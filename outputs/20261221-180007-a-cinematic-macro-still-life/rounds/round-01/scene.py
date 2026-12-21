import bpy
import bmesh
import math
import random
from mathutils import Vector

random.seed(7)

bpy.ops.wm.read_factory_settings(use_empty=True)

scene = bpy.context.scene


# =====================================================================
#  LOW LEVEL HELPERS
# =====================================================================
def make_obj(name, verts, faces, mat=None, smooth=False, loc=(0.0, 0.0, 0.0),
             rot=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0), recalc=True, parent=None):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    me.validate(verbose=False)
    me.update(calc_edges=True)
    ob = bpy.data.objects.new(name, me)
    ob.location = loc
    ob.rotation_euler = rot
    ob.scale = scale
    scene.collection.objects.link(ob)
    if mat is not None:
        me.materials.append(mat)
    if recalc:
        bm = bmesh.new()
        bm.from_mesh(me)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(me)
        bm.free()
        me.update()
    if smooth:
        for p in me.polygons:
            p.use_smooth = True
    if parent is not None:
        ob.parent = parent
    return ob


def make_empty(name, loc=(0.0, 0.0, 0.0), rot=(0.0, 0.0, 0.0)):
    e = bpy.data.objects.new(name, None)
    e.empty_display_size = 0.04
    e.location = loc
    e.rotation_euler = rot
    scene.collection.objects.link(e)
    return e


def add_bevel(ob, width=0.001, segments=2, angle_deg=40.0):
    m = ob.modifiers.new("Bevel", "BEVEL")
    m.width = width
    m.segments = segments
    m.limit_method = 'ANGLE'
    m.angle_limit = math.radians(angle_deg)
    return m


def add_solidify(ob, thickness=0.004):
    m = ob.modifiers.new("Solidify", "SOLIDIFY")
    m.thickness = thickness
    m.offset = 0.0
    m.use_rim = True
    return m


# =====================================================================
#  GEOMETRY GENERATORS
# =====================================================================
def box_data(sx, sy, sz, center=(0.0, 0.0, 0.0)):
    x, y, z = sx * 0.5, sy * 0.5, sz * 0.5
    cx, cy, cz = center
    verts = [
        (cx - x, cy - y, cz - z), (cx + x, cy - y, cz - z),
        (cx + x, cy + y, cz - z), (cx - x, cy + y, cz - z),
        (cx - x, cy - y, cz + z), (cx + x, cy - y, cz + z),
        (cx + x, cy + y, cz + z), (cx - x, cy + y, cz + z),
    ]
    faces = [
        (0, 1, 2, 3), (4, 7, 6, 5),
        (0, 4, 5, 1), (1, 5, 6, 2),
        (2, 6, 7, 3), (3, 7, 4, 0),
    ]
    return verts, faces


def cyl_data(radius, depth, segments=32, r_top=None):
    if r_top is None:
        r_top = radius
    h = depth * 0.5
    verts = []
    for s in range(segments):
        a = 2.0 * math.pi * s / segments
        verts.append((radius * math.cos(a), radius * math.sin(a), -h))
    for s in range(segments):
        a = 2.0 * math.pi * s / segments
        verts.append((r_top * math.cos(a), r_top * math.sin(a), h))
    faces = []
    for s in range(segments):
        t = (s + 1) % segments
        faces.append((s, t, segments + t, segments + s))
    faces.append(tuple(range(segments - 1, -1, -1)))
    faces.append(tuple(range(segments, 2 * segments)))
    return verts, faces


def sphere_data(radius, u=24, v=12):
    verts = []
    faces = []
    rings = []
    for j in range(1, v):
        phi = math.pi * j / v
        z = radius * math.cos(phi)
        r = radius * math.sin(phi)
        ring = []
        for i in range(u):
            th = 2.0 * math.pi * i / u
            verts.append((r * math.cos(th), r * math.sin(th), z))
            ring.append(len(verts) - 1)
        rings.append(ring)
    top = len(verts)
    verts.append((0.0, 0.0, radius))
    bot = len(verts)
    verts.append((0.0, 0.0, -radius))
    for i in range(u):
        i2 = (i + 1) % u
        faces.append((top, rings[0][i], rings[0][i2]))
    for j in range(len(rings) - 1):
        for i in range(u):
            i2 = (i + 1) % u
            faces.append((rings[j][i], rings[j + 1][i], rings[j + 1][i2], rings[j][i2]))
    for i in range(u):
        i2 = (i + 1) % u
        faces.append((bot, rings[-1][i2], rings[-1][i]))
    return verts, faces


def torus_data(R, r, mseg=48, nseg=12):
    verts = []
    faces = []
    for i in range(mseg):
        a = 2.0 * math.pi * i / mseg
        ca, sa = math.cos(a), math.sin(a)
        for j in range(nseg):
            b = 2.0 * math.pi * j / nseg
            rr = R + r * math.cos(b)
            verts.append((rr * ca, rr * sa, r * math.sin(b)))
    for i in range(mseg):
        i2 = (i + 1) % mseg
        for j in range(nseg):
            j2 = (j + 1) % nseg
            faces.append((i * nseg + j, i2 * nseg + j, i2 * nseg + j2, i * nseg + j2))
    return verts, faces


def lathe_data(profile, segments=32):
    verts = []
    rings = []
    for (r, z) in profile:
        if r <= 1e-7:
            verts.append((0.0, 0.0, z))
            rings.append(([len(verts) - 1], True))
        else:
            ring = []
            for s in range(segments):
                a = 2.0 * math.pi * s / segments
                verts.append((r * math.cos(a), r * math.sin(a), z))
                ring.append(len(verts) - 1)
            rings.append((ring, False))
    faces = []
    for i in range(len(rings) - 1):
        r0, p0 = rings[i]
        r1, p1 = rings[i + 1]
        if p0 and p1:
            continue
        if p0:
            for s in range(segments):
                faces.append((r0[0], r1[s], r1[(s + 1) % segments]))
        elif p1:
            for s in range(segments):
                faces.append((r0[s], r0[(s + 1) % segments], r1[0]))
        else:
            for s in range(segments):
                s2 = (s + 1) % segments
                faces.append((r0[s], r0[s2], r1[s2], r1[s]))
    return verts, faces


def gear_data(teeth, r_outer, r_root, r_inner, thickness):
    step = 2.0 * math.pi / teeth
    pts = []
    for i in range(teeth):
        a = i * step
        pts.append((r_root, a - 0.30 * step))
        pts.append((r_outer, a - 0.16 * step))
        pts.append((r_outer, a + 0.16 * step))
        pts.append((r_root, a + 0.31 * step))
    n = len(pts)
    h = thickness * 0.5
    verts = []
    for (r, a) in pts:
        verts.append((r * math.cos(a), r * math.sin(a), h))
    for (r, a) in pts:
        verts.append((r * math.cos(a), r * math.sin(a), -h))
    for (r, a) in pts:
        verts.append((r_inner * math.cos(a), r_inner * math.sin(a), h))
    for (r, a) in pts:
        verts.append((r_inner * math.cos(a), r_inner * math.sin(a), -h))
    TO, BO, TI, BI = 0, n, 2 * n, 3 * n
    faces = []
    for i in range(n):
        j = (i + 1) % n
        faces.append((TO + i, TO + j, TI + j, TI + i))
        faces.append((BO + j, BO + i, BI + i, BI + j))
        faces.append((BO + i, BO + j, TO + j, TO + i))
        faces.append((BI + i, BI + j, TI + j, TI + i))
    return verts, faces


def merge_data(a, b, offset=(0.0, 0.0, 0.0), rot_z=0.0, scale=(1.0, 1.0, 1.0)):
    va, fa = a
    vb, fb = b
    base = len(va)
    c = math.cos(rot_z)
    s = math.sin(rot_z)
    ox, oy, oz = offset
    sx, sy, sz = scale
    nv = list(va)
    for (x, y, z) in vb:
        x *= sx
        y *= sy
        z *= sz
        xr = x * c - y * s
        yr = x * s + y * c
        nv.append((xr + ox, yr + oy, z + oz))
    nf = list(fa)
    for f in fb:
        nf.append(tuple(i + base for i in f))
    return nv, nf


# =====================================================================
#  MATERIAL HELPERS
# =====================================================================
def new_mat(name):
    mat = bpy.data.materials.new(name)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    bsdf = None
    out = None
    for n in nt.nodes:
        if n.type == 'BSDF_PRINCIPLED':
            bsdf = n
        elif n.type == 'OUTPUT_MATERIAL':
            out = n
    if bsdf is None:
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    if out is None:
        out = nt.nodes.new("ShaderNodeOutputMaterial")
    if len(bsdf.outputs[0].links) == 0:
        nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
    return mat, nt, bsdf, out


def no_light_sampling(mat):
    try:
        mat.cycles.emission_sampling = 'NONE'
    except Exception:
        pass


def make_metal(name, col_a, col_b, rough_lo=0.12, rough_hi=0.38, grain_scale=20.0,
                bump_strength=0.10, bump_dist=0.0006, metallic=1.0):
    mat, nt, bsdf, out = new_mat(name)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])

    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = grain_scale
    noise.inputs["Detail"].default_value = 8.0
    noise.inputs["Roughness"].default_value = 0.62
    noise.inputs["Distortion"].default_value = 0.35
    nt.links.new(mp.outputs["Vector"], noise.inputs["Vector"])

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.36
    ramp.color_ramp.elements[0].color = (col_a[0], col_a[1], col_a[2], 1.0)
    ramp.color_ramp.elements[1].position = 0.66
    ramp.color_ramp.elements[1].color = (col_b[0], col_b[1], col_b[2], 1.0)
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    noise2 = nt.nodes.new("ShaderNodeTexNoise")
    noise2.inputs["Scale"].default_value = grain_scale * 3.2
    noise2.inputs["Detail"].default_value = 6.0
    noise2.inputs["Roughness"].default_value = 0.55
    nt.links.new(mp.outputs["Vector"], noise2.inputs["Vector"])

    ramp2 = nt.nodes.new("ShaderNodeValToRGB")
    ramp2.color_ramp.elements[0].position = 0.32
    ramp2.color_ramp.elements[0].color = (rough_lo, rough_lo, rough_lo, 1.0)
    ramp2.color_ramp.elements[1].position = 0.70
    ramp2.color_ramp.elements[1].color = (rough_hi, rough_hi, rough_hi, 1.0)
    nt.links.new(noise2.outputs["Fac"], ramp2.inputs["Fac"])
    nt.links.new(ramp2.outputs["Color"], bsdf.inputs["Roughness"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = bump_strength
    bump.inputs["Distance"].default_value = bump_dist
    nt.links.new(noise2.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    bsdf.inputs["Metallic"].default_value = metallic
    return mat


def make_wood(name, c_dark, c_mid, c_light, stretch=(1.0, 22.0, 1.0),
               grain_scale=3.0, rough=0.27, coat=0.35):
    mat, nt, bsdf, out = new_mat(name)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    mp.inputs["Scale"].default_value = stretch
    nt.links.new(tc.outputs["Object"], mp.inputs["Vector"])

    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = grain_scale
    noise.inputs["Detail"].default_value = 10.0
    noise.inputs["Roughness"].default_value = 0.68
    noise.inputs["Distortion"].default_value = 1.4
    nt.links.new(mp.outputs["Vector"], noise.inputs["Vector"])

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.30
    ramp.color_ramp.elements[0].color = (c_dark[0], c_dark[1], c_dark[2], 1.0)
    ramp.color_ramp.elements[1].position = 0.74
    ramp.color_ramp.elements[1].color = (c_light[0], c_light[1], c_light[2], 1.0)
    mid = ramp.color_ramp.elements.new(0.52)
    mid.color = (c_mid[0], c_mid[1], c_mid[2], 1.0)
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    noise2 = nt.nodes.new("ShaderNodeTexNoise")
    noise2.inputs["Scale"].default_value = grain_scale * 8.0
    noise2.inputs["Detail"].default_value = 6.0
    nt.links.new(mp.outputs["Vector"], noise2.inputs["Vector"])

    ramp2 = nt.nodes.new("ShaderNodeValToRGB")
    ramp2.color_ramp.elements[0].position = 0.30
    ramp2.color_ramp.elements[0].color = (rough - 0.06, rough - 0.06, rough - 0.06, 1.0)
    ramp2.color_ramp.elements[1].position = 0.72
    ramp2.color_ramp.elements[1].color = (rough + 0.14, rough + 0.14, rough + 0.14, 1.0)
    nt.links.new(noise2.outputs["Fac"], ramp2.inputs["Fac"])
    nt.links.new(ramp2.outputs["Color"], bsdf.inputs["Roughness"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.14
    bump.inputs["Distance"].default_value = 0.0012
    nt.links.new(noise2.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    bsdf.inputs["Metallic"].default_value = 0.0
    bsdf.inputs["Coat Weight"].default_value = coat
    bsdf.inputs["Coat Roughness"].default_value = 0.07
    return mat


def make_leather(name, c_dark, c_light, rough=0.48, grain=220.0, coat=0.18):
    mat, nt, bsdf, out = new_mat(name)
    tc = nt.nodes.new("ShaderNodeTexCoord")

    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 32.0
    noise.inputs["Detail"].default_value = 6.0
    noise.inputs["Roughness"].default_value = 0.6
    nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.34
    ramp.color_ramp.elements[0].color = (c_dark[0], c_dark[1], c_dark[2], 1.0)
    ramp.color_ramp.elements[1].position = 0.72
    ramp.color_ramp.elements[1].color = (c_light[0], c_light[1], c_light[2], 1.0)
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.inputs["Scale"].default_value = grain
    nt.links.new(tc.outputs["Object"], vor.inputs["Vector"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.35
    bump.inputs["Distance"].default_value = 0.0006
    nt.links.new(vor.outputs["Distance"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = 0.0
    bsdf.inputs["Coat Weight"].default_value = coat
    bsdf.inputs["Coat Roughness"].default_value = 0.28
    return mat


def make_simple(name, color, metallic=0.0, roughness=0.4, coat=0.0,
                 emission_color=None, emission_strength=0.0, ior=1.45):
    mat, nt, bsdf, out = new_mat(name)
    bsdf.inputs["Base Color"].default_value = (color[0], color[1], color[2], 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["IOR"].default_value = ior
    if coat > 0.0:
        bsdf.inputs["Coat Weight"].default_value = coat
        bsdf.inputs["Coat Roughness"].default_value = 0.06
    if emission_color is not None:
        bsdf.inputs["Emission Color"].default_value = (emission_color[0], emission_color[1], emission_color[2], 1.0)
        bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


def make_glass(name, tint=(0.93, 0.90, 0.80), rough=0.012, ior=1.46):
    mat, nt, bsdf, out = new_mat(name)
    bsdf.inputs["Base Color"].default_value = (tint[0], tint[1], tint[2], 1.0)
    bsdf.inputs["Metallic"].default_value = 0.0
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["IOR"].default_value = ior
    bsdf.inputs["Transmission Weight"].default_value = 1.0
    return mat


def make_wax(name):
    mat, nt, bsdf, out = new_mat(name)
    bsdf.inputs["Base Color"].default_value = (0.95, 0.86, 0.68, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.32
    bsdf.inputs["Subsurface Weight"].default_value = 0.6
    bsdf.inputs["Subsurface Radius"].default_value = (0.030, 0.015, 0.008)
    bsdf.inputs["Subsurface Scale"].default_value = 0.05

    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.62
    ramp.color_ramp.elements[0].color = (0.0, 0.0, 0.0, 1.0)
    ramp.color_ramp.elements[1].position = 1.0
    ramp.color_ramp.elements[1].color = (2.4, 2.4, 2.4, 1.0)
    nt.links.new(sep.outputs["Z"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Emission Strength"])
    bsdf.inputs["Emission Color"].default_value = (1.0, 0.42, 0.12, 1.0)
    return mat


def make_flame(name, c_base, c_tip, strength=22.0):
    mat, nt, bsdf, out = new_mat(name)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    nt.links.new(tc.outputs["Generated"], sep.inputs["Vector"])

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.05
    ramp.color_ramp.elements[0].color = (c_base[0], c_base[1], c_base[2], 1.0)
    ramp.color_ramp.elements[1].position = 0.88
    ramp.color_ramp.elements[1].color = (c_tip[0], c_tip[1], c_tip[2], 1.0)
    nt.links.new(sep.outputs["Z"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Emission Color"])

    bsdf.inputs["Base Color"].default_value = (0.0, 0.0, 0.0, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.5
    bsdf.inputs["Emission Strength"].default_value = strength
    return mat


def make_sky(name):
    mat, nt, bsdf, out = new_mat(name)
    bsdf.inputs["Base Color"].default_value = (0.0, 0.0, 0.0, 1.0)
    bsdf.inputs["Roughness"].default_value = 1.0
    bsdf.inputs["Metallic"].default_value = 0.0

    tc = nt.nodes.new("ShaderNodeTexCoord")
    vor = nt.nodes.new("ShaderNodeTexVoronoi")
    vor.inputs["Scale"].default_value = 3.2
    nt.links.new(tc.outputs["Object"], vor.inputs["Vector"])

    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].position = 0.0
    ramp.color_ramp.elements[0].color = (0.85, 0.92, 1.0, 1.0)
    ramp.color_ramp.elements[1].position = 0.035
    ramp.color_ramp.elements[1].color = (0.004, 0.010, 0.035, 1.0)
    nt.links.new(vor.outputs["Distance"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Emission Color"])
    bsdf.inputs["Emission Strength"].default_value = 1.0
    no_light_sampling(mat)
    return mat


def make_plaster(name):
    mat, nt, bsdf, out = new_mat(name)
    bsdf.inputs["Base Color"].default_value = (0.028, 0.031, 0.030, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.92
    bsdf.inputs["Metallic"].default_value = 0.0

    tc = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 45.0
    noise.inputs["Detail"].default_value = 8.0
    noise.inputs["Roughness"].default_value = 0.7
    nt.links.new(tc.outputs["Object"], noise.inputs["Vector"])

    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.3
    bump.inputs["Distance"].default_value = 0.003
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
    return mat


# =====================================================================
#  MATERIAL PALETTE
# =====================================================================
mat_brass = make_metal("Brass", (0.36, 0.23, 0.07), (0.86, 0.64, 0.25),
                        rough_lo=0.10, rough_hi=0.34, grain_scale=20.0,
                        bump_strength=0.08, bump_dist=0.0006)
mat_brass_dark = make_metal("BrassDark", (0.16, 0.12, 0.05), (0.50, 0.36, 0.13),
                             rough_lo=0.28, rough_hi=0.55, grain_scale=16.0,
                             bump_strength=0.16, bump_dist=0.0008)
mat_gold = make_metal("Gold", (0.55, 0.36, 0.08), (1.00, 0.80, 0.34),
                       rough_lo=0.06, rough_hi=0.20, grain_scale=26.0,
                       bump_strength=0.05, bump_dist=0.0004)
mat_gold_soft = make_metal("GoldSoft", (0.55, 0.46, 0.22), (0.96, 0.87, 0.58),
                            rough_lo=0.10, rough_hi=0.26, grain_scale=24.0,
                            bump_strength=0.06, bump_dist=0.0004)
mat_gold_glow = make_simple("GoldGlow", (1.0, 0.80, 0.36), metallic=1.0, roughness=0.12,
                             emission_color=(1.0, 0.60, 0.20), emission_strength=1.6)
mat_steel = make_metal("Steel", (0.30, 0.31, 0.33), (0.72, 0.74, 0.78),
                        rough_lo=0.12, rough_hi=0.30, grain_scale=30.0,
                        bump_strength=0.06, bump_dist=0.0004)
mat_copper = make_metal("Copper", (0.32, 0.11, 0.04), (0.85, 0.38, 0.20),
                         rough_lo=0.14, rough_hi=0.36, grain_scale=22.0,
                         bump_strength=0.08, bump_dist=0.0005)
mat_red = make_metal("MarsRed", (0.22, 0.05, 0.02), (0.62, 0.19, 0.09),
                      rough_lo=0.20, rough_hi=0.45, grain_scale=22.0,
                      bump_strength=0.12, bump_dist=0.0006)
mat_enamel = make_simple("LapisEnamel", (0.045, 0.135, 0.34), metallic=0.15,
                          roughness=0.12, coat=0.8)

mat_wood_desk = make_wood("MahoganyDesk", (0.035, 0.010, 0.005), (0.110, 0.035, 0.015),
                           (0.200, 0.070, 0.028), stretch=(1.0, 24.0, 1.0),
                           grain_scale=3.2, rough=0.26, coat=0.40)
mat_wood_dark = make_wood("DarkWalnut", (0.020, 0.008, 0.004), (0.060, 0.022, 0.010),
                           (0.110, 0.042, 0.018), stretch=(1.0, 1.0, 1.0),
                           grain_scale=14.0, rough=0.34, coat=0.25)
mat_wood_frame = make_wood("WindowWood", (0.014, 0.006, 0.003), (0.040, 0.016, 0.008),
                            (0.075, 0.030, 0.013), stretch=(1.0, 3.0, 1.0),
                            grain_scale=10.0, rough=0.42, coat=0.15)

mat_leather = make_leather("LeatherOxblood", (0.030, 0.008, 0.006), (0.115, 0.030, 0.020),
                            rough=0.46, grain=220.0, coat=0.22)
mat_leather_dark = make_leather("LeatherDark", (0.020, 0.007, 0.005), (0.070, 0.022, 0.014),
                                 rough=0.52, grain=200.0, coat=0.15)
mat_leather_red = make_leather("LeatherRibbon", (0.10, 0.015, 0.015), (0.30, 0.045, 0.040),
                                rough=0.55, grain=260.0, coat=0.10)

mat_paper = make_simple("AgedPaper", (0.80, 0.73, 0.58), metallic=0.0, roughness=0.86)
mat_ink = make_simple("Ink", (0.020, 0.014, 0.012), metallic=0.0, roughness=0.55)
mat_wick = make_simple("Wick", (0.020, 0.018, 0.016), metallic=0.0, roughness=0.85)
mat_plaster = make_plaster("PlasterWall")

mat_glass_dome = make_glass("GlassDome", tint=(0.93, 0.90, 0.80), rough=0.012, ior=1.46)
mat_glass_lens = make_glass("GlassLens", tint=(0.96, 0.97, 0.95), rough=0.005, ior=1.52)
mat_ink_glass = make_simple("InkwellGlass", (0.015, 0.015, 0.025), metallic=0.0,
                             roughness=0.08, coat=1.0)

mat_wax = make_wax("CandleWax")
mat_flame = make_flame("Flame", (1.0, 0.92, 0.72), (1.0, 0.35, 0.06), strength=24.0)
mat_flame_core = make_flame("FlameCore", (1.0, 0.98, 0.90), (1.0, 0.75, 0.35), strength=60.0)

mat_moon = make_simple("Moon", (0.82, 0.88, 0.98), metallic=0.0, roughness=0.9,
                        emission_color=(0.85, 0.90, 1.0), emission_strength=6.0)
no_light_sampling(mat_moon)
mat_sky = make_sky("NightSky")

mat_dust_warm = make_simple("DustWarm", (1.0, 0.85, 0.65), metallic=0.0, roughness=0.6,
                             emission_color=(1.0, 0.62, 0.28), emission_strength=3.5)
no_light_sampling(mat_dust_warm)
mat_dust_cool = make_simple("DustCool", (0.80, 0.88, 1.0), metallic=0.0, roughness=0.6,
                             emission_color=(0.65, 0.80, 1.0), emission_strength=3.0)
no_light_sampling(mat_dust_cool)


# =====================================================================
#  ROOM / WINDOW / SKY
# =====================================================================
def build_room():
    yc = 1.66
    t = 0.12
    # wall panels framing the tall window opening (x 0.06..0.94, z 0.04..1.80)
    panels = [
        (2.66, 3.10, -1.27, 1.25),
        (1.66, 3.10, 1.77, 1.25),
        (0.88, 0.34, 0.50, -0.13),
        (0.88, 1.00, 0.50, 2.30),
    ]
    for i, (w, h, cx, cz) in enumerate(panels):
        v, f = box_data(w, t, h, center=(cx, yc, cz))
        make_obj("Wall_%d" % i, v, f, mat=mat_plaster)

    # window casing
    v, f = box_data(0.055, 0.10, 1.84, center=(0.032, 1.57, 0.92))
    make_obj("Win_JambL", v, f, mat=mat_wood_frame)
    v, f = box_data(0.055, 0.10, 1.84, center=(0.968, 1.57, 0.92))
    make_obj("Win_JambR", v, f, mat=mat_wood_frame)
    v, f = box_data(1.05, 0.14, 0.055, center=(0.50, 1.55, 0.02))
    make_obj("Win_Sill", v, f, mat=mat_wood_frame)
    v, f = box_data(1.05, 0.10, 0.055, center=(0.50, 1.57, 1.82))
    make_obj("Win_Head", v, f, mat=mat_wood_frame)

    # mullions
    for x in (0.353, 0.647):
        v, f = box_data(0.024, 0.04, 1.76, center=(x, 1.64, 0.92))
        make_obj("Win_MV", v, f, mat=mat_wood_frame)
    for z in (0.48, 0.92, 1.36):
        v, f = box_data(0.88, 0.04, 0.024, center=(0.50, 1.64, z))
        make_obj("Win_MH", v, f, mat=mat_wood_frame)

    # night sky plane with procedural stars
    v = [(-5.0, 0.0, -4.0), (5.0, 0.0, -4.0), (5.0, 0.0, 4.0), (-5.0, 0.0, 4.0)]
    f = [(0, 1, 2, 3)]
    make_obj("NightSky", v, f, mat=mat_sky, loc=(0.30, 3.40, 1.00), recalc=False)

    # moon
    v, f = sphere_data(0.11, 32, 16)
    make_obj("Moon", v, f, mat=mat_moon, smooth=True, loc=(0.62, 2.80, 0.30))


# =====================================================================
#  DESK
# =====================================================================
def build_desk():
    v, f = box_data(3.40, 2.62, 0.075, center=(0.0, 0.31, -0.0375))
    desk = make_obj("Desk_Top", v, f, mat=mat_wood_desk)
    add_bevel(desk, 0.012, 3, 40.0)

    v, f = box_data(3.40, 0.05, 0.028, center=(0.0, -0.99, -0.058))
    make_obj("Desk_Moulding", v, f, mat=mat_wood_dark)


# =====================================================================
#  ORRERY
# =====================================================================
def build_deck_gear(name, x, y, z, teeth, r_outer, r_root, r_inner, thick, mat):
    v, f = gear_data(teeth, r_outer, r_root, r_inner, thick)
    ob = make_obj(name, v, f, mat=mat, loc=(x, y, z))
    add_bevel(ob, 0.0006, 1, 35.0)
    hub_r = r_inner + 0.005
    v, f = cyl_data(hub_r, thick * 2.0, 20)
    make_obj(name + "_Hub", v, f, mat=mat_brass_dark, smooth=True, loc=(x, y, z))


def build_arm(name, cx, cy, R, z, ang, pr, mat, ring=False, moon=False):
    ca = math.cos(ang)
    sa = math.sin(ang)
    r0 = 0.008
    length = R - r0
    mid = (r0 + R) * 0.5
    v, f = cyl_data(0.0028, length, 12)
    make_obj(name + "_Arm", v, f, mat=mat_brass, smooth=True,
              loc=(cx + mid * ca, cy + mid * sa, z),
              rot=(0.0, math.pi * 0.5, ang))
    # counterweight
    v, f = sphere_data(0.0075, 12, 8)
    make_obj(name + "_Counterweight", v, f, mat=mat_brass, smooth=True,
              loc=(cx - 0.042 * ca, cy - 0.042 * sa, z))
    # joint collar at the column
    v, f = sphere_data(0.0065, 12, 8)
    make_obj(name + "_Collar", v, f, mat=mat_gold, smooth=True,
              loc=(cx + 0.012 * ca, cy + 0.012 * sa, z))
    # end finial
    v, f = sphere_data(0.0045, 12, 8)
    make_obj(name + "_Finial", v, f, mat=mat_gold, smooth=True,
              loc=(cx + R * ca, cy + R * sa, z))
    # vertical pin
    pin_h = 0.020
    v, f = cyl_data(0.0016, pin_h, 10)
    make_obj(name + "_Pin", v, f, mat=mat_gold, smooth=True,
              loc=(cx + R * ca, cy + R * sa, z + pin_h * 0.5))
    # planet
    pz = z + pin_h + pr * 0.9
    px = cx + R * ca
    py = cy + R * sa
    v, f = sphere_data(pr, 24, 14)
    make_obj(name + "_Planet", v, f, mat=mat, smooth=True, loc=(px, py, pz))
    if ring:
        v, f = torus_data(pr * 1.65, pr * 0.16, 40, 10)
        make_obj(name + "_Ring", v, f, mat=mat_brass, smooth=True,
                  loc=(px, py, pz),
                  rot=(math.radians(22), math.radians(-18), 0.0))
    if moon:
        mA = ang + 0.9
        mR = 0.024
        v, f = cyl_data(0.0010, mR, 8)
        make_obj(name + "_MoonArm", v, f, mat=mat_gold, smooth=True,
                  loc=(px + (mR * 0.5) * math.cos(mA), py + (mR * 0.5) * math.sin(mA), pz),
                  rot=(0.0, math.pi * 0.5, mA))
        v, f = sphere_data(0.0038, 12, 8)
        make_obj(name + "_Moon", v, f, mat=mat_steel, smooth=True,
                  loc=(px + mR * math.cos(mA), py + mR * math.sin(mA), pz + 0.004))


def build_orrery():
    cx, cy = 0.02, 0.45

    # wooden plinth
    prof = [(0.0, 0.0), (0.212, 0.0), (0.212, 0.016), (0.206, 0.024), (0.196, 0.028), (0.0, 0.028)]
    v, f = lathe_data(prof, 64)
    make_obj("Orrery_Plinth", v, f, mat=mat_wood_dark, smooth=True, loc=(cx, cy, 0.0))

    # brass deck plate
    prof = [(0.0, 0.028), (0.190, 0.028), (0.192, 0.032), (0.192, 0.036), (0.0, 0.036)]
    v, f = lathe_data(prof, 64)
    make_obj("Orrery_Deck", v, f, mat=mat_brass, smooth=True, loc=(cx, cy, 0.0))

    # engraved degree ticks
    tv, tf = ([], [])
    for i in range(72):
        a = 2.0 * math.pi * i / 72.0
        is_long = (i % 6 == 0)
        ln = 0.011 if is_long else 0.006
        wd = 0.0022 if is_long else 0.0014
        vv, ff = box_data(ln, wd, 0.0007)
        tv, tf = merge_data((tv, tf), (vv, ff),
                             offset=(0.172 * math.cos(a), 0.172 * math.sin(a), 0.0362),
                             rot_z=a)
    make_obj("Orrery_Ticks", tv, tf, mat=mat_brass_dark, loc=(cx, cy, 0.0))

    # dome collar
    v, f = torus_data(0.188, 0.007, 64, 10)
    make_obj("Orrery_Collar", v, f, mat=mat_brass, smooth=True, loc=(cx, cy, 0.038))

    # gear train on the deck
    build_deck_gear("Gear_A", cx, cy, 0.0395, 36, 0.0850, 0.0760, 0.024, 0.007, mat_brass)
    build_deck_gear("Gear_B", cx - 0.1094, cy - 0.0510, 0.0395, 18, 0.0447, 0.0357, 0.012, 0.007, mat_brass_dark)
    build_deck_gear("Gear_C", cx + 0.0856, cy - 0.0719, 0.0395, 14, 0.0358, 0.0268, 0.009, 0.007, mat_brass)

    # central turned column
    prof = [(0.0, 0.036), (0.027, 0.036), (0.027, 0.050), (0.021, 0.058), (0.018, 0.082),
            (0.023, 0.098), (0.025, 0.110), (0.019, 0.122), (0.014, 0.148), (0.012, 0.186),
            (0.016, 0.200), (0.017, 0.210), (0.012, 0.224), (0.010, 0.262), (0.014, 0.278),
            (0.015, 0.290), (0.011, 0.298), (0.0, 0.298)]
    v, f = lathe_data(prof, 32)
    make_obj("Orrery_Column", v, f, mat=mat_brass, smooth=True, loc=(cx, cy, 0.0))

    # the sun
    v, f = sphere_data(0.034, 32, 18)
    make_obj("Orrery_Sun", v, f, mat=mat_gold_glow, smooth=True, loc=(cx, cy, 0.322))
    v, f = torus_data(0.045, 0.0022, 48, 8)
    make_obj("Orrery_SunRing", v, f, mat=mat_gold, smooth=True, loc=(cx, cy, 0.322),
              rot=(math.radians(18), math.radians(12), 0.0))

    # planets
    planets = [
        ("Mercury", 0.048, 0.256, math.radians(22),  0.0065, mat_steel,      False, False),
        ("Venus",   0.068, 0.238, math.radians(138), 0.0095, mat_copper,     False, False),
        ("Earth",   0.090, 0.220, math.radians(252), 0.0105, mat_enamel,     False, True),
        ("Mars",    0.108, 0.202, math.radians(318), 0.0085, mat_red,        False, False),
        ("Jupiter", 0.126, 0.184, math.radians(64),  0.0155, mat_gold,       False, False),
        ("Saturn",  0.143, 0.166, math.radians(196), 0.0130, mat_gold_soft,  True,  False),
    ]
    for (nm, R, z, ang, pr, mat, ring, moon) in planets:
        build_arm(nm, cx, cy, R, z, ang, pr, mat, ring, moon)

    # glass bell jar
    prof = [(0.186, 0.036), (0.190, 0.046), (0.190, 0.240)]
    for i in range(1, 17):
        a = (math.pi * 0.5) * i / 16.0
        prof.append((0.190 * math.cos(a), 0.240 + 0.190 * math.sin(a)))
    prof += [(0.007, 0.432), (0.008, 0.442), (0.014, 0.448),
             (0.014, 0.455), (0.007, 0.464), (0.0, 0.468)]
    v, f = lathe_data(prof, 56)
    dome = make_obj("Glass_Dome", v, f, mat=mat_glass_dome, smooth=True, loc=(cx, cy, 0.0))
    add_solidify(dome, 0.004)


# =====================================================================
#  CANDLE
# =====================================================================
def build_candle():
    cx, cy = -0.48, 0.30

    prof = [(0.0, 0.0), (0.063, 0.0), (0.063, 0.007), (0.052, 0.013), (0.034, 0.018),
            (0.021, 0.026), (0.016, 0.044), (0.022, 0.056), (0.024, 0.066), (0.017, 0.076),
            (0.013, 0.096), (0.018, 0.108), (0.030, 0.116), (0.041, 0.122), (0.041, 0.128),
            (0.031, 0.134), (0.023, 0.140), (0.023, 0.152), (0.0, 0.152)]
    v, f = lathe_data(prof, 48)
    make_obj("Candle_Stick", v, f, mat=mat_brass, smooth=True, loc=(cx, cy, 0.0))

    prof = [(0.0, 0.150), (0.0215, 0.150), (0.0215, 0.284), (0.0210, 0.294),
            (0.0185, 0.300), (0.0090, 0.303), (0.0, 0.300)]
    v, f = lathe_data(prof, 32)
    make_obj("Candle_Wax", v, f, mat=mat_wax, smooth=True, loc=(cx, cy, 0.0))

    for i in range(7):
        a = i * 0.93 + 0.35
        z = 0.262 + 0.006 * (i % 4)
        rr = 0.0045 + 0.0012 * math.sin(i * 2.1)
        v, f = sphere_data(rr, 10, 6)
        make_obj("Candle_Drip_%d" % i, v, f, mat=mat_wax, smooth=True,
                  loc=(cx + 0.0205 * math.cos(a), cy + 0.0205 * math.sin(a), z),
                  scale=(1.0, 1.0, 2.4))

    v, f = cyl_data(0.0009, 0.016, 6)
    make_obj("Candle_Wick", v, f, mat=mat_wick, loc=(cx, cy, 0.307))

    fprof = [(0.0, 0.0), (0.0032, 0.004), (0.0060, 0.010), (0.0068, 0.017), (0.0062, 0.025),
             (0.0045, 0.033), (0.0024, 0.041), (0.0009, 0.046), (0.0, 0.049)]
    v, f = lathe_data(fprof, 20)
    make_obj("Candle_Flame", v, f, mat=mat_flame, smooth=True, loc=(cx, cy, 0.312))

    cprof = [(0.0, 0.0), (0.0020, 0.003), (0.0034, 0.008), (0.0032, 0.014),
             (0.0018, 0.021), (0.0, 0.026)]
    v, f = lathe_data(cprof, 16)
    make_obj("Candle_FlameCore", v, f, mat=mat_flame_core, smooth=True, loc=(cx, cy, 0.314))


# =====================================================================
#  JOURNAL / BOOKS
# =====================================================================
def build_journal():
    root = make_empty("Journal", (0.42, 0.32, 0.0), (0.0, 0.0, math.radians(16.0)))
    W, H, T = 0.250, 0.330, 0.052

    v, f = box_data(W, H, 0.007)
    ob = make_obj("Journal_BackCover", v, f, mat=mat_leather, loc=(0.0, 0.0, 0.0035), parent=root)
    add_bevel(ob, 0.002, 2)

    v, f = box_data(W - 0.014, H - 0.018, T - 0.016)
    make_obj("Journal_Pages", v, f, mat=mat_paper, loc=(0.005, 0.0, T * 0.5), parent=root)

    v, f = box_data(W, H, 0.007)
    ob = make_obj("Journal_FrontCover", v, f, mat=mat_leather, loc=(0.0, 0.0, T - 0.0035), parent=root)
    add_bevel(ob, 0.002, 2)

    v, f = cyl_data(0.030, H, 24)
    make_obj("Journal_Spine", v, f, mat=mat_leather_dark, smooth=True,
              loc=(-W * 0.5 + 0.010, 0.0, T * 0.5),
              rot=(math.pi * 0.5, 0.0, 0.0), parent=root)

    for i, yy in enumerate((-0.125, -0.045, 0.035, 0.115)):
        v, f = cyl_data(0.0315, 0.010, 24)
        make_obj("Journal_Band_%d" % i, v, f, mat=mat_brass_dark, smooth=True,
                  loc=(-W * 0.5 + 0.010, yy, T * 0.5),
                  rot=(math.pi * 0.5, 0.0, 0.0), parent=root)

    for i, (sx, sy) in enumerate(((-1, -1), (-1, 1), (1, -1), (1, 1))):
        v, f = box_data(0.032, 0.032, 0.009)
        make_obj("Journal_Corner_%d" % i, v, f, mat=mat_brass,
                  loc=(sx * (W * 0.5 - 0.016), sy * (H * 0.5 - 0.016), T - 0.0035), parent=root)

    v, f = torus_data(0.038, 0.0018, 40, 8)
    make_obj("Journal_Emblem", v, f, mat=mat_brass, smooth=True,
              loc=(0.012, 0.015, T + 0.0005), parent=root)
    v, f = sphere_data(0.006, 16, 8)
    make_obj("Journal_EmblemDot", v, f, mat=mat_brass, smooth=True,
              loc=(0.012, 0.015, T + 0.002), parent=root)

    v, f = box_data(0.011, 0.11, 0.0014)
    make_obj("Journal_Ribbon", v, f, mat=mat_leather_red,
              loc=(0.045, -H * 0.5 - 0.035, 0.0012), parent=root)


def build_book(name, loc, rot_z, W, H, T, mat_cover, mat_band):
    root = make_empty(name, loc, (0.0, 0.0, rot_z))

    v, f = box_data(W, H, 0.008)
    ob = make_obj(name + "_Back", v, f, mat=mat_cover, loc=(0.0, 0.0, 0.004), parent=root)
    add_bevel(ob, 0.002, 2)

    v, f = box_data(W - 0.014, H - 0.018, T - 0.018)
    make_obj(name + "_Pages", v, f, mat=mat_paper, loc=(0.005, 0.0, T * 0.5), parent=root)

    v, f = box_data(W, H, 0.008)
    ob = make_obj(name + "_Front", v, f, mat=mat_cover, loc=(0.0, 0.0, T - 0.004), parent=root)
    add_bevel(ob, 0.002, 2)

    v, f = cyl_data(T * 0.52, H, 20)
    make_obj(name + "_Spine", v, f, mat=mat_cover, smooth=True,
              loc=(-W * 0.5 + 0.008, 0.0, T * 0.5),
              rot=(math.pi * 0.5, 0.0, 0.0), parent=root)

    for i, yy in enumerate((-H * 0.30, 0.0, H * 0.30)):
        v, f = cyl_data(T * 0.56, 0.012, 20)
        make_obj(name + "_Band%d" % i, v, f, mat=mat_band, smooth=True,
                  loc=(-W * 0.5 + 0.008, yy, T * 0.5),
                  rot=(math.pi * 0.5, 0.0, 0.0), parent=root)


# =====================================================================
#  MAGNIFYING GLASS
# =====================================================================
def build_magnifier():
    root = make_empty("Magnifier", (-0.14, 0.17, 0.006), (0.0, 0.0, math.radians(-38.0)))

    prof = [(0.0, -0.0035), (0.020, -0.0045), (0.038, -0.0040), (0.050, -0.0020),
            (0.052, 0.0), (0.050, 0.0020), (0.038, 0.0040), (0.020, 0.0045), (0.0, 0.0035)]
    v, f = lathe_data(prof, 40)
    make_obj("Mag_Lens", v, f, mat=mat_glass_lens, smooth=True, loc=(0.0, 0.0, 0.0), parent=root)

    v, f = torus_data(0.054, 0.0055, 48, 12)
    make_obj("Mag_Rim", v, f, mat=mat_brass, smooth=True, loc=(0.0, 0.0, 0.0), parent=root)

    hprof = [(0.0, 0.0), (0.0075, 0.0), (0.0090, 0.008), (0.0075, 0.020), (0.0068, 0.045),
             (0.0092, 0.070), (0.0084, 0.092), (0.0110, 0.112), (0.0070, 0.126),
             (0.0035, 0.134), (0.0, 0.136)]
    v, f = lathe_data(hprof, 20)
    make_obj("Mag_Handle", v, f, mat=mat_brass, smooth=True, loc=(0.056, 0.0, 0.0),
              rot=(0.0, math.pi * 0.5, 0.0), parent=root)

    v, f = cyl_data(0.0088, 0.014, 20)
    make_obj("Mag_Ferrule", v, f, mat=mat_brass_dark, smooth=True, loc=(0.060, 0.0, 0.0),
              rot=(0.0, math.pi * 0.5, 0.0), parent=root)


# =====================================================================
#  STAR CHART
# =====================================================================
def build_star_chart():
    root = make_empty("StarChart", (-0.02, 0.15, 0.0), (0.0, 0.0, math.radians(-7.0)))

    v, f = box_data(0.34, 0.26, 0.0012)
    make_obj("StarChart_Paper", v, f, mat=mat_paper, loc=(0.0, 0.0, 0.0008), parent=root)

    pts = [(-0.100, 0.055), (-0.045, 0.082), (0.020, 0.045), (0.072, 0.070),
           (0.105, 0.012), (0.032, -0.028), (-0.050, -0.018), (-0.100, -0.060),
           (0.080, -0.080), (-0.020, -0.090), (0.048, -0.048)]

    iv, if_ = ([], [])
    for (px, py) in pts:
        vv, ff = cyl_data(0.0026, 0.0005, 8)
        iv, if_ = merge_data((iv, if_), (vv, ff), offset=(px, py, 0.0017))

    for i in range(len(pts) - 1):
        x0, y0 = pts[i]
        x1, y1 = pts[i + 1]
        dx, dy = x1 - x0, y1 - y0
        L = math.hypot(dx, dy)
        ang = math.atan2(dy, dx)
        if L > 0.0001:
            vv, ff = box_data(L, 0.0008, 0.0004)
            iv, if_ = merge_data((iv, if_), (vv, ff),
                                  offset=((x0 + x1) * 0.5, (y0 + y1) * 0.5, 0.0017),
                                  rot_z=ang)

    make_obj("StarChart_Ink", iv, if_, mat=mat_ink, parent=root)


# =====================================================================
#  LOOSE GEARS
# =====================================================================
def build_loose_gear(name, loc, rot_z_deg, teeth, r_outer, r_root, r_inner, thick, mat):
    root = make_empty(name + "_Root", loc, (0.0, 0.0, math.radians(rot_z_deg)))

    v, f = gear_data(teeth, r_outer, r_root, r_inner, thick)
    ob = make_obj(name, v, f, mat=mat, parent=root)
    add_bevel(ob, 0.0005, 1, 35.0)

    hub_r = r_inner * 0.42
    v, f = cyl_data(hub_r, thick * 1.35, 20)
    make_obj(name + "_Hub", v, f, mat=mat_brass_dark, smooth=True, loc=(0.0, 0.0, 0.0), parent=root)

    sv, sf = ([], [])
    n = 5
    for k in range(n):
        a = 2.0 * math.pi * k / n
        L = r_inner - hub_r
        vv, ff = box_data(L * 1.05, 0.0050, thick * 0.72)
        rmid = hub_r + L * 0.5
        sv, sf = merge_data((sv, sf), (vv, ff),
                             offset=(rmid * math.cos(a), rmid * math.sin(a), 0.0),
                             rot_z=a)
    make_obj(name + "_Spokes", sv, sf, mat=mat_brass, parent=root)


def build_loose_gears():
    build_loose_gear("LooseGear_A", (-0.28, 0.17, 0.004), 12.0,
                      20, 0.0380, 0.0308, 0.0200, 0.008, mat_brass)
    build_loose_gear("LooseGear_B", (-0.195, 0.105, 0.004), 40.0,
                      14, 0.0290, 0.0230, 0.0150, 0.008, mat_brass_dark)
    build_loose_gear("LooseGear_C", (-0.355, 0.245, 0.004), 25.0,
                      16, 0.0330, 0.0265, 0.0175, 0.008, mat_brass)


# =====================================================================
#  COMPASS + INKWELL
# =====================================================================
def build_compass():
    cx, cy = -0.30, 0.68
    prof = [(0.0, 0.0), (0.046, 0.0), (0.046, 0.008), (0.043, 0.012),
            (0.040, 0.012), (0.040, 0.009), (0.0, 0.009)]
    v, f = lathe_data(prof, 40)
    make_obj("Compass_Body", v, f, mat=mat_brass, smooth=True, loc=(cx, cy, 0.0))

    v, f = cyl_data(0.039, 0.001, 40)
    make_obj("Compass_Dial", v, f, mat=mat_paper, loc=(cx, cy, 0.0105))

    v, f = box_data(0.055, 0.0035, 0.0012)
    make_obj("Compass_Needle", v, f, mat=mat_brass_dark, loc=(cx, cy, 0.0125),
              rot=(0.0, 0.0, math.radians(35.0)))

    v, f = sphere_data(0.004, 12, 8)
    make_obj("Compass_Pin", v, f, mat=mat_brass, smooth=True, loc=(cx, cy, 0.0135))

    v, f = torus_data(0.040, 0.0025, 32, 8)
    make_obj("Compass_Rim", v, f, mat=mat_brass, smooth=True, loc=(cx, cy, 0.0135))

    v, f = cyl_data(0.039, 0.0008, 32)
    make_obj("Compass_Glass", v, f, mat=mat_glass_lens, loc=(cx, cy, 0.0150))


def build_inkwell():
    cx, cy = 0.66, 0.62
    prof = [(0.0, 0.0), (0.030, 0.0), (0.034, 0.006), (0.036, 0.030),
            (0.032, 0.044), (0.022, 0.050), (0.020, 0.056), (0.0, 0.056)]
    v, f = lathe_data(prof, 32)
    make_obj("Inkwell_Body", v, f, mat=mat_ink_glass, smooth=True, loc=(cx, cy, 0.0))

    prof = [(0.0, 0.054), (0.021, 0.054), (0.022, 0.062), (0.016, 0.066), (0.0, 0.066)]
    v, f = lathe_data(prof, 24)
    make_obj("Inkwell_Lid", v, f, mat=mat_brass, smooth=True, loc=(cx, cy, 0.0))


# =====================================================================
#  DUST MOTES
# =====================================================================
def build_dust():
    wv, wf = ([], [])
    for _ in range(90):
        x = random.uniform(-0.62, 0.02)
        y = random.uniform(0.05, 0.85)
        z = random.uniform(0.03, 0.52)
        r = random.uniform(0.0007, 0.0020)
        vv, ff = sphere_data(r, 6, 4)
        wv, wf = merge_data((wv, wf), (vv, ff), offset=(x, y, z))
    make_obj("Dust_Warm", wv, wf, mat=mat_dust_warm)

    cv, cf = ([], [])
    for _ in range(90):
        x = random.uniform(-0.35, 0.70)
        y = random.uniform(0.15, 1.25)
        z = random.uniform(0.05, 0.62)
        r = random.uniform(0.0007, 0.0022)
        vv, ff = sphere_data(r, 6, 4)
        cv, cf = merge_data((cv, cf), (vv, ff), offset=(x, y, z))
    make_obj("Dust_Cool", cv, cf, mat=mat_dust_cool)


# =====================================================================
#  LIGHTS
# =====================================================================
def build_lights():
    # warm candle key
    ld = bpy.data.lights.new("Candle_Key", type='POINT')
    ld.energy = 32.0
    ld.color = (1.0, 0.43, 0.11)
    ld.shadow_soft_size = 0.018
    lo = bpy.data.objects.new("Candle_Key", ld)
    lo.location = (-0.48, 0.30, 0.335)
    scene.collection.objects.link(lo)

    # cool moon key coming through the window
    md = bpy.data.lights.new("Moon_Key", type='SUN')
    md.energy = 4.0
    md.color = (0.52, 0.68, 1.0)
    md.angle = math.radians(1.5)
    mo = bpy.data.objects.new("Moon_Key", md)
    mo.location = (1.0, 2.2, 1.2)
    d = Vector((-0.26, -0.86, -0.30)).normalized()
    mo.rotation_euler = d.to_track_quat('-Z', 'Y').to_euler()
    scene.collection.objects.link(mo)

    # soft warm front fill
    fd = bpy.data.lights.new("Front_Fill", type='AREA')
    fd.energy = 6.0
    fd.color = (1.0, 0.60, 0.32)
    fd.size = 1.0
    fo = bpy.data.objects.new("Front_Fill", fd)
    fo.location = (0.10, -0.55, 0.60)
    d2 = (Vector((0.02, 0.45, 0.28)) - Vector((0.10, -0.55, 0.60))).normalized()
    fo.rotation_euler = d2.to_track_quat('-Z', 'Y').to_euler()
    scene.collection.objects.link(fo)

    # tiny practical glow at the sun of the orrery
    gd = bpy.data.lights.new("Sun_Glow", type='POINT')
    gd.energy = 2.4
    gd.color = (1.0, 0.78, 0.42)
    gd.shadow_soft_size = 0.030
    go = bpy.data.objects.new("Sun_Glow", gd)
    go.location = (0.02, 0.45, 0.322)
    scene.collection.objects.link(go)


# =====================================================================
#  WORLD / CAMERA / RENDER
# =====================================================================
def build_world():
    w = bpy.data.worlds.new("NightWorld")
    w.use_nodes = True
    bg = None
    for n in w.node_tree.nodes:
        if n.type == 'BACKGROUND':
            bg = n
            break
    if bg is not None:
        bg.inputs["Color"].default_value = (0.012, 0.018, 0.038, 1.0)
        bg.inputs["Strength"].default_value = 0.55
    scene.world = w


def build_camera():
    cam_data = bpy.data.cameras.new("HeroCam")
    cam_data.lens = 42.0
    cam_data.sensor_width = 36.0
    cam_data.sensor_fit = 'HORIZONTAL'
    cam_data.clip_start = 0.05
    cam_data.clip_end = 60.0
    cam_data.dof.use_dof = True
    cam_data.dof.focus_distance = 1.625
    cam_data.dof.aperture_fstop = 3.2
    cam_data.dof.aperture_blades = 6

    cam = bpy.data.objects.new("HeroCam", cam_data)
    cam.location = (0.15, -1.15, 0.55)
    cam.rotation_euler = Vector((-0.15, 1.60, -0.35)).to_track_quat('-Z', 'Y').to_euler()
    scene.collection.objects.link(cam)
    scene.camera = cam
    return cam


def setup_render():
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 48
    scene.cycles.use_adaptive_sampling = True
    scene.cycles.adaptive_threshold = 0.02
    scene.cycles.adaptive_min_samples = 16
    scene.cycles.use_denoising = True
    try:
        scene.cycles.denoiser = 'OPENIMAGEDENOISE'
    except Exception:
        pass
    scene.cycles.max_bounces = 8
    scene.cycles.diffuse_bounces = 3
    scene.cycles.glossy_bounces = 4
    scene.cycles.transmission_bounces = 10
    scene.cycles.transparent_max_bounces = 8
    scene.cycles.caustics_reflective = False
    scene.cycles.caustics_refractive = True
    scene.cycles.sample_clamp_indirect = 8.0
    scene.cycles.use_light_tree = True

    scene.render.film_transparent = False
    scene.view_settings.exposure = 0.30
    try:
        scene.view_settings.look = 'AgX - Medium High Contrast'
    except Exception:
        try:
            scene.view_settings.look = 'Medium High Contrast'
        except Exception:
            pass


# =====================================================================
#  BUILD EVERYTHING
# =====================================================================
build_world()
build_room()
build_desk()
build_orrery()
build_candle()
build_journal()
build_book("Book_Back_A", (0.60, 0.76, 0.0), math.radians(-12.0),
           0.27, 0.21, 0.055, mat_leather_dark, mat_brass_dark)
build_book("Book_Back_B", (0.57, 0.79, 0.055), math.radians(9.0),
           0.23, 0.18, 0.042, mat_leather, mat_brass)
build_magnifier()
build_star_chart()
build_loose_gears()
build_compass()
build_inkwell()
build_dust()
build_lights()
hero_cam = build_camera()
setup_render()
