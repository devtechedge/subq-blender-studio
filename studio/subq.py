"""Minimal SubQ (OpenAI-compatible) chat client used by the studio.

Requests are streamed (SSE). A max-effort coding reply reasons for minutes
before it emits the script, and the non-streaming path was observed to sit
silent past the client timeout, while the streaming path delivers the reply.

The key is only ever placed in the Authorization header. It is never logged,
echoed in errors, or written to run files.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

import requests

from .config import (
    DEFAULT_BASE_URL,
    DEFAULT_EFFORT,
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    DEFAULT_TIMEOUT_S,
)


class SubQError(RuntimeError):
    """Raised when the SubQ API call fails after retries."""

    def __init__(self, message: str, status: int | None = None, body: str | None = None):
        super().__init__(message)
        self.status = status
        self.body = body


@dataclass
class Completion:
    content: str
    reasoning: str
    usage: dict[str, Any] = field(default_factory=dict)
    model: str = ""
    latency_s: float = 0.0
    response_id: str = ""
    finish_reason: str = ""


RETRYABLE_STATUS = {408, 409, 425, 429, 500, 502, 503, 504}


def consume_sse(lines: Iterable[str]) -> tuple[str, str, dict[str, Any], str, str, str]:
    """Fold OpenAI-style SSE lines into a single completion.

    Returns (content, reasoning, usage, model, response_id, finish_reason).
    """
    content_parts: list[str] = []
    reasoning_parts: list[str] = []
    usage: dict[str, Any] = {}
    model = ""
    response_id = ""
    finish_reason = ""
    for raw in lines:
        if not raw:
            continue
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", "replace")
        if not raw.startswith("data:"):
            continue
        data = raw[5:].strip()
        if data == "[DONE]":
            break
        try:
            chunk = json.loads(data)
        except ValueError:
            continue
        if chunk.get("id"):
            response_id = str(chunk["id"])
        if chunk.get("model"):
            model = str(chunk["model"])
        if chunk.get("usage"):
            usage = chunk["usage"]
        choices = chunk.get("choices") or []
        if not choices:
            continue
        delta = choices[0].get("delta") or {}
        if delta.get("reasoning"):
            reasoning_parts.append(str(delta["reasoning"]))
        if delta.get("content"):
            content_parts.append(str(delta["content"]))
        if choices[0].get("finish_reason"):
            finish_reason = str(choices[0]["finish_reason"])
    return "".join(content_parts), "".join(reasoning_parts), usage, model, response_id, finish_reason


def _read_error_body(resp: requests.Response) -> str:
    try:
        raw = b"".join(resp.iter_content(chunk_size=8192))
    except Exception:
        return ""
    return raw.decode("utf-8", "replace")[:2000]


class SubQClient:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        model: str = DEFAULT_MODEL,
        effort: str = DEFAULT_EFFORT,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        timeout_s: int = DEFAULT_TIMEOUT_S,
        max_retries: int = 3,
    ):
        if not api_key:
            raise SubQError("SUBQ_API_KEY is not set")
        self.api_key = api_key
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.effort = effort
        self.max_tokens = max_tokens
        self.timeout_s = timeout_s
        self.max_retries = max_retries

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }

    def list_models(self) -> list[str]:
        resp = requests.get(
            f"{self.base_url}/models",
            headers={"Authorization": f"Bearer {self.api_key}"},
            timeout=60,
        )
        if resp.status_code != 200:
            raise SubQError(
                f"GET /models failed with HTTP {resp.status_code}",
                status=resp.status_code,
                body=resp.text[:500],
            )
        data = resp.json()
        return [m.get("id", "") for m in data.get("data", []) if m.get("id")]

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        effort: str | None = None,
        max_tokens: int | None = None,
    ) -> Completion:
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "max_tokens": max_tokens or self.max_tokens,
            "reasoning_effort": effort or self.effort,
            "stream": True,
        }
        started = time.time()
        last_error: Exception | None = None
        for attempt in range(1, self.max_retries + 1):
            try:
                resp = requests.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    timeout=(30, self.timeout_s),
                    stream=True,
                )
            except requests.RequestException as exc:
                last_error = exc
                if attempt < self.max_retries:
                    time.sleep(2.0 * attempt)
                    continue
                raise SubQError(f"SubQ request failed: {type(exc).__name__}: {exc}") from exc

            with resp:
                if resp.status_code in RETRYABLE_STATUS and attempt < self.max_retries:
                    time.sleep(2.0 * attempt)
                    continue
                if resp.status_code != 200:
                    body = _read_error_body(resp)
                    raise SubQError(
                        f"SubQ API returned HTTP {resp.status_code}",
                        status=resp.status_code,
                        body=body,
                    )
                try:
                    content, reasoning, usage, model, response_id, finish_reason = consume_sse(
                        resp.iter_lines(decode_unicode=True)
                    )
                except requests.RequestException as exc:
                    last_error = exc
                    if attempt < self.max_retries:
                        time.sleep(2.0 * attempt)
                        continue
                    raise SubQError(f"SubQ stream interrupted: {type(exc).__name__}: {exc}") from exc

                return Completion(
                    content=content,
                    reasoning=reasoning,
                    usage=usage,
                    model=model or self.model,
                    latency_s=round(time.time() - started, 2),
                    response_id=response_id,
                    finish_reason=finish_reason,
                )

        raise SubQError(f"SubQ request failed after retries: {last_error}")


def usage_totals(usage: dict[str, Any] | None) -> dict[str, int]:
    """Flatten the usage block we care about into stable integer buckets."""
    usage = usage or {}
    details = usage.get("completion_tokens_details") or {}
    return {
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
        "reasoning_tokens": int(details.get("reasoning_tokens") or 0),
        "total_tokens": int(usage.get("total_tokens") or 0),
    }
