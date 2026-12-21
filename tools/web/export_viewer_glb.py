"""Runs INSIDE Blender: build a viewer-friendly GLB from a saved scene.blend.

glTF cannot carry Blender's procedural shader graphs, so materials whose Base
Color is driven by noise / ramps export as plain white. For the website's
interactive viewer only, this opens the finished .blend, resolves a
representative base colour for each material from its node tree, flattens that
one input, and exports a separate viewer.glb. The original scene.blend and
scene.glb are never modified.

Invoked as:
  blender.exe -b --factory-startup --python-exit-code 1 --python export_viewer_glb.py -- \
      --blend <scene.blend> --out <viewer.glb>
"""

import json
import os
import sys

from mathutils import Vector


def parse_args():
    argv = sys.argv
    args = argv[argv.index("--") + 1:] if "--" in argv else []
    opts = {}
    i = 0
    while i < len(args):
        if i + 1 < len(args) and not args[i + 1].startswith("--"):
            opts[args[i].lstrip("-")] = args[i + 1]
            i += 2
        else:
            opts[args[i].lstrip("-")] = "1"
            i += 1
    return opts


def _average(colors):
    colors = [c for c in colors if c]
    if not colors:
        return None
    return tuple(sum(c[i] for c in colors) / len(colors) for i in range(3))


SKIP_TYPES = {
    "ShaderNodeTexNoise", "ShaderNodeTexVoronoi", "ShaderNodeTexWave", "ShaderNodeTexGradient",
    "ShaderNodeTexMagic", "ShaderNodeTexBrick", "ShaderNodeTexChecker", "ShaderNodeTexWhiteNoise",
    "ShaderNodeTexCoord", "ShaderNodeNewGeometry", "ShaderNodeTexImage", "ShaderNodeTexEnvironment",
    "ShaderNodeBsdfPrincipled", "ShaderNodeOutputMaterial", "ShaderNodeBump", "ShaderNodeNormalMap",
    "ShaderNodeMapping", "ShaderNodeVectorMath", "ShaderNodeMath", "ShaderNodeSeparateXYZ",
    "ShaderNodeCombineXYZ", "ShaderNodeValToRGB_placeholder",
}


def socket_color(socket, depth=0, seen=None):
    """Best-effort representative RGB for a shader socket, or None."""
    if socket is None or depth > 24:
        return None
    seen = seen if seen is not None else set()
    if not socket.is_linked:
        try:
            v = socket.default_value
            n = len(v)
        except TypeError:
            return None
        if n >= 3:
            return (float(v[0]), float(v[1]), float(v[2]))
        return None
    link = socket.links[0]
    node = link.from_node
    if node.name in seen:
        return None
    seen.add(node.name)
    return _node_color(node, depth + 1, seen)


def _node_color(node, depth, seen):
    t = node.bl_idname
    if t == "ShaderNodeValToRGB":
        ramp = node.color_ramp
        samples = []
        for x in (0.2, 0.4, 0.5, 0.6, 0.8):
            c = ramp.evaluate(x)
            samples.append((float(c[0]), float(c[1]), float(c[2])))
        return _average(samples)
    if t == "ShaderNodeRGB":
        v = node.outputs[0].default_value
        return (float(v[0]), float(v[1]), float(v[2]))
    if t == "ShaderNodeMix":
        # RGBA mode has two enabled RGBA inputs named A and B plus a Factor.
        cols = [s for s in node.inputs if s.type == "RGBA" and s.enabled]
        if len(cols) >= 2:
            return _average([socket_color(s, depth, seen) for s in cols[:2]])
        return None
    if t == "ShaderNodeMixRGB":
        return _average([socket_color(node.inputs[1], depth, seen), socket_color(node.inputs[2], depth, seen)])
    if t in ("ShaderNodeHueSaturation", "ShaderNodeBrightContrast", "ShaderNodeGamma", "ShaderNodeRGBCurve"):
        for s in node.inputs:
            if s.type == "RGBA" and s.enabled:
                return socket_color(s, depth, seen)
        return None
    if t in SKIP_TYPES:
        return None
    # Generic: try enabled RGBA inputs first
    for s in node.inputs:
        if s.enabled and s.type == "RGBA":
            c = socket_color(s, depth, seen)
            if c:
                return c
    return None


def _upstream_colors(node, seen=None):
    """Collect colours from every RGB / ColorRamp node feeding this node."""
    seen = seen if seen is not None else set()
    found = []
    if node.name in seen:
        return found
    seen.add(node.name)
    if node.bl_idname == "ShaderNodeValToRGB":
        ramp = node.color_ramp
        c = ramp.evaluate(0.5)
        found.append((float(c[0]), float(c[1]), float(c[2])))
    elif node.bl_idname == "ShaderNodeRGB":
        v = node.outputs[0].default_value
        found.append((float(v[0]), float(v[1]), float(v[2])))
    for s in node.inputs:
        if s.is_linked and s.enabled:
            for link in s.links:
                found += _upstream_colors(link.from_node, seen)
    return found


def resolve_base_color(bsdf):
    socket = bsdf.inputs.get("Base Color")
    if socket is None:
        return None, "none"
    if not socket.is_linked:
        return None, "constant"
    c = socket_color(socket)
    if c:
        return c, "direct"
    # fallback: average every colour node anywhere upstream of the base colour
    upstream = []
    for link in socket.links:
        upstream += _upstream_colors(link.from_node, set())
    c = _average(upstream)
    if c:
        return c, "upstream"
    return None, "unresolved"


VOLUME_NODES = {"ShaderNodeVolumeScatter", "ShaderNodeVolumeAbsorption", "ShaderNodeVolumePrincipled"}
BLOCKER_NAME_PARTS = ("fog", "mist", "volume", "nightsky", "night_sky", "backdrop", "skybox", "background")
MAX_EMISSION_STRENGTH = 2.0


def _is_blocker(obj):
    """True for volumetrics and sky/backdrop cards that hide the scene in a viewer."""
    name = obj.name.lower()
    if any(part in name for part in BLOCKER_NAME_PARTS):
        return True
    for slot in obj.material_slots:
        mat = slot.material
        if mat is None or mat.node_tree is None:
            continue
        if mat.name.lower().startswith("mat_vol") or "volume" in mat.name.lower():
            return True
        if any(n.bl_idname in VOLUME_NODES for n in mat.node_tree.nodes):
            return True
    return False


def main():
    opts = parse_args()
    blend = opts["blend"]
    out = opts["out"]
    bpy = __import__("bpy")
    bpy.ops.wm.open_mainfile(filepath=blend)
    report = {"resolved": [], "unresolved": [], "constant": [], "removed": [], "emission_clamped": []}

    # Remove volumetrics and sky/backdrop cards that are impossible or ugly in glTF.
    removed = []
    for obj in list(bpy.context.scene.objects):
        if obj.type == "MESH" and _is_blocker(obj):
            removed.append(obj.name)
            bpy.data.objects.remove(obj, do_unlink=True)
    report["removed"] = removed

    # Focus box for the viewer camera: ignore walls, windows and sky shells so
    # the model is framed instead of the whole room. Converted from Blender's
    # Z-up coordinates to glTF's Y-up convention: (x, y, z) -> (x, z, -y).
    env_parts = ("wall", "window", "sky", "ceiling", "backdrop")
    focus_objs = []
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH":
            continue
        mats = [s.material.name.lower() for s in obj.material_slots if s.material]
        name = obj.name.lower()
        is_env = any(any(part in m for part in env_parts) for m in mats) or any(part in name for part in ("wall_", "win_", "window", "nightsky"))
        if not is_env:
            focus_objs.append(obj)
    if not focus_objs:
        focus_objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    bpy.context.view_layer.update()
    mn = [1e18, 1e18, 1e18]
    mx = [-1e18, -1e18, -1e18]
    for obj in focus_objs:
        for corner in obj.bound_box:
            w = obj.matrix_world @ Vector(corner)
            for i in range(3):
                mn[i] = min(mn[i], w[i])
                mx[i] = max(mx[i], w[i])
    report["focus"] = {
        "min": [round(mn[0], 4), round(mn[2], 4), round(-mx[1], 4)],
        "max": [round(mx[0], 4), round(mx[2], 4), round(-mn[1], 4)],
        "objects": len(focus_objs),
    }

    for mat in bpy.data.materials:
        if not mat.node_tree:
            continue
        bsdf = next((n for n in mat.node_tree.nodes if n.bl_idname == "ShaderNodeBsdfPrincipled"), None)
        if bsdf is None:
            continue
        emit_color = bsdf.inputs.get("Emission Color")
        if emit_color is not None and emit_color.is_linked:
            ec = socket_color(emit_color)
            if ec:
                for link in list(emit_color.links):
                    mat.node_tree.links.remove(link)
                emit_color.default_value = (ec[0], ec[1], ec[2], 1.0)
                report.setdefault("emission_resolved", []).append([mat.name, [round(c, 3) for c in ec]])
        emit_strength = bsdf.inputs.get("Emission Strength")
        if emit_strength is not None:
            current = float(emit_strength.default_value)
            if current > MAX_EMISSION_STRENGTH:
                for link in list(emit_strength.links):
                    mat.node_tree.links.remove(link)
                emit_strength.default_value = MAX_EMISSION_STRENGTH
                report["emission_clamped"].append([mat.name, round(current, 2)])
        color, how = resolve_base_color(bsdf)
        if how == "constant":
            v = bsdf.inputs["Base Color"].default_value
            report["constant"].append([mat.name, [round(float(v[0]), 3), round(float(v[1]), 3), round(float(v[2]), 3)]])
        elif color:
            socket = bsdf.inputs["Base Color"]
            for link in list(socket.links):
                mat.node_tree.links.remove(link)
            socket.default_value = (color[0], color[1], color[2], 1.0)
            report["resolved"].append([mat.name, [round(c, 3) for c in color], how])
        else:
            report["unresolved"].append(mat.name)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=out, export_format="GLB")
    print("VIEWER_EXPORT " + json.dumps(report), flush=True)
    print("VIEWER_EXPORT_BYTES " + str(os.path.getsize(out)), flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
