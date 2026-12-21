"""Build the static showcase assets for the Vercel frontend from outputs/.

Reads the completed runs under ../outputs, writes optimized WebP previews and
downloadable originals into web/assets/scenes/<slug>/, and emits
web/assets/scenes.json which the page renders.

Usage (from the project root):
    python web/scripts/build_assets.py
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from studio.config import find_blender  # noqa: E402

OUTPUTS = ROOT / "outputs"
WEB = ROOT / "web"
ASSETS = WEB / "assets" / "scenes"
DATA_PATH = WEB / "assets" / "scenes.json"
EXPORT_VIEWER_SCRIPT = Path(__file__).with_name("export_viewer_glb.py")

# Curated ordering and copy for the runs we shipped.
SCENES = [
    {
        "slug": "orrery-hero",
        "run_id": "20261221-180007-a-cinematic-macro-still-life",
        "title": "The Astronomer's Orrery",
        "tagline": "A brass orrery under a glass cloche on a moonlit desk, art-directed across two passes.",
        "accent": "#ffb45e",
    },
    {
        "slug": "mushroom-grove",
        "run_id": "20261221-182513-a-bioluminescent-mushroom-gr",
        "title": "Bioluminescent Grove",
        "tagline": "A midnight mushroom grove in EEVEE, pushed from pastel haze to dramatic glow.",
        "accent": "#7ce8ff",
    },
    {
        "slug": "orrery-quick",
        "run_id": "20261221-174445-a-cinematic-macro-still-life",
        "title": "Orrery, Quick Study",
        "tagline": "The first single-pass run, including an automatic repair when the first script crashed.",
        "accent": "#ff8a3d",
    },
]

ENGINE_LABEL = {"CYCLES": "Cycles", "BLENDER_EEVEE": "EEVEE", "BLENDER_WORKBENCH": "Workbench"}


def save_webp(src: Path, dst: Path, max_width: int, quality: int) -> tuple[int, int]:
    with Image.open(src) as im:
        rgb = im.convert("RGB")
        if rgb.width > max_width:
            h = round(rgb.height * max_width / rgb.width)
            rgb = rgb.resize((max_width, h), Image.LANCZOS)
        dst.parent.mkdir(parents=True, exist_ok=True)
        rgb.save(dst, "WEBP", quality=quality, method=6)
        return rgb.width, rgb.height


def export_viewer_glb(blend_path: Path, out_path: Path) -> dict:
    """Run Blender headless to write a flattened-colour viewer.glb.

    The original scene.blend and scene.glb are only read, never modified.
    """
    blender = find_blender()
    if not blender:
        return {"ok": False, "error": "Blender not found"}
    cmd = [
        blender, "-b", "--factory-startup", "--python-exit-code", "1",
        "--python", str(EXPORT_VIEWER_SCRIPT),
        "--", "--blend", str(blend_path), "--out", str(out_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=900)
    report = {}
    for line in (proc.stdout or "").splitlines():
        if line.startswith("VIEWER_EXPORT "):
            try:
                report = json.loads(line[len("VIEWER_EXPORT "):])
            except ValueError:
                report = {}
    if proc.returncode != 0 or not out_path.is_file():
        tail = (proc.stderr or proc.stdout or "").strip()[-600:]
        return {"ok": False, "error": f"Blender exit {proc.returncode}: {tail}"}
    return {
        "ok": True,
        "bytes": out_path.stat().st_size,
        "resolved": len(report.get("resolved", [])),
        "constant": len(report.get("constant", [])),
        "unresolved": report.get("unresolved", []),
        "removed": report.get("removed", []),
        "emission_clamped": report.get("emission_clamped", []),
        "emission_resolved": report.get("emission_resolved", []),
        "focus": report.get("focus"),
    }


def build_scene(spec: dict) -> dict:
    run_dir = OUTPUTS / spec["run_id"]
    run = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    if run.get("status") != "done" or not run.get("final"):
        raise SystemExit(f"Run {spec['run_id']} is not finished (status={run.get('status')})")

    slug = spec["slug"]
    out_dir = ASSETS / slug
    dl_dir = out_dir / "downloads"
    if out_dir.exists():
        shutil.rmtree(out_dir)
    dl_dir.mkdir(parents=True, exist_ok=True)

    cfg = run["config"]
    final = run["final"]
    final_render = run_dir / final["render"]

    final_w, final_h = save_webp(final_render, out_dir / "final.webp", min(cfg["width"], 1920), 88)
    save_webp(final_render, out_dir / "final-thumb.webp", 640, 80)

    # Downloadable originals (byte-identical copies of what Blender produced).
    downloads = {
        "png": f"assets/scenes/{slug}/downloads/hero.png",
        "blend": f"assets/scenes/{slug}/downloads/scene.blend",
        "glb": f"assets/scenes/{slug}/downloads/scene.glb",
        "script": f"assets/scenes/{slug}/downloads/scene.py",
        "run": f"assets/scenes/{slug}/downloads/run.json",
    }
    shutil.copyfile(final_render, dl_dir / "hero.png")
    shutil.copyfile(run_dir / final["blend"], dl_dir / "scene.blend")
    shutil.copyfile(run_dir / final["scene_py"], dl_dir / "scene.py")
    shutil.copyfile(run_dir / "run.json", dl_dir / "run.json")
    has_glb = bool(final.get("glb")) and (run_dir / final["glb"]).is_file()
    if has_glb:
        shutil.copyfile(run_dir / final["glb"], dl_dir / "scene.glb")
    else:
        downloads.pop("glb")

    # Separate viewer-only GLB with procedural base colours flattened for glTF.
    viewer_glb = out_dir / "viewer.glb"
    viewer_report = export_viewer_glb(run_dir / final["blend"], viewer_glb) if has_glb else {"ok": False, "error": "no glb"}

    passes = []
    for rd in run.get("rounds", []):
        idx = rd["index"]
        if rd.get("status") != "ok" or not rd.get("render"):
            continue
        render_path = run_dir / rd["render"]
        webp_rel = f"assets/scenes/{slug}/pass-{idx:02d}.webp"
        save_webp(render_path, WEB / webp_rel, 1600, 86)
        stats = rd.get("stats", {})
        engine = stats.get("engine", "")
        usage = rd.get("usage", {})
        model_s = round(sum(float(a.get("latency_s") or 0.0) for a in rd.get("attempts", [])), 2)
        errors = []
        for a in rd.get("attempts", []):
            if a.get("status") in ("error", "rejected") and a.get("error"):
                lines = [ln.strip() for ln in str(a["error"]).splitlines() if ln.strip()]
                if lines:
                    errors.append(lines[-1])
        passes.append(
            {
                "index": idx,
                "kind": rd.get("kind", ""),
                "title": rd.get("title", f"Pass {idx}"),
                "image": webp_rel,
                "engine": engine,
                "engine_label": ENGINE_LABEL.get(engine, engine),
                "samples": stats.get("cycles_samples") or stats.get("eevee_samples") or 0,
                "objects": stats.get("objects", 0),
                "meshes": stats.get("meshes", 0),
                "materials": stats.get("materials", 0),
                "lights": stats.get("lights", 0),
                "lens_mm": stats.get("lens_mm", 0),
                "render_s": round(float(rd.get("render_s") or 0.0), 2),
                "blender_s": round(float(rd.get("blender_elapsed_s") or 0.0), 2),
                "model_s": model_s,
                "attempts": len(rd.get("attempts", [])),
                "note": errors[0] if errors else "",
                "usage": usage,
                "html_render": f"outputs/{run['id']}/" + rd["render"],
            }
        )

    final_stats = final.get("stats", {})
    engine = final_stats.get("engine", "")
    return {
        "slug": slug,
        "run_id": run["id"],
        "title": spec["title"],
        "tagline": spec["tagline"],
        "accent": spec["accent"],
        "prompt": run["prompt"],
        "status": run["status"],
        "quality": cfg["quality"],
        "width": cfg["width"],
        "height": cfg["height"],
        "refinements": cfg["rounds"],
        "elapsed_s": run["elapsed_s"],
        "model": cfg["model"],
        "effort": cfg["effort"],
        "engine": engine,
        "engine_label": ENGINE_LABEL.get(engine, engine),
        "samples": final_stats.get("cycles_samples") or final_stats.get("eevee_samples") or 0,
        "objects": final_stats.get("objects", 0),
        "meshes": final_stats.get("meshes", 0),
        "materials": final_stats.get("materials", 0),
        "lights": final_stats.get("lights", 0),
        "lens_mm": final_stats.get("lens_mm", 0),
        "render_s": final.get("render_s", 0),
        "usage": run["usage"],
        "final": {
            "image": f"assets/scenes/{slug}/final.webp",
            "thumb": f"assets/scenes/{slug}/final-thumb.webp",
            "width": final_w,
            "height": final_h,
            "bytes": (out_dir / "final.webp").stat().st_size,
            "round": final.get("round"),
        },
        "downloads": downloads,
        "sizes": {k: (out_dir / "downloads" / v.rsplit("/", 1)[-1]).stat().st_size for k, v in downloads.items()},
        "has_glb": has_glb,
        "viewer_glb": f"assets/scenes/{slug}/viewer.glb" if viewer_report.get("ok") else (f"assets/scenes/{slug}/downloads/scene.glb" if has_glb else ""),
        "viewer_focus": viewer_report.get("focus") if viewer_report.get("ok") else None,
        "viewer": viewer_report,
        "passes": passes,
    }


def main() -> int:
    scenes = []
    for spec in SCENES:
        scene = build_scene(spec)
        scenes.append(scene)
        v = scene["viewer"]
        print(
            f"{scene['slug']:<14} passes={len(scene['passes'])} final={scene['final']['width']}x{scene['final']['height']} "
            f"webp={scene['final']['bytes']:,}B glb={'yes' if scene['has_glb'] else 'no'} "
            f"viewer_glb={'ok ' + format(v.get('bytes', 0), ',') + 'B resolved=' + str(v.get('resolved', 0)) + ' constant=' + str(v.get('constant', 0)) + ' unresolved=' + str(len(v.get('unresolved', []))) + ' removed=' + str(len(v.get('removed', []))) + ' clamped=' + str(len(v.get('emission_clamped', []))) if v.get('ok') else 'FAILED ' + str(v.get('error', ''))}"
        )
    data = {
        "app": "SubQ Blender Studio",
        "generated_from": "outputs/*/run.json",
        "model": scenes[0]["model"] if scenes else "subq-savant-latest",
        "effort": scenes[0]["effort"] if scenes else "max",
        "scenes": scenes,
    }
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATA_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {DATA_PATH} ({DATA_PATH.stat().st_size:,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
