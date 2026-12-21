"""Runs INSIDE Blender (bpy available). Executes a generated scene script, then
saves the .blend, exports a .glb and renders the hero still.

Invoked as:
  blender.exe -b --factory-startup --python-exit-code 1 --python render_harness.py -- \
      --script <scene.py> --out <dir> --width 1920 --height 1080 --prefix render

The last stdout line starting with HARNESS_RESULT is a JSON summary parsed by
studio/blender_runner.py. Exit code 0 means every artifact was written.
"""

import json
import os
import runpy
import sys
import time
import traceback


def _parse_args():
    argv = sys.argv
    args = argv[argv.index("--") + 1:] if "--" in argv else []
    opts = {}
    i = 0
    while i < len(args):
        key = args[i].lstrip("-")
        if i + 1 < len(args) and not args[i + 1].startswith("--"):
            opts[key] = args[i + 1]
            i += 2
        else:
            opts[key] = "1"
            i += 1
    return opts


def _emit(result):
    print("HARNESS_RESULT " + json.dumps(result), flush=True)


def main():
    opts = _parse_args()
    script = opts["script"]
    out_dir = opts["out"]
    width = int(opts.get("width", "1280"))
    height = int(opts.get("height", "720"))
    prefix = opts.get("prefix", "render")
    os.makedirs(out_dir, exist_ok=True)

    timings = {}
    t0 = time.time()
    try:
        runpy.run_path(script, run_name="__main__")
    except SystemExit as exc:
        code = exc.code
        if code not in (0, None):
            traceback.print_exc()
            _emit({"ok": False, "stage": "script", "error": "SystemExit(%r)" % (code,)})
            return 1
    except BaseException:
        tb = traceback.format_exc()
        sys.stderr.write(tb + "\n")
        sys.stderr.flush()
        _emit({"ok": False, "stage": "script", "error": tb[-4000:]})
        return 1
    timings["script_s"] = round(time.time() - t0, 2)

    import bpy  # imported after the generated script so its reset cannot break us

    scene = bpy.context.scene
    cams = [o for o in scene.objects if o.type == "CAMERA"]
    if scene.camera is None:
        if cams:
            scene.camera = cams[0]
        else:
            _emit({"ok": False, "stage": "camera", "error": "The scene has no camera and scene.camera is not set."})
            return 2

    stats = {
        "engine": scene.render.engine,
        "camera": scene.camera.name,
        "lens_mm": round(float(scene.camera.data.lens), 2),
        "objects": len(scene.objects),
        "meshes": sum(1 for o in scene.objects if o.type == "MESH"),
        "materials": len(bpy.data.materials),
        "lights": sum(1 for o in scene.objects if o.type == "LIGHT"),
        "render_size": [width, height],
    }
    if scene.render.engine == "CYCLES":
        stats["cycles_samples"] = int(scene.cycles.samples)
        stats["cycles_denoise"] = bool(scene.cycles.use_denoising)
    elif scene.render.engine == "BLENDER_EEVEE":
        stats["eevee_samples"] = int(scene.eevee.taa_render_samples)

    # Harness owns output geometry and paths.
    scene.render.resolution_x = width
    scene.render.resolution_y = height
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.render.image_settings.color_depth = "8"
    scene.render.use_file_extension = False
    render_path = os.path.join(out_dir, prefix + ".png")
    scene.render.filepath = render_path

    if scene.render.engine == "CYCLES":
        # A denoised frame is always the better default for the hero still.
        try:
            scene.cycles.use_denoising = True
        except Exception:
            pass

    blend_path = os.path.join(out_dir, "scene.blend")
    glb_path = os.path.join(out_dir, "scene.glb")

    timings["save_blend_s"] = 0.0
    t = time.time()
    try:
        bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    except Exception:
        tb = traceback.format_exc()
        sys.stderr.write(tb + "\n")
        _emit({"ok": False, "stage": "save_blend", "error": tb[-4000:]})
        return 3
    timings["save_blend_s"] = round(time.time() - t, 2)

    glb_warning = ""
    timings["export_glb_s"] = 0.0
    t = time.time()
    try:
        bpy.ops.export_scene.gltf(filepath=glb_path, export_format="GLB")
    except Exception as exc:  # export is a bonus; the render is the deliverable
        glb_warning = "%s: %s" % (type(exc).__name__, exc)
    timings["export_glb_s"] = round(time.time() - t, 2)

    timings["render_s"] = 0.0
    t = time.time()
    try:
        bpy.ops.render.render(write_still=True)
    except Exception:
        tb = traceback.format_exc()
        sys.stderr.write(tb + "\n")
        _emit({"ok": False, "stage": "render", "error": tb[-4000:]})
        return 4
    timings["render_s"] = round(time.time() - t, 2)

    render_ok = os.path.isfile(render_path) and os.path.getsize(render_path) > 0
    result = {
        "ok": bool(render_ok),
        "stage": "done" if render_ok else "render",
        "stats": stats,
        "timings": timings,
        "render": render_path,
        "render_bytes": os.path.getsize(render_path) if os.path.isfile(render_path) else 0,
        "blend": blend_path,
        "blend_bytes": os.path.getsize(blend_path) if os.path.isfile(blend_path) else 0,
        "glb": glb_path if os.path.isfile(glb_path) else "",
        "glb_bytes": os.path.getsize(glb_path) if os.path.isfile(glb_path) else 0,
        "glb_warning": glb_warning,
    }
    if not render_ok:
        result["error"] = "Blender finished without writing the render PNG."
    _emit(result)
    return 0 if render_ok else 5


if __name__ == "__main__":
    sys.exit(main())
