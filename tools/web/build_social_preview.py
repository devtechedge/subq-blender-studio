"""Compose the 1280x640 social preview from the hero orrery render.

Writes byte-identical copies to web/assets/social-preview.png (served by the
site) and docs/screenshots/social-preview.png (uploaded manually on GitHub).
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "outputs" / "20261221-180007-a-cinematic-macro-still-life" / "final" / "hero.png"
OUT_WEB = ROOT / "web" / "assets" / "social-preview.png"
OUT_DOCS = ROOT / "docs" / "screenshots" / "social-preview.png"
W, H = 1280, 640
FONT_DIR = Path(r"C:\Windows\Fonts")


def font(names: list[str], size: int) -> ImageFont.FreeTypeFont:
    for name in names:
        p = FONT_DIR / name
        if p.is_file():
            return ImageFont.truetype(str(p), size)
    return ImageFont.load_default()


def main() -> int:
    im = Image.open(SRC).convert("RGB")
    scale = max(W / im.width, H / im.height)
    nw, nh = round(im.width * scale), round(im.height * scale)
    im = im.resize((nw, nh), Image.LANCZOS)
    left = (nw - W) // 2
    top = max(0, min(nh - H, int((nh - H) * 0.35)))
    im = im.crop((left, top, left + W, top + H))

    arr = np.asarray(im).astype(np.float32)
    x = np.linspace(0, 1, W)[None, :, None]
    y = np.linspace(0, 1, H)[:, None, None]
    dark_left = np.clip(1.0 - x / 0.74, 0, 1) ** 1.35
    alpha = 0.95 * dark_left + 0.08
    alpha = np.clip(alpha + 0.42 * np.clip((y - 0.62) / 0.38, 0, 1), 0, 0.97)
    bg = np.array([6, 8, 12], dtype=np.float32)
    out = arr * (1 - alpha) + bg * alpha
    base = Image.fromarray(out.clip(0, 255).astype(np.uint8))

    draw = ImageDraw.Draw(base)
    amber = (255, 166, 87)
    soft = (214, 222, 233)
    white = (246, 248, 251)

    # small cube mark
    cx, cy, r = 92, 84, 22
    for pts in [
        [(cx, cy - r), (cx + r, cy - r / 2), (cx + r, cy + r / 2), (cx, cy + r), (cx - r, cy + r / 2), (cx - r, cy - r / 2), (cx, cy - r)],
        [(cx - r, cy - r / 2), (cx, cy), (cx + r, cy - r / 2)],
        [(cx, cy), (cx, cy + r)],
    ]:
        draw.line(pts, fill=amber, width=3, joint="curve")

    f_eyebrow = font(["seguisb.ttf", "segoeuib.ttf", "segoeui.ttf"], 17)
    f_title = font(["segoeuib.ttf", "seguisb.ttf", "segoeui.ttf"], 74)
    f_sub = font(["seguisb.ttf", "segoeuib.ttf", "segoeui.ttf"], 40)
    f_foot = font(["segoeui.ttf"], 19)

    draw.text((132, 74), "TEXT  →  PROCEDURAL BLENDER  →  RENDERED STILL", font=f_eyebrow, fill=amber)
    draw.text((70, 250), "SubQ × Blender Studio", font=f_title, fill=white)
    draw.text((70, 352), "One sentence in.", font=f_sub, fill=soft)
    draw.text((70, 406), "A rendered 3D world out.", font=f_sub, fill=amber)
    draw.text((70, 566), "subq-savant-latest · reasoning_effort: max · Blender 5.3.1 ARM64 · Cycles + EEVEE", font=f_foot, fill=(170, 182, 198))

    OUT_WEB.parent.mkdir(parents=True, exist_ok=True)
    OUT_DOCS.parent.mkdir(parents=True, exist_ok=True)
    base.save(OUT_WEB, "PNG", optimize=True)
    data = OUT_WEB.read_bytes()
    OUT_DOCS.write_bytes(data)
    print(f"wrote {OUT_WEB} ({len(data):,} bytes)")
    print(f"wrote {OUT_DOCS} ({OUT_DOCS.stat().st_size:,} bytes)")
    print("under 1 MB:", len(data) < 1_000_000)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
