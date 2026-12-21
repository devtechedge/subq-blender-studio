import bpy
bpy.ops.wm.read_factory_settings(use_empty=True)
import bmesh
import math
import random
from mathutils import Vector, Matrix

random.seed(7)

scene = bpy.context.scene

# ----------------------------------------------------------------------------
# Render setup
# ----------------------------------------------------------------------------
scene.render.engine = "CYCLES"
scene.cycles.device = "CPU"
scene.cycles.samples = 48
scene.cycles.use_adaptive_sampling = True
scene.cycles.adaptive_threshold = 0.03
scene.cycles.use_denoising = True
try:
    scene.cycles.denoiser = "OPENIMAGEDENOISE"
except Exception:
    pass
scene.cycles.max_bounces = 10
scene.cycles.diffuse_bounces = 3
scene.cycles.glossy_bounces = 4
scene.cycles.transmission_bounces = 8
scene.cycles.transparent_max_bounces = 8
scene.cycles.caustics_reflective = False
scene.cycles.caustics_refractive = False
scene.cycles.sample_clamp_indirect = 8.0

scene.view_settings.view_transform = "AgX"
try:
    scene.view_settings.look = "AgX - Medium High Contrast"
except Exception:
    pass
scene.view_settings.exposure = 0.35

# ----------------------------------------------------------------------------
# World
# ----------------------------------------------------------------------------
world = bpy.data.worlds.new("NightWorld")
world.use_nodes = True
wnt = world.node_tree
bg = wnt.nodes.get("Background")
if bg is None:
    bg = wnt.nodes.new("ShaderNodeBackground")
    wout = wnt.nodes.get("World Output")
    if wout is None:
        wout = wnt.nodes.new("ShaderNodeOutputWorld")
    wnt.links.new(bg.outputs[0], wout.inputs["Surface"])
bg.inputs["Color"].default_value = (0.010, 0.015, 0.030, 1.0)
bg.inputs["Strength"].default_value = 1.2
scene.world = world

# ----------------------------------------------------------------------------
# Material helpers
# ----------------------------------------------------------------------------
def basic_mat(name, base, metallic=0.0, roughness=0.5, transmission=0.0, ior=1.45,
               coat=0.0, coat_roughness=0.03, sheen=0.0, emission=None, emission_strength=0.0):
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
        nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
    bsdf.inputs["Base Color"].default_value = (base[0], base[1], base[2], 1.0)
    bsdf.inputs["Metallic"].default_value = metallic
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["IOR"].default_value = ior
    bsdf.inputs["Transmission Weight"].default_value = transmission
    bsdf.inputs["Coat Weight"].default_value = coat
    bsdf.inputs["Coat Roughness"].default_value = coat_roughness
    bsdf.inputs["Sheen Weight"].default_value = sheen
    if emission is not None:
        bsdf.inputs["Emission Color"].default_value = (emission[0], emission[1], emission[2], 1.0)
        bsdf.inputs["Emission Strength"].default_value = emission_strength
    return mat


def add_noise_color(mat, colors, scale=6.0, detail=8.0, distortion=0.6,
                     positions=(0.38, 0.55, 0.72), mapping=None):
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    vec_out = tc.outputs["Object"]
    if mapping is not None:
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = mapping
        nt.links.new(vec_out, mp.inputs["Vector"])
        vec_out = mp.outputs["Vector"]
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = scale
    noise.inputs["Detail"].default_value = detail
    noise.inputs["Roughness"].default_value = 0.6
    noise.inputs["Distortion"].default_value = distortion
    nt.links.new(vec_out, noise.inputs["Vector"])
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    els = ramp.color_ramp.elements
    els[0].position = positions[0]
    els[0].color = (colors[0][0], colors[0][1], colors[0][2], 1.0)
    els[1].position = positions[2]
    els[1].color = (colors[2][0], colors[2][1], colors[2][2], 1.0)
    mid = els.new(positions[1])
    mid.color = (colors[1][0], colors[1][1], colors[1][2], 1.0)
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])
    return noise


def add_bump(mat, scale=40.0, detail=3.0, strength=0.15, distance=0.0015, roughness=0.5, mapping=None):
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    vec_out = tc.outputs["Object"]
    if mapping is not None:
        mp = nt.nodes.new("ShaderNodeMapping")
        mp.inputs["Scale"].default_value = mapping
        nt.links.new(vec_out, mp.inputs["Vector"])
        vec_out = mp.outputs["Vector"]
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = scale
    noise.inputs["Detail"].default_value = detail
    noise.inputs["Roughness"].default_value = roughness
    nt.links.new(vec_out, noise.inputs["Vector"])
    bump = nt.nodes.new("ShaderNodeBump")
    bump.inputs["Strength"].default_value = strength
    bump.inputs["Distance"].default_value = distance
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
    nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])


def brass_mat(name, colors, rough=0.22, coat=0.08, scale=8.0,
               bump_scale=55.0, bump_strength=0.12, mapping=None):
    mat = basic_mat(name, colors[1], metallic=1.0, roughness=rough, coat=coat, coat_roughness=0.05)
    add_noise_color(mat, colors, scale=scale, detail=7.0, distortion=0.5,
                     positions=(0.36, 0.55, 0.74), mapping=mapping)
    add_bump(mat, scale=bump_scale, detail=4.0, strength=bump_strength,
              distance=0.0010, mapping=mapping)
    return mat


def wood_mat(name, colors, scale=3.0, grain=(1.0, 5.0, 1.0), rough=0.25, coat=0.35,
              bump_scale=60.0, bump_strength=0.12, bump_dist=0.0015):
    mat = basic_mat(name, colors[1], roughness=rough, coat=coat, coat_roughness=0.07)
    add_noise_color(mat, colors, scale=scale, detail=9.0, distortion=1.7,
                     positions=(0.30, 0.52, 0.76), mapping=grain)
    add_bump(mat, scale=bump_scale, detail=4.0, strength=bump_strength,
              distance=bump_dist, mapping=grain)
    return mat


def leather_mat(name, colors, scale=14.0, rough=0.5, bump_scale=110.0, bump_strength=0.30):
    mat = basic_mat(name, colors[1], roughness=rough, sheen=0.15)
    add_noise_color(mat, colors, scale=scale, detail=10.0, distortion=0.8,
                     positions=(0.32, 0.50, 0.72))
    add_bump(mat, scale=bump_scale, detail=6.0, strength=bump_strength, distance=0.0012)
    return mat


def emission_mat(name, color, strength):
    mat = bpy.data.materials.new(name)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs["Color"].default_value = (color[0], color[1], color[2], 1.0)
    em.inputs["Strength"].default_value = strength
    nt.links.new(em.outputs[0], out.inputs["Surface"])
    return mat


def sky_mat(name, c1, c2, strength):
    mat = bpy.data.materials.new(name)
    if mat.node_tree is None:
        mat.use_nodes = True
    nt = mat.node_tree
    for n in list(nt.nodes):
        nt.nodes.remove(n)
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    em = nt.nodes.new("ShaderNodeEmission")
    tc = nt.nodes.new("ShaderNodeTexCoord")
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 2.0
    noise.inputs["Detail"].default_value = 4.0
    noise.inputs["Distortion"].default_value = 1.5
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    els = ramp.color_ramp.elements
    els[0].position = 0.30
    els[0].color = (c1[0], c1[1], c1[2], 1.0)
    els[1].position = 0.75
    els[1].color = (c2[0], c2[1], c2[2], 1.0)
    nt.links.new(tc.outputs["Generated"], noise.inputs["Vector"])
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], em.inputs["Color"])
    em.inputs["Strength"].default_value = strength
    nt.links.new(em.outputs[0], out.inputs["Surface"])
    return mat


def glass_mat(name, color=(0.92, 0.86, 0.75), roughness=0.02, ior=1.46):
    mat = basic_mat(name, color, roughness=roughness, transmission=1.0, ior=ior,
                     coat=0.15, coat_roughness=0.02)
    nt = mat.node_tree
    bsdf = nt.nodes.get("Principled BSDF")
    out = nt.nodes.get("Material Output")
    if out is None:
        out = nt.nodes.new("ShaderNodeOutputMaterial")
    transp = nt.nodes.new("ShaderNodeBsdfTransparent")
    lp = nt.nodes.new("ShaderNodeLightPath")
    mix = nt.nodes.new("ShaderNodeMixShader")
    nt.links.new(lp.outputs["Is Shadow Ray"], mix.inputs[0])
    nt.links.new(transp.outputs[0], mix.inputs[1])
    nt.links.new(bsdf.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    return mat


# ----------------------------------------------------------------------------
# Materials
# ----------------------------------------------------------------------------
MAT_BRASS = brass_mat("BrassAntique",
                        [(0.22, 0.12, 0.03), (0.62, 0.40, 0.12), (0.93, 0.68, 0.25)],
                        rough=0.22, scale=8.0)
MAT_BRASS_BRIGHT = brass_mat("BrassGilded",
                               [(0.45, 0.28, 0.08), (0.85, 0.58, 0.18), (1.0, 0.80, 0.35)],
                               rough=0.13, coat=0.15, scale=12.0, bump_strength=0.05)
MAT_BRONZE_DARK = basic_mat("BronzeDark", (0.16, 0.09, 0.03), metallic=1.0, roughness=0.38)
MAT_STEEL = basic_mat("SteelDark", (0.11, 0.11, 0.125), metallic=1.0, roughness=0.32)

MAT_MAHOGANY_DESK = wood_mat("MahoganyDesk",
                               [(0.028, 0.010, 0.006), (0.11, 0.038, 0.016), (0.23, 0.085, 0.032)],
                               scale=2.5, grain=(1.0, 6.5, 1.0), rough=0.24, coat=0.38,
                               bump_scale=75.0, bump_strength=0.10, bump_dist=0.0018)
MAT_MAHOGANY_SMALL = wood_mat("MahoganySmall",
                                [(0.035, 0.012, 0.007), (0.14, 0.048, 0.018), (0.28, 0.10, 0.035)],
                                scale=7.0, grain=(1.0, 4.5, 1.0), rough=0.22, coat=0.45,
                                bump_scale=80.0, bump_strength=0.08, bump_dist=0.0010)
MAT_WALNUT_DARK = wood_mat("WalnutDark",
                             [(0.012, 0.007, 0.005), (0.045, 0.024, 0.014), (0.10, 0.055, 0.028)],
                             scale=4.5, grain=(1.0, 3.5, 1.0), rough=0.36, coat=0.15,
                             bump_scale=70.0, bump_strength=0.10, bump_dist=0.0015)

MAT_LEATHER_OX = leather_mat("LeatherOxblood",
                               [(0.030, 0.006, 0.006), (0.085, 0.016, 0.012), (0.18, 0.042, 0.028)],
                               scale=16.0, rough=0.48, bump_scale=120.0, bump_strength=0.30)
MAT_LEATHER_GREEN = leather_mat("LeatherForest",
                                 [(0.010, 0.020, 0.014), (0.030, 0.060, 0.038), (0.065, 0.115, 0.070)],
                                 scale=7.0, rough=0.50, bump_scale=100.0, bump_strength=0.28)
MAT_LEATHER_TAN = leather_mat("LeatherTan",
                                [(0.070, 0.035, 0.014), (0.17, 0.085, 0.035), (0.30, 0.17, 0.075)],
                                scale=16.0, rough=0.52, bump_scale=120.0, bump_strength=0.30)

MAT_PAPER = basic_mat("PaperPages", (0.68, 0.57, 0.40), roughness=0.82)
add_noise_color(MAT_PAPER,
                 [(0.55, 0.44, 0.28), (0.68, 0.57, 0.40), (0.78, 0.68, 0.50)],
                 scale=30.0, detail=6.0, distortion=0.4, positions=(0.30, 0.55, 0.80))
add_bump(MAT_PAPER, scale=150.0, detail=3.0, strength=0.08, distance=0.0004)

MAT_PARCHMENT = basic_mat("Parchment", (0.56, 0.43, 0.25), roughness=0.78)
add_noise_color(MAT_PARCHMENT,
                 [(0.40, 0.29, 0.15), (0.56, 0.43, 0.25), (0.68, 0.55, 0.35)],
                 scale=18.0, detail=8.0, distortion=1.0, positions=(0.30, 0.55, 0.80))
add_bump(MAT_PARCHMENT, scale=100.0, detail=4.0, strength=0.12, distance=0.0006)

MAT_INK = basic_mat("InkSepia", (0.035, 0.020, 0.012), roughness=0.60)
MAT_DIAL_CREAM = basic_mat("DialCream", (0.72, 0.62, 0.44), roughness=0.55)
MAT_RIBBON = basic_mat("RibbonCrimson", (0.28, 0.015, 0.02), roughness=0.35, sheen=0.3)
MAT_EBONY = wood_mat("Ebony",
                      [(0.006, 0.004, 0.003), (0.018, 0.011, 0.008), (0.045, 0.028, 0.018)],
                      scale=20.0, grain=(1.0, 3.0, 1.0), rough=0.22, coat=0.4,
                      bump_scale=90.0, bump_strength=0.06, bump_dist=0.0006)
MAT_QUILL = basic_mat("QuillShaft", (0.78, 0.70, 0.55), roughness=0.40)
MAT_FEATHER = basic_mat("FeatherSlate", (0.035, 0.055, 0.085), roughness=0.45, sheen=0.35)

MAT_WAX = basic_mat("CandleWax", (0.88, 0.76, 0.55), roughness=0.34, coat=0.08)
try:
    _wax_bsdf = MAT_WAX.node_tree.nodes.get("Principled BSDF")
    _wax_bsdf.inputs["Subsurface Weight"].default_value = 0.25
    _wax_bsdf.inputs["Subsurface Radius"].default_value = (0.02, 0.01, 0.005)
    _wax_bsdf.inputs["Subsurface Scale"].default_value = 0.2
except Exception:
    pass
MAT_WAX_GLOW = basic_mat("WaxGlow", (0.95, 0.72, 0.40), roughness=0.30,
                          emission=(1.0, 0.45, 0.12), emission_strength=0.7)
MAT_WICK = basic_mat("WickChar", (0.015, 0.012, 0.010), roughness=0.90)
MAT_FLAME_OUT = emission_mat("FlameOuter", (1.0, 0.30, 0.04), 16.0)
MAT_FLAME_IN = emission_mat("FlameInner", (1.0, 0.72, 0.28), 40.0)

MAT_GLASS_DOME = glass_mat("GlassAmberDome", (0.93, 0.86, 0.72), roughness=0.02, ior=1.46)
MAT_GLASS_LENS = glass_mat("GlassClearLens", (0.88, 0.94, 1.0), roughness=0.008, ior=1.50)
MAT_INKGLASS = glass_mat("GlassInkBottle", (0.02, 0.03, 0.06), roughness=0.06, ior=1.52)

MAT_MERCURY = basic_mat("PlanetMercury", (0.28, 0.25, 0.22), metallic=0.7, roughness=0.35)
MAT_VENUS = basic_mat("PlanetVenus", (0.82, 0.65, 0.38), metallic=0.15, roughness=0.25, coat=0.5)
MAT_EARTH = basic_mat("PlanetEarth", (0.02, 0.08, 0.26), roughness=0.18, coat=0.7)
add_noise_color(MAT_EARTH,
                 [(0.015, 0.05, 0.16), (0.025, 0.10, 0.28), (0.05, 0.22, 0.30)],
                 scale=90.0, detail=6.0, distortion=1.2, positions=(0.35, 0.55, 0.70))
MAT_MARS = basic_mat("PlanetMars", (0.33, 0.055, 0.025), metallic=0.1, roughness=0.36, coat=0.3)
MAT_JUPITER = basic_mat("PlanetJupiter", (0.72, 0.56, 0.36), roughness=0.28, coat=0.5)
add_noise_color(MAT_JUPITER,
                 [(0.42, 0.24, 0.12), (0.72, 0.56, 0.36), (0.88, 0.78, 0.58)],
                 scale=70.0, detail=5.0, distortion=2.0, positions=(0.35, 0.55, 0.70),
                 mapping=(1.0, 1.0, 3.5))
MAT_SATURN = basic_mat("PlanetSaturn", (0.80, 0.68, 0.46), metallic=0.15, roughness=0.28, coat=0.5)
MAT_MOON = basic_mat("MoonSilver", (0.48, 0.48, 0.52), metallic=0.35, roughness=0.40)
MAT_SATURN_RING = basic_mat("SaturnRing", (0.75, 0.60, 0.38), metallic=0.5, roughness=0.25, coat=0.2)
MAT_SUN = basic_mat("SunGold", (1.0, 0.62, 0.16), metallic=1.0, roughness=0.14,
                     emission=(1.0, 0.42, 0.06), emission_strength=4.5)

MAT_WALL = basic_mat("WallPlaster", (0.035, 0.032, 0.034), roughness=0.90)
add_noise_color(MAT_WALL,
                 [(0.020, 0.020, 0.025), (0.036, 0.032, 0.034), (0.060, 0.050, 0.045)],
                 scale=5.0, detail=8.0, distortion=1.0, positions=(0.30, 0.55, 0.78))
add_bump(MAT_WALL, scale=30.0, detail=4.0, strength=0.35, distance=0.006)

MAT_SKY = sky_mat("NightSky", (0.008, 0.018, 0.055), (0.025, 0.050, 0.130), 1.0)
MAT_MOON_EMIT = emission_mat("MoonEmission", (0.55, 0.72, 1.0), 3.5)
MAT_STAR = emission_mat("StarEmission", (0.75, 0.85, 1.0), 9.0)
MAT_DUST_WARM = emission_mat("DustWarm", (1.0, 0.52, 0.18), 3.0)
MAT_DUST_COOL = emission_mat("DustCool", (0.55, 0.70, 1.0), 2.2)

# ----------------------------------------------------------------------------
# Geometry helpers
# ----------------------------------------------------------------------------
def finish_bm(bm, name, mat=None, loc=(0.0, 0.0, 0.0), rot=(0.0, 0.0, 0.0),
               smooth="none", bevel=0.0, bevel_segments=2, recalc=True):
    if recalc:
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.normal_update()
    if smooth == "all":
        for f in bm.faces:
            f.smooth = True
    elif smooth == "sides":
        for f in bm.faces:
            f.smooth = abs(f.normal.z) < 0.5
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    if mat is not None:
        mesh.materials.append(mat)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = loc
    obj.rotation_euler = rot
    scene.collection.objects.link(obj)
    if bevel > 0.0:
        mod = obj.modifiers.new("Bevel", "BEVEL")
        mod.width = bevel
        mod.segments = bevel_segments
        mod.limit_method = 'ANGLE'
        mod.angle_limit = math.radians(35.0)
    return obj


def make_box(name, size, loc, mat, rot=(0.0, 0.0, 0.0), bevel=0.0, bevel_segments=2,
              smooth="none"):
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector(size), verts=list(bm.verts))
    return finish_bm(bm, name, mat, loc, rot, smooth, bevel, bevel_segments)


def make_cylinder(name, radius, depth, loc, mat, radius2=None, segments=32,
                   rot=(0.0, 0.0, 0.0), smooth="sides", bevel=0.0, bevel_segments=2):
    bm = bmesh.new()
    r2 = radius if radius2 is None else radius2
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segments,
                           radius1=radius, radius2=r2, depth=depth)
    return finish_bm(bm, name, mat, loc, rot, smooth, bevel, bevel_segments)


def make_sphere(name, radius, loc, mat, scale=(1.0, 1.0, 1.0), rot=(0.0, 0.0, 0.0),
                 segs=24, rings=12, smooth="all"):
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=segs, v_segments=rings, radius=radius)
    if scale != (1.0, 1.0, 1.0):
        bmesh.ops.scale(bm, vec=Vector(scale), verts=list(bm.verts))
    return finish_bm(bm, name, mat, loc, rot, smooth)


def make_torus(name, major_r, minor_r, loc, mat, rot=(0.0, 0.0, 0.0),
                major_seg=48, minor_seg=10, scale=(1.0, 1.0, 1.0)):
    bm = bmesh.new()
    verts = []
    for i in range(major_seg):
        a = 2.0 * math.pi * i / major_seg
        ca = math.cos(a)
        sa = math.sin(a)
        for j in range(minor_seg):
            b = 2.0 * math.pi * j / minor_seg
            rr = major_r + minor_r * math.cos(b)
            verts.append(bm.verts.new((rr * ca, rr * sa, minor_r * math.sin(b))))
    for i in range(major_seg):
        ni = (i + 1) % major_seg
        for j in range(minor_seg):
            nj = (j + 1) % minor_seg
            bm.faces.new((verts[i * minor_seg + j],
                           verts[ni * minor_seg + j],
                           verts[ni * minor_seg + nj],
                           verts[i * minor_seg + nj]))
    if scale != (1.0, 1.0, 1.0):
        bmesh.ops.scale(bm, vec=Vector(scale), verts=list(bm.verts))
    return finish_bm(bm, name, mat, loc, rot, "all")


def rod(name, p1, p2, radius, mat, segments=10, radius2=None):
    p1 = Vector(p1)
    p2 = Vector(p2)
    d = p2 - p1
    length = d.length
    if length < 1e-6:
        return None
    bm = bmesh.new()
    r2 = radius if radius2 is None else radius2
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=segments,
                           radius1=radius, radius2=r2, depth=length)
    bm.normal_update()
    for f in bm.faces:
        f.smooth = abs(f.normal.z) < 0.5
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    mesh.materials.append(mat)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = (p1 + p2) * 0.5
    obj.rotation_mode = 'QUATERNION'
    obj.rotation_quaternion = Vector((0.0, 0.0, 1.0)).rotation_difference(d.normalized())
    scene.collection.objects.link(obj)
    return obj


def lathe(name, profile, loc, mat, segments=64):
    bm = bmesh.new()
    rings = []
    for (r, z) in profile:
        if r <= 1e-6:
            rings.append([bm.verts.new((0.0, 0.0, z))])
        else:
            ring = []
            for i in range(segments):
                a = 2.0 * math.pi * i / segments
                ring.append(bm.verts.new((r * math.cos(a), r * math.sin(a), z)))
            rings.append(ring)
    for k in range(len(rings) - 1):
        a_ring = rings[k]
        b_ring = rings[k + 1]
        if len(a_ring) == 1 and len(b_ring) > 1:
            for i in range(segments):
                bm.faces.new((a_ring[0], b_ring[i], b_ring[(i + 1) % segments]))
        elif len(a_ring) > 1 and len(b_ring) == 1:
            for i in range(segments):
                bm.faces.new((a_ring[i], a_ring[(i + 1) % segments], b_ring[0]))
        elif len(a_ring) == 1 and len(b_ring) == 1:
            continue
        else:
            for i in range(segments):
                ni = (i + 1) % segments
                bm.faces.new((a_ring[i], a_ring[ni], b_ring[ni], b_ring[i]))
    return finish_bm(bm, name, mat, loc, smooth="all")


def make_gear(name, teeth, r_pitch, tooth_h, r_inner, thickness, loc, mat,
               hub_r=None, spokes=5, bevel=0.0012):
    bm = bmesh.new()
    r_tip = r_pitch + tooth_h
    r_root = r_pitch - tooth_h
    prof = []
    for t in range(teeth):
        a0 = 2.0 * math.pi * t / teeth
        pitch = 2.0 * math.pi / teeth
        prof.append((a0 + 0.00 * pitch, r_root))
        prof.append((a0 + 0.18 * pitch, r_tip))
        prof.append((a0 + 0.52 * pitch, r_tip))
        prof.append((a0 + 0.70 * pitch, r_root))
    n = len(prof)
    top_out = []
    bot_out = []
    top_in = []
    bot_in = []
    for (a, r) in prof:
        c = math.cos(a)
        s = math.sin(a)
        top_out.append(bm.verts.new((r * c, r * s, thickness * 0.5)))
        bot_out.append(bm.verts.new((r * c, r * s, -thickness * 0.5)))
        top_in.append(bm.verts.new((r_inner * c, r_inner * s, thickness * 0.5)))
        bot_in.append(bm.verts.new((r_inner * c, r_inner * s, -thickness * 0.5)))
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new((top_in[i], top_out[i], top_out[j], top_in[j]))
        bm.faces.new((bot_in[j], bot_out[j], bot_out[i], bot_in[i]))
        bm.faces.new((bot_out[i], bot_out[j], top_out[j], top_out[i]))
        bm.faces.new((bot_in[j], bot_in[i], top_in[i], top_in[j]))
    if hub_r is None:
        hub_r = max(r_inner * 0.45, 0.008)
    bmesh.ops.create_cone(bm, cap_ends=True, cap_tris=False, segments=20,
                           radius1=hub_r, radius2=hub_r, depth=thickness * 1.7)
    for k in range(spokes):
        ang = 2.0 * math.pi * k / spokes + 0.25
        length = max(r_inner - hub_r * 0.65, 0.012)
        width = max(hub_r * 0.50, 0.004)
        center = hub_r * 0.65 + length * 0.5
        m4 = (Matrix.Translation((center * math.cos(ang), center * math.sin(ang), 0.0))
              @ Matrix.Rotation(ang, 4, 'Z')
              @ Matrix.Diagonal((length, width, thickness * 0.72, 1.0)))
        bmesh.ops.create_cube(bm, size=1.0, matrix=m4)
    return finish_bm(bm, name, mat, loc=loc, smooth="none", bevel=bevel, bevel_segments=2)


def make_feather(name, base, tip, width, mat, side_hint=(1.0, 0.15, 0.0)):
    base = Vector(base)
    tip = Vector(tip)
    axis = tip - base
    an = axis.normalized()
    side = Vector(side_hint)
    side = side - an * side.dot(an)
    if side.length < 1e-5:
        side = Vector((1.0, 0.0, 0.0))
    side.normalize()
    bm = bmesh.new()
    n = 14
    left = []
    right = []
    for i in range(n + 1):
        t = i / n
        center = base + axis * t
        w = width * (math.sin(math.pi * t) ** 0.65) * (0.35 + 0.65 * t)
        left.append(bm.verts.new(center + side * w))
        right.append(bm.verts.new(center - side * w * 0.72))
    for i in range(n):
        bm.faces.new((left[i], left[i + 1], right[i + 1], right[i]))
    return finish_bm(bm, name, mat, smooth="all", recalc=False)


# ----------------------------------------------------------------------------
# Scene constants
# ----------------------------------------------------------------------------
DESK_TOP = 0.82
BLOTTER_TOP = DESK_TOP + 0.006

# ----------------------------------------------------------------------------
# Desk and blotter
# ----------------------------------------------------------------------------
make_box("DeskTop", (3.40, 1.95, 0.085), (0.0, 0.20, DESK_TOP - 0.0425),
          MAT_MAHOGANY_DESK, bevel=0.012, bevel_segments=3)
make_box("DeskBlotter", (0.86, 0.64, 0.006), (-0.16, 0.17, DESK_TOP + 0.003),
          MAT_LEATHER_GREEN, bevel=0.003, bevel_segments=2)

# gold tooling on blotter
make_box("BlotterLine_Front", (0.828, 0.004, 0.0008), (-0.16, -0.134, BLOTTER_TOP + 0.0004),
          MAT_BRASS_BRIGHT)
make_box("BlotterLine_Back", (0.828, 0.004, 0.0008), (-0.16, 0.474, BLOTTER_TOP + 0.0004),
          MAT_BRASS_BRIGHT)
make_box("BlotterLine_Left", (0.004, 0.604, 0.0008), (-0.574, 0.17, BLOTTER_TOP + 0.0004),
          MAT_BRASS_BRIGHT)
make_box("BlotterLine_Right", (0.004, 0.604, 0.0008), (0.254, 0.17, BLOTTER_TOP + 0.0004),
          MAT_BRASS_BRIGHT)

# ----------------------------------------------------------------------------
# Room wall, tall window, night sky, moon and stars
# ----------------------------------------------------------------------------
WALL_Y = 1.55
make_box("Wall_Left", (2.70, 0.10, 3.20), (-0.85, WALL_Y, 1.60), MAT_WALL)
make_box("Wall_Right", (1.18, 0.10, 3.20), (1.81, WALL_Y, 1.60), MAT_WALL)
make_box("Wall_Bottom", (0.72, 0.10, 0.92), (0.86, WALL_Y, 0.46), MAT_WALL)
make_box("Wall_Top", (0.72, 0.10, 0.85), (0.86, WALL_Y, 2.775), MAT_WALL)

make_box("Window_TrimLeft", (0.06, 0.08, 1.49), (0.505, 1.51, 1.635),
          MAT_WALNUT_DARK, bevel=0.004)
make_box("Window_TrimRight", (0.06, 0.08, 1.49), (1.215, 1.51, 1.635),
          MAT_WALNUT_DARK, bevel=0.004)
make_box("Window_TrimTop", (0.77, 0.08, 0.06), (0.86, 1.51, 2.345),
          MAT_WALNUT_DARK, bevel=0.004)
make_box("Window_Sill", (0.86, 0.12, 0.06), (0.86, 1.49, 0.905),
          MAT_WALNUT_DARK, bevel=0.005)

for i, mx in enumerate((0.74, 0.98)):
    make_box("Window_MullionV_%d" % i, (0.028, 0.035, 1.40), (mx, 1.53, 1.64),
              MAT_WALNUT_DARK, bevel=0.002)
for i, mz in enumerate((1.16, 1.49)):
    make_box("Window_MullionH_%d" % i, (0.69, 0.035, 0.028), (0.86, 1.53, mz),
              MAT_WALNUT_DARK, bevel=0.002)

make_box("NightSky", (2.40, 0.01, 2.40), (0.86, 3.30, 1.75), MAT_SKY)
moon = make_sphere("Moon", 0.13, (0.82, 3.15, 1.70), MAT_MOON_EMIT, segs=32, rings=16)
moon.visible_shadow = False

# stars
bm_stars = bmesh.new()
for i in range(38):
    sx = random.uniform(0.48, 1.30)
    sz = random.uniform(1.00, 2.15)
    if (sx - 0.82) ** 2 + (sz - 1.70) ** 2 < 0.18 ** 2:
        continue
    sr = random.uniform(0.0045, 0.0085)
    bmesh.ops.create_icosphere(bm_stars, subdivisions=1, radius=sr,
                                matrix=Matrix.Translation((sx, 3.12, sz)))
stars_obj = finish_bm(bm_stars, "Stars", MAT_STAR, smooth="all")
stars_obj.visible_shadow = False

# spyglass on windowsill
rod("Spyglass_Eyepiece", (0.72, 1.44, 0.950), (0.79, 1.44, 0.956),
    0.011, MAT_BRASS_BRIGHT, segments=16, radius2=0.014)
rod("Spyglass_MainTube", (0.79, 1.44, 0.956), (0.97, 1.44, 0.966),
    0.021, MAT_BRASS, segments=24, radius2=0.019)
rod("Spyglass_FrontTube", (0.97, 1.44, 0.966), (1.10, 1.44, 0.974),
    0.015, MAT_BRASS_BRIGHT, segments=20, radius2=0.013)
rod("Spyglass_Band", (0.86, 1.44, 0.960), (0.90, 1.44, 0.962),
    0.0225, MAT_LEATHER_OX, segments=24)

# ----------------------------------------------------------------------------
# Orrery
# ----------------------------------------------------------------------------
OX, OY, OZ = -0.10, 0.14, BLOTTER_TOP


def op(x=0.0, y=0.0, z=0.0):
    return (OX + x, OY + y, OZ + z)


make_cylinder("Orrery_WoodBase", 0.285, 0.030, op(0, 0, 0.015),
               MAT_MAHOGANY_SMALL, segments=64, bevel=0.006, bevel_segments=3)
make_torus("Orrery_BrassRim", 0.281, 0.006, op(0, 0, 0.030),
            MAT_BRASS, major_seg=64, minor_seg=10)
make_cylinder("Orrery_BrassPlate", 0.244, 0.020, op(0, 0, 0.040),
               MAT_BRASS, segments=64, bevel=0.003)

make_torus("Orrery_DialRingOuter", 0.232, 0.0014, op(0, 0, 0.0508),
            MAT_BRONZE_DARK, major_seg=64, minor_seg=6)
make_torus("Orrery_DialRingMid", 0.207, 0.0011, op(0, 0, 0.0508),
            MAT_BRONZE_DARK, major_seg=64, minor_seg=6)
make_torus("Orrery_DialRingInner", 0.196, 0.0008, op(0, 0, 0.0508),
            MAT_BRONZE_DARK, major_seg=64, minor_seg=6)

# engraved dial ticks
bm_ticks = bmesh.new()
for i in range(48):
    a = 2.0 * math.pi * i / 48.0
    long_tick = (i % 4 == 0)
    radial_len = 0.020 if long_tick else 0.011
    width = 0.0030 if long_tick else 0.0017
    rad = 0.2195
    m4 = (Matrix.Translation((rad * math.cos(a), rad * math.sin(a), 0.0508))
          @ Matrix.Rotation(a, 4, 'Z')
          @ Matrix.Diagonal((radial_len, width, 0.0014, 1.0)))
    bmesh.ops.create_cube(bm_ticks, size=1.0, matrix=m4)
finish_bm(bm_ticks, "Orrery_DialTicks", MAT_BRONZE_DARK, loc=(OX, OY, OZ))

# interlocking gears
gear_specs = [
    ("Orrery_GearA", 26, 0.088, 0.0065, 0.055, 0.012, (-0.140, -0.055, 0.0580), 5),
    ("Orrery_GearB", 20, 0.065, 0.0058, 0.042, 0.011, (0.012, -0.105, 0.0575), 5),
    ("Orrery_GearC", 17, 0.056, 0.0052, 0.036, 0.010, (0.127, -0.060, 0.0570), 4),
    ("Orrery_GearD", 14, 0.048, 0.0046, 0.030, 0.009, (0.157, 0.042, 0.0565), 4),
]
for gname, teeth, rp, th, ri, thick, (gx, gy, gz), spokes in gear_specs:
    make_gear(gname, teeth, rp, th, ri, thick, op(gx, gy, gz), MAT_BRASS,
               hub_r=max(ri * 0.42, 0.009), spokes=spokes)
    make_cylinder(gname + "_Pin", 0.0055, 0.028, op(gx, gy, 0.064),
                   MAT_STEEL, segments=16)
    make_sphere(gname + "_PinCap", 0.0065, op(gx, gy, 0.078),
                 MAT_BRASS_BRIGHT, segs=16, rings=8)

# central column
make_cylinder("Orrery_ColumnFoot", 0.062, 0.030, op(0, 0, 0.065),
               MAT_BRASS, segments=48, bevel=0.004)
make_cylinder("Orrery_ColumnShaft", 0.022, 0.185, op(0, 0, 0.1725),
               MAT_BRASS, segments=32)
make_cylinder("Orrery_Capital", 0.040, 0.020, op(0, 0, 0.275),
               MAT_BRASS, segments=32, bevel=0.003)
make_cylinder("Orrery_SunPost", 0.007, 0.016, op(0, 0, 0.293),
               MAT_BRASS_BRIGHT, segments=16)
make_sphere("Orrery_Sun", 0.028, op(0, 0, 0.318), MAT_SUN, segs=32, rings=16)
make_torus("Orrery_EclipticRing", 0.074, 0.0022, op(0, 0, 0.318),
            MAT_BRASS_BRIGHT,
            rot=(math.radians(22.0), math.radians(8.0), math.radians(30.0)),
            major_seg=48, minor_seg=8)
make_torus("Orrery_EclipticRing2", 0.092, 0.0015, op(0, 0, 0.318),
            MAT_BRASS,
            rot=(math.radians(-18.0), math.radians(12.0), math.radians(-25.0)),
            major_seg=48, minor_seg=6)

# arms and planets
arm_defs = [
    dict(n="Mercury", h=0.150, L=0.090, a=120.0, r=0.010, mat=MAT_MERCURY, counter=0.034, post=0.010),
    dict(n="Venus", h=0.172, L=0.130, a=15.0, r=0.015, mat=MAT_VENUS, counter=0.038, post=0.012),
    dict(n="Earth", h=0.194, L=0.165, a=300.0, r=0.018, mat=MAT_EARTH, counter=0.040, post=0.013, moon=True),
    dict(n="Mars", h=0.216, L=0.195, a=75.0, r=0.014, mat=MAT_MARS, counter=0.042, post=0.012),
    dict(n="Jupiter", h=0.238, L=0.225, a=210.0, r=0.025, mat=MAT_JUPITER, counter=0.044, post=0.015),
    dict(n="Saturn", h=0.260, L=0.205, a=330.0, r=0.021, mat=MAT_SATURN, counter=0.044, post=0.014, ring=True),
]
for d in arm_defs:
    n = d["n"]
    h = d["h"]
    L = d["L"]
    r = d["r"]
    ang = math.radians(d["a"])
    dx = math.cos(ang)
    dy = math.sin(ang)
    counter = d["counter"]
    post = d["post"]

    rod("Orrery_%s_Arm" % n, op(0, 0, h), op(dx * L, dy * L, h),
        0.0034, MAT_BRASS_BRIGHT, segments=10, radius2=0.0028)
    rod("Orrery_%s_Counter" % n, op(0, 0, h + 0.002),
        op(-dx * counter, -dy * counter, h + 0.002),
        0.0022, MAT_BRASS_BRIGHT, segments=8)
    make_sphere("Orrery_%s_Weight" % n, 0.0075,
                 op(-dx * counter, -dy * counter, h + 0.002),
                 MAT_BRASS_BRIGHT, segs=16, rings=8)
    make_cylinder("Orrery_%s_Collar" % n, 0.030, 0.008, op(0, 0, h),
                   MAT_BRASS_BRIGHT, segments=24, bevel=0.001)
    make_cylinder("Orrery_%s_Post" % n, 0.0026, post,
                   op(dx * L, dy * L, h + post * 0.5),
                   MAT_BRASS_BRIGHT, segments=10)

    pz = h + post + r * 0.85
    make_sphere("Orrery_%s_Planet" % n, r, op(dx * L, dy * L, pz),
                 d["mat"], segs=28, rings=14)

    if d.get("moon"):
        ma = ang + math.radians(70.0)
        mx = dx * L + math.cos(ma) * 0.036
        my = dy * L + math.sin(ma) * 0.036
        mz = pz + 0.004
        rod("Orrery_Earth_MoonRod", op(dx * L, dy * L, pz), op(mx, my, mz),
            0.0020, MAT_BRASS_BRIGHT, segments=8)
        make_sphere("Orrery_Earth_Moon", 0.006, op(mx, my, mz),
                     MAT_MOON, segs=16, rings=8)

    if d.get("ring"):
        make_torus("Orrery_%s_Ring" % n, r * 1.55, 0.0042,
                    op(dx * L, dy * L, pz), MAT_SATURN_RING,
                    rot=(math.radians(24.0), math.radians(12.0), 0.0),
                    major_seg=32, minor_seg=8)

# ----------------------------------------------------------------------------
# Glass dome
# ----------------------------------------------------------------------------
DX, DY = 0.54, 0.36
make_cylinder("Dome_WoodBase", 0.158, 0.022, (DX, DY, DESK_TOP + 0.011),
               MAT_MAHOGANY_SMALL, segments=64, bevel=0.004)
make_torus("Dome_BrassRim", 0.155, 0.005, (DX, DY, DESK_TOP + 0.022),
            MAT_BRASS, major_seg=64, minor_seg=10)
make_torus("Dome_GlassSeat", 0.142, 0.003, (DX, DY, DESK_TOP + 0.024),
            MAT_BRASS_BRIGHT, major_seg=64, minor_seg=8)

dome_profile = [
    (0.140, 0.000), (0.140, 0.095), (0.136, 0.130), (0.125, 0.165),
    (0.108, 0.195), (0.086, 0.220), (0.062, 0.238), (0.034, 0.249),
    (0.000, 0.253)
]
dome = lathe("Dome_Glass", dome_profile, (DX, DY, DESK_TOP + 0.022),
              MAT_GLASS_DOME, segments=64)
dome_mod = dome.modifiers.new("Solidify", "SOLIDIFY")
dome_mod.thickness = 0.0035
dome_mod.offset = -1.0
dome_mod.use_rim = True
make_sphere("Dome_Knob", 0.013, (DX, DY, DESK_TOP + 0.022 + 0.253 + 0.009),
             MAT_BRASS_BRIGHT, segs=24, rings=12)

make_cylinder("Dome_InnerStand", 0.016, 0.020, (DX, DY, DESK_TOP + 0.022 + 0.010),
               MAT_BRASS_BRIGHT, segments=24, bevel=0.002)
make_sphere("Dome_InnerGlobe", 0.026, (DX, DY, DESK_TOP + 0.022 + 0.045),
             MAT_DIAL_CREAM, segs=24, rings=12)
make_torus("Dome_InnerRing", 0.036, 0.0022, (DX, DY, DESK_TOP + 0.022 + 0.045),
            MAT_BRASS_BRIGHT,
            rot=(math.radians(25.0), math.radians(15.0), 0.0),
            major_seg=32, minor_seg=6)

# ----------------------------------------------------------------------------
# Candle
# ----------------------------------------------------------------------------
CX, CY = -0.70, -0.10
make_cylinder("Candle_Dish", 0.075, 0.010, (CX, CY, DESK_TOP + 0.005),
               MAT_BRASS, segments=48, bevel=0.003)
make_torus("Candle_DishRim", 0.073, 0.004, (CX, CY, DESK_TOP + 0.010),
            MAT_BRASS_BRIGHT, major_seg=48, minor_seg=8)
make_cylinder("Candle_Cup", 0.032, 0.018, (CX, CY, DESK_TOP + 0.019),
               MAT_BRASS, segments=32, bevel=0.002)

make_cylinder("Candle_Wax", 0.023, 0.230, (CX, CY, 0.848 + 0.115),
               MAT_WAX, radius2=0.0215, segments=40, bevel=0.002)
make_cylinder("Candle_MeltPool", 0.019, 0.003, (CX, CY, 1.0795),
               MAT_WAX_GLOW, segments=32)
make_cylinder("Candle_Wick", 0.0014, 0.018, (CX, CY, 1.086),
               MAT_WICK, segments=8)

for i, (a, zz, rr) in enumerate([
    (0.4, 1.062, 0.0050), (1.5, 1.050, 0.0045), (2.7, 1.068, 0.0055),
    (3.9, 1.055, 0.0048), (5.2, 1.064, 0.0052)
]):
    px = CX + 0.022 * math.cos(a)
    py = CY + 0.022 * math.sin(a)
    make_sphere("Candle_Drip_%d" % i, rr, (px, py, zz),
                 MAT_WAX, scale=(1.0, 1.0, 2.4), segs=16, rings=8)

flame_outer = make_sphere("Candle_FlameOuter", 0.012, (CX, CY, 1.112),
                           MAT_FLAME_OUT, scale=(1.0, 1.0, 2.7), segs=20, rings=10)
flame_outer.visible_shadow = False
flame_inner = make_sphere("Candle_FlameInner", 0.0065, (CX, CY, 1.109),
                           MAT_FLAME_IN, scale=(1.0, 1.0, 2.3), segs=16, rings=8)
flame_inner.visible_shadow = False

make_torus("Candle_Handle", 0.028, 0.0045, (CX - 0.083, CY, DESK_TOP + 0.032),
            MAT_BRASS, rot=(math.radians(90.0), 0.0, 0.0),
            major_seg=32, minor_seg=8)

# ----------------------------------------------------------------------------
# Leather journal
# ----------------------------------------------------------------------------
JX, JY = 0.50, -0.12
JA = math.radians(-14.0)


def jp(x, y, z):
    ca = math.cos(JA)
    sa = math.sin(JA)
    return (JX + x * ca - y * sa, JY + x * sa + y * ca, DESK_TOP + z)


make_box("Journal_BackCover", (0.33, 0.25, 0.008), jp(0, 0, 0.004),
          MAT_LEATHER_OX, rot=(0, 0, JA), bevel=0.003)
make_box("Journal_Pages", (0.305, 0.228, 0.034), jp(0, 0, 0.025),
          MAT_PAPER, rot=(0, 0, JA), bevel=0.0012)
make_box("Journal_FrontCover", (0.33, 0.25, 0.008), jp(0, 0, 0.046),
          MAT_LEATHER_OX, rot=(0, 0, JA), bevel=0.003)
make_cylinder("Journal_Spine", 0.026, 0.25, jp(-0.165, 0, 0.025),
               MAT_LEATHER_OX, rot=(math.radians(90.0), 0.0, JA),
               segments=24, bevel=0.002)

for i, (sx, sy) in enumerate([(-1, -1), (1, -1), (-1, 1), (1, 1)]):
    make_box("Journal_Corner_%d" % i, (0.035, 0.035, 0.003),
              jp(sx * 0.140, sy * 0.105, 0.0504),
              MAT_BRASS_BRIGHT, rot=(0, 0, JA), bevel=0.001)

make_torus("Journal_MedallionRing", 0.026, 0.0028, jp(0, 0, 0.0508),
            MAT_BRASS_BRIGHT, rot=(0, 0, JA), major_seg=32, minor_seg=8)
make_sphere("Journal_MedallionSun", 0.012, jp(0, 0, 0.0508),
             MAT_BRASS_BRIGHT, scale=(1.0, 1.0, 0.35), rot=(0, 0, JA),
             segs=20, rings=10)
make_box("Journal_Ribbon", (0.012, 0.13, 0.0012), jp(0.065, -0.055, 0.0506),
          MAT_RIBBON, rot=(0, 0, JA + 0.03))

# ----------------------------------------------------------------------------
# Star chart
# ----------------------------------------------------------------------------
CPX, CPY = 0.32, -0.45
CA = math.radians(6.0)


def cp(x, y, z):
    ca = math.cos(CA)
    sa = math.sin(CA)
    return (CPX + x * ca - y * sa, CPY + x * sa + y * ca, DESK_TOP + z)


make_box("StarChart_Paper", (0.32, 0.22, 0.0012), (CPX, CPY, DESK_TOP + 0.0006),
          MAT_PARCHMENT, rot=(0, 0, CA))

for i, rr in enumerate((0.038, 0.070, 0.096)):
    make_torus("StarChart_Ring_%d" % i, rr, 0.0007,
                cp(0, 0, 0.0018), MAT_INK, rot=(0, 0, CA),
                major_seg=48, minor_seg=4)

bm_lines = bmesh.new()
for k in range(8):
    a = k * math.pi / 8.0 + 0.1
    m4 = (Matrix.Translation((0.0, 0.0, 0.0))
          @ Matrix.Rotation(CA + a, 4, 'Z')
          @ Matrix.Diagonal((0.19, 0.0007, 0.0004, 1.0)))
    bmesh.ops.create_cube(bm_lines, size=1.0, matrix=m4)
finish_bm(bm_lines, "StarChart_Lines", MAT_INK,
           loc=(CPX, CPY, DESK_TOP + 0.0018))

bm_starchart_stars = bmesh.new()
for i in range(24):
    sx = random.uniform(-0.105, 0.105)
    sy = random.uniform(-0.070, 0.070)
    if sx * sx + sy * sy > 0.100 * 0.100:
        continue
    sr = random.uniform(0.0013, 0.0024)
    bmesh.ops.create_icosphere(bm_starchart_stars, subdivisions=1, radius=sr,
                                matrix=Matrix.Translation((sx, sy, 0.0)))
finish_bm(bm_starchart_stars, "StarChart_Stars", MAT_BRASS_BRIGHT,
           loc=(CPX, CPY, DESK_TOP + 0.0019), smooth="all")

# ----------------------------------------------------------------------------
# Magnifying glass
# ----------------------------------------------------------------------------
LX, LY, LZ = 0.31, -0.40, DESK_TOP + 0.016
HA = math.radians(-35.0)

make_torus("Magnifier_Ring", 0.072, 0.007, (LX, LY, LZ),
            MAT_BRASS_BRIGHT, major_seg=48, minor_seg=12)
mag_lens = make_sphere("Magnifier_Lens", 0.070, (LX, LY, LZ),
                        MAT_GLASS_LENS, scale=(1.0, 1.0, 0.14),
                        segs=32, rings=16)
mag_lens.visible_shadow = False

hx = math.cos(HA)
hy = math.sin(HA)
rod("Magnifier_Ferrule",
    (LX + hx * 0.080, LY + hy * 0.080, LZ),
    (LX + hx * 0.108, LY + hy * 0.108, LZ),
    0.014, MAT_BRASS_BRIGHT, segments=16, radius2=0.013)
rod("Magnifier_Handle",
    (LX + hx * 0.108, LY + hy * 0.108, LZ),
    (LX + hx * 0.250, LY + hy * 0.250, LZ),
    0.012, MAT_EBONY, segments=20, radius2=0.016)
make_sphere("Magnifier_Finial", 0.016,
             (LX + hx * 0.256, LY + hy * 0.256, LZ),
             MAT_BRASS_BRIGHT, segs=20, rings=10)

# ----------------------------------------------------------------------------
# Pocket compass (foreground)
# ----------------------------------------------------------------------------
PX, PY = -0.42, -0.48
make_cylinder("Compass_Case", 0.058, 0.016, (PX, PY, DESK_TOP + 0.008),
               MAT_BRASS, segments=48, bevel=0.003)
make_cylinder("Compass_Dial", 0.050, 0.003, (PX, PY, DESK_TOP + 0.0175),
               MAT_DIAL_CREAM, segments=48)
make_torus("Compass_Rim", 0.056, 0.003, (PX, PY, DESK_TOP + 0.0165),
            MAT_BRASS_BRIGHT, major_seg=48, minor_seg=8)
make_box("Compass_Needle", (0.006, 0.070, 0.0015), (PX, PY, DESK_TOP + 0.0195),
          MAT_STEEL, rot=(0, 0, 0.7))
make_sphere("Compass_Pivot", 0.007, (PX, PY, DESK_TOP + 0.0205),
             MAT_BRASS_BRIGHT, segs=16, rings=8)
comp_glass = make_sphere("Compass_Glass", 0.050, (PX, PY, DESK_TOP + 0.020),
                          MAT_GLASS_LENS, scale=(1.0, 1.0, 0.10),
                          segs=32, rings=12)
comp_glass.visible_shadow = False

bm_compticks = bmesh.new()
for i in range(12):
    a = 2.0 * math.pi * i / 12.0
    m4 = (Matrix.Translation((0.043 * math.cos(a), 0.043 * math.sin(a), 0.0))
          @ Matrix.Rotation(a, 4, 'Z')
          @ Matrix.Diagonal((0.008 if i % 3 == 0 else 0.005, 0.0015, 0.0004, 1.0)))
    bmesh.ops.create_cube(bm_compticks, size=1.0, matrix=m4)
finish_bm(bm_compticks, "Compass_Ticks", MAT_INK,
           loc=(PX, PY, DESK_TOP + 0.0192))

# ----------------------------------------------------------------------------
# Background books, inkwell and quill
# ----------------------------------------------------------------------------
BX1, BY1 = -0.86, 0.47
BA1 = 0.14
make_box("Book1_BottomCover", (0.30, 0.21, 0.007), (BX1, BY1, DESK_TOP + 0.0035),
          MAT_LEATHER_GREEN, rot=(0, 0, BA1), bevel=0.002)
make_box("Book1_Pages", (0.285, 0.195, 0.040), (BX1, BY1, DESK_TOP + 0.027),
          MAT_PAPER, rot=(0, 0, BA1), bevel=0.001)
make_box("Book1_TopCover", (0.30, 0.21, 0.007), (BX1, BY1, DESK_TOP + 0.0505),
          MAT_LEATHER_GREEN, rot=(0, 0, BA1), bevel=0.002)

BA2 = -0.22
make_box("Book2_BottomCover", (0.24, 0.17, 0.006), (BX1 + 0.02, BY1 - 0.01, DESK_TOP + 0.057),
          MAT_LEATHER_TAN, rot=(0, 0, BA2), bevel=0.002)
make_box("Book2_Pages", (0.228, 0.158, 0.032), (BX1 + 0.02, BY1 - 0.01, DESK_TOP + 0.076),
          MAT_PAPER, rot=(0, 0, BA2), bevel=0.001)
make_box("Book2_TopCover", (0.24, 0.17, 0.006), (BX1 + 0.02, BY1 - 0.01, DESK_TOP + 0.095),
          MAT_LEATHER_TAN, rot=(0, 0, BA2), bevel=0.002)

make_cylinder("Inkwell_Body", 0.030, 0.055, (-0.47, 0.53, DESK_TOP + 0.0275),
               MAT_INKGLASS, segments=32, bevel=0.003)
make_cylinder("Inkwell_Neck", 0.020, 0.014, (-0.47, 0.53, DESK_TOP + 0.062),
               MAT_BRASS, segments=24, bevel=0.002)
make_sphere("Inkwell_Knob", 0.009, (-0.47, 0.53, DESK_TOP + 0.074),
             MAT_BRASS_BRIGHT, segs=16, rings=8)

rod("Quill_Rachis", (-0.47, 0.53, 0.885), (-0.34, 0.57, 1.17),
    0.0022, MAT_QUILL, segments=8, radius2=0.0008)
make_feather("Quill_Vane", (-0.47, 0.53, 0.885), (-0.34, 0.57, 1.17),
              0.032, MAT_FEATHER)

# ----------------------------------------------------------------------------
# Dust motes
# ----------------------------------------------------------------------------
bm_warm = bmesh.new()
for i in range(40):
    if i < 22:
        x = CX + random.uniform(-0.28, 0.28)
        y = CY + random.uniform(-0.22, 0.28)
        z = 1.05 + random.uniform(-0.22, 0.22)
    else:
        x = random.uniform(-0.65, 0.15)
        y = random.uniform(-0.65, 0.10)
        z = random.uniform(0.90, 1.28)
    rr = random.uniform(0.0012, 0.0030)
    bmesh.ops.create_icosphere(bm_warm, subdivisions=1, radius=rr,
                                matrix=Matrix.Translation((x, y, z)))
dust_warm = finish_bm(bm_warm, "DustMotes_Warm", MAT_DUST_WARM, smooth="all")
dust_warm.visible_shadow = False

bm_cool = bmesh.new()
for i in range(48):
    t = random.uniform(0.05, 1.0)
    x = 0.82 + (0.05 - 0.82) * t + random.uniform(-0.22, 0.22)
    y = 1.25 + (0.15 - 1.25) * t + random.uniform(-0.18, 0.18)
    z = 1.45 + (1.05 - 1.45) * t + random.uniform(-0.20, 0.20)
    rr = random.uniform(0.0010, 0.0026)
    bmesh.ops.create_icosphere(bm_cool, subdivisions=1, radius=rr,
                                matrix=Matrix.Translation((x, y, z)))
dust_cool = finish_bm(bm_cool, "DustMotes_Cool", MAT_DUST_COOL, smooth="all")
dust_cool.visible_shadow = False

# ----------------------------------------------------------------------------
# Lights
# ----------------------------------------------------------------------------
candle_data = bpy.data.lights.new("CandleLight", type="POINT")
candle_data.energy = 30.0
candle_data.color = (1.0, 0.48, 0.16)
candle_data.shadow_soft_size = 0.035
candle_light = bpy.data.objects.new("CandleLight", candle_data)
candle_light.location = (CX, CY, 1.112)
scene.collection.objects.link(candle_light)


def add_area(name, loc, target, energy, color, size=0.5):
    ld = bpy.data.lights.new(name, type="AREA")
    ld.energy = energy
    ld.color = color
    ld.shape = 'DISK'
    ld.size = size
    ob = bpy.data.objects.new(name, ld)
    ob.location = loc
    d = Vector(target) - Vector(loc)
    ob.rotation_euler = d.to_track_quat('-Z', 'Y').to_euler()
    scene.collection.objects.link(ob)
    return ob


def add_spot(name, loc, target, energy, color, spot_size=0.78, blend=0.32, soft=0.09):
    ld = bpy.data.lights.new(name, type="SPOT")
    ld.energy = energy
    ld.color = color
    ld.spot_size = spot_size
    ld.spot_blend = blend
    ld.shadow_soft_size = soft
    ob = bpy.data.objects.new(name, ld)
    ob.location = loc
    d = Vector(target) - Vector(loc)
    ob.rotation_euler = d.to_track_quat('-Z', 'Y').to_euler()
    scene.collection.objects.link(ob)
    return ob


add_spot("Moonlight_Spot", (1.45, 2.55, 2.12), (-0.03, 0.10, 1.00),
         1000.0, (0.46, 0.62, 1.0), spot_size=0.78, blend=0.32, soft=0.09)
add_area("Moonlight_Fill", (0.75, 1.10, 1.55), (0.0, 0.10, 1.0),
          12.0, (0.45, 0.60, 1.0), size=0.55)
add_area("Candle_Bounce", (-0.35, -0.35, 1.12), (-0.08, 0.12, 1.0),
          3.0, (1.0, 0.55, 0.25), size=0.45)

# ----------------------------------------------------------------------------
# Hero camera
# ----------------------------------------------------------------------------
cam_data = bpy.data.cameras.new("HeroCamera")
cam_data.lens = 42.0
cam_data.sensor_width = 36.0
cam_data.clip_start = 0.05
cam_data.clip_end = 100.0
cam_obj = bpy.data.objects.new("HeroCamera", cam_data)
cam_obj.location = (0.22, -2.35, 1.40)
target = Vector((-0.06, 0.12, 1.02))
cam_obj.rotation_euler = (target - Vector(cam_obj.location)).to_track_quat('-Z', 'Y').to_euler()
scene.collection.objects.link(cam_obj)
scene.camera = cam_obj

cam_data.dof.use_dof = True
cam_data.dof.focus_distance = (Vector((-0.08, 0.10, 1.03)) - Vector(cam_obj.location)).length
cam_data.dof.aperture_fstop = 2.2
cam_data.dof.aperture_blades = 7
