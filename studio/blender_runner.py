"""Host-side helpers: run Blender headless, extract code, statically validate it."""

from __future__ import annotations

import ast
import json
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .config import HARNESS_PATH, find_blender

# Imports a generated scene script has no business making.
FORBIDDEN_IMPORTS = {
    "subprocess",
    "socket",
    "requests",
    "urllib",
    "urllib2",
    "urllib3",
    "http",
    "httplib",
    "shutil",
    "ctypes",
    "multiprocessing",
    "webbrowser",
    "ftplib",
    "smtplib",
    "telnetlib",
    "paramiko",
    "pip",
    "pty",
    "signal",
    "threading",
    "_thread",
    "asyncio",
}

FORBIDDEN_BUILTINS = {"eval", "exec", "compile", "__import__", "open", "input", "breakpoint"}

# os.<attr> calls that touch the filesystem or processes.
FORBIDDEN_OS_ATTRS = {
    "system",
    "popen",
    "remove",
    "unlink",
    "rmdir",
    "removedirs",
    "rename",
    "renames",
    "replace",
    "startfile",
    "kill",
    "execv",
    "execve",
    "spawnl",
    "putenv",
    "environ",
}

RESULT_PREFIX = "HARNESS_RESULT "


@dataclass
class BlenderResult:
    ok: bool
    returncode: int
    elapsed_s: float
    log: str = ""
    result: dict[str, Any] = field(default_factory=dict)
    error: str = ""
    timed_out: bool = False


def extract_code(text: str) -> str:
    """Pull the Python script out of a model reply.

    Handles fenced blocks (```python ...```), bare code, and code preceded by
    a short prose preamble. Returns '' when nothing usable is found.
    """
    if not text:
        return ""
    fence = re.compile(r"```[ \t]*(?:python|py|python3)?[ \t]*\r?\n(.*?)```", re.DOTALL)
    blocks = [m.group(1) for m in fence.finditer(text)]
    if blocks:
        good = [b for b in blocks if "bpy" in b] or blocks
        return max(good, key=len).strip() + "\n"

    lines = text.splitlines()
    start = None
    pattern = re.compile(r"^\s*(?:import bpy|from bpy|import bmesh|from bmesh|import math$|import os$|import random$|import sys$|def \w+\()")
    for i, line in enumerate(lines):
        if pattern.match(line):
            start = i
            break
    if start is None:
        return ""
    return "\n".join(lines[start:]).strip() + "\n"


def validate_script(code: str) -> list[str]:
    """Static checks on generated code before handing it to Blender.

    Returns a list of human-readable violations (empty list = safe to run).
    """
    violations: list[str] = []
    if not code or not code.strip():
        return ["The reply contained no Python code."]
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return [f"SyntaxError: {exc.msg} (line {exc.lineno})"]

    if "bpy" not in code:
        violations.append("The script does not use Blender's bpy module.")

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in FORBIDDEN_IMPORTS:
                    violations.append(f"Forbidden import '{alias.name}' (line {node.lineno}).")
        elif isinstance(node, ast.ImportFrom):
            root = (node.module or "").split(".")[0]
            if root in FORBIDDEN_IMPORTS:
                violations.append(f"Forbidden import from '{node.module}' (line {node.lineno}).")
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name):
                if func.id in FORBIDDEN_BUILTINS:
                    violations.append(f"Forbidden call '{func.id}()' (line {node.lineno}).")
            elif isinstance(func, ast.Attribute):
                if isinstance(func.value, ast.Name) and func.value.id == "os" and func.attr in FORBIDDEN_OS_ATTRS:
                    violations.append(f"Forbidden call 'os.{func.attr}()' (line {node.lineno}).")
        elif isinstance(node, ast.Attribute):
            # e.g. bpy.ops.render.render -> attr chain handled below via source scan
            pass

    if re.search(r"bpy\.ops\.render\.render\s*\(", code):
        violations.append("The script calls bpy.ops.render.render(); the harness owns rendering.")
    if re.search(r"bpy\.ops\.wm\.save_as_mainfile\s*\(", code):
        violations.append("The script calls bpy.ops.wm.save_as_mainfile(); the harness owns saving.")
    if re.search(r"bpy\.ops\.wm\.quit_blender\s*\(", code):
        violations.append("The script calls bpy.ops.wm.quit_blender(); the harness owns the lifecycle.")

    return violations


def run_blender(
    script_path: Path,
    out_dir: Path,
    width: int,
    height: int,
    *,
    prefix: str = "render",
    timeout_s: int = 1200,
    blender_exe: str | None = None,
) -> BlenderResult:
    """Execute a generated scene script in headless Blender and collect artifacts."""
    exe = blender_exe or find_blender()
    if not exe or not Path(exe).is_file():
        return BlenderResult(False, -1, 0.0, error="Blender executable not found. Install Blender or set BLENDER_PATH.")

    out_dir.mkdir(parents=True, exist_ok=True)
    cmd = [
        exe,
        "-b",
        "--factory-startup",
        "--python-exit-code",
        "1",
        "--python",
        str(HARNESS_PATH),
        "--",
        "--script",
        str(script_path),
        "--out",
        str(out_dir),
        "--width",
        str(width),
        "--height",
        str(height),
        "--prefix",
        prefix,
    ]
    started = time.time()
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            cwd=str(out_dir),
        )
        elapsed = round(time.time() - started, 2)
        stdout = proc.stdout or ""
        stderr = proc.stderr or ""
        log = stdout + ("\n----- STDERR -----\n" + stderr if stderr.strip() else "")
        try:
            (out_dir / "blender.log").write_text(log, encoding="utf-8", newline="\n")
        except OSError:
            pass

        parsed: dict[str, Any] = {}
        for line in stdout.splitlines():
            if line.startswith(RESULT_PREFIX):
                try:
                    parsed = json.loads(line[len(RESULT_PREFIX):])
                except ValueError:
                    parsed = {}

        ok = proc.returncode == 0 and bool(parsed.get("ok"))
        error = ""
        if not ok:
            if parsed.get("error"):
                error = str(parsed["error"])
            else:
                error = _tail(stderr.strip() or stdout.strip(), 4000)
            error = f"Blender exit code {proc.returncode}." + ("\n" + error if error else "")
        return BlenderResult(
            ok=ok,
            returncode=proc.returncode,
            elapsed_s=elapsed,
            log=log,
            result=parsed,
            error=error,
        )
    except subprocess.TimeoutExpired as exc:
        elapsed = round(time.time() - started, 2)
        out = (exc.stdout or "") if isinstance(exc.stdout, str) else ""
        err = (exc.stderr or "") if isinstance(exc.stderr, str) else ""
        log = out + ("\n----- STDERR -----\n" + err if err.strip() else "")
        try:
            (out_dir / "blender.log").write_text(log, encoding="utf-8", newline="\n")
        except OSError:
            pass
        return BlenderResult(
            False,
            -1,
            elapsed,
            log=log,
            error=f"Blender timed out after {timeout_s}s.",
            timed_out=True,
        )


def _tail(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text[-limit:] if len(text) > limit else text
