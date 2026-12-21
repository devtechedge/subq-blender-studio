import bpy
import math
import random
from mathutils import Vector

bpy.ops.wm.read_factory_settings(use_empty=True)
random.seed(7)
scene = bpy.context.scene


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------
def clamp(v, lo, hi):
    if v < lo:
        return lo
    if v > hi:
        return hi
    return v


def smoothstep(e0, e1, x):
    if e0 == e1:
        return 0.0
    t = clamp((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def set_input(node, name, value):
    try:
        node.inputs[name].default_value = value
    except Exception:
        pass


def add_noise(nt, vector_socket, scale, detail=5.0, roughness=0.55, distortion=0.0):
    n = nt.nodes.new("ShaderNodeTexNoise")
    set_input(n, "Scale", scale)
    set_input(n, "Detail", detail)
    set_input(n, "Roughness", roughness)
    set_input(n, "Distortion", distortion)
    nt.links.new(vector_socket, n.inputs["Vector"])
    return n


def add_ramp(nt, stops, input_socket=None):
    r = nt.nodes.new("ShaderNodeValToRGB")
    els = r.color_ramp.elements
    c0 = stops[0][1]
    c1 = stops[1][1]
    els[0].position = stops[0][0]
    els[0].color = (c0[0], c0[1], c0[2], 1.0)
    els[1].position = stops[1][0]
    els[1].color = (c1[0], c1[1], c1[2], 1.0)
    for pos, col in stops[2:]:
        e = els.new(pos)
        e.color = (col[0], col[1], col[2], 1.0)
    if input_socket is not None:
        nt.links.new(input_socket, r.inputs["Fac"])
    return r


def create_principled(name):
    mat = bpy.data.materials.new(name)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    if bsdf is None:
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        out = nt.nodes.get("Material Output")
        if out is None:
            out = nt.nodes.new("ShaderNodeOutputMaterial")
        nt.links.new(bsdf.outputs[0], out.inputs[0])
    return mat, nt, bsdf


def create_mesh_object(name, verts, faces, material, smooth=True, location=(0.0, 0.0, 0.0)):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(verts, [], faces)
    mesh.validate(verbose=False)
    mesh.update()
    if material is not None:
        mesh.materials.append(material)
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = location
    if smooth:
        for poly in mesh.polygons:
            poly.use_smooth = True
    return obj


def sphere_geometry(radius=1.0, segments=12, rings=8, noise_amp=0.0, seed=0.0):
    verts = []
    faces = []
    verts.append((0.0, 0.0, radius))
    for ri in range(1, rings):
        phi = math.pi * ri / rings
        rr = radius * math.sin(phi)
        z = radius * math.cos(phi)
        for s in range(segments):
            th = 2.0 * math.pi * s / segments
            x = rr * math.cos(th)
            y = rr * math.sin(th)
            zz = z
            if noise_amp != 0.0:
                n = (
                    math.sin(x * 2.7 + seed) * math.cos(y * 3.1 + seed * 0.7)
                    + 0.6 * math.sin(zz * 4.3 + seed * 1.4)
                    + 0.35 * math.sin((x + y) * 5.1 + seed)
                )
                sc = 1.0 + noise_amp * n
                x *= sc
                y *= sc
                zz *= sc
            verts.append((x, y, zz))
    verts.append((0.0, 0.0, -radius))
    top = 0
    bottom = len(verts) - 1
    for s in range(segments):
        faces.append((top, 1 + s, 1 + (s + 1) % segments))
    for ri in range(rings - 2):
        a0 = 1 + ri * segments
        b0 = 1 + (ri + 1) * segments
        for s in range(segments):
            a = a0 + s
            b = a0 + (s + 1) % segments
            c = b0 + s
            d = b0 + (s + 1) % segments
            faces.append((a, c, d, b))
    last = 1 + (rings - 2) * segments
    for s in range(segments):
        faces.append((last + s, bottom, last + (s + 1) % segments))
    return verts, faces


def append_world_geo(dst_v, dst_f, src_v, src_f):
    off = len(dst_v)
    dst_v.extend(src_v)
    for f in src_f:
        dst_f.append(tuple(off + i for i in f))


def append_scaled_geo(dst_v, dst_f, src_v, src_f, cx, cy, cz, sx, sy=None, sz=None):
    if sy is None:
        sy = sx
    if sz is None:
        sz = sx
    off = len(dst_v)
    for v in src_v:
        dst_v.append((cx + v[0] * sx, cy + v[1] * sy, cz + v[2] * sz))
    for f in src_f:
        dst_f.append(tuple(off + i for i in f))


def weighted_choice(items):
    total = 0.0
    for _, w in items:
        total += w
    r = random.random() * total
    acc = 0.0
    for k, w in items:
        acc += w
        if r <= acc:
            return k
    return items[-1][0]


# -----------------------------------------------------------------------------
# Stream and terrain functions
# -----------------------------------------------------------------------------
def stream_center(y):
    return 0.65 * math.sin(y * 0.33 + 0.4) + 0.15 * math.sin(y * 0.13 + 1.2) - 0.1


def stream_halfwidth(y):
    return 1.05 + 0.28 * math.sin(y * 0.5 + 0.8) + 0.10 * math.sin(y * 1.3 + 0.2)


def terrain_height(x, y):
    c = stream_center(y)
    hw = stream_halfwidth(y)
    edge = abs(x - c) - hw
    und = (
        0.16
        + 0.20 * math.sin(x * 0.55 + 0.3) * math.cos(y * 0.42 + 0.8)
        + 0.09 * math.sin(y * 0.8 + x * 0.23 + 0.5)
    )
    if und < 0.10:
        und = 0.10
    bank = und + 0.16 * smoothstep(0.0, 2.2, edge) + 0.035 * max(0.0, edge - 0.5)
    bed = -0.55 + 0.06 * math.sin(y * 1.15) + 0.04 * math.sin(x * 1.9 + y * 0.7)
    t = smoothstep(-0.25, 0.60, edge)
    h = bed * (1.0 - t) + bank * t
    if edge > 0.2:
        h += 0.03 * math.sin(x * 3.1 + y * 1.7) * smoothstep(0.2, 1.0, edge)
    return h


# -----------------------------------------------------------------------------
# Materials
# -----------------------------------------------------------------------------
def make_cap_material(name, col_a, col_b, spot_col, strength, spot_strength, roughness=0.26):
    mat, nt, bsdf = create_principled(name)
    bsdf.inputs["Base Color"].default_value = (
        0.015 + col_a[0] * 0.10,
        0.015 + col_a[1] * 0.10,
        0.02 + col_a[2] * 0.10,
        1.0,
    )
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["IOR"].default_value = 1.42
    set_input(bsdf, "Coat Weight", 0.7)
    set_input(bsdf, "Coat Roughness", 0.07)
    set_input(bsdf, "Specular IOR Level", 0.75)
    set_input(bsdf, "Subsurface Weight", 0.32)
    set_input(bsdf, "Subsurface Radius", (0.55, 0.85, 1.0))
    set_input(bsdf, "Subsurface Scale", 0.12)

    tc = nt.nodes.new("ShaderNodeTexCoord")
    gen = tc.outputs["Generated"]

    noise = add_noise(nt, gen, 2.7, 6.0, 0.58, 0.5)
    mid_col = (
        (col_a[0] + col_b[0]) * 0.5,
        (col_a[1] + col_b[1]) * 0.5,
        (col_a[2] + col_b[2]) * 0.5,
    )
    ramp = add_ramp(
        nt,
        [(0.30, col_a), (0.55, mid_col), (0.76, col_b)],
        noise.outputs["Fac"],
    )

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    try:
        vor.feature = "F1"
    except Exception:
        pass
    set_input(vor, "Scale", 8.5)
    set_input(vor, "Randomness", 1.0)
    nt.links.new(gen, vor.inputs["Vector"])
    spot_ramp = add_ramp(
        nt,
        [(0.025, (1.0, 1.0, 1.0)), (0.085, (0.0, 0.0, 0.0))],
        vor.outputs["Distance"],
    )

    mixn = nt.nodes.new("ShaderNodeMixRGB")
    mixn.blend_type = "MIX"
    nt.links.new(spot_ramp.outputs["Color"], mixn.inputs[0])
    nt.links.new(ramp.outputs["Color"], mixn.inputs[1])
    mixn.inputs[2].default_value = (spot_col[0], spot_col[1], spot_col[2], 1.0)
    nt.links.new(mixn.outputs["Color"], bsdf.inputs["Emission Color"])

    if spot_strength > 0.0:
        mul = nt.nodes.new("ShaderNodeMath")
        mul.operation = "MULTIPLY"
        mul.inputs[1].default_value = spot_strength
        nt.links.new(spot_ramp.outputs["Color"], mul.inputs[0])
        add = nt.nodes.new("ShaderNodeMath")
        add.operation = "ADD"
        add.inputs[1].default_value = strength
        nt.links.new(mul.outputs[0], add.inputs[0])
        nt.links.new(add.outputs[0], bsdf.inputs["Emission Strength"])
    else:
        bsdf.inputs["Emission Strength"].default_value = strength

    nb = add_noise(nt, gen, 24.0, 4.0, 0.6, 0.0)
    bump = nt.nodes.new("ShaderNodeBump")
    set_input(bump, "Strength", 0.18)
    set_input(bump, "Distance", 0.05)
    nt.links.new(nb.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_glow_material(name, color, strength, roughness=0.3, coat=0.5):
    mat, nt, bsdf = create_principled(name)
    bsdf.inputs["Base Color"].default_value = (
        0.015 + color[0] * 0.20,
        0.015 + color[1] * 0.20,
        0.02 + color[2] * 0.20,
        1.0,
    )
    bsdf.inputs["Roughness"].default_value = roughness
    set_input(bsdf, "Specular IOR Level", 0.6)
    set_input(bsdf, "Coat Weight", coat)
    set_input(bsdf, "Coat Roughness", 0.08)
    bsdf.inputs["Emission Color"].default_value = (color[0], color[1], color[2], 1.0)
    bsdf.inputs["Emission Strength"].default_value = strength
    return mat


def make_stem_material(name, light_col, dark_col, glow_col, glow_strength):
    mat, nt, bsdf = create_principled(name)
    bsdf.inputs["Roughness"].default_value = 0.42
    set_input(bsdf, "Specular IOR Level", 0.55)
    set_input(bsdf, "Subsurface Weight", 0.35)
    set_input(bsdf, "Subsurface Radius", (0.5, 0.8, 0.95))
    set_input(bsdf, "Subsurface Scale", 0.10)
    set_input(bsdf, "Coat Weight", 0.25)
    set_input(bsdf, "Coat Roughness", 0.15)

    tc = nt.nodes.new("ShaderNodeTexCoord")
    gen = tc.outputs["Generated"]
    n1 = add_noise(nt, gen, 4.5, 5.0, 0.55, 0.35)
    ramp = add_ramp(nt, [(0.30, light_col), (0.72, dark_col)], n1.outputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    nov = add_noise(nt, gen, 18.0, 3.0, 0.55, 0.0)
    emr = add_ramp(
        nt,
        [(0.55, (0.0, 0.0, 0.0)), (0.72, (1.0, 1.0, 1.0))],
        nov.outputs["Fac"],
    )
    bsdf.inputs["Emission Color"].default_value = (glow_col[0], glow_col[1], glow_col[2], 1.0)
    mul = nt.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    mul.inputs[1].default_value = glow_strength
    nt.links.new(emr.outputs["Color"], mul.inputs[0])
    nt.links.new(mul.outputs[0], bsdf.inputs["Emission Strength"])

    nb = add_noise(nt, gen, 28.0, 4.0, 0.6, 0.0)
    bump = nt.nodes.new("ShaderNodeBump")
    set_input(bump, "Strength", 0.30)
    set_input(bump, "Distance", 0.05)
    nt.links.new(nb.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_ground_material():
    mat, nt, bsdf = create_principled("Mat_Ground")
    bsdf.inputs["Roughness"].default_value = 0.68
    set_input(bsdf, "Specular IOR Level", 0.5)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    obj = tc.outputs["Object"]
    n1 = add_noise(nt, obj, 0.55, 6.0, 0.60, 0.45)
    ramp = add_ramp(
        nt,
        [
            (0.28, (0.016, 0.014, 0.011)),
            (0.52, (0.028, 0.058, 0.026)),
            (0.78, (0.048, 0.090, 0.036)),
        ],
        n1.outputs["Fac"],
    )
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    nb = add_noise(nt, obj, 16.0, 5.0, 0.62, 0.1)
    bump = nt.nodes.new("ShaderNodeBump")
    set_input(bump, "Strength", 0.50)
    set_input(bump, "Distance", 0.12)
    nt.links.new(nb.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    try:
        vor.feature = "F1"
    except Exception:
        pass
    set_input(vor, "Scale", 3.8)
    nt.links.new(obj, vor.inputs["Vector"])
    sramp = add_ramp(
        nt,
        [(0.02, (0.02, 0.35, 0.45)), (0.085, (0.0, 0.0, 0.0))],
        vor.outputs["Distance"],
    )
    nt.links.new(sramp.outputs["Color"], bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = 0.55
    return mat


def make_rock_material():
    mat, nt, bsdf = create_principled("Mat_RockMoss")
    bsdf.inputs["Roughness"].default_value = 0.84
    set_input(bsdf, "Specular IOR Level", 0.45)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    gen = tc.outputs["Generated"]
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(gen, sep.inputs["Vector"])
    top = add_ramp(
        nt,
        [(0.45, (0.0, 0.0, 0.0)), (0.72, (1.0, 1.0, 1.0))],
        sep.outputs["Z"],
    )
    n1 = add_noise(nt, gen, 2.6, 6.0, 0.60, 0.5)
    patch = add_ramp(
        nt,
        [(0.34, (0.0, 0.0, 0.0)), (0.64, (1.0, 1.0, 1.0))],
        n1.outputs["Fac"],
    )
    mul = nt.nodes.new("ShaderNodeMath")
    mul.operation = "MULTIPLY"
    nt.links.new(top.outputs["Color"], mul.inputs[0])
    nt.links.new(patch.outputs["Color"], mul.inputs[1])
    mixn = nt.nodes.new("ShaderNodeMixRGB")
    mixn.blend_type = "MIX"
    nt.links.new(mul.outputs[0], mixn.inputs[0])
    mixn.inputs[1].default_value = (0.030, 0.034, 0.042, 1.0)
    mixn.inputs[2].default_value = (0.035, 0.090, 0.040, 1.0)
    nt.links.new(mixn.outputs["Color"], bsdf.inputs["Base Color"])

    nb = add_noise(nt, gen, 16.0, 5.0, 0.62, 0.2)
    bump = nt.nodes.new("ShaderNodeBump")
    set_input(bump, "Strength", 0.55)
    set_input(bump, "Distance", 0.12)
    nt.links.new(nb.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    try:
        vor.feature = "F1"
    except Exception:
        pass
    set_input(vor, "Scale", 11.0)
    nt.links.new(gen, vor.inputs["Vector"])
    sramp = add_ramp(
        nt,
        [(0.02, (0.02, 0.30, 0.36)), (0.075, (0.0, 0.0, 0.0))],
        vor.outputs["Distance"],
    )
    nt.links.new(sramp.outputs["Color"], bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = 0.50
    return mat


def make_moss_material():
    mat, nt, bsdf = create_principled("Mat_Moss")
    bsdf.inputs["Base Color"].default_value = (0.022, 0.075, 0.030, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.92
    set_input(bsdf, "Specular IOR Level", 0.35)
    set_input(bsdf, "Sheen Weight", 0.5)
    set_input(bsdf, "Sheen Roughness", 0.6)
    bsdf.inputs["Emission Color"].default_value = (0.0, 0.12, 0.11, 1.0)
    bsdf.inputs["Emission Strength"].default_value = 0.35
    tc = nt.nodes.new("ShaderNodeTexCoord")
    gen = tc.outputs["Generated"]
    nb = add_noise(nt, gen, 14.0, 4.0, 0.6, 0.2)
    bump = nt.nodes.new("ShaderNodeBump")
    set_input(bump, "Strength", 0.55)
    set_input(bump, "Distance", 0.06)
    nt.links.new(nb.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_water_material():
    mat, nt, bsdf = create_principled("Mat_Water")
    bsdf.inputs["Base Color"].default_value = (0.004, 0.018, 0.028, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.25
    bsdf.inputs["Roughness"].default_value = 0.055
    bsdf.inputs["IOR"].default_value = 1.333
    set_input(bsdf, "Specular IOR Level", 0.9)
    set_input(bsdf, "Coat Weight", 0.6)
    set_input(bsdf, "Coat Roughness", 0.03)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    obj = tc.outputs["Object"]
    nb = add_noise(nt, obj, 4.0, 5.0, 0.55, 0.3)
    bump = nt.nodes.new("ShaderNodeBump")
    set_input(bump, "Strength", 0.22)
    set_input(bump, "Distance", 0.08)
    nt.links.new(nb.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    try:
        vor.feature = "F1"
    except Exception:
        pass
    set_input(vor, "Scale", 6.5)
    nt.links.new(obj, vor.inputs["Vector"])
    sramp = add_ramp(
        nt,
        [(0.022, (0.02, 0.45, 0.55)), (0.07, (0.0, 0.0, 0.0))],
        vor.outputs["Distance"],
    )
    nt.links.new(sramp.outputs["Color"], bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = 0.90
    return mat


def make_halo_material(name, color, strength=2.2):
    mat = bpy.data.materials.new(name)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    transp = nt.nodes.new("ShaderNodeBsdfTransparent")
    emis = nt.nodes.new("ShaderNodeEmission")
    emis.inputs["Color"].default_value = (color[0], color[1], color[2], 1.0)
    emis.inputs["Strength"].default_value = strength
    lw = nt.nodes.new("ShaderNodeLayerWeight")
    set_input(lw, "Blend", 0.35)
    ramp = add_ramp(
        nt,
        [
            (0.0, (0.62, 0.62, 0.62)),
            (0.55, (0.16, 0.16, 0.16)),
            (0.85, (0.0, 0.0, 0.0)),
        ],
        lw.outputs["Facing"],
    )
    mixs = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(ramp.outputs["Color"], mixs.inputs[0])
    nt.links.new(transp.outputs[0], mixs.inputs[1])
    nt.links.new(emis.outputs[0], mixs.inputs[2])
    nt.links.new(mixs.outputs[0], out.inputs["Surface"])
    try:
        mat.surface_render_method = "BLENDED"
    except Exception:
        pass
    try:
        mat.use_transparent_shadow = True
    except Exception:
        pass
    try:
        mat.use_backface_culling = False
    except Exception:
        pass
    return mat


def make_volume_material(name, color, density, anisotropy=0.4, noise_scale=None):
    mat = bpy.data.materials.new(name)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    sc = nt.nodes.new("ShaderNodeVolumeScatter")
    sc.inputs["Color"].default_value = (color[0], color[1], color[2], 1.0)
    sc.inputs["Anisotropy"].default_value = anisotropy
    if noise_scale is not None:
        tc = nt.nodes.new("ShaderNodeTexCoord")
        n = add_noise(nt, tc.outputs["Generated"], noise_scale, 4.0, 0.55, 0.3)
        add = nt.nodes.new("ShaderNodeMath")
        add.operation = "ADD"
        add.inputs[1].default_value = 0.55
        nt.links.new(n.outputs["Fac"], add.inputs[0])
        mul = nt.nodes.new("ShaderNodeMath")
        mul.operation = "MULTIPLY"
        mul.inputs[1].default_value = density
        nt.links.new(add.outputs[0], mul.inputs[0])
        nt.links.new(mul.outputs[0], sc.inputs["Density"])
    else:
        sc.inputs["Density"].default_value = density
    nt.links.new(sc.outputs[0], out.inputs["Volume"])
    return mat


# -----------------------------------------------------------------------------
# Build materials
# -----------------------------------------------------------------------------
mat_cap_cyan = make_cap_material(
    "Mat_Cap_Cyan",
    (0.02, 0.52, 0.95),
    (0.36, 0.10, 0.95),
    (0.15, 1.0, 0.85),
    2.8,
    2.6,
)
mat_cap_violet = make_cap_material(
    "Mat_Cap_Violet",
    (0.48, 0.08, 0.95),
    (0.95, 0.12, 0.55),
    (0.20, 0.90, 1.0),
    2.7,
    2.4,
)
mat_cap_amber = make_cap_material(
    "Mat_Cap_Amber",
    (1.0, 0.36, 0.04),
    (1.0, 0.68, 0.12),
    (1.0, 0.28, 0.04),
    3.3,
    2.5,
)

mat_gill_cyan = make_glow_material("Mat_Gill_Cyan", (0.04, 0.85, 1.0), 5.0, 0.32, 0.45)
mat_gill_violet = make_glow_material("Mat_Gill_Violet", (0.62, 0.18, 1.0), 4.6, 0.32, 0.45)
mat_gill_amber = make_glow_material("Mat_Gill_Amber", (1.0, 0.45, 0.07), 5.3, 0.32, 0.45)

mat_stem_cyan = make_stem_material(
    "Mat_Stem_Cyan", (0.32, 0.55, 0.62), (0.12, 0.20, 0.35), (0.05, 0.7, 0.9), 0.55
)
mat_stem_violet = make_stem_material(
    "Mat_Stem_Violet", (0.50, 0.40, 0.62), (0.20, 0.12, 0.32), (0.55, 0.2, 0.95), 0.55
)
mat_stem_amber = make_stem_material(
    "Mat_Stem_Amber", (0.60, 0.46, 0.28), (0.30, 0.18, 0.08), (1.0, 0.4, 0.08), 0.55
)

mat_ground = make_ground_material()
mat_rock = make_rock_material()
mat_moss = make_moss_material()
mat_water = make_water_material()

mat_tiny_caps = {
    "cyan": make_glow_material("Mat_Tiny_Cyan", (0.04, 0.82, 1.0), 5.5, 0.28, 0.5),
    "violet": make_glow_material("Mat_Tiny_Violet", (0.58, 0.14, 1.0), 5.8, 0.28, 0.5),
    "amber": make_glow_material("Mat_Tiny_Amber", (1.0, 0.40, 0.06), 5.4, 0.28, 0.5),
}
mat_tiny_stem = make_glow_material("Mat_Tiny_Stem", (0.22, 0.45, 0.50), 0.45, 0.5, 0.1)


# -----------------------------------------------------------------------------
# Terrain and water
# -----------------------------------------------------------------------------
terrain_v = []
terrain_f = []
NX = 100
NY = 140
XMIN, XMAX = -14.0, 14.0
YMIN, YMAX = -12.0, 27.0
for j in range(NY + 1):
    y = YMIN + (YMAX - YMIN) * j / NY
    for i in range(NX + 1):
        x = XMIN + (XMAX - XMIN) * i / NX
        terrain_v.append((x, y, terrain_height(x, y)))
for j in range(NY):
    for i in range(NX):
        a = j * (NX + 1) + i
        b = a + 1
        c = a + (NX + 1)
        d = c + 1
        terrain_f.append((a, b, d, c))
create_mesh_object("Terrain", terrain_v, terrain_f, mat_ground)

water_v = []
water_f = []
WSEG_Y = 90
WSEG_X = 8
for j in range(WSEG_Y + 1):
    y = YMIN + (YMAX - YMIN) * j / WSEG_Y
    c = stream_center(y)
    hw = stream_halfwidth(y) + 0.55
    for i in range(WSEG_X + 1):
        u = -1.0 + 2.0 * i / WSEG_X
        x = c + u * hw
        z = 0.008 + 0.012 * math.sin(x * 3.2 + y * 2.1) + 0.008 * math.sin(y * 4.3 - x * 1.7 + 1.0)
        water_v.append((x, y, z))
for j in range(WSEG_Y):
    for i in range(WSEG_X):
        a = j * (WSEG_X + 1) + i
        b = a + 1
        c = a + (WSEG_X + 1)
        d = c + 1
        water_f.append((a, b, d, c))
create_mesh_object("Stream_Water", water_v, water_f, mat_water)


# -----------------------------------------------------------------------------
# Giant mushrooms
# -----------------------------------------------------------------------------
def build_giant_mushroom(
    name,
    x,
    y,
    height,
    cap_radius,
    cap_height,
    mat_cap,
    mat_gill,
    mat_stem,
    mat_skirt,
    lean_x=0.0,
    lean_y=0.0,
    phase=0.0,
    has_skirt=True,
):
    base_z = terrain_height(x, y)
    stem_r0 = cap_radius * 0.125
    stem_bottom = base_z - 0.22
    top_z = base_z + height
    stem_top = top_z + cap_height * 0.74
    total_h = stem_top - stem_bottom

    def axis_xy(v):
        vv = clamp(v, 0.0, 1.0)
        ax = x + lean_x * (vv ** 1.6) + 0.05 * math.sin(vv * math.pi * 1.5 + phase) * (1.0 - 0.35 * vv)
        ay = y + lean_y * (vv ** 1.6) + 0.03 * math.sin(vv * math.pi * 1.1 + phase * 0.7) * (1.0 - 0.35 * vv)
        return ax, ay

    def stem_radius(vv):
        mul = 0.82 + 0.65 * (1.0 - smoothstep(0.0, 0.24, vv)) + 0.12 * smoothstep(0.6, 1.0, vv)
        return stem_r0 * mul

    # Stem
    stem_v = []
    stem_f = []
    sides = 18
    levels = 16
    for li in range(levels + 1):
        zf = li / levels
        z = stem_bottom + total_h * zf
        vv = clamp((z - base_z) / height, 0.0, 1.0)
        ax, ay = axis_xy(vv)
        rr = stem_radius(vv)
        for s in range(sides):
            ang = 2.0 * math.pi * s / sides + phase * 0.2
            wob = 1.0 + 0.035 * math.sin(3.0 * ang + vv * 7.0 + phase)
            stem_v.append((ax + rr * math.cos(ang) * wob, ay + rr * math.sin(ang) * wob, z))
    for li in range(levels):
        for s in range(sides):
            a = li * sides + s
            b = li * sides + (s + 1) % sides
            c = (li + 1) * sides + s
            d = (li + 1) * sides + (s + 1) % sides
            stem_f.append((a, b, d, c))

    # Cap
    cap_cx, cap_cy = axis_xy(1.0)
    cap_segs = 44
    cap_rings = 12

    def outer_z(t):
        return top_z + cap_height * (max(0.0, 1.0 - t * t) ** 0.62) - 0.10 * cap_height * (t ** 3)

    def inner_z(t):
        return outer_z(t) - cap_height * (0.055 + 0.30 * ((1.0 - t) ** 1.6))

    def cap_point(t, ang, inner=False):
        wob_r = (
            1.0
            + 0.055 * math.sin(3.0 * ang + phase) * t * t
            + 0.025 * math.sin(7.0 * ang + 2.0 * phase) * (t ** 3)
        )
        wob_z = cap_height * (
            0.045 * math.sin(2.0 * ang + phase) * t * t
            + 0.022 * math.sin(5.0 * ang + 0.7 * phase) * (t ** 3)
        )
        rr = cap_radius * t * wob_r
        zz = (inner_z(t) if inner else outer_z(t)) + wob_z
        return (cap_cx + rr * math.cos(ang), cap_cy + rr * math.sin(ang), zz)

    cap_v = []
    cap_f = []
    cap_v.append((cap_cx, cap_cy, top_z + cap_height))
    outer_start = len(cap_v)
    for i in range(1, cap_rings + 1):
        t = i / cap_rings
        for s in range(cap_segs):
            ang = 2.0 * math.pi * s / cap_segs
            cap_v.append(cap_point(t, ang, False))
    inner_start = len(cap_v)
    for i in range(cap_rings, 0, -1):
        t = i / cap_rings
        for s in range(cap_segs):
            ang = 2.0 * math.pi * s / cap_segs
            cap_v.append(cap_point(t, ang, True))

    for s in range(cap_segs):
        cap_f.append((0, outer_start + s, outer_start + (s + 1) % cap_segs))
    for i in range(cap_rings - 1):
        a0 = outer_start + i * cap_segs
        b0 = outer_start + (i + 1) * cap_segs
        for s in range(cap_segs):
            a = a0 + s
            b = a0 + (s + 1) % cap_segs
            c = b0 + s
            d = b0 + (s + 1) % cap_segs
            cap_f.append((a, b, d, c))
    o_last = outer_start + (cap_rings - 1) * cap_segs
    i_first = inner_start
    for s in range(cap_segs):
        a = o_last + s
        b = i_first + s
        c = i_first + (s + 1) % cap_segs
        d = o_last + (s + 1) % cap_segs
        cap_f.append((a, b, c, d))
    for i in range(cap_rings - 1):
        a0 = inner_start + i * cap_segs
        b0 = inner_start + (i + 1) * cap_segs
        for s in range(cap_segs):
            a = a0 + s
            b = b0 + s
            c = b0 + (s + 1) % cap_segs
            d = a0 + (s + 1) % cap_segs
            cap_f.append((a, b, c, d))
    inner_center = len(cap_v)
    cap_v.append((cap_cx, cap_cy, inner_z(0.0)))
    i_last = inner_start + (cap_rings - 1) * cap_segs
    for s in range(cap_segs):
        cap_f.append((i_last + s, inner_center, i_last + (s + 1) % cap_segs))

    # Gills
    gill_v = []
    gill_f = []
    n_gills = 42
    g_steps = 4
    r_min_t = 0.16
    r_max_t = 0.93
    for g in range(n_gills):
        ang = 2.0 * math.pi * g / n_gills + 0.03 * math.sin(g * 2.3 + phase)
        top_idx = []
        bot_idx = []
        for j in range(g_steps + 1):
            u = j / g_steps
            t = r_min_t + (r_max_t - r_min_t) * u
            p = cap_point(t, ang, True)
            depth = (
                cap_height
                * (0.018 + 0.20 * (max(0.0, math.sin(math.pi * u)) ** 0.75))
                * (0.80 + 0.20 * (math.sin(g * 1.7 + phase) ** 2))
            )
            top_idx.append(len(gill_v))
            gill_v.append((p[0], p[1], p[2] - 0.008))
            bot_idx.append(len(gill_v))
            gill_v.append((p[0], p[1], p[2] - 0.008 - depth))
        for j in range(g_steps):
            a = top_idx[j]
            b = top_idx[j + 1]
            c = bot_idx[j + 1]
            d = bot_idx[j]
            gill_f.append((a, b, c, d))

    create_mesh_object(name + "_Stem", stem_v, stem_f, mat_stem)
    create_mesh_object(name + "_Cap", cap_v, cap_f, mat_cap)
    create_mesh_object(name + "_Gills", gill_v, gill_f, mat_gill)

    if has_skirt:
        v_att = 0.78
        ax, ay = axis_xy(v_att)
        rz = base_z + height * v_att
        sv = []
        sf = []
        ssegs = 28
        inner_r = stem_radius(v_att) * 1.04
        outer_r_base = stem_r0 * (2.0 + 0.3 * math.sin(phase * 3.0))
        for s in range(ssegs):
            ang = 2.0 * math.pi * s / ssegs
            ri = inner_r
            ro = outer_r_base * (1.0 + 0.16 * math.sin(4.0 * ang + phase))
            zi = rz + 0.02
            zo = rz - 0.06 - 0.06 * math.sin(3.0 * ang + phase * 1.4) - 0.03 * math.sin(7.0 * ang)
            sv.append((ax + ri * math.cos(ang), ay + ri * math.sin(ang), zi))
            sv.append((ax + ro * math.cos(ang), ay + ro * math.sin(ang), zo))
        for s in range(ssegs):
            i0 = s * 2
            o0 = s * 2 + 1
            i1 = ((s + 1) % ssegs) * 2
            o1 = ((s + 1) % ssegs) * 2 + 1
            sf.append((i0, o0, o1, i1))
        create_mesh_object(name + "_Skirt", sv, sf, mat_skirt)

    return {
        "base": (x, y, base_z),
        "cap_center": (cap_cx, cap_cy, top_z),
        "cap_radius": cap_radius,
        "cap_height": cap_height,
    }


giants_spec = [
    ("Giant_A", -3.35, 3.0, 5.95, 2.15, 0.88, 0.38, 0.05, 0.3, "cyan", True),
    ("Giant_B", 3.50, 4.9, 6.95, 2.55, 1.05, -0.32, 0.16, 1.7, "violet", True),
    ("Giant_C", -5.20, 9.0, 5.80, 1.95, 0.82, 0.22, 0.08, 2.9, "cyan", False),
    ("Giant_D", 5.30, 11.0, 6.40, 2.10, 0.90, -0.28, -0.05, 4.1, "violet", True),
    ("Giant_E", -3.40, 17.5, 7.40, 2.40, 1.00, 0.35, 0.00, 5.2, "cyan", True),
    ("Giant_F", -3.25, -1.9, 3.35, 1.18, 0.52, 0.22, -0.04, 0.9, "violet", True),
    ("Giant_G", 3.20, -1.1, 2.95, 1.04, 0.47, -0.16, 0.04, 3.3, "amber", False),
    ("Giant_H", 2.70, 8.2, 4.30, 1.42, 0.60, -0.18, 0.05, 2.1, "cyan", False),
]

giant_mats = {
    "cyan": (mat_cap_cyan, mat_gill_cyan, mat_stem_cyan),
    "violet": (mat_cap_violet, mat_gill_violet, mat_stem_violet),
    "amber": (mat_cap_amber, mat_gill_amber, mat_stem_amber),
}

giant_info = {}
for (nm, gx, gy, gh, gr, gch, glx, gly, ph, kind, skirt) in giants_spec:
    mc, mg, ms = giant_mats[kind]
    info = build_giant_mushroom(
        nm,
        gx,
        gy,
        gh,
        gr,
        gch,
        mc,
        mg,
        ms,
        mg,
        lean_x=glx,
        lean_y=gly,
        phase=ph,
        has_skirt=skirt,
    )
    info["kind"] = kind
    giant_info[nm] = info


# -----------------------------------------------------------------------------
# Rocks and moss
# -----------------------------------------------------------------------------
rock_records = []


def make_rock(name, x, y, size, yaw, seed, wet=False, flat=1.0):
    tv, tf = sphere_geometry(1.0, 12, 7, 0.16, seed)
    sx = size * random.uniform(0.85, 1.25)
    sy = size * random.uniform(0.80, 1.20)
    sz = size * random.uniform(0.52, 0.78) * flat
    cy = math.cos(yaw)
    syw = math.sin(yaw)
    verts = []
    for v in tv:
        px = v[0] * sx
        py = v[1] * sy
        pz = v[2] * sz
        rx = px * cy - py * syw
        ry = px * syw + py * cy
        verts.append((rx, ry, pz))
    if wet:
        center_z = -0.16 + sz * 0.55
    else:
        center_z = terrain_height(x, y) + sz * 0.30
    create_mesh_object(name, verts, tf, mat_rock, True, (x, y, center_z))
    rock_records.append((x, y, center_z, sz, sx, sy))


rock_specs = [
    (-2.30, -0.8, 0.62, False),
    (2.15, 1.7, 0.70, False),
    (-4.60, 5.4, 0.82, False),
    (2.30, 6.4, 0.55, False),
    (-1.60, 7.9, 0.48, False),
    (4.25, 2.7, 0.52, False),
    (-5.70, 2.1, 0.40, False),
    (-0.25, 2.2, 0.42, True),
    (0.95, 4.3, 0.45, True),
    (-0.55, 6.9, 0.38, True),
    (0.15, 9.5, 0.42, True),
    (0.00, 12.0, 0.36, True),
]

rock_idx = 0
for (rx, ry, rs, rw) in rock_specs:
    rock_idx += 1
    make_rock(
        "Rock_%02d" % rock_idx,
        rx,
        ry,
        rs,
        random.uniform(0.0, 6.283),
        random.uniform(0.0, 10.0),
        wet=rw,
        flat=(0.55 if rw else 1.0),
    )

for i in range(14):
    yy = random.uniform(-4.5, 19.0)
    side = random.choice((-1, 1))
    dd = stream_halfwidth(yy) + random.uniform(0.5, 2.3)
    xx = stream_center(yy) + side * dd
    if abs(xx) > 11.5:
        continue
    skip = False
    for nm, info in giant_info.items():
        bx, by, _ = info["base"]
        if math.hypot(xx - bx, yy - by) < 0.85:
            skip = True
            break
    if skip:
        continue
    rock_idx += 1
    make_rock(
        "Rock_%02d" % rock_idx,
        xx,
        yy,
        random.uniform(0.18, 0.50),
        random.uniform(0.0, 6.283),
        random.uniform(0.0, 10.0),
        wet=False,
    )

# Moss clumps
moss_tv, moss_tf = sphere_geometry(1.0, 8, 4, 0.18, 8.3)
moss_v = []
moss_f = []

for (rx, ry, rz, rsz, rsx, rsy) in rock_records:
    size = max(rsx, rsy)
    if size > 0.30:
        nclump = random.randint(2, 3)
        for k in range(nclump):
            ox = random.uniform(-0.38 * size, 0.38 * size)
            oy = random.uniform(-0.38 * size, 0.38 * size)
            zz = rz + rsz * 0.78 + random.uniform(-0.02, 0.05)
            rad = size * random.uniform(0.14, 0.27) + 0.025
            append_scaled_geo(moss_v, moss_f, moss_tv, moss_tf, rx + ox, ry + oy, zz, rad, rad, rad * 0.40)

for i in range(28):
    yy = random.uniform(-5.0, 18.5)
    side = random.choice((-1, 1))
    dd = stream_halfwidth(yy) + random.uniform(0.35, 2.2)
    xx = stream_center(yy) + side * dd
    if abs(xx) > 11.0:
        continue
    zz = terrain_height(xx, yy) - 0.01
    rad = random.uniform(0.05, 0.16)
    append_scaled_geo(moss_v, moss_f, moss_tv, moss_tf, xx, yy, zz, rad, rad, rad * 0.35)

create_mesh_object("Moss_Clumps", moss_v, moss_f, mat_moss)


# -----------------------------------------------------------------------------
# Tiny luminous mushroom carpet
# -----------------------------------------------------------------------------
def add_tiny_mushroom(
    stem_v, stem_f, cap_v, cap_f, x, y, z, h, cap_r, lean_x, lean_y, phase
):
    sides = 6
    stem_r = max(0.008, cap_r * 0.15)
    levels = ((0.0, 1.25), (0.55, 0.82), (1.0, 0.95))
    base_idx = len(stem_v)
    for t, rmul in levels:
        ax = x + lean_x * t
        ay = y + lean_y * t
        az = z + h * t
        rr = stem_r * rmul
        for s in range(sides):
            ang = 2.0 * math.pi * s / sides + phase
            stem_v.append((ax + rr * math.cos(ang), ay + rr * math.sin(ang), az))
    for li in range(len(levels) - 1):
        for s in range(sides):
            a = base_idx + li * sides + s
            b = base_idx + li * sides + (s + 1) % sides
            c = base_idx + (li + 1) * sides + s
            d = base_idx + (li + 1) * sides + (s + 1) % sides
            stem_f.append((a, b, d, c))

    cap_base = len(cap_v)
    segs = 8
    cap_h = cap_r * 0.58
    cx = x + lean_x
    cy = y + lean_y
    rim_z = z + h
    cap_v.append((cx, cy, rim_z + cap_h))
    ring_ts = (0.38, 0.70, 1.0)
    for t in ring_ts:
        rr = cap_r * t
        zz = rim_z + cap_h * (max(0.0, 1.0 - t * t) ** 0.65) - 0.07 * cap_h * (t ** 3)
        for s in range(segs):
            ang = 2.0 * math.pi * s / segs + phase
            wob = 1.0 + 0.05 * math.sin(3.0 * ang + phase) * t * t
            cap_v.append(
                (
                    cx + rr * math.cos(ang) * wob,
                    cy + rr * math.sin(ang) * wob,
                    zz + 0.02 * cap_h * math.sin(2.0 * ang + phase) * t * t,
                )
            )
    for s in range(segs):
        cap_f.append((cap_base, cap_base + 1 + s, cap_base + 1 + (s + 1) % segs))
    for ri in range(len(ring_ts) - 1):
        a0 = cap_base + 1 + ri * segs
        b0 = cap_base + 1 + (ri + 1) * segs
        for s in range(segs):
            a = a0 + s
            b = a0 + (s + 1) % segs
            c = b0 + s
            d = b0 + (s + 1) % segs
            cap_f.append((a, b, d, c))
    rim_base = cap_base + 1 + (len(ring_ts) - 1) * segs
    under_center = len(cap_v)
    cap_v.append((cx, cy, rim_z + 0.16 * cap_h))
    for s in range(segs):
        a = rim_base + s
        b = rim_base + (s + 1) % segs
        cap_f.append((b, a, under_center))


tiny_stem_v = []
tiny_stem_f = []
tiny_caps_v = {"cyan": [], "violet": [], "amber": []}
tiny_caps_f = {"cyan": [], "violet": [], "amber": []}

bank_weights = [("cyan", 0.43), ("violet", 0.35), ("amber", 0.22)]
cluster_weights = {
    "cyan": [("cyan", 0.62), ("violet", 0.26), ("amber", 0.12)],
    "violet": [("violet", 0.58), ("cyan", 0.27), ("amber", 0.15)],
    "amber": [("amber", 0.55), ("cyan", 0.28), ("violet", 0.17)],
}


def add_tiny_at(x, y, z, cap_r, kind):
    h = cap_r * random.uniform(1.4, 2.3)
    lx = cap_r * random.uniform(-0.45, 0.45)
    ly = cap_r * random.uniform(-0.45, 0.45)
    ph = random.uniform(0.0, 6.28318)
    add_tiny_mushroom(
        tiny_stem_v,
        tiny_stem_f,
        tiny_caps_v[kind],
        tiny_caps_f[kind],
        x,
        y,
        z,
        h,
        cap_r,
        lx,
        ly,
        ph,
    )


for nm, info in giant_info.items():
    gx, gy, _ = info["base"]
    weights = cluster_weights[info["kind"]]
    count = random.randint(10, 14)
    for i in range(count):
        ang = random.uniform(0.0, 6.28318)
        rad = random.uniform(0.28, 1.08)
        x = gx + math.cos(ang) * rad
        y = gy + math.sin(ang) * rad
        if abs(x - stream_center(y)) < stream_halfwidth(y) + 0.30:
            continue
        cr = 0.05 + 0.16 * (random.random() ** 1.8)
        add_tiny_at(x, y, terrain_height(x, y) - 0.01, cr, weighted_choice(weights))

for i in range(170):
    y = random.uniform(-5.5, 20.5)
    side = random.choice((-1, 1))
    d = stream_halfwidth(y) + random.uniform(0.36, 2.3)
    x = stream_center(y) + side * d
    if abs(x) > 11.5:
        continue
    if random.random() < 0.06:
        cr = random.uniform(0.24, 0.36)
    else:
        cr = 0.045 + 0.18 * (random.random() ** 2.0)
    add_tiny_at(x, y, terrain_height(x, y) - 0.012, cr, weighted_choice(bank_weights))

create_mesh_object("Tiny_Stems", tiny_stem_v, tiny_stem_f, mat_tiny_stem)
for kind in ("cyan", "violet", "amber"):
    create_mesh_object(
        "Tiny_Caps_" + kind,
        tiny_caps_v[kind],
        tiny_caps_f[kind],
        mat_tiny_caps[kind],
    )


# -----------------------------------------------------------------------------
# Fireflies, spores and water ripples
# -----------------------------------------------------------------------------
mat_ff_amber_core = make_glow_material("Mat_Firefly_Amber_Core", (1.0, 0.40, 0.06), 42.0, 0.2, 0.2)
mat_ff_cyan_core = make_glow_material("Mat_Firefly_Cyan_Core", (0.10, 0.85, 1.0), 40.0, 0.2, 0.2)
mat_ff_amber_halo = make_halo_material("Mat_Firefly_Amber_Halo", (1.0, 0.36, 0.05), 2.8)
mat_ff_cyan_halo = make_halo_material("Mat_Firefly_Cyan_Halo", (0.06, 0.72, 0.95), 2.4)

ff_positions = []
for i in range(16):
    y = random.uniform(-6.5, -2.2)
    x = stream_center(y) + random.uniform(-2.6, 2.6)
    z = random.uniform(0.45, 2.1)
    ff_positions.append((x, y, z))
for i in range(24):
    y = random.uniform(-2.0, 9.0)
    x = stream_center(y) + random.uniform(-3.6, 3.6)
    z = random.uniform(0.4, 3.4)
    ff_positions.append((x, y, z))
for nm in ("Giant_A", "Giant_B", "Giant_F", "Giant_G"):
    cc = giant_info[nm]["cap_center"]
    for i in range(4):
        ang = random.uniform(0.0, 6.28318)
        rad = random.uniform(0.7, 1.9)
        x = cc[0] + math.cos(ang) * rad
        y = cc[1] + math.sin(ang) * rad
        z = cc[2] + random.uniform(-0.2, 0.9)
        ff_positions.append((x, y, z))

ff_core_tv, ff_core_tf = sphere_geometry(1.0, 6, 4)
ff_halo_tv, ff_halo_tf = sphere_geometry(1.0, 10, 6)
ff_cores_v = {"amber": [], "cyan": []}
ff_cores_f = {"amber": [], "cyan": []}
ff_halos_v = {"amber": [], "cyan": []}
ff_halos_f = {"amber": [], "cyan": []}

for (fx, fy, fz) in ff_positions:
    kind = "amber" if random.random() < 0.64 else "cyan"
    core_r = random.uniform(0.018, 0.034)
    halo_r = core_r * random.uniform(7.0, 11.0)
    if fy < -2.0:
        halo_r *= 1.18
    append_scaled_geo(
        ff_cores_v[kind], ff_cores_f[kind], ff_core_tv, ff_core_tf, fx, fy, fz, core_r
    )
    append_scaled_geo(
        ff_halos_v[kind], ff_halos_f[kind], ff_halo_tv, ff_halo_tf, fx, fy, fz, halo_r
    )

ff_core_objs = []
ff_halo_objs = []
for kind, mat in (("amber", mat_ff_amber_core), ("cyan", mat_ff_cyan_core)):
    ff_core_objs.append(
        create_mesh_object("Fireflies_" + kind + "_Core", ff_cores_v[kind], ff_cores_f[kind], mat)
    )
for kind, mat in (("amber", mat_ff_amber_halo), ("cyan", mat_ff_cyan_halo)):
    obj = create_mesh_object("Fireflies_" + kind + "_Halo", ff_halos_v[kind], ff_halos_f[kind], mat)
    ff_halo_objs.append(obj)

for obj in ff_halo_objs:
    try:
        obj.visible_shadow = False
    except Exception:
        pass

# Floating spores
mat_spore_cyan = make_glow_material("Mat_Spore_Cyan", (0.15, 0.80, 1.0), 8.0, 0.3, 0.0)
mat_spore_amber = make_glow_material("Mat_Spore_Amber", (1.0, 0.42, 0.07), 7.0, 0.3, 0.0)
spore_tv, spore_tf = sphere_geometry(1.0, 6, 4)
spore_v = {"cyan": [], "amber": []}
spore_f = {"cyan": [], "amber": []}
for i in range(78):
    yy = random.uniform(-6.0, 16.0)
    xx = stream_center(yy) + random.uniform(-3.2, 3.2)
    zz = 0.15 + 4.2 * (random.random() ** 1.6)
    rad = random.uniform(0.006, 0.015)
    kind = "cyan" if random.random() < 0.66 else "amber"
    append_scaled_geo(spore_v[kind], spore_f[kind], spore_tv, spore_tf, xx, yy, zz, rad)
create_mesh_object("Spores_Cyan", spore_v["cyan"], spore_f["cyan"], mat_spore_cyan)
create_mesh_object("Spores_Amber", spore_v["amber"], spore_f["amber"], mat_spore_amber)

# Water ripples
mat_ripple_cyan = make_glow_material("Mat_Ripple_Cyan", (0.05, 0.65, 0.85), 1.5, 0.15, 0.3)
mat_ripple_amber = make_glow_material("Mat_Ripple_Amber", (1.0, 0.40, 0.06), 1.7, 0.15, 0.3)


def ring_geometry(cx, cy, cz, r, width, segs=28, phase=0.0):
    verts = []
    faces = []
    inner = max(0.005, r - width * 0.5)
    outer = r + width * 0.5
    for s in range(segs):
        ang = 2.0 * math.pi * s / segs
        wob = 1.0 + 0.05 * math.sin(3.0 * ang + phase)
        verts.append((cx + inner * wob * math.cos(ang), cy + inner * wob * math.sin(ang), cz))
        verts.append((cx + outer * wob * math.cos(ang), cy + outer * wob * math.sin(ang), cz))
    for s in range(segs):
        a = s * 2
        b = a + 1
        c = ((s + 1) % segs) * 2
        d = c + 1
        faces.append((a, b, d, c))
    return verts, faces


ripple_cyan_v = []
ripple_cyan_f = []
ripple_amber_v = []
ripple_amber_f = []
cyan_ripples = [(-2.8, 0.10, 0.28), (-0.6, -0.20, 0.38), (2.3, 0.30, 0.25), (4.4, -0.30, 0.45), (7.2, 0.10, 0.35), (9.8, -0.20, 0.50)]
for (ry, off, rr) in cyan_ripples:
    rx = stream_center(ry) + off
    v, f = ring_geometry(rx, ry, 0.024, rr, 0.018, 28, ry * 1.3)
    append_world_geo(ripple_cyan_v, ripple_cyan_f, v, f)
amber_ripples = [(-1.2, 0.45, 0.22), (1.2, 0.10, 0.18)]
for (ry, off, rr) in amber_ripples:
    rx = stream_center(ry) + off
    v, f = ring_geometry(rx, ry, 0.025, rr, 0.016, 28, ry * 1.1)
    append_world_geo(ripple_amber_v, ripple_amber_f, v, f)
create_mesh_object("Ripples_Cyan", ripple_cyan_v, ripple_cyan_f, mat_ripple_cyan)
create_mesh_object("Ripples_Amber", ripple_amber_v, ripple_amber_f, mat_ripple_amber)


# -----------------------------------------------------------------------------
# Volumetric fog and mist
# -----------------------------------------------------------------------------
mat_vol_global = make_volume_material("Mat_Fog_Global", (0.42, 0.58, 1.0), 0.004, 0.55, None)
mat_vol_mist = make_volume_material("Mat_Mist_Ground", (0.50, 0.70, 1.0), 0.032, 0.45, 2.2)
mat_vol_mid = make_volume_material("Mat_Mist_Mid", (0.48, 0.66, 1.0), 0.022, 0.48, 2.0)
mat_vol_far = make_volume_material("Mat_Fog_Far", (0.40, 0.55, 1.0), 0.016, 0.60, 1.5)

CUBE_V = [
    (-1.0, -1.0, -1.0),
    (1.0, -1.0, -1.0),
    (1.0, 1.0, -1.0),
    (-1.0, 1.0, -1.0),
    (-1.0, -1.0, 1.0),
    (1.0, -1.0, 1.0),
    (1.0, 1.0, 1.0),
    (-1.0, 1.0, 1.0),
]
CUBE_F = [
    (0, 3, 2, 1),
    (4, 5, 6, 7),
    (0, 1, 5, 4),
    (1, 2, 6, 5),
    (2, 3, 7, 6),
    (3, 0, 4, 7),
]


def create_volume_box(name, center, half, material):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(CUBE_V, [], CUBE_F)
    mesh.validate(verbose=False)
    mesh.update()
    mesh.materials.append(material)
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.location = center
    obj.scale = half
    try:
        obj.visible_shadow = False
    except Exception:
        pass
    return obj


create_volume_box("Vol_Global", (0.0, 7.0, 7.0), (32.0, 46.0, 15.0), mat_vol_global)
create_volume_box("Vol_NearMist", (0.0, -1.5, 0.55), (26.0, 22.0, 1.1), mat_vol_mist)
create_volume_box("Vol_MidMist", (0.0, 11.0, 1.0), (30.0, 24.0, 2.0), mat_vol_mid)
create_volume_box("Vol_Far", (0.0, 24.0, 5.0), (32.0, 16.0, 11.0), mat_vol_far)


# -----------------------------------------------------------------------------
# Lights
# -----------------------------------------------------------------------------
def aim_object(obj, loc, target):
    obj.location = loc
    direction = Vector(target) - Vector(loc)
    obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def add_area_light(name, loc, target, energy, color, size):
    ld = bpy.data.lights.new(name, type="AREA")
    ld.energy = energy
    ld.color = color
    try:
        ld.shape = "SQUARE"
    except Exception:
        pass
    try:
        ld.size = size
    except Exception:
        pass
    obj = bpy.data.objects.new(name, ld)
    scene.collection.objects.link(obj)
    aim_object(obj, loc, target)
    return obj


def add_point_light(name, loc, energy, color, radius=0.6, use_shadow=False):
    ld = bpy.data.lights.new(name, type="POINT")
    ld.energy = energy
    ld.color = color
    try:
        ld.shadow_soft_size = radius
    except Exception:
        pass
    try:
        ld.use_shadow = use_shadow
    except Exception:
        pass
    obj = bpy.data.objects.new(name, ld)
    scene.collection.objects.link(obj)
    obj.location = loc
    return obj


def add_spot_light(name, loc, target, energy, color, angle_deg, blend=0.65):
    ld = bpy.data.lights.new(name, type="SPOT")
    ld.energy = energy
    ld.color = color
    try:
        ld.spot_size = math.radians(angle_deg)
        ld.spot_blend = blend
        ld.shadow_soft_size = 0.9
    except Exception:
        pass
    obj = bpy.data.objects.new(name, ld)
    scene.collection.objects.link(obj)
    aim_object(obj, loc, target)
    return obj


def add_sun_light(name, loc, target, energy, color, angle=0.06):
    ld = bpy.data.lights.new(name, type="SUN")
    ld.energy = energy
    ld.color = color
    try:
        ld.angle = angle
    except Exception:
        pass
    obj = bpy.data.objects.new(name, ld)
    scene.collection.objects.link(obj)
    aim_object(obj, loc, target)
    return obj


add_sun_light("Moonlight_Sun", (-8.0, 2.0, 12.0), (0.0, 4.0, 0.0), 0.55, (0.42, 0.58, 1.0), 0.06)
add_area_light("Key_Moon", (-6.0, 3.0, 10.0), (0.0, 3.5, 2.0), 1800.0, (0.36, 0.55, 1.0), 8.0)
add_area_light("Fill_Cyan", (6.5, -4.5, 4.2), (0.0, 1.5, 1.4), 800.0, (0.22, 0.65, 1.0), 6.0)
add_area_light("Rim_Violet", (1.5, 12.5, 8.0), (0.0, 5.0, 2.6), 1600.0, (0.55, 0.30, 1.0), 7.0)
add_area_light("Warm_Amber_Pool", (4.0, -0.2, 1.3), (1.2, 0.8, 0.1), 220.0, (1.0, 0.42, 0.10), 1.6)
add_spot_light("Moonbeam_Spot", (-5.0, 8.5, 12.0), (0.2, 4.0, 0.0), 2600.0, (0.42, 0.68, 1.0), 26.0, 0.65)

point_glow_specs = [
    ("Giant_A", 70.0, (0.05, 0.75, 1.0)),
    ("Giant_B", 90.0, (0.60, 0.20, 1.0)),
    ("Giant_D", 60.0, (0.60, 0.20, 1.0)),
    ("Giant_E", 45.0, (0.05, 0.75, 1.0)),
    ("Giant_F", 35.0, (0.60, 0.20, 1.0)),
    ("Giant_G", 60.0, (1.0, 0.42, 0.08)),
    ("Giant_H", 45.0, (0.05, 0.75, 1.0)),
]
for nm, en, col in point_glow_specs:
    cc = giant_info[nm]["cap_center"]
    ch = giant_info[nm]["cap_height"]
    loc = (cc[0], cc[1], cc[2] - 0.25 * ch)
    add_point_light("CapGlow_" + nm, loc, en, col, 0.6, False)


# -----------------------------------------------------------------------------
# World
# -----------------------------------------------------------------------------
world = bpy.data.worlds.new("MidnightWorld")
world.use_nodes = True
wnt = world.node_tree
bg = wnt.nodes.get("Background")
if bg is None:
    bg = wnt.nodes.new("ShaderNodeBackground")
    wout = wnt.nodes.get("World Output")
    if wout is None:
        wout = wnt.nodes.new("ShaderNodeOutputWorld")
    wnt.links.new(bg.outputs[0], wout.inputs[0])

wtc = wnt.nodes.new("ShaderNodeTexCoord")
wsep = wnt.nodes.new("ShaderNodeSeparateXYZ")
wnt.links.new(wtc.outputs["Generated"], wsep.inputs["Vector"])
wramp = add_ramp(
    wnt,
    [
        (0.25, (0.010, 0.012, 0.038)),
        (0.75, (0.002, 0.004, 0.016)),
    ],
    wsep.outputs["Z"],
)
wnt.links.new(wramp.outputs["Color"], bg.inputs["Color"])
bg.inputs["Strength"].default_value = 0.18
scene.world = world


# -----------------------------------------------------------------------------
# Camera
# -----------------------------------------------------------------------------
cam_data = bpy.data.cameras.new("HeroCam")
cam_data.lens = 28.0
cam_data.sensor_width = 36.0
cam_data.clip_start = 0.05
cam_data.clip_end = 250.0
cam_data.dof.use_dof = True
cam_data.dof.focus_distance = 13.5
cam_data.dof.aperture_fstop = 2.8
hero_cam = bpy.data.objects.new("HeroCam", cam_data)
scene.collection.objects.link(hero_cam)
cam_loc = (0.45, -10.2, 1.05)
cam_target = (0.10, 3.2, 3.0)
hero_cam.location = cam_loc
hero_cam.rotation_euler = (Vector(cam_target) - Vector(cam_loc)).to_track_quat("-Z", "Y").to_euler()
scene.camera = hero_cam


# -----------------------------------------------------------------------------
# Render settings
# -----------------------------------------------------------------------------
scene.render.engine = "BLENDER_EEVEE"
try:
    scene.eevee.taa_render_samples = 48
except Exception:
    pass

eevee_settings = [
    ("use_shadows", True),
    ("use_raytracing", True),
    ("use_volumetric_shadows", True),
    ("volumetric_start", 0.1),
    ("volumetric_end", 80.0),
    ("volumetric_samples", 64),
    ("volumetric_shadow_samples", 16),
    ("volumetric_tile_size", "8"),
    ("shadow_ray_count", 2),
    ("shadow_step_count", 6),
]
for attr, val in eevee_settings:
    try:
        setattr(scene.eevee, attr, val)
    except Exception:
        pass

try:
    scene.view_settings.view_transform = "AgX"
except Exception:
    pass
for look_name in ("AgX - Medium High Contrast", "Medium High Contrast"):
    try:
        scene.view_settings.look = look_name
        break
    except Exception:
        pass
try:
    scene.view_settings.exposure = 0.30
except Exception:
    pass


# -----------------------------------------------------------------------------
# Compositor bloom (safe fallback to passthrough)
# -----------------------------------------------------------------------------
def setup_bloom():
    if not (
        hasattr(bpy.types, "CompositorNodeRLayers")
        and hasattr(bpy.types, "CompositorNodeComposite")
        and hasattr(bpy.types, "CompositorNodeGlare")
    ):
        return
    try:
        scene.use_nodes = True
        tree = scene.node_tree
        if tree is None:
            return
    except Exception:
        return
    try:
        tree.nodes.clear()
        rl = tree.nodes.new("CompositorNodeRLayers")
        comp = tree.nodes.new("CompositorNodeComposite")
        tree.links.new(rl.outputs["Image"], comp.inputs["Image"])
        try:
            glare = tree.nodes.new("CompositorNodeGlare")
            for gt in ("BLOOM", "FOG_GLOW"):
                try:
                    glare.glare_type = gt
                    break
                except Exception:
                    pass
            for attr, val in (("quality", "HIGH"), ("threshold", 0.9), ("size", 7)):
                try:
                    setattr(glare, attr, val)
                except Exception:
                    pass
            tree.links.new(rl.outputs["Image"], glare.inputs["Image"])
            tree.links.new(glare.outputs["Image"], comp.inputs["Image"])
        except Exception:
            pass
        try:
            scene.render.use_compositing = True
        except Exception:
            pass
    except Exception:
        pass


setup_bloom()
