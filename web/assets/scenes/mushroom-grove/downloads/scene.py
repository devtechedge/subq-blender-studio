import bpy
import math
import random
from mathutils import Vector

bpy.ops.wm.read_factory_settings(use_empty=True)
random.seed(7)
scene = bpy.context.scene


# -----------------------------------------------------------------------------
# Utilities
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


def add_noise(nt, vec_socket, scale, detail=5.0, roughness=0.55, distortion=0.0):
    n = nt.nodes.new("ShaderNodeTexNoise")
    set_input(n, "Scale", scale)
    set_input(n, "Detail", detail)
    set_input(n, "Roughness", roughness)
    set_input(n, "Distortion", distortion)
    nt.links.new(vec_socket, n.inputs["Vector"])
    return n


def add_ramp(nt, stops, fac_socket=None):
    r = nt.nodes.new("ShaderNodeValToRGB")
    els = r.color_ramp.elements
    p0, c0 = stops[0]
    p1, c1 = stops[1]
    els[0].position = clamp(p0, 0.0, 1.0)
    els[0].color = (c0[0], c0[1], c0[2], 1.0)
    els[1].position = clamp(p1, 0.0, 1.0)
    els[1].color = (c1[0], c1[1], c1[2], 1.0)
    for p, c in stops[2:]:
        e = els.new(clamp(p, 0.0, 1.0))
        e.color = (c[0], c[1], c[2], 1.0)
    if fac_socket is not None:
        nt.links.new(fac_socket, r.inputs["Fac"])
    return r


def add_math(nt, op, a=None, b=None):
    m = nt.nodes.new("ShaderNodeMath")
    m.operation = op
    for idx, val in ((0, a), (1, b)):
        if val is None:
            continue
        if isinstance(val, (int, float)):
            try:
                m.inputs[idx].default_value = float(val)
            except Exception:
                pass
        else:
            nt.links.new(val, m.inputs[idx])
    return m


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


def create_mesh_object(name, verts, faces, material=None, smooth=True, location=(0.0, 0.0, 0.0)):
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
# Stream and terrain
# -----------------------------------------------------------------------------
def stream_center(y):
    return 0.72 * math.sin(y * 0.32 + 0.35) + 0.18 * math.sin(y * 0.13 + 1.1) - 0.08


def stream_halfwidth(y):
    return 1.02 + 0.22 * math.sin(y * 0.47 + 0.6) + 0.08 * math.sin(y * 1.1 + 0.2)


def terrain_height(x, y):
    c = stream_center(y)
    hw = stream_halfwidth(y)
    edge = abs(x - c) - hw
    und = (
        0.18
        + 0.18 * math.sin(x * 0.50 + 0.30) * math.cos(y * 0.40 + 0.80)
        + 0.08 * math.sin(y * 0.75 + x * 0.22 + 0.40)
    )
    if und < 0.12:
        und = 0.12
    bank = und + 0.22 * smoothstep(0.0, 2.4, edge) + 0.04 * max(0.0, edge - 0.6)
    bed = -0.48 + 0.05 * math.sin(y * 1.1) + 0.03 * math.sin(x * 1.7 + y * 0.6)
    t = smoothstep(-0.35, 0.55, edge)
    h = bed * (1.0 - t) + bank * t
    if edge > 0.15:
        h += 0.022 * math.sin(x * 3.1 + y * 1.7) * smoothstep(0.15, 1.0, edge)
    return h


# -----------------------------------------------------------------------------
# Materials
# -----------------------------------------------------------------------------
def make_cap_material(name, col_a, col_b, spot_col, base_strength=0.9, spot_boost=1.6, roughness=0.24):
    mat, nt, bsdf = create_principled(name)
    bsdf.inputs["Base Color"].default_value = (
        0.006 + col_a[0] * 0.08,
        0.006 + col_a[1] * 0.08,
        0.008 + col_a[2] * 0.08,
        1.0,
    )
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["IOR"].default_value = 1.43
    set_input(bsdf, "Specular IOR Level", 0.72)
    set_input(bsdf, "Coat Weight", 0.82)
    set_input(bsdf, "Coat Roughness", 0.06)
    set_input(bsdf, "Coat IOR", 1.50)
    set_input(bsdf, "Sheen Weight", 0.18)
    set_input(bsdf, "Sheen Roughness", 0.45)
    set_input(bsdf, "Subsurface Weight", 0.10)
    set_input(bsdf, "Subsurface Radius", (0.60, 0.90, 1.00))
    set_input(bsdf, "Subsurface Scale", 0.08)

    tc = nt.nodes.new("ShaderNodeTexCoord")
    gen = tc.outputs["Generated"]

    n1 = add_noise(nt, gen, 3.2, 6.0, 0.60, 0.35)
    mid = (
        (col_a[0] + col_b[0]) * 0.5,
        (col_a[1] + col_b[1]) * 0.5,
        (col_a[2] + col_b[2]) * 0.5,
    )
    ramp = add_ramp(
        nt,
        [(0.24, col_a), (0.52, mid), (0.82, col_b)],
        n1.outputs["Fac"],
    )

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    try:
        vor.feature = "F1"
    except Exception:
        pass
    set_input(vor, "Scale", 9.5)
    set_input(vor, "Randomness", 1.0)
    nt.links.new(gen, vor.inputs["Vector"])
    spot_ramp = add_ramp(
        nt,
        [(0.025, (1.0, 1.0, 1.0)), (0.070, (0.0, 0.0, 0.0))],
        vor.outputs["Distance"],
    )

    mixn = nt.nodes.new("ShaderNodeMixRGB")
    mixn.blend_type = "MIX"
    nt.links.new(spot_ramp.outputs["Color"], mixn.inputs[0])
    nt.links.new(ramp.outputs["Color"], mixn.inputs[1])
    mixn.inputs[2].default_value = (spot_col[0], spot_col[1], spot_col[2], 1.0)
    nt.links.new(mixn.outputs["Color"], bsdf.inputs["Emission Color"])

    lw = nt.nodes.new("ShaderNodeLayerWeight")
    set_input(lw, "Blend", 0.35)
    rim_ramp = add_ramp(
        nt,
        [(0.35, (0.0, 0.0, 0.0)), (0.90, (1.0, 1.0, 1.0))],
        lw.outputs["Facing"],
    )
    m_rim = add_math(nt, "MULTIPLY", rim_ramp.outputs["Color"], 0.85)
    m_spot = add_math(nt, "MULTIPLY", spot_ramp.outputs["Color"], spot_boost)
    m_add = add_math(nt, "ADD", m_rim.outputs[0], m_spot.outputs[0])
    m_base = add_math(nt, "ADD", m_add.outputs[0], base_strength)
    nt.links.new(m_base.outputs[0], bsdf.inputs["Emission Strength"])

    nb = add_noise(nt, gen, 22.0, 4.0, 0.60, 0.0)
    bump = nt.nodes.new("ShaderNodeBump")
    set_input(bump, "Strength", 0.22)
    set_input(bump, "Distance", 0.04)
    nt.links.new(nb.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_gill_material(name, color, strength, roughness=0.34):
    mat, nt, bsdf = create_principled(name)
    bsdf.inputs["Base Color"].default_value = (
        0.008 + color[0] * 0.10,
        0.008 + color[1] * 0.10,
        0.010 + color[2] * 0.10,
        1.0,
    )
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["IOR"].default_value = 1.38
    set_input(bsdf, "Specular IOR Level", 0.55)
    set_input(bsdf, "Coat Weight", 0.35)
    set_input(bsdf, "Coat Roughness", 0.10)
    bsdf.inputs["Emission Color"].default_value = (color[0], color[1], color[2], 1.0)

    tc = nt.nodes.new("ShaderNodeTexCoord")
    gen = tc.outputs["Generated"]
    n = add_noise(nt, gen, 11.0, 4.0, 0.55, 0.2)
    r = add_ramp(
        nt,
        [(0.28, (0.65, 0.65, 0.65)), (0.72, (1.0, 1.0, 1.0))],
        n.outputs["Fac"],
    )
    m = add_math(nt, "MULTIPLY", r.outputs["Color"], strength)
    nt.links.new(m.outputs[0], bsdf.inputs["Emission Strength"])
    return mat


def make_stem_material(name, light_col, dark_col, glow_col, glow_strength=0.5):
    mat, nt, bsdf = create_principled(name)
    bsdf.inputs["Roughness"].default_value = 0.45
    bsdf.inputs["IOR"].default_value = 1.40
    set_input(bsdf, "Specular IOR Level", 0.55)
    set_input(bsdf, "Coat Weight", 0.30)
    set_input(bsdf, "Coat Roughness", 0.15)
    set_input(bsdf, "Subsurface Weight", 0.14)
    set_input(bsdf, "Subsurface Radius", (0.5, 0.8, 0.95))
    set_input(bsdf, "Subsurface Scale", 0.08)

    tc = nt.nodes.new("ShaderNodeTexCoord")
    gen = tc.outputs["Generated"]

    n1 = add_noise(nt, gen, 4.2, 5.0, 0.58, 0.35)
    ramp = add_ramp(
        nt,
        [(0.25, light_col), (0.72, dark_col)],
        n1.outputs["Fac"],
    )
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    nov = add_noise(nt, gen, 16.0, 3.0, 0.55, 0.1)
    emr = add_ramp(
        nt,
        [(0.55, (0.0, 0.0, 0.0)), (0.78, (1.0, 1.0, 1.0))],
        nov.outputs["Fac"],
    )
    bsdf.inputs["Emission Color"].default_value = (glow_col[0], glow_col[1], glow_col[2], 1.0)
    m = add_math(nt, "MULTIPLY", emr.outputs["Color"], glow_strength)
    nt.links.new(m.outputs[0], bsdf.inputs["Emission Strength"])

    nb = add_noise(nt, gen, 28.0, 4.0, 0.60, 0.0)
    bump = nt.nodes.new("ShaderNodeBump")
    set_input(bump, "Strength", 0.34)
    set_input(bump, "Distance", 0.04)
    nt.links.new(nb.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_ground_material():
    mat, nt, bsdf = create_principled("Mat_Ground")
    bsdf.inputs["Roughness"].default_value = 0.74
    set_input(bsdf, "Specular IOR Level", 0.45)

    tc = nt.nodes.new("ShaderNodeTexCoord")
    obj = tc.outputs["Object"]

    n1 = add_noise(nt, obj, 0.45, 7.0, 0.65, 0.50)
    ramp = add_ramp(
        nt,
        [
            (0.22, (0.010, 0.008, 0.006)),
            (0.48, (0.022, 0.042, 0.020)),
            (0.74, (0.040, 0.075, 0.042)),
        ],
        n1.outputs["Fac"],
    )
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    nb = add_noise(nt, obj, 18.0, 5.0, 0.62, 0.1)
    bump = nt.nodes.new("ShaderNodeBump")
    set_input(bump, "Strength", 0.55)
    set_input(bump, "Distance", 0.10)
    nt.links.new(nb.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    try:
        vor.feature = "DISTANCE_TO_EDGE"
    except Exception:
        pass
    set_input(vor, "Scale", 4.5)
    set_input(vor, "Randomness", 1.0)
    nt.links.new(obj, vor.inputs["Vector"])
    veins = add_ramp(
        nt,
        [(0.000, (1.0, 1.0, 1.0)), (0.035, (0.0, 0.0, 0.0))],
        vor.outputs["Distance"],
    )
    patch_n = add_noise(nt, obj, 0.65, 5.0, 0.55, 0.4)
    patch = add_ramp(
        nt,
        [(0.38, (0.0, 0.0, 0.0)), (0.62, (1.0, 1.0, 1.0))],
        patch_n.outputs["Fac"],
    )
    vm = add_math(nt, "MULTIPLY", veins.outputs["Color"], patch.outputs["Color"])
    em = add_math(nt, "MULTIPLY", vm.outputs[0], 0.32)
    bsdf.inputs["Emission Color"].default_value = (0.02, 0.40, 0.50, 1.0)
    nt.links.new(em.outputs[0], bsdf.inputs["Emission Strength"])
    return mat


def make_rock_material():
    mat, nt, bsdf = create_principled("Mat_Rock")
    bsdf.inputs["Roughness"].default_value = 0.82
    set_input(bsdf, "Specular IOR Level", 0.50)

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
    mul = add_math(nt, "MULTIPLY", top.outputs["Color"], patch.outputs["Color"])
    mixn = nt.nodes.new("ShaderNodeMixRGB")
    mixn.blend_type = "MIX"
    nt.links.new(mul.outputs[0], mixn.inputs[0])
    mixn.inputs[1].default_value = (0.020, 0.026, 0.036, 1.0)
    mixn.inputs[2].default_value = (0.025, 0.070, 0.032, 1.0)
    nt.links.new(mixn.outputs["Color"], bsdf.inputs["Base Color"])

    nb = add_noise(nt, gen, 18.0, 5.0, 0.62, 0.2)
    bump = nt.nodes.new("ShaderNodeBump")
    set_input(bump, "Strength", 0.60)
    set_input(bump, "Distance", 0.10)
    nt.links.new(nb.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    try:
        vor.feature = "DISTANCE_TO_EDGE"
    except Exception:
        pass
    set_input(vor, "Scale", 7.5)
    set_input(vor, "Randomness", 1.0)
    nt.links.new(gen, vor.inputs["Vector"])
    lichen = add_ramp(
        nt,
        [(0.000, (1.0, 1.0, 1.0)), (0.040, (0.0, 0.0, 0.0))],
        vor.outputs["Distance"],
    )
    patch2 = add_ramp(
        nt,
        [(0.42, (0.0, 0.0, 0.0)), (0.66, (1.0, 1.0, 1.0))],
        add_noise(nt, gen, 2.2, 5.0, 0.55, 0.4).outputs["Fac"],
    )
    lm = add_math(nt, "MULTIPLY", lichen.outputs["Color"], patch2.outputs["Color"])
    em = add_math(nt, "MULTIPLY", lm.outputs[0], 0.38)
    bsdf.inputs["Emission Color"].default_value = (0.02, 0.38, 0.44, 1.0)
    nt.links.new(em.outputs[0], bsdf.inputs["Emission Strength"])
    return mat


def make_pebble_material():
    mat, nt, bsdf = create_principled("Mat_Pebble")
    bsdf.inputs["Roughness"].default_value = 0.28
    set_input(bsdf, "Specular IOR Level", 0.70)
    set_input(bsdf, "Coat Weight", 0.50)
    set_input(bsdf, "Coat Roughness", 0.05)

    tc = nt.nodes.new("ShaderNodeTexCoord")
    obj = tc.outputs["Object"]
    n = add_noise(nt, obj, 10.0, 5.0, 0.60, 0.2)
    ramp = add_ramp(
        nt,
        [
            (0.25, (0.008, 0.012, 0.016)),
            (0.55, (0.022, 0.032, 0.040)),
            (0.80, (0.045, 0.058, 0.060)),
        ],
        n.outputs["Fac"],
    )
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    nb = add_noise(nt, obj, 24.0, 4.0, 0.6, 0.0)
    bump = nt.nodes.new("ShaderNodeBump")
    set_input(bump, "Strength", 0.35)
    set_input(bump, "Distance", 0.03)
    nt.links.new(nb.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_moss_material():
    mat, nt, bsdf = create_principled("Mat_Moss")
    bsdf.inputs["Roughness"].default_value = 0.92
    set_input(bsdf, "Specular IOR Level", 0.35)
    set_input(bsdf, "Sheen Weight", 0.55)
    set_input(bsdf, "Sheen Roughness", 0.55)

    tc = nt.nodes.new("ShaderNodeTexCoord")
    obj = tc.outputs["Object"]
    n = add_noise(nt, obj, 12.0, 5.0, 0.6, 0.3)
    ramp = add_ramp(
        nt,
        [
            (0.25, (0.012, 0.028, 0.012)),
            (0.55, (0.028, 0.070, 0.028)),
            (0.82, (0.045, 0.105, 0.040)),
        ],
        n.outputs["Fac"],
    )
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Emission Color"].default_value = (0.00, 0.08, 0.06, 1.0)
    bsdf.inputs["Emission Strength"].default_value = 0.16

    nb = add_noise(nt, obj, 22.0, 4.0, 0.6, 0.2)
    bump = nt.nodes.new("ShaderNodeBump")
    set_input(bump, "Strength", 0.60)
    set_input(bump, "Distance", 0.05)
    nt.links.new(nb.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_water_material():
    mat, nt, bsdf = create_principled("Mat_Water")
    bsdf.inputs["Base Color"].default_value = (0.003, 0.012, 0.020, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.12
    bsdf.inputs["Roughness"].default_value = 0.045
    bsdf.inputs["IOR"].default_value = 1.333
    set_input(bsdf, "Specular IOR Level", 0.95)
    set_input(bsdf, "Coat Weight", 1.0)
    set_input(bsdf, "Coat Roughness", 0.02)

    tc = nt.nodes.new("ShaderNodeTexCoord")
    obj = tc.outputs["Object"]

    nb = add_noise(nt, obj, 6.0, 6.0, 0.55, 0.8)
    bump = nt.nodes.new("ShaderNodeBump")
    set_input(bump, "Strength", 0.24)
    set_input(bump, "Distance", 0.05)
    nt.links.new(nb.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    ne = add_noise(nt, obj, 2.4, 5.0, 0.60, 1.3)
    eramp = add_ramp(
        nt,
        [
            (0.42, (0.0, 0.0, 0.0)),
            (0.56, (0.0, 0.05, 0.08)),
            (0.70, (0.0, 0.10, 0.16)),
            (0.84, (0.06, 0.02, 0.09)),
        ],
        ne.outputs["Fac"],
    )
    nt.links.new(eramp.outputs["Color"], bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = 0.85
    return mat


def make_bark_material():
    mat, nt, bsdf = create_principled("Mat_Bark")
    bsdf.inputs["Roughness"].default_value = 0.88
    set_input(bsdf, "Specular IOR Level", 0.40)

    tc = nt.nodes.new("ShaderNodeTexCoord")
    obj = tc.outputs["Object"]
    n = add_noise(nt, obj, 8.0, 6.0, 0.65, 0.5)
    ramp = add_ramp(
        nt,
        [
            (0.22, (0.015, 0.010, 0.007)),
            (0.50, (0.050, 0.035, 0.020)),
            (0.78, (0.025, 0.055, 0.025)),
        ],
        n.outputs["Fac"],
    )
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    nb = add_noise(nt, obj, 20.0, 5.0, 0.65, 0.2)
    bump = nt.nodes.new("ShaderNodeBump")
    set_input(bump, "Strength", 0.75)
    set_input(bump, "Distance", 0.08)
    nt.links.new(nb.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_fern_material():
    mat, nt, bsdf = create_principled("Mat_Fern")
    bsdf.inputs["Roughness"].default_value = 0.58
    set_input(bsdf, "Specular IOR Level", 0.45)
    set_input(bsdf, "Sheen Weight", 0.40)
    set_input(bsdf, "Sheen Roughness", 0.50)

    tc = nt.nodes.new("ShaderNodeTexCoord")
    obj = tc.outputs["Object"]
    n = add_noise(nt, obj, 10.0, 4.0, 0.6, 0.3)
    ramp = add_ramp(
        nt,
        [(0.25, (0.008, 0.028, 0.012)), (0.75, (0.020, 0.060, 0.028))],
        n.outputs["Fac"],
    )
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Emission Color"].default_value = (0.010, 0.060, 0.040, 1.0)
    bsdf.inputs["Emission Strength"].default_value = 0.20

    nb = add_noise(nt, obj, 26.0, 4.0, 0.6, 0.2)
    bump = nt.nodes.new("ShaderNodeBump")
    set_input(bump, "Strength", 0.28)
    set_input(bump, "Distance", 0.03)
    nt.links.new(nb.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_grass_material():
    mat, nt, bsdf = create_principled("Mat_Grass")
    bsdf.inputs["Roughness"].default_value = 0.62
    set_input(bsdf, "Specular IOR Level", 0.40)
    set_input(bsdf, "Sheen Weight", 0.30)

    tc = nt.nodes.new("ShaderNodeTexCoord")
    obj = tc.outputs["Object"]
    n = add_noise(nt, obj, 14.0, 4.0, 0.6, 0.25)
    ramp = add_ramp(
        nt,
        [(0.25, (0.010, 0.030, 0.014)), (0.75, (0.035, 0.075, 0.035))],
        n.outputs["Fac"],
    )
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Emission Color"].default_value = (0.010, 0.055, 0.040, 1.0)
    bsdf.inputs["Emission Strength"].default_value = 0.16

    nb = add_noise(nt, obj, 30.0, 4.0, 0.6, 0.1)
    bump = nt.nodes.new("ShaderNodeBump")
    set_input(bump, "Strength", 0.25)
    set_input(bump, "Distance", 0.02)
    nt.links.new(nb.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


def make_glow_material(name, color, strength, roughness=0.3, coat=0.5):
    mat, nt, bsdf = create_principled(name)
    bsdf.inputs["Base Color"].default_value = (
        0.010 + color[0] * 0.15,
        0.010 + color[1] * 0.15,
        0.010 + color[2] * 0.15,
        1.0,
    )
    bsdf.inputs["Roughness"].default_value = roughness
    set_input(bsdf, "Specular IOR Level", 0.60)
    set_input(bsdf, "Coat Weight", coat)
    set_input(bsdf, "Coat Roughness", 0.08)
    bsdf.inputs["Emission Color"].default_value = (color[0], color[1], color[2], 1.0)
    bsdf.inputs["Emission Strength"].default_value = strength
    return mat


def make_volume_material(name, color, density, anisotropy=0.45, noise_scale=None):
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
        n = add_noise(nt, tc.outputs["Generated"], noise_scale, 4.0, 0.55, 0.35)
        ramp = add_ramp(
            nt,
            [(0.28, (0.20, 0.20, 0.20)), (0.74, (1.0, 1.0, 1.0))],
            n.outputs["Fac"],
        )
        mul = add_math(nt, "MULTIPLY", ramp.outputs["Color"], density)
        nt.links.new(mul.outputs[0], sc.inputs["Density"])
    else:
        sc.inputs["Density"].default_value = density
    nt.links.new(sc.outputs[0], out.inputs["Volume"])
    return mat


# -----------------------------------------------------------------------------
# Build materials
# -----------------------------------------------------------------------------
mat_cap_cyan = make_cap_material(
    "Mat_Cap_Cyan", (0.015, 0.38, 0.72), (0.18, 0.08, 0.72), (0.12, 1.00, 0.82), 0.90, 1.60
)
mat_cap_violet = make_cap_material(
    "Mat_Cap_Violet", (0.32, 0.06, 0.72), (0.78, 0.06, 0.42), (0.30, 0.85, 1.00), 0.95, 1.65
)
mat_cap_amber = make_cap_material(
    "Mat_Cap_Amber", (0.75, 0.18, 0.02), (1.00, 0.52, 0.05), (1.00, 0.28, 0.02), 1.10, 1.80
)

mat_gill_cyan = make_gill_material("Mat_Gill_Cyan", (0.03, 0.72, 1.00), 3.5)
mat_gill_violet = make_gill_material("Mat_Gill_Violet", (0.42, 0.10, 1.00), 3.3)
mat_gill_amber = make_gill_material("Mat_Gill_Amber", (1.00, 0.32, 0.04), 4.0)

mat_stem_cyan = make_stem_material(
    "Mat_Stem_Cyan", (0.12, 0.26, 0.34), (0.03, 0.06, 0.10), (0.03, 0.50, 0.70), 0.50
)
mat_stem_violet = make_stem_material(
    "Mat_Stem_Violet", (0.26, 0.18, 0.32), (0.06, 0.03, 0.09), (0.35, 0.12, 0.70), 0.45
)
mat_stem_amber = make_stem_material(
    "Mat_Stem_Amber", (0.35, 0.24, 0.12), (0.10, 0.06, 0.03), (0.80, 0.30, 0.05), 0.55
)

mat_ground = make_ground_material()
mat_rock = make_rock_material()
mat_pebble = make_pebble_material()
mat_moss = make_moss_material()
mat_water = make_water_material()
mat_bark = make_bark_material()
mat_fern = make_fern_material()
mat_grass = make_grass_material()

mat_tiny_caps = {
    "cyan": make_glow_material("Mat_Tiny_Cyan", (0.02, 0.72, 1.00), 3.4, 0.28, 0.45),
    "violet": make_glow_material("Mat_Tiny_Violet", (0.42, 0.08, 0.95), 3.6, 0.28, 0.45),
    "amber": make_glow_material("Mat_Tiny_Amber", (1.00, 0.28, 0.03), 3.2, 0.28, 0.45),
}
mat_tiny_stem = make_glow_material("Mat_Tiny_Stem", (0.08, 0.16, 0.18), 0.35, 0.50, 0.10)

mat_ff_amber = make_glow_material("Mat_Firefly_Amber", (1.00, 0.32, 0.03), 38.0, 0.20, 0.15)
mat_ff_cyan = make_glow_material("Mat_Firefly_Cyan", (0.05, 0.75, 1.00), 34.0, 0.20, 0.15)

mat_spore_cyan = make_glow_material("Mat_Spore_Cyan", (0.05, 0.72, 1.00), 5.5, 0.30, 0.0)
mat_spore_violet = make_glow_material("Mat_Spore_Violet", (0.45, 0.10, 1.00), 5.5, 0.30, 0.0)
mat_spore_amber = make_glow_material("Mat_Spore_Amber", (1.00, 0.30, 0.03), 5.0, 0.30, 0.0)

mat_ground_glow = {
    "cyan": make_glow_material("Mat_GroundGlow_Cyan", (0.05, 0.65, 0.85), 3.0, 0.30, 0.0),
    "violet": make_glow_material("Mat_GroundGlow_Violet", (0.40, 0.10, 0.90), 3.0, 0.30, 0.0),
    "amber": make_glow_material("Mat_GroundGlow_Amber", (1.00, 0.35, 0.05), 2.8, 0.30, 0.0),
}

mat_bg_cap_cyan = make_cap_material(
    "Mat_BG_Cap_Cyan", (0.01, 0.05, 0.12), (0.03, 0.015, 0.09), (0.02, 0.15, 0.20), 0.30, 0.40
)
mat_bg_cap_violet = make_cap_material(
    "Mat_BG_Cap_Violet", (0.08, 0.02, 0.12), (0.10, 0.02, 0.06), (0.02, 0.12, 0.18), 0.30, 0.40
)
mat_bg_gill_cyan = make_gill_material("Mat_BG_Gill_Cyan", (0.02, 0.28, 0.42), 1.0)
mat_bg_gill_violet = make_gill_material("Mat_BG_Gill_Violet", (0.28, 0.10, 0.42), 1.0)
mat_bg_stem = make_stem_material(
    "Mat_BG_Stem", (0.08, 0.10, 0.14), (0.02, 0.025, 0.04), (0.02, 0.12, 0.16), 0.22
)


# -----------------------------------------------------------------------------
# Terrain and water
# -----------------------------------------------------------------------------
terrain_v = []
terrain_f = []
NX = 110
NY = 150
XMIN, XMAX = -17.0, 17.0
YMIN, YMAX = -13.0, 30.0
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
WSEG_Y = 110
WSEG_X = 8
for j in range(WSEG_Y + 1):
    y = YMIN + (YMAX - YMIN) * j / WSEG_Y
    c = stream_center(y)
    hw = stream_halfwidth(y) + 0.55
    for i in range(WSEG_X + 1):
        u = -1.0 + 2.0 * i / WSEG_X
        x = c + u * hw
        z = 0.022 + 0.010 * math.sin(x * 3.2 + y * 2.1) + 0.007 * math.sin(y * 4.3 - x * 1.7 + 1.0)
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
# Giant mushroom builder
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
    mat_skirt=None,
    lean_x=0.0,
    lean_y=0.0,
    phase=0.0,
    has_skirt=True,
    cap_segs=48,
    cap_rings=12,
    stem_sides=20,
    gill_count=44,
):
    base_z = terrain_height(x, y)
    stem_r0 = cap_radius * 0.135
    stem_bottom = base_z - 0.28
    top_z = base_z + height
    stem_top = top_z + cap_height * 0.70
    total_h = stem_top - stem_bottom

    def axis_xy(vv):
        vv = clamp(vv, 0.0, 1.0)
        ax = x + lean_x * (vv ** 1.7) + 0.06 * math.sin(vv * math.pi * 1.6 + phase) * (1.0 - 0.30 * vv)
        ay = y + lean_y * (vv ** 1.7) + 0.04 * math.sin(vv * math.pi * 1.2 + phase * 0.7) * (1.0 - 0.30 * vv)
        return ax, ay

    def stem_radius(vv):
        vv = clamp(vv, 0.0, 1.0)
        flare = 1.0 + 0.85 * (1.0 - smoothstep(0.0, 0.18, vv))
        taper = 0.84 + 0.22 * smoothstep(0.35, 1.0, vv)
        return stem_r0 * flare * taper

    # Stem
    stem_v = []
    stem_f = []
    levels = 18
    for li in range(levels + 1):
        zf = li / levels
        z = stem_bottom + total_h * zf
        vv = clamp((z - base_z) / height, 0.0, 1.0)
        ax, ay = axis_xy(vv)
        rr = stem_radius(vv)
        for s in range(stem_sides):
            ang = 2.0 * math.pi * s / stem_sides + phase * 0.17
            flute = 1.0 + 0.035 * math.sin(3.0 * ang + vv * 7.5 + phase)
            flute += 0.075 * (1.0 - smoothstep(0.0, 0.16, vv)) * math.sin(5.0 * ang + phase * 0.6)
            flute += 0.015 * math.sin(7.0 * ang - vv * 4.0 + phase * 1.3)
            stem_v.append(
                (ax + rr * math.cos(ang) * flute, ay + rr * math.sin(ang) * flute, z)
            )
    for li in range(levels):
        for s in range(stem_sides):
            a = li * stem_sides + s
            b = li * stem_sides + (s + 1) % stem_sides
            c = (li + 1) * stem_sides + s
            d = (li + 1) * stem_sides + (s + 1) % stem_sides
            stem_f.append((a, b, d, c))
    create_mesh_object(name + "_Stem", stem_v, stem_f, mat_stem)

    # Cap
    cap_cx, cap_cy = axis_xy(1.0)

    def wob_r(t, ang):
        return (
            1.0
            + 0.055 * math.sin(3.0 * ang + phase) * t * t
            + 0.024 * math.sin(7.0 * ang + 2.0 * phase) * (t ** 3)
        )

    def wob_z(t, ang):
        return cap_height * (
            0.040 * math.sin(2.0 * ang + phase) * t * t
            + 0.020 * math.sin(5.0 * ang + 0.7 * phase) * (t ** 3)
        )

    def outer_z(t):
        return top_z + cap_height * ((max(0.0, 1.0 - t * t)) ** 0.60 - 0.14 * (t ** 4))

    def inner_z(t):
        return outer_z(t) - cap_height * (0.055 + 0.24 * ((1.0 - t) ** 1.6))

    cap_v = []
    cap_f = []
    cap_v.append((cap_cx, cap_cy, top_z + cap_height))
    outer_start = len(cap_v)
    for i in range(1, cap_rings + 1):
        t = i / cap_rings
        for s in range(cap_segs):
            ang = 2.0 * math.pi * s / cap_segs
            rr = cap_radius * t * wob_r(t, ang)
            zz = outer_z(t) + wob_z(t, ang)
            cap_v.append((cap_cx + rr * math.cos(ang), cap_cy + rr * math.sin(ang), zz))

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
            cap_f.append((a, c, d, b))

    rim_in_start = len(cap_v)
    for s in range(cap_segs):
        ang = 2.0 * math.pi * s / cap_segs
        rr = cap_radius * 0.972 * wob_r(1.0, ang)
        zz = inner_z(1.0) + wob_z(1.0, ang)
        cap_v.append((cap_cx + rr * math.cos(ang), cap_cy + rr * math.sin(ang), zz))
    o_last = outer_start + (cap_rings - 1) * cap_segs
    for s in range(cap_segs):
        a = o_last + s
        b = o_last + (s + 1) % cap_segs
        c = rim_in_start + s
        d = rim_in_start + (s + 1) % cap_segs
        cap_f.append((a, c, d, b))
    create_mesh_object(name + "_Cap", cap_v, cap_f, mat_cap)

    # Gill underside
    gill_v = []
    gill_f = []
    t_list = [1.0, 0.94, 0.86, 0.76, 0.64, 0.50, 0.36, 0.24, 0.13]
    ring_starts = []
    for ti, t in enumerate(t_list):
        ring_starts.append(len(gill_v))
        for s in range(cap_segs):
            ang = 2.0 * math.pi * s / cap_segs
            if ti == 0:
                rr = cap_radius * 0.972 * wob_r(1.0, ang)
            else:
                rr = cap_radius * t * wob_r(t, ang)
            zz = inner_z(t) + wob_z(t, ang)
            gill_v.append((cap_cx + rr * math.cos(ang), cap_cy + rr * math.sin(ang), zz))
    for i in range(len(t_list) - 1):
        a0 = ring_starts[i]
        b0 = ring_starts[i + 1]
        for s in range(cap_segs):
            a = a0 + s
            b = a0 + (s + 1) % cap_segs
            c = b0 + s
            d = b0 + (s + 1) % cap_segs
            gill_f.append((a, c, d, b))

    gill_steps = 5
    t0 = 0.16
    t1 = 0.94
    for g in range(gill_count):
        ang = 2.0 * math.pi * g / gill_count + 0.03 * math.sin(g * 2.3 + phase)
        top_idx = []
        bot_idx = []
        for j in range(gill_steps + 1):
            u = j / gill_steps
            t = t0 + (t1 - t0) * u
            rr = cap_radius * t * wob_r(t, ang)
            zz = inner_z(t) + wob_z(t, ang) - 0.006
            depth = cap_height * (
                0.020 + 0.190 * (max(0.0, math.sin(math.pi * u)) ** 0.8)
            ) * (0.80 + 0.20 * (math.sin(g * 1.7 + phase) ** 2))
            px = cap_cx + rr * math.cos(ang)
            py = cap_cy + rr * math.sin(ang)
            top_idx.append(len(gill_v))
            gill_v.append((px, py, zz))
            bot_idx.append(len(gill_v))
            gill_v.append((px, py, zz - depth))
        for j in range(gill_steps):
            a = top_idx[j]
            b = top_idx[j + 1]
            c = bot_idx[j + 1]
            d = bot_idx[j]
            gill_f.append((a, b, c, d))
    create_mesh_object(name + "_Gills", gill_v, gill_f, mat_gill)

    # Small annular veil
    if has_skirt:
        v_att = 0.74
        ax, ay = axis_xy(v_att)
        rz = base_z + height * v_att
        rr_in = stem_radius(v_att) * 1.03
        rr_out = stem_radius(v_att) * 2.15
        ssegs = 28
        sv = []
        sf = []
        for s in range(ssegs):
            ang = 2.0 * math.pi * s / ssegs
            ro = rr_out * (
                1.0
                + 0.18 * math.sin(4.0 * ang + phase)
                + 0.07 * math.sin(9.0 * ang + phase * 0.8)
            )
            rm = rr_in + (ro - rr_in) * 0.55
            zi = rz + 0.025
            zm = rz - 0.035 - 0.025 * math.sin(3.0 * ang + phase)
            zo = rz - 0.115 - 0.045 * math.sin(3.0 * ang + phase * 1.3 + 0.7) - 0.015 * math.sin(7.0 * ang + phase)
            ca = math.cos(ang)
            sa = math.sin(ang)
            sv.append((ax + rr_in * ca, ay + rr_in * sa, zi))
            sv.append((ax + rm * ca, ay + rm * sa, zm))
            sv.append((ax + ro * ca, ay + ro * sa, zo))
        for s in range(ssegs):
            s2 = (s + 1) % ssegs
            for k in (0, 1):
                a = s * 3 + k
                b = s * 3 + k + 1
                c = s2 * 3 + k
                d = s2 * 3 + k + 1
                sf.append((a, b, d, c))
        create_mesh_object(
            name + "_Skirt", sv, sf, mat_skirt if mat_skirt is not None else mat_stem
        )

    return {
        "base": (x, y, base_z),
        "cap_center": (cap_cx, cap_cy, top_z),
        "cap_radius": cap_radius,
        "cap_height": cap_height,
    }


giant_specs = [
    ("Giant_A", -3.15, 2.60, 5.95, 2.10, 0.92, 0.38, 0.05, 0.3, "cyan", True),
    ("Giant_B", 3.65, 4.60, 6.80, 2.45, 1.02, -0.32, 0.15, 1.7, "violet", True),
    ("Giant_C", -4.70, 9.50, 5.70, 1.85, 0.80, 0.22, 0.08, 2.9, "cyan", False),
    ("Giant_D", 4.90, 11.50, 6.30, 2.00, 0.88, -0.28, -0.05, 4.1, "violet", True),
    ("Giant_E", -3.60, 17.50, 7.20, 2.30, 0.98, 0.32, 0.00, 5.2, "cyan", True),
    ("Giant_F", -4.60, 0.30, 3.05, 1.05, 0.48, 0.24, -0.04, 0.9, "violet", True),
    ("Giant_G", 3.00, -0.40, 2.65, 0.98, 0.46, -0.18, 0.04, 3.3, "amber", False),
    ("Giant_H", 2.00, 8.20, 4.10, 1.32, 0.58, -0.18, 0.05, 2.1, "cyan", False),
    ("Giant_I", 6.20, 17.00, 5.20, 1.60, 0.68, -0.20, 0.00, 3.8, "violet", False),
]

giant_mats = {
    "cyan": (mat_cap_cyan, mat_gill_cyan, mat_stem_cyan),
    "violet": (mat_cap_violet, mat_gill_violet, mat_stem_violet),
    "amber": (mat_cap_amber, mat_gill_amber, mat_stem_amber),
}

giant_info = {}
for (nm, gx, gy, gh, gr, gch, glx, gly, ph, kind, skirt) in giant_specs:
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
        ms,
        lean_x=glx,
        lean_y=gly,
        phase=ph,
        has_skirt=skirt,
    )
    info["kind"] = kind
    giant_info[nm] = info


# -----------------------------------------------------------------------------
# Distant background giants
# -----------------------------------------------------------------------------
bg_mats = {
    "cyan": (mat_bg_cap_cyan, mat_bg_gill_cyan, mat_bg_stem),
    "violet": (mat_bg_cap_violet, mat_bg_gill_violet, mat_bg_stem),
}
bg_specs = [
    ("BG_A", -7.5, 16.0, 6.5, 2.0, 0.80, 0.20, 0.03, 1.0, "cyan"),
    ("BG_B", 0.8, 22.5, 8.0, 2.6, 1.05, -0.30, 0.05, 2.2, "violet"),
    ("BG_C", 8.0, 18.5, 7.0, 2.2, 0.88, 0.25, -0.04, 3.1, "violet"),
    ("BG_D", -11.0, 24.5, 9.0, 2.8, 1.15, 0.30, 0.00, 4.0, "cyan"),
    ("BG_E", 11.5, 26.0, 8.5, 2.5, 1.05, -0.25, 0.00, 5.1, "cyan"),
]
for (nm, gx, gy, gh, gr, gch, glx, gly, ph, kind) in bg_specs:
    mc, mg, ms = bg_mats[kind]
    build_giant_mushroom(
        nm,
        gx,
        gy,
        gh,
        gr,
        gch,
        mc,
        mg,
        ms,
        None,
        lean_x=glx,
        lean_y=gly,
        phase=ph,
        has_skirt=False,
        cap_segs=28,
        cap_rings=8,
        stem_sides=12,
        gill_count=22,
    )


# -----------------------------------------------------------------------------
# Rocks, pebbles, moss
# -----------------------------------------------------------------------------
rock_records = []


def make_rock(name, x, y, size, yaw, seed, wet=False, flat=1.0):
    tv, tf = sphere_geometry(1.0, 16, 9, 0.22, seed)
    sx = size * random.uniform(0.85, 1.25)
    sy = size * random.uniform(0.80, 1.20)
    sz = size * random.uniform(0.50, 0.75) * flat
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
    bank_z = terrain_height(x, y)
    if wet or bank_z < 0.05:
        center_z = 0.018 + sz * 0.25
    else:
        center_z = bank_z + sz * 0.30
    create_mesh_object(name, verts, tf, mat_rock, True, (x, y, center_z))
    rock_records.append(
        {"x": x, "y": y, "z": center_z, "sx": sx, "sy": sy, "sz": sz, "size": size, "wet": wet}
    )


fixed_rocks = [
    (-2.45, -2.60, 0.50, False, 1.0),
    (-3.45, 0.50, 0.62, False, 1.0),
    (2.20, -1.85, 0.46, False, 1.0),
    (2.85, 1.20, 0.64, False, 1.0),
    (-4.20, 4.00, 0.76, False, 1.0),
    (-2.10, 6.10, 0.56, False, 1.0),
    (3.25, 5.80, 0.62, False, 1.0),
    (4.55, 7.40, 0.52, False, 1.0),
    (-5.60, 10.50, 0.70, False, 1.0),
    (2.05, 11.50, 0.46, False, 1.0),
    (-2.00, 13.20, 0.56, False, 1.0),
    (4.80, 14.50, 0.50, False, 1.0),
    (-4.20, -0.80, 0.42, False, 1.0),
    (4.50, -0.20, 0.36, False, 1.0),
]
rock_specs = list(fixed_rocks)

for yy, off, sz in [
    (0.90, -0.45, 0.30),
    (1.55, 0.35, 0.26),
    (5.00, 0.35, 0.28),
    (8.00, -0.30, 0.24),
]:
    rock_specs.append((stream_center(yy) + off, yy, sz, True, 0.45))

for _ in range(26):
    yy = random.uniform(-7.0, 21.5)
    side = random.choice((-1, 1))
    dd = stream_halfwidth(yy) + random.uniform(0.60, 3.40)
    xx = stream_center(yy) + side * dd
    if abs(xx) > 12.8:
        continue
    skip = False
    for info in giant_info.values():
        bx, by, _ = info["base"]
        if math.hypot(xx - bx, yy - by) < 0.75:
            skip = True
            break
    if skip:
        continue
    rock_specs.append((xx, yy, random.uniform(0.14, 0.42), False, 1.0))

for idx, (rx, ry, rs, rw, rflat) in enumerate(rock_specs):
    make_rock(
        "Rock_%02d" % (idx + 1),
        rx,
        ry,
        rs,
        random.uniform(0.0, 6.283185),
        random.uniform(0.0, 10.0),
        wet=rw,
        flat=rflat,
    )

# Pebbles
peb_tv, peb_tf = sphere_geometry(1.0, 8, 5, 0.18, 4.2)
pebble_v = []
pebble_f = []
for i in range(120):
    yy = random.uniform(-8.0, 22.0)
    side = random.choice((-1, 1))
    dd = stream_halfwidth(yy) + random.uniform(-0.55, 2.40)
    xx = stream_center(yy) + side * dd
    if abs(xx) > 13.5:
        continue
    if dd < stream_halfwidth(yy) + 0.15:
        zz = 0.025
    else:
        zz = max(0.0, terrain_height(xx, yy))
    r = random.uniform(0.018, 0.075)
    append_scaled_geo(
        pebble_v,
        pebble_f,
        peb_tv,
        peb_tf,
        xx,
        yy,
        zz + r * 0.08,
        r,
        r * random.uniform(0.80, 1.20),
        r * random.uniform(0.35, 0.60),
    )
create_mesh_object("Pebbles", pebble_v, pebble_f, mat_pebble)


# -----------------------------------------------------------------------------
# Fallen mossy log
# -----------------------------------------------------------------------------
def build_log(name, p0, p1, r0, r1, material, sides=10, segs=6):
    v0 = Vector(p0)
    v1 = Vector(p1)
    d = v1 - v0
    length = d.length
    d.normalize()
    up = Vector((0.0, 0.0, 1.0))
    if abs(d.dot(up)) > 0.95:
        up = Vector((1.0, 0.0, 0.0))
    side = d.cross(up).normalized()
    up2 = side.cross(d).normalized()
    verts = []
    faces = []
    for i in range(segs + 1):
        t = i / segs
        center = v0 + d * (length * t)
        rr = r0 * (1.0 - t) + r1 * t
        rr *= 1.0 + 0.06 * math.sin(t * math.pi * 3.0)
        for s in range(sides):
            ang = 2.0 * math.pi * s / sides
            wob = 1.0 + 0.08 * math.sin(3.0 * ang + i * 1.7)
            p = center + side * (math.cos(ang) * rr * wob) + up2 * (math.sin(ang) * rr * wob * 0.88)
            verts.append((p.x, p.y, p.z))
    for i in range(segs):
        for s in range(sides):
            a = i * sides + s
            b = i * sides + (s + 1) % sides
            c = (i + 1) * sides + s
            d2 = (i + 1) * sides + (s + 1) % sides
            faces.append((a, b, d2, c))
    c0 = len(verts)
    verts.append((v0.x, v0.y, v0.z))
    for s in range(sides):
        faces.append((c0, (s + 1) % sides, s))
    c1 = len(verts)
    verts.append((v1.x, v1.y, v1.z))
    base = segs * sides
    for s in range(sides):
        faces.append((c1, base + s, base + (s + 1) % sides))
    return create_mesh_object(name, verts, faces, material, True)


log_x0, log_y0 = -3.35, -3.00
log_x1, log_y1 = -1.75, -2.10
log_r0 = 0.26
log_r1 = 0.19
log_p0 = (
    log_x0,
    log_y0,
    terrain_height(log_x0, log_y0) + 0.26,
)
log_p1 = (
    log_x1,
    log_y1,
    terrain_height(log_x1, log_y1) + 0.20,
)
build_log("Fallen_Log", log_p0, log_p1, log_r0, log_r1, mat_bark)


def log_point(t, up_frac=0.8):
    px = log_p0[0] * (1.0 - t) + log_p1[0] * t
    py = log_p0[1] * (1.0 - t) + log_p1[1] * t
    pz = log_p0[2] * (1.0 - t) + log_p1[2] * t
    rr = log_r0 * (1.0 - t) + log_r1 * t
    return (px, py, pz + rr * up_frac)


# -----------------------------------------------------------------------------
# Moss clumps
# -----------------------------------------------------------------------------
moss_tv, moss_tf = sphere_geometry(1.0, 8, 4, 0.18, 8.3)
moss_v = []
moss_f = []

for rec in rock_records:
    if rec["size"] > 0.28:
        nclump = random.randint(2, 3)
        for _ in range(nclump):
            ox = random.uniform(-0.35 * rec["sx"], 0.35 * rec["sx"])
            oy = random.uniform(-0.35 * rec["sy"], 0.35 * rec["sy"])
            zz = rec["z"] + rec["sz"] * 0.80 + random.uniform(-0.01, 0.03)
            rad = max(0.055, rec["size"] * random.uniform(0.18, 0.32))
            append_scaled_geo(
                moss_v,
                moss_f,
                moss_tv,
                moss_tf,
                rec["x"] + ox,
                rec["y"] + oy,
                zz,
                rad,
                rad * random.uniform(0.8, 1.2),
                rad * 0.38,
            )

for info in giant_info.values():
    bx, by, bz = info["base"]
    for _ in range(3):
        ang = random.uniform(0.0, 6.283185)
        rad0 = random.uniform(0.35, 0.65)
        px = bx + math.cos(ang) * rad0
        py = by + math.sin(ang) * rad0
        if abs(px - stream_center(py)) - stream_halfwidth(py) < 0.20:
            continue
        rad = random.uniform(0.20, 0.36)
        append_scaled_geo(
            moss_v, moss_f, moss_tv, moss_tf, px, py, bz + 0.02, rad, rad * random.uniform(0.8, 1.2), rad * 0.34
        )

for _ in range(40):
    yy = random.uniform(-7.0, 21.0)
    side = random.choice((-1, 1))
    dd = stream_halfwidth(yy) + random.uniform(0.35, 3.0)
    xx = stream_center(yy) + side * dd
    if abs(xx) > 13.0:
        continue
    zz = terrain_height(xx, yy)
    if zz < 0.01:
        continue
    rad = random.uniform(0.05, 0.14)
    append_scaled_geo(
        moss_v, moss_f, moss_tv, moss_tf, xx, yy, zz, rad, rad * random.uniform(0.8, 1.2), rad * 0.35
    )

for _ in range(6):
    t = random.uniform(0.10, 0.90)
    px, py, pz = log_point(t, 0.66)
    rad = random.uniform(0.10, 0.18)
    append_scaled_geo(
        moss_v, moss_f, moss_tv, moss_tf, px, py, pz, rad, rad * random.uniform(0.8, 1.2), rad * 0.35
    )

create_mesh_object("Moss_Clumps", moss_v, moss_f, mat_moss)


# -----------------------------------------------------------------------------
# Ferns
# -----------------------------------------------------------------------------
def add_fern(v, f, x, y, size, n_fronds=5):
    z0 = terrain_height(x, y)
    for k in range(n_fronds):
        ang = 2.0 * math.pi * k / n_fronds + random.uniform(-0.35, 0.35)
        L = size * random.uniform(0.70, 1.10)
        dx = math.cos(ang)
        dy = math.sin(ang)
        sx = -dy
        sy = dx
        n = 7
        pts = []
        for j in range(n + 1):
            t = j / n
            out = L * t
            zz = z0 + size * (0.035 + 0.58 * (math.sin(math.pi * t) ** 0.8))
            pts.append((x + dx * out, y + dy * out, zz))
        for j in range(n):
            t0 = j / n
            t1 = (j + 1) / n
            w0 = max(0.004, size * 0.012 * (1.0 - t0 * 0.80))
            w1 = max(0.003, size * 0.012 * (1.0 - t1 * 0.80))
            p0 = pts[j]
            p1 = pts[j + 1]
            i0 = len(v)
            v.append((p0[0] + sx * w0, p0[1] + sy * w0, p0[2]))
            v.append((p0[0] - sx * w0, p0[1] - sy * w0, p0[2]))
            v.append((p1[0] + sx * w1, p1[1] + sy * w1, p1[2]))
            v.append((p1[0] - sx * w1, p1[1] - sy * w1, p1[2]))
            f.append((i0, i0 + 2, i0 + 3, i0 + 1))
        for j in range(1, n):
            t = j / n
            leaf_len = size * 0.23 * (math.sin(math.pi * t) ** 0.7)
            if leaf_len <= 0.002:
                continue
            px, py, pz = pts[j]
            for sgn in (-1.0, 1.0):
                tipx = px + sx * sgn * leaf_len + dx * 0.02 * size
                tipy = py + sy * sgn * leaf_len + dy * 0.02 * size
                tipz = pz - size * 0.035
                i0 = len(v)
                v.append((px + dx * 0.01 * size, py + dy * 0.01 * size, pz))
                v.append((px - dx * 0.01 * size, py - dy * 0.01 * size, pz))
                v.append((tipx, tipy, tipz))
                f.append((i0, i0 + 1, i0 + 2))


fern_v = []
fern_f = []
for _ in range(52):
    yy = random.uniform(-7.2, 20.5)
    side = random.choice((-1, 1))
    dd = stream_halfwidth(yy) + random.uniform(0.55, 3.20)
    xx = stream_center(yy) + side * dd
    if abs(xx) > 13.0:
        continue
    if terrain_height(xx, yy) < 0.04:
        continue
    size = random.uniform(0.30, 0.68)
    if yy < -2.0:
        size *= 1.15
    add_fern(fern_v, fern_f, xx, yy, size, n_fronds=random.randint(4, 6))

for info in giant_info.values():
    bx, by, _ = info["base"]
    for _ in range(2):
        ang = random.uniform(0.0, 6.283185)
        rad0 = random.uniform(0.75, 1.35)
        xx = bx + math.cos(ang) * rad0
        yy = by + math.sin(ang) * rad0
        if abs(xx - stream_center(yy)) - stream_halfwidth(yy) < 0.50:
            continue
        if terrain_height(xx, yy) < 0.04:
            continue
        add_fern(fern_v, fern_f, xx, yy, random.uniform(0.34, 0.60), n_fronds=random.randint(4, 6))

for (fx, fy, fs) in [(-3.8, -4.2, 0.52), (3.2, -3.7, 0.44), (-5.0, 1.6, 0.58), (4.8, 1.0, 0.52)]:
    if terrain_height(fx, fy) > 0.03:
        add_fern(fern_v, fern_f, fx, fy, fs, n_fronds=5)

create_mesh_object("Ferns", fern_v, fern_f, mat_fern)


# -----------------------------------------------------------------------------
# Grass and reeds
# -----------------------------------------------------------------------------
def add_grass_tuft(v, f, x, y, z, height, n_blades=7):
    for _ in range(n_blades):
        ang = random.uniform(0.0, 6.283185)
        h = height * random.uniform(0.60, 1.15)
        lean = random.uniform(0.05, 0.45) * h
        dx = math.cos(ang)
        dy = math.sin(ang)
        px = -dy
        py = dx
        w = 0.006 + 0.008 * random.random()
        i0 = len(v)
        v.append((x + px * w, y + py * w, z))
        v.append((x - px * w, y - py * w, z))
        v.append((x + dx * lean + px * w * 0.15, y + dy * lean + py * w * 0.15, z + h))
        f.append((i0, i0 + 1, i0 + 2))


grass_v = []
grass_f = []
for _ in range(130):
    yy = random.uniform(-7.5, 21.0)
    side = random.choice((-1, 1))
    dd = stream_halfwidth(yy) + random.uniform(0.14, 3.00)
    xx = stream_center(yy) + side * dd
    if abs(xx) > 13.2:
        continue
    zz = terrain_height(xx, yy)
    if zz < 0.012:
        continue
    if dd < stream_halfwidth(yy) + 0.55:
        hh = random.uniform(0.55, 1.00)
    else:
        hh = random.uniform(0.16, 0.46)
    add_grass_tuft(grass_v, grass_f, xx, yy, zz, hh, n_blades=random.randint(5, 9))

for _ in range(12):
    yy = random.uniform(-6.5, -2.0)
    side = random.choice((-1, 1))
    dd = stream_halfwidth(yy) + random.uniform(0.30, 1.80)
    xx = stream_center(yy) + side * dd
    zz = terrain_height(xx, yy)
    if zz > 0.02:
        add_grass_tuft(grass_v, grass_f, xx, yy, zz, random.uniform(0.35, 0.70), n_blades=7)

create_mesh_object("Grass_Reeds", grass_v, grass_f, mat_grass)


# -----------------------------------------------------------------------------
# Tiny luminous mushroom carpet
# -----------------------------------------------------------------------------
def add_tiny_mushroom(stem_v, stem_f, cap_v, cap_f, x, y, z, cap_r, lean_x, lean_y, phase):
    h = cap_r * random.uniform(1.7, 2.6)
    stem_r = max(0.006, cap_r * 0.16)
    sides = 6
    levels = ((0.0, 1.25), (0.5, 0.85), (1.0, 0.95))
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
    segs = 7
    cap_h = cap_r * 0.72
    cx = x + lean_x
    cy = y + lean_y
    rim_z = z + h
    cap_v.append((cx, cy, rim_z + cap_h))
    ring_ts = (0.34, 0.62, 0.84, 1.0)
    for t in ring_ts:
        rr = cap_r * t
        zz = rim_z + cap_h * (max(0.0, 1.0 - t * t) ** 0.62) - 0.08 * cap_h * (t ** 4)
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
    under = len(cap_v)
    cap_v.append((cx, cy, rim_z + 0.12 * cap_h))
    for s in range(segs):
        a = rim_base + s
        b = rim_base + (s + 1) % segs
        cap_f.append((b, a, under))


tiny_stem_v = []
tiny_stem_f = []
tiny_caps_v = {"cyan": [], "violet": [], "amber": []}
tiny_caps_f = {"cyan": [], "violet": [], "amber": []}

cluster_weights = {
    "cyan": [("cyan", 0.55), ("violet", 0.26), ("amber", 0.19)],
    "violet": [("violet", 0.55), ("cyan", 0.25), ("amber", 0.20)],
    "amber": [("amber", 0.52), ("cyan", 0.28), ("violet", 0.20)],
}
bank_weights = [("cyan", 0.42), ("violet", 0.34), ("amber", 0.24)]


def add_tiny_at(x, y, z, cap_r, kind):
    h = cap_r * random.uniform(1.7, 2.6)
    lx = cap_r * random.uniform(-0.35, 0.35)
    ly = cap_r * random.uniform(-0.35, 0.35)
    ph = random.uniform(0.0, 6.283185)
    add_tiny_mushroom(
        tiny_stem_v,
        tiny_stem_f,
        tiny_caps_v[kind],
        tiny_caps_f[kind],
        x,
        y,
        z,
        cap_r,
        lx,
        ly,
        ph,
    )


def tiny_radius(foreground=False):
    u = random.random()
    if foreground:
        if u < 0.65:
            return random.uniform(0.045, 0.100)
        if u < 0.94:
            return random.uniform(0.100, 0.160)
        return random.uniform(0.160, 0.220)
    if u < 0.74:
        return random.uniform(0.035, 0.090)
    if u < 0.95:
        return random.uniform(0.090, 0.150)
    return random.uniform(0.150, 0.230)


for nm, info in giant_info.items():
    bx, by, _ = info["base"]
    weights = cluster_weights[info["kind"]]
    count = 16 + random.randint(0, 4)
    min_r = 0.32 + 0.10 * info["cap_radius"]
    max_r = 0.85 + 0.28 * info["cap_radius"]
    for _ in range(count):
        ang = random.uniform(0.0, 6.283185)
        rad = random.uniform(min_r, max_r)
        xx = bx + math.cos(ang) * rad
        yy = by + math.sin(ang) * rad
        if abs(xx) > 13.5:
            continue
        if abs(xx - stream_center(yy)) - stream_halfwidth(yy) < 0.30:
            continue
        zz = terrain_height(xx, yy)
        if zz < 0.015:
            continue
        add_tiny_at(xx, yy, zz - 0.01, random.uniform(0.040, 0.130), weighted_choice(weights))

for _ in range(320):
    yy = random.uniform(-7.2, 20.5)
    side = random.choice((-1, 1))
    dd = stream_halfwidth(yy) + random.uniform(0.35, 3.20)
    xx = stream_center(yy) + side * dd
    if abs(xx) > 13.5:
        continue
    zz = terrain_height(xx, yy)
    if zz < 0.015:
        continue
    add_tiny_at(xx, yy, zz - 0.012, tiny_radius(False), weighted_choice(bank_weights))

for _ in range(60):
    yy = random.uniform(-6.5, -1.5)
    side = random.choice((-1, 1))
    dd = stream_halfwidth(yy) + random.uniform(0.35, 2.20)
    xx = stream_center(yy) + side * dd
    if abs(xx) > 13.5:
        continue
    zz = terrain_height(xx, yy)
    if zz < 0.015:
        continue
    add_tiny_at(xx, yy, zz - 0.012, tiny_radius(True), weighted_choice(bank_weights))

# Tiny mushrooms growing on rocks
for rec in rock_records:
    if rec["size"] <= 0.32:
        continue
    for _ in range(random.randint(1, 2)):
        ox = random.uniform(-0.35 * rec["sx"], 0.35 * rec["sx"])
        oy = random.uniform(-0.35 * rec["sy"], 0.35 * rec["sy"])
        zz = rec["z"] + rec["sz"] * 0.78 - 0.01
        add_tiny_at(
            rec["x"] + ox,
            rec["y"] + oy,
            zz,
            random.uniform(0.035, 0.075),
            weighted_choice([("cyan", 0.34), ("violet", 0.18), ("amber", 0.48)]),
        )

# Tiny mushrooms on the log
for _ in range(10):
    t = random.uniform(0.08, 0.92)
    px, py, pz = log_point(t, 0.78)
    add_tiny_at(
        px,
        py,
        pz,
        random.uniform(0.040, 0.090),
        weighted_choice([("amber", 0.55), ("cyan", 0.35), ("violet", 0.10)]),
    )

create_mesh_object("Tiny_Stems", tiny_stem_v, tiny_stem_f, mat_tiny_stem)
for kind in ("cyan", "violet", "amber"):
    create_mesh_object(
        "Tiny_Caps_" + kind,
        tiny_caps_v[kind],
        tiny_caps_f[kind],
        mat_tiny_caps[kind],
    )


# -----------------------------------------------------------------------------
# Ground glow dots
# -----------------------------------------------------------------------------
dot_tv, dot_tf = sphere_geometry(1.0, 6, 4)
dot_v = {"cyan": [], "violet": [], "amber": []}
dot_f = {"cyan": [], "violet": [], "amber": []}

for _ in range(170):
    yy = random.uniform(-7.2, 20.0)
    side = random.choice((-1, 1))
    dd = stream_halfwidth(yy) + random.uniform(0.35, 3.00)
    xx = stream_center(yy) + side * dd
    if abs(xx) > 13.2:
        continue
    zz = terrain_height(xx, yy)
    if zz < 0.012:
        continue
    kind = weighted_choice([("cyan", 0.50), ("violet", 0.20), ("amber", 0.30)])
    r = random.uniform(0.006, 0.016)
    append_scaled_geo(
        dot_v[kind], dot_f[kind], dot_tv, dot_tf, xx, yy, zz + 0.012, r, r, r * 0.55
    )

for _ in range(30):
    t = random.uniform(0.08, 0.92)
    px, py, pz = log_point(t, 0.68)
    kind = weighted_choice([("amber", 0.55), ("cyan", 0.35), ("violet", 0.10)])
    r = random.uniform(0.006, 0.012)
    append_scaled_geo(
        dot_v[kind], dot_f[kind], dot_tv, dot_tf, px, py, pz + 0.006, r, r, r * 0.55
    )

for kind in ("cyan", "violet", "amber"):
    create_mesh_object(
        "Ground_Glow_" + kind,
        dot_v[kind],
        dot_f[kind],
        mat_ground_glow[kind],
    )


# -----------------------------------------------------------------------------
# Fireflies and drifting spores
# -----------------------------------------------------------------------------
def adjust_air_z(x, y, z, margin=0.20):
    th = terrain_height(x, y)
    if z < th + margin:
        z = th + random.uniform(0.25, 0.85)
    return z


ff_positions = []

for _ in range(26):
    yy = random.uniform(-6.8, 4.5)
    xx = stream_center(yy) + random.uniform(-3.2, 3.2)
    zz = adjust_air_z(xx, yy, random.uniform(0.35, 2.60))
    ff_positions.append((xx, yy, zz))
for _ in range(20):
    yy = random.uniform(5.0, 18.0)
    xx = stream_center(yy) + random.uniform(-4.2, 4.2)
    zz = adjust_air_z(xx, yy, random.uniform(0.60, 4.30))
    ff_positions.append((xx, yy, zz))
for nm in ("Giant_A", "Giant_B", "Giant_F", "Giant_G", "Giant_H"):
    info = giant_info[nm]
    cc = info["cap_center"]
    ch = info["cap_height"]
    for _ in range(5):
        ang = random.uniform(0.0, 6.283185)
        rad = random.uniform(0.65, 1.85)
        xx = cc[0] + math.cos(ang) * rad
        yy = cc[1] + math.sin(ang) * rad
        zz = cc[2] + random.uniform(-0.25 * ch, 0.90 * ch)
        ff_positions.append((xx, yy, zz))

ff_tv, ff_tf = sphere_geometry(1.0, 6, 4)
ff_v = {"amber": [], "cyan": []}
ff_f = {"amber": [], "cyan": []}
for (fx, fy, fz) in ff_positions:
    kind = "amber" if random.random() < 0.62 else "cyan"
    r = random.uniform(0.012, 0.022)
    append_scaled_geo(ff_v[kind], ff_f[kind], ff_tv, ff_tf, fx, fy, fz, r)

ff_obj_a = create_mesh_object("Fireflies_Amber", ff_v["amber"], ff_f["amber"], mat_ff_amber)
ff_obj_c = create_mesh_object("Fireflies_Cyan", ff_v["cyan"], ff_f["cyan"], mat_ff_cyan)
for obj in (ff_obj_a, ff_obj_c):
    try:
        obj.visible_shadow = False
    except Exception:
        pass

spore_tv, spore_tf = sphere_geometry(1.0, 6, 4)
spore_v = {"cyan": [], "violet": [], "amber": []}
spore_f = {"cyan": [], "violet": [], "amber": []}
for _ in range(160):
    yy = random.uniform(-6.0, 22.0)
    xx = stream_center(yy) + random.uniform(-4.5, 4.5)
    zz = 0.15 + 4.50 * (random.random() ** 1.4)
    zz = adjust_air_z(xx, yy, zz, 0.08)
    kind = weighted_choice([("cyan", 0.52), ("violet", 0.20), ("amber", 0.28)])
    r = random.uniform(0.004, 0.010)
    append_scaled_geo(spore_v[kind], spore_f[kind], spore_tv, spore_tf, xx, yy, zz, r)

for kind, mat in (
    ("cyan", mat_spore_cyan),
    ("violet", mat_spore_violet),
    ("amber", mat_spore_amber),
):
    obj = create_mesh_object("Spores_" + kind, spore_v[kind], spore_f[kind], mat)
    try:
        obj.visible_shadow = False
    except Exception:
        pass


# -----------------------------------------------------------------------------
# Volumetric fog and mist
# -----------------------------------------------------------------------------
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


mat_vol_ground = make_volume_material(
    "Mat_Vol_GroundMist", (0.36, 0.52, 0.82), 0.010, 0.45, 2.4
)
mat_vol_far = make_volume_material(
    "Mat_Vol_FarFog", (0.29, 0.41, 0.72), 0.016, 0.55, 1.7
)
create_volume_box("Vol_GroundMist", (0.0, 2.0, 0.52), (20.0, 10.0, 0.60), mat_vol_ground)
create_volume_box("Vol_FarFog", (0.0, 22.0, 4.0), (24.0, 12.0, 4.5), mat_vol_far)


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
        ld.shadow_soft_size = 1.2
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


add_sun_light(
    "Moon_Sun", (-8.0, -4.0, 12.0), (0.0, 4.0, 0.0), 0.20, (0.32, 0.46, 0.90), 0.08
)
add_area_light(
    "Moon_Key", (-6.5, -4.5, 10.5), (0.0, 3.0, 2.2), 760.0, (0.36, 0.55, 1.00), 9.0
)
add_area_light(
    "Fill_Teal", (6.5, -2.0, 4.0), (0.0, 2.5, 1.2), 230.0, (0.14, 0.55, 0.78), 6.0
)
add_area_light(
    "Rim_Violet", (3.5, 14.0, 8.5), (0.0, 4.5, 3.0), 980.0, (0.52, 0.26, 1.00), 7.0
)
add_spot_light(
    "Moonbeam_Spot", (-6.0, 7.0, 14.0), (0.2, 4.0, 0.0), 1500.0, (0.38, 0.60, 1.00), 27.0, 0.65
)

cap_glow_specs = {
    "Giant_A": (30.0, (0.05, 0.62, 0.95)),
    "Giant_B": (38.0, (0.52, 0.20, 1.00)),
    "Giant_C": (16.0, (0.05, 0.62, 0.95)),
    "Giant_D": (24.0, (0.52, 0.20, 1.00)),
    "Giant_E": (18.0, (0.05, 0.62, 0.95)),
    "Giant_F": (20.0, (0.52, 0.20, 1.00)),
    "Giant_G": (72.0, (1.00, 0.36, 0.06)),
    "Giant_H": (20.0, (0.05, 0.62, 0.95)),
    "Giant_I": (12.0, (0.52, 0.20, 1.00)),
}
for nm, (en, col) in cap_glow_specs.items():
    info = giant_info[nm]
    cc = info["cap_center"]
    ch = info["cap_height"]
    add_point_light(
        "CapGlow_" + nm,
        (cc[0], cc[1], cc[2] - 0.25 * ch),
        en,
        col,
        0.7,
        False,
    )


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
        (0.08, (0.018, 0.025, 0.060)),
        (0.45, (0.008, 0.014, 0.040)),
        (0.88, (0.002, 0.003, 0.012)),
    ],
    wsep.outputs["Z"],
)
wnt.links.new(wramp.outputs["Color"], bg.inputs["Color"])
bg.inputs["Strength"].default_value = 0.45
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
cam_data.dof.focus_distance = 13.0
cam_data.dof.aperture_fstop = 3.2
hero_cam = bpy.data.objects.new("HeroCam", cam_data)
scene.collection.objects.link(hero_cam)
cam_loc = (0.85, -9.80, 0.95)
cam_target = (-0.15, 3.50, 3.15)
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
    ("volumetric_end", 70.0),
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
for look_name in ("AgX - Medium High Contrast", "Medium High Contrast", "AgX - Punchy"):
    try:
        scene.view_settings.look = look_name
        break
    except Exception:
        pass
try:
    scene.view_settings.exposure = 0.15
except Exception:
    pass
try:
    scene.view_settings.gamma = 1.0
except Exception:
    pass


# -----------------------------------------------------------------------------
# Compositor bloom
# -----------------------------------------------------------------------------
def configure_glare(glare):
    for gt in ("BLOOM", "FOG_GLOW"):
        try:
            glare.glare_type = gt
            break
        except Exception:
            pass
    for attr, val in (("quality", "HIGH"), ("threshold", 0.90), ("size", 6), ("mix", 0.0)):
        try:
            setattr(glare, attr, val)
        except Exception:
            pass
    for nm, val in (
        ("Threshold", 0.90),
        ("Highlights Threshold", 0.90),
        ("Strength", 0.28),
        ("Saturation", 1.0),
        ("Size", 0.55),
    ):
        try:
            glare.inputs[nm].default_value = val
        except Exception:
            pass


def setup_bloom():
    # Blender 5.x compositor node group API
    if hasattr(scene, "compositing_node_group"):
        try:
            ng = bpy.data.node_groups.new("Hero_Compositor", "CompositorNodeTree")
            try:
                ng.interface.new_socket(
                    name="Image", in_out="OUTPUT", socket_type="NodeSocketColor"
                )
            except Exception:
                pass
            rl = ng.nodes.new("CompositorNodeRLayers")
            glare = ng.nodes.new("CompositorNodeGlare")
            outn = ng.nodes.new("NodeGroupOutput")
            ng.links.new(rl.outputs["Image"], glare.inputs["Image"])
            if len(outn.inputs) == 0:
                raise Exception("no group output socket")
            ng.links.new(glare.outputs["Image"], outn.inputs[0])
            configure_glare(glare)
            scene.compositing_node_group = ng
            try:
                scene.render.use_compositing = True
            except Exception:
                pass
            return
        except Exception:
            pass

    # Legacy compositor fallback
    try:
        scene.use_nodes = True
        tree = scene.node_tree
        if tree is not None:
            tree.nodes.clear()
            rl = tree.nodes.new("CompositorNodeRLayers")
            comp = tree.nodes.new("CompositorNodeComposite")
            glare = tree.nodes.new("CompositorNodeGlare")
            configure_glare(glare)
            tree.links.new(rl.outputs["Image"], glare.inputs["Image"])
            tree.links.new(glare.outputs["Image"], comp.inputs["Image"])
            try:
                scene.render.use_compositing = True
            except Exception:
                pass
    except Exception:
        pass


setup_bloom()
