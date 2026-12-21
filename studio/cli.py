"""Command line entry point: python -m studio <doctor|generate|serve>."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

from . import __version__
from .config import (
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    DEFAULT_QUALITY,
    DEFAULT_ROUNDS,
    MAX_ROUNDS,
    OUTPUTS_DIR,
    QUALITY_PRESETS,
    find_blender,
    get_api_key,
    mask_key,
)
from .pipeline import generate_scene
from .server import DEFAULT_PORT, serve
from .subq import SubQClient, SubQError


def _cmd_doctor(args: argparse.Namespace) -> int:
    ok = True
    print("SubQ Blender Studio doctor")
    print("---------------------------")
    print(f"Python      : {sys.version.split()[0]} ({sys.executable})")

    key = get_api_key()
    if key:
        print(f"SUBQ_API_KEY: found ({mask_key(key)})")
    else:
        print("SUBQ_API_KEY: MISSING (set it in the environment or ~/.dsh/.credentials.yaml)")
        ok = False

    if key:
        client = SubQClient(key, base_url=args.base_url, model=args.model)
        try:
            models = client.list_models()
            has_model = args.model in models
            print(f"SubQ API    : reachable at {client.base_url} ({len(models)} models)")
            print(f"Model       : {args.model} -> {'available' if has_model else 'NOT LISTED'}")
            if not has_model:
                ok = False
        except SubQError as exc:
            print(f"SubQ API    : FAILED - {exc}")
            ok = False

    exe = find_blender()
    if exe:
        version = ""
        try:
            out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=60)
            version = (out.stdout or "").strip().splitlines()[0] if out.stdout else ""
        except Exception as exc:  # pragma: no cover - environment dependent
            version = f"(version check failed: {exc})"
        print(f"Blender     : {exe}")
        print(f"Blender ver : {version}")
    else:
        print("Blender     : NOT FOUND (install Blender 4.3+ or set BLENDER_PATH)")
        ok = False

    print(f"Outputs     : {OUTPUTS_DIR}")
    print("---------------------------")
    print("STATUS: OK" if ok else "STATUS: NOT READY")
    return 0 if ok else 1


def _cmd_generate(args: argparse.Namespace) -> int:
    prompt = " ".join(args.prompt).strip()
    if not prompt:
        print("A creative brief is required.", file=sys.stderr)
        return 2

    def on_event(entry: dict) -> None:
        print(f"[{entry.get('t', '')}] {entry.get('message', '')}", flush=True)

    run = generate_scene(
        prompt,
        rounds=args.rounds,
        quality=args.quality,
        effort=args.effort,
        model=args.model,
        base_url=args.base_url,
        on_event=on_event,
    )
    data = run.data
    print()
    print("Run:", run.id)
    print("Status:", data.get("status"))
    if data.get("final"):
        print("Final render:", run.dir / data["final"]["render"])
        print("Blend file  :", run.dir / data["final"]["blend"])
        if data["final"].get("glb"):
            print("glTF export  :", run.dir / data["final"]["glb"])
    if data.get("error"):
        print("Error:", data["error"], file=sys.stderr)
    return 0 if data.get("status") == "done" else 1


def _cmd_serve(args: argparse.Namespace) -> int:
    serve(port=args.port, open_browser=args.open)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m studio",
        description="SubQ Blender Studio - turn a text brief into a rendered 3D scene with SubQ Savant and Blender.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="Check the SubQ key, API reachability and Blender.")
    p_doc.add_argument("--model", default=DEFAULT_MODEL)
    p_doc.add_argument("--base-url", default=DEFAULT_BASE_URL)
    p_doc.set_defaults(func=_cmd_doctor)

    p_gen = sub.add_parser("generate", help="Generate and render a 3D scene from a text brief.")
    p_gen.add_argument("prompt", nargs="+", help="The creative brief (wrap in quotes).")
    p_gen.add_argument("--rounds", type=int, default=DEFAULT_ROUNDS, help=f"Art-direction refinements after the first render (0-{MAX_ROUNDS}).")
    p_gen.add_argument("--quality", choices=list(QUALITY_PRESETS), default=DEFAULT_QUALITY)
    p_gen.add_argument("--effort", choices=["low", "high", "max"], default="max")
    p_gen.add_argument("--model", default=DEFAULT_MODEL)
    p_gen.add_argument("--base-url", default=DEFAULT_BASE_URL)
    p_gen.set_defaults(func=_cmd_generate)

    p_srv = sub.add_parser("serve", help="Start the local web studio.")
    p_srv.add_argument("--port", type=int, default=DEFAULT_PORT)
    p_srv.add_argument("--open", action="store_true", help="Open the studio in your default browser.")
    p_srv.set_defaults(func=_cmd_serve)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
