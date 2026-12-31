"""Blender 3D 배경 (화면 없이 렌더). 주제마다 끊김 없이 반복되는 장면을 한 번만 그려 외장 SSD 에 둔다.

  Blender -b -P loops.py -- <종류> <출력 폴더> <가로> <세로> <프레임 수> [미리보기 프레임]
종류: chip(반도체) · network(AI 신경망) · coin(코인) · bars(증시) · globe(세계) · server(데이터센터)
모든 움직임이 한 바퀴(2π) 단위라 마지막 프레임 다음이 첫 프레임과 이어진다.
"""
import math
import random
import sys

import bpy

kind, out, W, H, N = sys.argv[sys.argv.index("--") + 1:][:5]
rest = sys.argv[sys.argv.index("--") + 6:]
W, H, N = int(W), int(H), int(N)
random.seed(7)
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
TAU = math.tau


def mat(name, color, emit=0.0, metal=0.0, rough=0.4):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Metallic"].default_value = metal
    b.inputs["Roughness"].default_value = rough
    if emit:
        b.inputs["Emission Color"].default_value = (*color, 1)
        b.inputs["Emission Strength"].default_value = emit
    return m


def box(loc, size, m, bevel=0.04):
    bpy.ops.mesh.primitive_cube_add(location=loc)
    o = bpy.context.object
    o.scale = [s / 2 for s in size]
    bpy.ops.object.transform_apply(scale=True)
    if bevel:
        b = o.modifiers.new("b", "BEVEL")
        b.width, b.segments = bevel, 3
    o.data.materials.append(m)
    return o


def ball(loc, r, m):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=r, location=loc, segments=24, ring_count=14)
    o = bpy.context.object
    bpy.ops.object.shade_smooth()
    o.data.materials.append(m)
    return o


def tube(a, b, r, m):
    from mathutils import Vector
    a, b = Vector(a), Vector(b)
    bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=(b - a).length, location=(a + b) / 2, vertices=8)
    o = bpy.context.object
    o.rotation_euler = (b - a).to_track_quat("Z", "Y").to_euler()
    o.data.materials.append(m)
    return o


def drive(o, path, fn, idx=-1):
    """한 바퀴 도는 값을 프레임마다 직접 심는다."""
    for f in range(0, N + 1, 3):
        v = fn(TAU * f / N)
        if idx >= 0:
            getattr(o, path)[idx] = v
            o.keyframe_insert(path, index=idx, frame=f + 1)
        else:
            setattr(o, path, v)
            o.keyframe_insert(path, frame=f + 1)


def light(loc, power, color, size=4):
    d = bpy.data.lights.new("a", "AREA")
    d.energy, d.color, d.size = power, color, size
    o = bpy.data.objects.new("a", d)
    sc.collection.objects.link(o)
    o.location = loc
    c = o.constraints.new("TRACK_TO")
    c.target = target
    return o


target = bpy.data.objects.new("t", None)
sc.collection.objects.link(target)
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
sc.collection.objects.link(cam)
sc.camera = cam
cam.constraints.new("TRACK_TO").target = target
cam.data.lens = 50 if H > W else 42
world = bpy.data.worlds.new("w")
sc.world = world
world.use_nodes = True
bgn = next(n for n in world.node_tree.nodes if n.type == "BACKGROUND")

BLUE, CYAN, GOLD, GREEN, RED = (.18, .28, 1), (.08, .8, 1), (1, .55, .08), (.06, .9, .45), (1, .14, .1)
dark = mat("dark", (.012, .016, .035), metal=.6, rough=.35)
dist, orbit, height = 9, .35, 5
bgn.inputs[0].default_value = (.004, .007, .02, 1)

if kind == "chip":
    box((0, 0, -.2), (16, 26, .2), mat("pcb", (.008, .02, .05), metal=.3, rough=.5), 0)
    box((0, 0, .12), (3.4, 3.4, .35), dark, .08)
    box((0, 0, .33), (2.2, 2.2, .1), mat("die", (.25, .3, .5), metal=1, rough=.18), .03)
    core = mat("core", CYAN, 6)
    for i in range(4):
        for j in range(4):
            box((-.72 + i * .48, -.72 + j * .48, .4), (.3, .3, .03), core, 0)
    tr = mat("trace", BLUE, 2.5)
    pulse = mat("pulse", CYAN, 22)
    for k in range(44):
        side, off = k % 4, -1.55 + (k // 4) * .31
        L1, L2 = random.uniform(1, 3.2), random.uniform(2, 7)
        s = 1 if side < 2 else -1
        p0, p1 = (off, s * 1.75), (off, s * (1.75 + L1))
        p2 = (off + math.copysign(L1 * .5, off), s * (1.75 + L1 + L1 * .5))
        p3 = (p2[0], p2[1] + s * L2)
        pts = [p0, p1, p2, p3]
        if side % 2:
            pts = [(y, x) for x, y in pts]
        for a, b in zip(pts, pts[1:]):
            tube((*a, -.08), (*b, -.08), .022, tr)
        if k % 2 == 0:
            o = ball((*pts[0], -.05), .06, pulse)
            ph = random.randint(0, N)
            for f in range(0, N + 1, 3):
                u = ((f + ph) % N) / N * 3
                i = min(2, int(u))
                q = u - i
                o.location = (pts[i][0] + (pts[i + 1][0] - pts[i][0]) * q, pts[i][1] + (pts[i + 1][1] - pts[i][1]) * q, -.05)
                o.keyframe_insert("location", frame=f + 1)
    for _ in range(26):
        x, y = random.uniform(-6, 6), random.uniform(-9, 9)
        if abs(x) > 2.6 or abs(y) > 2.6:
            box((x, y, .02), (random.uniform(.3, .9), random.uniform(.3, .9), random.uniform(.15, .4)), dark, .03)
    dist, height, orbit = 7.5, 7, .3
elif kind == "network":
    layers = [6, 9, 9, 6]
    nodes, node_m, line_m = [], [mat("n%d" % i, c, 7) for i, c in enumerate((CYAN, BLUE, (.5, .2, 1)))], mat("l", (.1, .2, .7), .8)
    for li, n in enumerate(layers):
        ring = []
        for i in range(n):
            a = TAU * i / n + li * .4
            r = 1.5 + .7 * (li % 2)
            p = (r * math.cos(a), r * math.sin(a), (li - 1.5) * 2.1)
            o = ball(p, .15, node_m[(li + i) % 3])
            for ax in range(3):
                pass
            ph = random.random() * TAU
            drive(o, "scale", lambda t, ph=ph: [1 + .45 * math.sin(2 * t + ph)] * 3)
            ring.append(p)
        nodes.append(ring)
    for A, B in zip(nodes, nodes[1:]):
        for a in A:
            for b in random.sample(B, 3):
                tube(a, b, .012, line_m)
                if random.random() < .5:
                    o, ph = ball(a, .05, node_m[0]), random.randint(0, N)
                    for f in range(0, N + 1, 3):
                        u = ((f + ph) % N) / N
                        o.location = [x + (y - x) * u for x, y in zip(a, b)]
                        o.keyframe_insert("location", frame=f + 1)
    dist, height, orbit = 9.5, 1.2, .8
elif kind == "coin":
    gold, edge = mat("gold", (1, .5, .08), metal=1, rough=.22), mat("edge", (1, .6, .15), 1.5, metal=1)
    font = None
    for i, (x, y, z, s) in enumerate([(0, 0, .3, 1.35), (-2.1, 2.2, 2.6, .7), (2.0, 2.6, -1.9, .75), (-1.9, 1.6, -2.5, .6), (1.9, 1.5, 3.2, .55)]):
        bpy.ops.mesh.primitive_cylinder_add(radius=1, depth=.17, vertices=96, location=(0, 0, 0))
        c = bpy.context.object
        b = c.modifiers.new("b", "BEVEL"); b.width, b.segments = .04, 4
        c.data.materials.append(gold)
        parts = [c]
        for sg in (1, -1):
            bpy.ops.mesh.primitive_torus_add(major_radius=.83, minor_radius=.022, location=(0, 0, sg * .088), major_segments=72)
            parts.append(bpy.context.object); parts[-1].data.materials.append(edge)
            cu = bpy.data.curves.new("t", "FONT"); cu.body = "B" if i % 2 == 0 else "$"
            cu.align_x, cu.align_y, cu.extrude, cu.size = "CENTER", "CENTER", .02, 1.25
            for fp in ("/System/Library/Fonts/Supplemental/Arial Bold.ttf",):
                font = font or bpy.data.fonts.load(fp)
            cu.font = font
            o = bpy.data.objects.new("t", cu); sc.collection.objects.link(o)
            o.location, o.rotation_euler = (0, 0, sg * .09), (0 if sg > 0 else math.pi, 0, 0)
            cu.materials.append(edge); parts.append(o)
        e = bpy.data.objects.new("e", None); sc.collection.objects.link(e)
        for p in parts:
            p.parent = e
        e.location, e.scale = (x, y, z), (s, s, s)
        ph = i * 1.3
        d = 1 if i % 2 == 0 else -1
        for f in range(0, N + 1, 3):
            t = TAU * f / N
            e.rotation_euler = (math.pi / 2, 0, d * t + ph)
            e.location = (x, y, z + .16 * math.sin(t + ph))
            e.keyframe_insert("rotation_euler", frame=f + 1); e.keyframe_insert("location", frame=f + 1)
    dust = mat("dust", GREEN, 9)
    for _ in range(50):
        o = ball((random.uniform(-4, 4), random.uniform(1, 7), random.uniform(-6, 6)), random.uniform(.015, .05), dust)
    dist, height, orbit = 8.5, .4, .12
elif kind == "bars":
    ms = [mat("u", (1, .03, .03), .55, rough=.3), mat("d", (.02, .12, 1), .8, rough=.3)]
    box((0, 0, -.1), (30, 30, .1), mat("fl", (.01, .012, .025), metal=.8, rough=.22), 0)
    for i in range(9):
        for j in range(6):
            h = .5 + 1.7 * abs(math.sin(i * .7 + j * 1.1)) + i * .14
            o = box((-3.6 + i * .9, j * 1.5 - 1.5, 0), (.5, .5, 1), ms[(i * 3 + j) % 5 == 0], .04)
            ph = i * .6 + j
            for f in range(0, N + 1, 3):
                z = h * (1 + .32 * math.sin(TAU * f / N + ph))
                o.scale[2], o.location[2] = z, z / 2
                o.keyframe_insert("scale", index=2, frame=f + 1); o.keyframe_insert("location", index=2, frame=f + 1)
    dist, height, orbit = 9.5, 4.2, .3
    target.location = (0, 1, 1.2)
elif kind == "globe":
    ball((0, 0, 0), 1.95, mat("sea", (.01, .03, .1), metal=.4, rough=.4))
    pt, arc = mat("pt", CYAN, 5), mat("arc", GOLD, 7)
    root = bpy.data.objects.new("r", None); sc.collection.objects.link(root)
    P = []
    for i in range(420):  # 피보나치 구
        z = 1 - 2 * (i + .5) / 420
        a = i * 2.399963
        r = math.sqrt(1 - z * z)
        p = (2 * r * math.cos(a), 2 * r * math.sin(a), 2 * z)
        P.append(p)
        if math.sin(p[0] * 1.9) + math.cos(p[1] * 1.6 + p[2]) > .1:
            bpy.ops.mesh.primitive_ico_sphere_add(radius=.032, location=p, subdivisions=1)
            o = bpy.context.object; o.data.materials.append(pt); o.parent = root
    for _ in range(14):
        a, b = random.sample(P, 2)
        cu = bpy.data.curves.new("a", "CURVE"); cu.dimensions, cu.bevel_depth = "3D", .012
        sp = cu.splines.new("POLY"); sp.points.add(24)
        for k in range(25):
            u = k / 24
            v = [x + (y - x) * u for x, y in zip(a, b)]
            L = math.sqrt(sum(x * x for x in v)) or 1
            h = 2 + .75 * math.sin(math.pi * u)
            sp.points[k].co = (*[x / L * h for x in v], 1)
        cu.materials.append(arc)
        o = bpy.data.objects.new("a", cu); sc.collection.objects.link(o); o.parent = root
    drive(root, "rotation_euler", lambda t: t, 2)
    dist, height, orbit = 8.2, 1.4, 0
else:  # server
    leds = [mat("g", GREEN, 14), mat("c", CYAN, 14), mat("o", GOLD, 14)]
    box((0, 0, -.05), (20, 60, .1), mat("fl", (.01, .012, .025), metal=.8, rough=.18), 0)
    for side in (-1, 1):
        for r in range(10):
            y = r * 1.7 - 3
            box((side * 2.1, y, 2.2), (1.1, 1.55, 4.4), dark, .03)
            for u in range(13):
                z = .4 + u * .31
                box((side * 1.53, y, z), (.05, 1.35, .22), mat("u", (.03, .04, .08), metal=.7), 0)
                for k in range(3):
                    o = box((side * 1.49, y - .55 + k * .13 + random.random() * .5, z), (.03, .06, .05), random.choice(leds), 0)
                    ph, sp = random.random() * TAU, random.choice((1, 2, 3))
                    drive(o, "scale", lambda t, ph=ph, sp=sp: [1 if math.sin(sp * t + ph) > -.3 else .05] * 3)
    tube((0, -5, 4.7), (0, 14, 4.7), .05, mat("neon", BLUE, 16))
    dist, height, orbit = 8, .2, .05
    target.location = (0, 4, 2.1)

for f in range(0, N + 1, 3):
    t = TAU * f / N
    a = -math.pi / 2 + orbit * math.sin(t)
    tx, ty, tz = target.location
    cam.location = (tx + dist * math.cos(a), ty + dist * math.sin(a), tz + height + .25 * math.sin(t))
    cam.keyframe_insert("location", frame=f + 1)
light((5, -6, 7), 700, (.6, .7, 1))
light((-6, -3, 3), 500, (.4, .3, 1) if kind not in ("coin", "bars") else (1, .5, .2))
light((0, 7, 5), 600, (.1, .7, 1))

sc.render.engine = next(e for e in ("BLENDER_EEVEE", "BLENDER_EEVEE_NEXT") if e in [i.identifier for i in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items] or e == "BLENDER_EEVEE")
sc.eevee.taa_render_samples = 16
try:
    sc.eevee.use_raytracing = True
except AttributeError:
    pass
# 빛 번짐 (합성 노드). 버전마다 이름이 달라 실패하면 번짐 없이 그린다
try:
    ng = bpy.data.node_groups.new("comp", "CompositorNodeTree")
    sc.compositing_node_group = ng
    rl, gl, go = ng.nodes.new("CompositorNodeRLayers"), ng.nodes.new("CompositorNodeGlare"), ng.nodes.new("NodeGroupOutput")
    ng.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
    gl.inputs["Type"].default_value = "Bloom"
    gl.inputs["Strength"].default_value = .55
    ng.links.new(rl.outputs["Image"], gl.inputs["Image"])
    ng.links.new(gl.outputs["Image"], go.inputs[0])
except Exception as e:  # noqa: BLE001
    print("GLARE_SKIP", e)
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = W, H, 100
sc.render.image_settings.file_format = "JPEG"
sc.render.image_settings.quality = 88
sc.view_settings.look = "AgX - Medium High Contrast" if sc.view_settings.view_transform == "AgX" else "None"
sc.frame_start, sc.frame_end, sc.render.fps = 1, N, 30
if rest:
    sc.frame_set(int(rest[0]))
    sc.render.filepath = f"{out}/{kind}.jpg"
    bpy.ops.render.render(write_still=True)
else:
    sc.render.filepath = f"{out}/####"
    bpy.ops.render.render(animation=True)
