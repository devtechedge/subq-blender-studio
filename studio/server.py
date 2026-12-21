"""Local web UI for SubQ Blender Studio (stdlib only: ThreadingHTTPServer)."""

from __future__ import annotations

import json
import mimetypes
import queue
import threading
import time
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from . import __version__
from .config import (
    DEFAULT_BASE_URL,
    DEFAULT_EFFORT,
    DEFAULT_MODEL,
    MAX_ROUNDS,
    QUALITY_PRESETS,
    STATIC_DIR,
    find_blender,
    get_api_key,
    mask_key,
    resolve_outputs_dir,
)
from .pipeline import Run, create_run, generate_scene, now_iso

DEFAULT_PORT = 8777

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".svg": "image/svg+xml",
    ".txt": "text/plain; charset=utf-8",
    ".log": "text/plain; charset=utf-8",
    ".py": "text/plain; charset=utf-8",
    ".glb": "model/gltf-binary",
    ".gltf": "model/gltf+json",
    ".blend": "application/octet-stream",
    ".json.tmp": "application/octet-stream",
}

DOWNLOAD_NAMES = {
    ".png": "render.png",
    ".blend": "scene.blend",
    ".glb": "scene.glb",
    ".py": "scene.py",
    ".log": "blender.log",
}


def safe_output_file(outputs_dir: Path, url_path: str) -> Path | None:
    """Resolve /outputs/<run>/<rel> inside outputs_dir, or None if unsafe/missing."""
    prefix = "/outputs/"
    if not url_path.startswith(prefix):
        return None
    rel = unquote(url_path[len(prefix):])
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." or "\\" in p or ":" in p or "\x00" in p for p in parts):
        return None
    base = outputs_dir.resolve()
    target = base.joinpath(*parts).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        return None
    return target if target.is_file() else None


class StudioState:
    """Queue + worker shared by the HTTP handler threads."""

    def __init__(self, outputs_dir: Path):
        self.outputs_dir = Path(outputs_dir)
        self.outputs_dir.mkdir(parents=True, exist_ok=True)
        self.queue: "queue.Queue[Run | None]" = queue.Queue()
        self.jobs: dict[str, Run] = {}
        self.lock = threading.Lock()
        self.worker = threading.Thread(target=self._work, name="studio-worker", daemon=True)
        self.worker.start()

    def enqueue(self, run: Run) -> None:
        with self.lock:
            self.jobs[run.id] = run
        self.queue.put(run)

    def _work(self) -> None:
        while True:
            run = self.queue.get()
            try:
                if run is None:
                    continue
                cfg = run.data["config"]
                generate_scene(
                    run.data["prompt"],
                    run=run,
                    rounds=int(cfg.get("rounds", 0)),
                    quality=cfg.get("quality", "standard"),
                    effort=cfg.get("effort", DEFAULT_EFFORT),
                    model=cfg.get("model", DEFAULT_MODEL),
                    blender_exe=cfg.get("blender") or None,
                    root=self.outputs_dir,
                )
            except Exception:
                tb = traceback.format_exc()
                try:
                    if run is not None:
                        run.set(status="failed", stage="failed", error="Internal error: " + tb[-1500:], finished_at=now_iso())
                        run.event("Run failed with an internal error", "error")
                except Exception:
                    pass
            finally:
                self.queue.task_done()

    def load(self, run_id: str) -> dict[str, Any] | None:
        if not run_id or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_" for c in run_id):
            return None
        path = self.outputs_dir / run_id / "run.json"
        if not path.is_file():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def summaries(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for path in self.outputs_dir.glob("*/run.json"):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            final = data.get("final") or {}
            items.append(
                {
                    "id": data.get("id", path.parent.name),
                    "prompt": data.get("prompt", ""),
                    "status": data.get("status", "unknown"),
                    "stage": data.get("stage", ""),
                    "created_at": data.get("created_at", ""),
                    "elapsed_s": data.get("elapsed_s", 0),
                    "rounds": len(data.get("rounds") or []),
                    "render": f"/outputs/{data.get('id', path.parent.name)}/{final['render']}" if final.get("render") else "",
                    "error": data.get("error", ""),
                }
            )
        items.sort(key=lambda x: x.get("created_at") or "", reverse=True)
        return items


class StudioHandler(BaseHTTPRequestHandler):
    server_version = f"SubQBlenderStudio/{__version__}"
    protocol_version = "HTTP/1.1"
    studio: StudioState  # injected on the subclass

    # quiet default per-request stderr logging
    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        pass

    # -- low level helpers ------------------------------------------
    def _send(self, status: int, body: bytes, content_type: str, extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _json(self, obj: Any, status: int = 200) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _file(self, path: Path, download: bool = False) -> None:
        try:
            body = path.read_bytes()
        except OSError:
            self._json({"error": "File could not be read"}, 404)
            return
        suffix = path.suffix.lower()
        ctype = CONTENT_TYPES.get(suffix) or mimetypes.guess_type(str(path))[0] or "application/octet-stream"
        extra = {}
        if download:
            name = DOWNLOAD_NAMES.get(suffix, path.name)
            extra["Content-Disposition"] = f'attachment; filename="{name}"'
        self._send(200, body, ctype, extra)

    # -- routes ------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        try:
            if path in ("/", "/index.html"):
                self._file(STATIC_DIR / "index.html")
                return
            if path.startswith("/static/"):
                name = path[len("/static/"):]
                if any(c in name for c in ("/", "\\", "..", ":")) or not name:
                    self._json({"error": "Not found"}, 404)
                    return
                target = STATIC_DIR / name
                if not target.is_file():
                    self._json({"error": "Not found"}, 404)
                    return
                self._file(target)
                return
            if path == "/health":
                self._json({"ok": True, "app": "SubQ Blender Studio", "version": __version__})
                return
            if path == "/api/config":
                self._json(self._config())
                return
            if path == "/api/jobs":
                self._json({"jobs": self.studio.summaries()})
                return
            if path.startswith("/api/jobs/"):
                run_id = path[len("/api/jobs/"):].strip("/")
                data = self.studio.load(run_id)
                if data is None:
                    self._json({"error": "Run not found"}, 404)
                    return
                self._json(data)
                return
            if path.startswith("/outputs/"):
                target = safe_output_file(self.studio.outputs_dir, path)
                if target is None:
                    self._json({"error": "File not found"}, 404)
                    return
                self._file(target, download=query.get("download", ["0"])[0] in ("1", "true", "yes"))
                return
            self._json({"error": "Not found"}, 404)
        except Exception:
            traceback.print_exc()
            self._json({"error": "Internal server error"}, 500)

    def do_POST(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path != "/api/generate":
            self._json({"error": "Not found"}, 404)
            return
        try:
            length = int(self.headers.get("Content-Length") or "0")
        except ValueError:
            length = 0
        if length <= 0 or length > 2_000_000:
            self._json({"error": "Request body is empty or too large."}, 400)
            return
        try:
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._json({"error": "Body must be JSON."}, 400)
            return
        if not isinstance(payload, dict):
            self._json({"error": "Body must be a JSON object."}, 400)
            return

        prompt = str(payload.get("prompt") or "").strip()
        if not prompt:
            self._json({"error": "Write a creative brief first."}, 400)
            return
        if len(prompt) > 6000:
            self._json({"error": "The brief is too long (6000 characters max)."}, 400)
            return
        try:
            rounds = int(payload.get("rounds", 1))
        except (TypeError, ValueError):
            self._json({"error": "'rounds' must be a number."}, 400)
            return
        rounds = max(0, min(rounds, MAX_ROUNDS))
        quality = str(payload.get("quality") or "hero")
        if quality not in QUALITY_PRESETS:
            self._json({"error": f"Unknown quality preset: {quality}"}, 400)
            return
        if not get_api_key():
            self._json({"error": "SUBQ_API_KEY is not set. Add it to your environment or ~/.dsh/.credentials.yaml, then restart the studio."}, 400)
            return
        blender = find_blender()
        if not blender:
            self._json({"error": "Blender was not found. Install Blender 4.3+ or set BLENDER_PATH."}, 400)
            return

        try:
            run = create_run(
                prompt,
                root=self.studio.outputs_dir,
                model=DEFAULT_MODEL,
                effort=DEFAULT_EFFORT,
                rounds=rounds,
                quality=quality,
                blender=blender,
            )
        except Exception as exc:
            self._json({"error": f"Could not start the run: {exc}"}, 500)
            return
        self.studio.enqueue(run)
        self._json({"id": run.id, "run": run.data}, 201)

    def _config(self) -> dict[str, Any]:
        key = get_api_key()
        blender = find_blender()
        return {
            "app": "SubQ Blender Studio",
            "version": __version__,
            "model": DEFAULT_MODEL,
            "effort": DEFAULT_EFFORT,
            "base_url": DEFAULT_BASE_URL,
            "has_api_key": bool(key),
            "key_hint": mask_key(key),
            "blender": blender or "",
            "quality_presets": QUALITY_PRESETS,
            "max_rounds": MAX_ROUNDS,
            "default_quality": "hero",
            "default_rounds": 1,
            "outputs_dir": str(self.studio.outputs_dir),
        }


class StudioServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_server(port: int = DEFAULT_PORT, host: str = "127.0.0.1", outputs_dir: Path | None = None) -> StudioServer:
    state = StudioState(outputs_dir or resolve_outputs_dir())
    handler = type("BoundStudioHandler", (StudioHandler,), {"studio": state})
    httpd = StudioServer((host, port), handler)
    httpd.state = state  # type: ignore[attr-defined]
    return httpd


def serve(port: int = DEFAULT_PORT, open_browser: bool = False, host: str = "127.0.0.1", outputs_dir: Path | None = None) -> None:
    httpd = make_server(port=port, host=host, outputs_dir=outputs_dir)
    actual_port = httpd.server_address[1]
    url = f"http://{host}:{actual_port}/"
    print(f"SubQ Blender Studio is running at {url}")
    print("Press Ctrl+C to stop.")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\nStopping studio...")
    finally:
        httpd.server_close()
