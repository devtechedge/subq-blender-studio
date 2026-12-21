"""Generation pipeline: brief -> SubQ Savant -> Blender -> render -> critique -> refine."""

from __future__ import annotations

import base64
import io
import json
import os
import re
import shutil
import threading
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from . import __version__
from .blender_runner import BlenderResult, extract_code, run_blender, validate_script
from .config import (
    DEFAULT_BASE_URL,
    DEFAULT_EFFORT,
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    DEFAULT_QUALITY,
    DEFAULT_ROUNDS,
    DEFAULT_TIMEOUT_S,
    MAX_ROUNDS,
    QUALITY_PRESETS,
    find_blender,
    get_api_key,
    resolve_outputs_dir,
)
from .prompts import SYSTEM_PROMPT, critique_instruction, initial_user_message, repair_user_message
from .subq import SubQClient, SubQError, usage_totals

EventCallback = Callable[[dict[str, Any]], None]


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def clock() -> str:
    return datetime.now().strftime("%H:%M:%S")


def slugify(text: str, max_len: int = 28) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    slug = re.sub(r"-{2,}", "-", slug)
    if len(slug) > max_len:
        slug = slug[:max_len].rstrip("-")
    return slug or "scene"


def new_run_id(prompt: str, root: Path) -> str:
    base = time.strftime("%Y%m%d-%H%M%S") + "-" + slugify(prompt)
    candidate = base
    n = 2
    while (Path(root) / candidate).exists():
        candidate = f"{base}-{n}"
        n += 1
    return candidate


def _empty_usage() -> dict[str, int]:
    return {"calls": 0, "prompt_tokens": 0, "completion_tokens": 0, "reasoning_tokens": 0, "total_tokens": 0}


def _add_usage(total: dict[str, int], usage: dict[str, Any]) -> None:
    u = usage_totals(usage)
    total["calls"] = int(total.get("calls", 0)) + 1
    for key in ("prompt_tokens", "completion_tokens", "reasoning_tokens", "total_tokens"):
        total[key] = int(total.get(key, 0)) + u[key]


class Run:
    """A single generation run backed by outputs/<id>/run.json."""

    def __init__(
        self,
        prompt: str,
        *,
        root: Path,
        run_id: str,
        model: str,
        effort: str,
        rounds: int,
        quality: str,
        width: int,
        height: int,
        blender: str | None,
        on_event: EventCallback | None = None,
    ):
        self.root = Path(root)
        self.id = run_id
        self.dir = self.root / run_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self._t0 = time.time()
        self._save_lock = threading.Lock()
        self.on_event = on_event
        created = now_iso()
        self.data: dict[str, Any] = {
            "id": run_id,
            "app": "SubQ Blender Studio",
            "app_version": __version__,
            "prompt": prompt,
            "status": "queued",
            "stage": "queued",
            "created_at": created,
            "updated_at": created,
            "started_at": None,
            "finished_at": None,
            "elapsed_s": 0.0,
            "config": {
                "model": model,
                "effort": effort,
                "rounds": rounds,
                "quality": quality,
                "width": width,
                "height": height,
                "blender": blender or "",
                "base_url": DEFAULT_BASE_URL,
            },
            "rounds": [],
            "final": None,
            "usage": _empty_usage(),
            "events": [],
            "error": "",
        }
        self.save()

    # -- persistence -------------------------------------------------
    def touch(self) -> None:
        self.data["updated_at"] = now_iso()
        self.data["elapsed_s"] = round(time.time() - self._t0, 1)

    def save(self) -> None:
        with self._save_lock:
            self.dir.mkdir(parents=True, exist_ok=True)
            tmp = self.dir / f"run.json.{threading.get_ident()}.tmp"
            tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
            os.replace(tmp, self.dir / "run.json")

    def set(self, **fields: Any) -> None:
        self.data.update(fields)
        self.touch()
        self.save()

    def event(self, message: str, kind: str = "info") -> None:
        self.touch()
        entry = {"t": clock(), "kind": kind, "message": message, "elapsed_s": self.data["elapsed_s"]}
        self.data["events"].append(entry)
        if len(self.data["events"]) > 500:
            self.data["events"] = self.data["events"][-500:]
        self.save()
        if self.on_event:
            try:
                self.on_event(entry)
            except Exception:
                pass

    def add_usage(self, usage: dict[str, Any]) -> None:
        _add_usage(self.data["usage"], usage)
        self.touch()
        self.save()


def create_run(
    prompt: str,
    *,
    root: Path | None = None,
    run_id: str | None = None,
    model: str = DEFAULT_MODEL,
    effort: str = DEFAULT_EFFORT,
    rounds: int = DEFAULT_ROUNDS,
    quality: str = DEFAULT_QUALITY,
    on_event: EventCallback | None = None,
    blender: str | None = None,
) -> Run:
    root = Path(root) if root else resolve_outputs_dir()
    if quality not in QUALITY_PRESETS:
        raise ValueError(f"Unknown quality preset: {quality!r}")
    preset = QUALITY_PRESETS[quality]
    return Run(
        prompt,
        root=root,
        run_id=run_id or new_run_id(prompt, root),
        model=model,
        effort=effort,
        rounds=rounds,
        quality=quality,
        width=preset["width"],
        height=preset["height"],
        blender=blender or find_blender(),
        on_event=on_event,
    )


def _preview_jpeg(png_path: Path, max_width: int = 1024, quality: int = 88) -> bytes | None:
    try:
        from PIL import Image

        with Image.open(png_path) as im:
            rgb = im.convert("RGB")
            if rgb.width > max_width:
                new_h = max(1, round(rgb.height * max_width / rgb.width))
                rgb = rgb.resize((max_width, new_h), Image.LANCZOS)
            buf = io.BytesIO()
            rgb.save(buf, "JPEG", quality=quality)
            return buf.getvalue()
    except Exception:
        try:
            return png_path.read_bytes()
        except OSError:
            return None


def _critique_content(prompt: str, code: str, stats_line: str, jpeg: bytes | None) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = [{"type": "text", "text": critique_instruction(prompt, code, stats_line)}]
    if jpeg:
        b64 = base64.b64encode(jpeg).decode("ascii")
        parts.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64}})
    return parts


def _write_text(path: Path, text: str) -> None:
    path.write_text(text or "", encoding="utf-8", newline="\n")


def _chat_with_heartbeat(client: SubQClient, messages: list[dict[str, Any]], run: Run):
    """Call the model while keeping run.json's elapsed timer ticking for the UI.

    Max-effort calls can reason silently for minutes, so without this the web
    page would show a frozen elapsed time until the reply lands.
    """
    stop = threading.Event()

    def beat() -> None:
        while not stop.wait(15):
            try:
                run.touch()
                run.save()
            except Exception:
                break

    thread = threading.Thread(target=beat, name="studio-heartbeat", daemon=True)
    thread.start()
    try:
        return client.chat(messages)
    finally:
        stop.set()
        thread.join(timeout=2)


def _copy_if_exists(src: Path, dst: Path) -> bool:
    if src.is_file():
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, dst)
        return True
    return False


def generate_scene(
    prompt: str,
    *,
    run: Run | None = None,
    rounds: int = DEFAULT_ROUNDS,
    quality: str = DEFAULT_QUALITY,
    effort: str = DEFAULT_EFFORT,
    model: str = DEFAULT_MODEL,
    api_key: str | None = None,
    blender_exe: str | None = None,
    root: Path | None = None,
    on_event: EventCallback | None = None,
    max_repairs: int = 2,
    blender_timeout_s: int = 1200,
    timeout_s: int = DEFAULT_TIMEOUT_S,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    base_url: str = DEFAULT_BASE_URL,
    run_id: str | None = None,
) -> Run:
    """Generate a 3D scene from a text brief and render it.

    One initial concept render plus ``rounds`` art-direction refinements, each
    one a fresh look at the previous render. Blender errors and static
    validation failures are fed back to the model for repair, up to
    ``max_repairs`` times per round.
    """
    if not prompt or not prompt.strip():
        raise ValueError("The creative brief is empty.")
    if quality not in QUALITY_PRESETS:
        raise ValueError(f"Unknown quality preset: {quality!r}")
    rounds = max(0, min(int(rounds), MAX_ROUNDS))

    key = api_key or get_api_key()
    if not key:
        raise RuntimeError("SUBQ_API_KEY is not set. Add it to the environment or ~/.dsh/.credentials.yaml.")

    exe = blender_exe or find_blender()
    if not exe or not Path(exe).is_file():
        raise RuntimeError("Blender was not found. Install Blender 4.3+ or set BLENDER_PATH.")

    if run is None:
        run = create_run(
            prompt.strip(),
            root=root,
            run_id=run_id,
            model=model,
            effort=effort,
            rounds=rounds,
            quality=quality,
            on_event=on_event,
            blender=exe,
        )
    else:
        run.on_event = on_event
        run._t0 = time.time()

    cfg = run.data["config"]
    width, height = int(cfg["width"]), int(cfg["height"])
    rounds = int(cfg.get("rounds", rounds))

    client = SubQClient(key, base_url=base_url, model=model, effort=effort, max_tokens=max_tokens, timeout_s=timeout_s)

    run.set(status="running", stage="concept", started_at=now_iso(), error="")
    run.event(
        f"Started {model} at {effort} effort: {rounds + 1} render(s) planned at {width}x{height} ({quality})"
    )

    current_code: str | None = None
    last_good: dict[str, Any] | None = None
    failure: str = ""

    try:
        for phase in range(rounds + 1):
            round_no = phase + 1
            kind = "concept" if phase == 0 else "refine"
            title = "Concept" if phase == 0 else f"Art-direction pass {phase}"
            round_dir = run.dir / "rounds" / f"round-{round_no:02d}"
            round_dir.mkdir(parents=True, exist_ok=True)
            round_t0 = time.time()

            round_rec: dict[str, Any] = {
                "index": round_no,
                "kind": kind,
                "title": title,
                "status": "running",
                "started_at": now_iso(),
                "finished_at": None,
                "attempts": [],
                "usage": _empty_usage(),
                "render": "",
                "blend": "",
                "glb": "",
                "scene_py": "",
                "log": "",
                "render_s": 0.0,
                "blender_elapsed_s": 0.0,
                "stats": {},
                "error": "",
            }
            run.data["rounds"].append(round_rec)
            run.set(stage="concept" if phase == 0 else "refining")
            run.event(
                f"Round {round_no}/{rounds + 1} - {title}: asking {model} ({effort} effort) to "
                + ("design the scene" if phase == 0 else "study the render and rewrite the scene")
            )

            if phase == 0:
                messages: list[dict[str, Any]] = [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": initial_user_message(prompt.strip())},
                ]
            else:
                assert current_code is not None and last_good is not None
                jpeg = _preview_jpeg(run.dir / last_good["render"]) if last_good.get("render") else None
                stats_line = _stats_line(last_good, width, height)
                messages = [
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": _critique_content(prompt.strip(), current_code, stats_line, jpeg),
                    },
                ]
                if not jpeg:
                    run.event("Preview image could not be read; critique will be text-only", "warn")

            round_ok = False
            last_error = ""
            for attempt in range(1, max_repairs + 2):
                attempt_rec: dict[str, Any] = {"attempt": attempt, "started_at": now_iso(), "status": "running"}
                round_rec["attempts"].append(attempt_rec)
                try:
                    completion = _chat_with_heartbeat(client, messages, run)
                except SubQError as exc:
                    last_error = str(exc)
                    attempt_rec.update(status="error", error=last_error, finished_at=now_iso())
                    raise

                _write_text(round_dir / f"response-attempt-{attempt}.txt", completion.content)
                if completion.reasoning:
                    _write_text(round_dir / f"reasoning-attempt-{attempt}.txt", completion.reasoning)

                usage = usage_totals(completion.usage)
                _add_usage(round_rec["usage"], completion.usage)
                run.add_usage(completion.usage)
                attempt_rec.update(
                    status="replied",
                    latency_s=completion.latency_s,
                    usage=usage,
                    response_id=completion.response_id,
                    finish_reason=completion.finish_reason,
                )
                run.event(
                    f"{model} replied in {completion.latency_s}s ({usage['completion_tokens']} output tokens, "
                    f"{usage['reasoning_tokens']} reasoning tokens)"
                )

                if not completion.content.strip():
                    last_error = (
                        f"The model returned no script content (finish_reason={completion.finish_reason!r}, "
                        f"{usage['completion_tokens']} completion tokens, {usage['reasoning_tokens']} reasoning tokens). "
                        "The whole output budget was likely spent on internal reasoning. Be decisive: keep internal "
                        "reasoning concise and output the complete Blender Python script now."
                    )
                    attempt_rec.update(status="empty", error=last_error, finished_at=now_iso())
                    run.event(
                        f"Attempt {attempt}: no script came back ({usage['reasoning_tokens']} reasoning tokens, "
                        f"finish={completion.finish_reason})",
                        "warn",
                    )
                    if attempt <= max_repairs:
                        messages.append({"role": "assistant", "content": completion.content or "(no content)"})
                        messages.append({"role": "user", "content": repair_user_message(last_error, attempt)})
                        run.set(stage="repairing")
                        continue
                    break

                code = extract_code(completion.content)
                violations = validate_script(code)
                if violations:
                    last_error = "Static validation failed:\n" + "\n".join(f"- {v}" for v in violations)
                    _write_text(round_dir / f"rejected-attempt-{attempt}.py", code)
                    attempt_rec.update(status="rejected", error=last_error, finished_at=now_iso())
                    run.event(f"Attempt {attempt} rejected before Blender: {violations[0]}", "warn")
                    if attempt <= max_repairs:
                        messages.append({"role": "assistant", "content": completion.content})
                        messages.append({"role": "user", "content": repair_user_message(last_error, attempt)})
                        run.set(stage="repairing")
                        continue
                    break

                scene_path = round_dir / "scene.py"
                _write_text(scene_path, code)
                attempt_rec["scene_py"] = f"rounds/round-{round_no:02d}/scene.py"

                run.set(stage="rendering")
                run.event(
                    f"Blender: building the scene and rendering {width}x{height} (attempt {attempt}, up to {blender_timeout_s}s)"
                )
                bres: BlenderResult = run_blender(
                    scene_path, round_dir, width, height, timeout_s=blender_timeout_s, blender_exe=exe
                )
                attempt_rec["blender_returncode"] = bres.returncode
                attempt_rec["blender_elapsed_s"] = bres.elapsed_s
                round_rec["blender_elapsed_s"] = bres.elapsed_s

                if bres.ok:
                    timings = bres.result.get("timings", {}) or {}
                    stats = bres.result.get("stats", {}) or {}
                    round_rec.update(
                        status="ok",
                        finished_at=now_iso(),
                        render=f"rounds/round-{round_no:02d}/render.png",
                        blend=f"rounds/round-{round_no:02d}/scene.blend",
                        glb=f"rounds/round-{round_no:02d}/scene.glb" if bres.result.get("glb") else "",
                        scene_py=f"rounds/round-{round_no:02d}/scene.py",
                        log=f"rounds/round-{round_no:02d}/blender.log",
                        render_s=float(timings.get("render_s", 0.0) or 0.0),
                        stats=stats,
                        error="",
                    )
                    if bres.result.get("glb_warning"):
                        run.event(f"glTF export warning: {bres.result['glb_warning']}", "warn")
                    last_error = ""
                    attempt_rec.update(status="ok", finished_at=now_iso())
                    current_code = code
                    last_good = round_rec
                    round_ok = True
                    run.event(
                        f"Round {round_no} render saved in {bres.elapsed_s}s total "
                        f"({round_rec['render_s']}s render, {stats.get('engine', '?')}, {stats.get('objects', '?')} objects)",
                        "success",
                    )
                    break

                last_error = bres.error or "Blender failed."
                attempt_rec.update(status="error", error=last_error[-6000:], finished_at=now_iso())
                first_line = next((ln.strip() for ln in last_error.splitlines() if ln.strip()), "unknown error")
                run.event(f"Blender attempt {attempt} failed: {first_line[:240]}", "error")
                if attempt <= max_repairs:
                    messages.append({"role": "assistant", "content": completion.content})
                    messages.append({"role": "user", "content": repair_user_message(last_error, attempt)})
                    run.set(stage="repairing")
                    continue
                break

            if not round_ok:
                round_rec["status"] = "failed"
                round_rec["error"] = last_error
                round_rec["finished_at"] = now_iso()
                round_rec["total_s"] = round(time.time() - round_t0, 2)
                run.event(f"Round {round_no} failed after repair attempts", "error")
                if phase == 0:
                    failure = last_error
                break

            round_rec["total_s"] = round(time.time() - round_t0, 2)
            run.save()

        if last_good is None:
            run.set(status="failed", stage="failed", error=failure or "No render was produced.", finished_at=now_iso())
            run.event("Run failed: no render was produced", "error")
            return run

        final_dir = run.dir / "final"
        final_dir.mkdir(parents=True, exist_ok=True)
        _copy_if_exists(run.dir / last_good["render"], final_dir / "hero.png")
        _copy_if_exists(run.dir / last_good["blend"], final_dir / "scene.blend")
        if last_good.get("glb"):
            _copy_if_exists(run.dir / last_good["glb"], final_dir / "scene.glb")
        _copy_if_exists(run.dir / last_good["scene_py"], final_dir / "scene.py")

        run.data["final"] = {
            "round": last_good["index"],
            "title": last_good["title"],
            "render": "final/hero.png",
            "blend": "final/scene.blend",
            "glb": "final/scene.glb" if (final_dir / "scene.glb").is_file() else "",
            "scene_py": "final/scene.py",
            "stats": last_good.get("stats", {}),
            "render_s": last_good.get("render_s", 0.0),
        }
        total = run.data["usage"]
        run.set(status="done", stage="done", finished_at=now_iso(), error="")
        run.event(
            f"Done. Final image from round {last_good['index']} saved to final/hero.png "
            f"({total['calls']} model calls, {total['completion_tokens']} output tokens, "
            f"{total['reasoning_tokens']} reasoning tokens, {run.data['elapsed_s']}s total)",
            "success",
        )
        return run

    except Exception as exc:
        msg = f"{type(exc).__name__}: {exc}"
        run.set(status="failed", stage="failed", error=msg, finished_at=now_iso())
        run.event(f"Run failed: {msg}", "error")
        return run


def _stats_line(round_rec: dict[str, Any], width: int, height: int) -> str:
    stats = round_rec.get("stats", {}) or {}
    bits = [
        f"resolution {width}x{height}",
        f"engine {stats.get('engine', 'unknown')}",
        f"objects {stats.get('objects', '?')}",
        f"render time {round_rec.get('render_s', 0)}s",
    ]
    if stats.get("cycles_samples") is not None:
        bits.append(f"cycles samples {stats.get('cycles_samples')}")
    if stats.get("eevee_samples") is not None:
        bits.append(f"eevee samples {stats.get('eevee_samples')}")
    if stats.get("lens_mm") is not None:
        bits.append(f"lens {stats.get('lens_mm')}mm")
    return ", ".join(bits)
