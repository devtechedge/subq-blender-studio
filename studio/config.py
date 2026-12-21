"""Configuration, paths and environment discovery for SubQ Blender Studio."""

from __future__ import annotations

import glob
import os
import re
import shutil
import sys
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parent.parent
PKG_DIR = Path(__file__).resolve().parent
OUTPUTS_DIR = APP_ROOT / "outputs"
STATIC_DIR = PKG_DIR / "static"
HARNESS_PATH = PKG_DIR / "render_harness.py"

DEFAULT_BASE_URL = "https://api.subq.ai/v1"
DEFAULT_MODEL = "subq-savant-latest"
DEFAULT_EFFORT = "max"
# 128,000 is this model's max output budget in the DSH SubQ provider config.
# At reasoning_effort=max a complex brief can spend 64k+ tokens reasoning
# before it writes the script, so a smaller cap returns no code at all.
DEFAULT_MAX_TOKENS = 128000
DEFAULT_TIMEOUT_S = 1800

# Render size presets. Samples and engine are chosen by the model inside the
# generated script; the harness only fixes resolution and output paths.
QUALITY_PRESETS = {
    "draft": {"label": "Draft", "width": 960, "height": 540},
    "standard": {"label": "Standard", "width": 1280, "height": 720},
    "hero": {"label": "Hero", "width": 1920, "height": 1080},
}

DEFAULT_QUALITY = "standard"
DEFAULT_ROUNDS = 1  # number of art-direction refinements after the first render
MAX_ROUNDS = 4


def get_api_key() -> str | None:
    """Find SUBQ_API_KEY without ever logging it.

    Order: process environment -> Windows user/machine environment ->
    DSH credentials store (~/.dsh/.credentials.yaml, refs section).
    """
    value = os.environ.get("SUBQ_API_KEY")
    if value and value.strip():
        return value.strip()

    if sys.platform == "win32":
        try:
            import winreg

            for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
                try:
                    with winreg.OpenKey(root, "Environment") as key:
                        raw, _kind = winreg.QueryValueEx(key, "SUBQ_API_KEY")
                    if raw and str(raw).strip():
                        return str(raw).strip()
                except OSError:
                    continue
        except ImportError:
            pass

    cred = Path.home() / ".dsh" / ".credentials.yaml"
    if cred.is_file():
        try:
            text = cred.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            text = ""
        match = re.search(r"^\s*SUBQ_API_KEY:\s*(\S+)\s*$", text, re.MULTILINE)
        if match:
            return match.group(1).strip().strip("\"'")
    return None


def mask_key(key: str | None) -> str:
    """Safe display form of a key: never reveals more than a prefix."""
    if not key:
        return "(not set)"
    return f"{key[:3]}...{key[-2:]} (len {len(key)})"


def find_blender() -> str | None:
    """Locate blender.exe: env override, PATH, then Program Files installs."""
    override = os.environ.get("BLENDER_PATH")
    if override and Path(override).is_file():
        return str(Path(override))

    which = shutil.which("blender") or shutil.which("blender.exe")
    if which:
        return which

    candidates: list[str] = []
    roots = [
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local"))) / "Programs",
    ]
    for root in roots:
        candidates += glob.glob(str(root / "Blender Foundation" / "Blender *" / "blender.exe"))

    def version_key(path: str) -> tuple[int, ...]:
        match = re.search(r"Blender[ _-](\d+)(?:\.(\d+))?", path, re.IGNORECASE)
        if not match:
            return (0, 0)
        return tuple(int(g) for g in match.groups() if g is not None)

    candidates.sort(key=version_key, reverse=True)
    return candidates[0] if candidates else None


def relative_to_app(path: Path) -> str:
    try:
        return path.resolve().relative_to(APP_ROOT.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def resolve_outputs_dir() -> Path:
    """Outputs directory, overridable with SUBQ_STUDIO_OUTPUTS (used by tests)."""
    override = os.environ.get("SUBQ_STUDIO_OUTPUTS")
    return Path(override) if override else OUTPUTS_DIR
