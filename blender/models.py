"""설명용 3D 장면: 물건이 나타나 분해·조립되고, 부품 이름표가 붙을 자리를 프레임마다 함께 적는다.

  Blender -b -P models.py -- <이름> <출력 폴더> <가로> <세로> <프레임 수> [미리보기 프레임]
출력: ####.jpg + parts.json {"labels": [이름...], "at": [[[x, y], ...] 프레임마다]} (0~1 화면 비율)
앞 60프레임에 움직임이 끝나고, 61프레임부터 끝까지(90프레임)는 끊김 없이 되풀이된다.
"""
import json
import math
import random
import sys

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

kind, out, W, H, N = sys.argv[sys.argv.index("--") + 1:][:5]
rest = sys.argv[sys.argv.index("--") + 6:]
W, H, N = int(W), int(H), int(N)
random.seed(3)
bpy.ops.wm.read_factory_settings(use_empty=True)
sc = bpy.context.scene
BLUE, CYAN, GOLD, GREEN, RED, WHITE = (.12, .3, 1), (.05, .75, 1), (1, .5, .06), (.05, .85, .4), (1, .1, .07), (.8, .85, 1)
labels = []  # (이름, 물체, 물체 기준 위치)


def mat(color, emit=0.0, metal=0.0, rough=0.4, alpha=1.0):
    m = bpy.data.materials.new("m")
    m.use_nodes = True
    b = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
    b.inputs["Base Color"].default_value = (*color, 1)
    b.inputs["Metallic"].default_value, b.inputs["Roughness"].default_value = metal, rough
    if emit:
        b.inputs["Emission Color"].default_value = (*color, 1)
        b.inputs["Emission Strength"].default_value = emit
    if alpha < 1:
        b.inputs["Alpha"].default_value = alpha
        m.surface_render_method = "BLENDED"
    return m


def put(o, m, parent=None):
    o.data.materials.append(m)
    if parent:
        o.parent = parent
    return o


def box(loc, size, m, parent=None, bevel=.03):
    bpy.ops.mesh.primitive_cube_add(location=loc)
    o = bpy.context.object
    o.scale = [s / 2 for s in size]
    bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
    if bevel:
        b = o.modifiers.new("b", "BEVEL")
        b.width, b.segments = bevel, 3
    return put(o, m, parent)


def cyl(loc, r, h, m, parent=None, v=64, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=h, location=loc, vertices=v, rotation=rot)
    o = bpy.context.object
    b = o.modifiers.new("b", "BEVEL")
    b.width, b.segments, b.limit_method = min(.03, h / 4), 2, "ANGLE"
    return put(o, m, parent)


def ball(loc, r, m, parent=None):
    bpy.ops.mesh.primitive_uv_sphere_add(radius=r, location=loc, segments=24, ring_count=12)
    bpy.ops.object.shade_smooth()
    return put(bpy.context.object, m, parent)


def tube(a, b, r, m, parent=None):
    a, b = Vector(a), Vector(b)
    return cyl((a + b) / 2, r, (b - a).length, m, parent, 12, (b - a).to_track_quat("Z", "Y").to_euler())


def empty(loc=(0, 0, 0)):
    o = bpy.data.objects.new("e", None)
    sc.collection.objects.link(o)
    o.location = loc
    return o


def text(body, loc, size, m, parent=None, rot=(0, 0, 0)):
    cu = bpy.data.curves.new("t", "FONT")
    cu.body, cu.size, cu.extrude, cu.align_x, cu.align_y = body, size, .015, "CENTER", "CENTER"
    cu.font = bpy.data.fonts.load("/System/Library/Fonts/Supplemental/Arial Bold.ttf")
    o = bpy.data.objects.new("t", cu)
    sc.collection.objects.link(o)
    o.location, o.rotation_euler = loc, rot
    return put(o, m, parent)


ease = lambda x: (lambda x: x * x * (3 - 2 * x))(min(1, max(0, x)))  # noqa: E731
pop = lambda x: (lambda x: 1 + 2.2 * (x - 1) ** 3 + 1.2 * (x - 1) ** 2)(min(1, max(0, x)))  # noqa: E731


def move(o, a, b, f0, f1, path="location", fn=ease):
    """f0~f1 프레임 동안 a 에서 b 로."""
    for f in range(f0, f1 + 1, 2):
        k = fn((f - f0) / (f1 - f0))
        setattr(o, path, [x + (y - x) * k for x, y in zip(a, b)])
        o.keyframe_insert(path, frame=f)
    if f0 > 1:
        setattr(o, path, a)
        o.keyframe_insert(path, frame=1)


def label(name, o, off=(0, 0, 0)):
    labels.append((name, o, Vector(off)))


def pulses(path, m, n=3, r=.05, period=45):  # period 는 90 의 약수여야 되풀이가 이어진다
    """길을 따라 흐르는 빛."""
    seg = [(Vector(a), Vector(b)) for a, b in zip(path, path[1:])]
    L = [(b - a).length for a, b in seg]
    for i in range(n):
        o = ball(path[0], r, m)
        for f in range(1, N + 1):
            d = ((f / period + i / n) % 1) * sum(L)
            for (a, b), l in zip(seg, L):
                if d <= l:
                    o.location = a + (b - a) * (d / l)
                    break
                d -= l
            o.keyframe_insert("location", frame=f)
        for fc in curves(o):
            for k in fc.keyframe_points:
                k.interpolation = "CONSTANT"


def curves(o):
    try:
        return o.animation_data.action.fcurves
    except AttributeError:
        return [fc for l in o.animation_data.action.layers for s in l.strips for b in s.channelbags for fc in b.fcurves]


dark, metal = mat((.035, .045, .09), metal=.6, rough=.4), mat((.3, .35, .48), metal=.9, rough=.3)
gold = mat((1, .5, .1), metal=1, rough=.22)
glow = {k: mat(c, 7) for k, c in dict(b=BLUE, c=CYAN, g=GREEN, r=RED, o=GOLD, w=WHITE).items()}
green = mat((.01, .07, .05), metal=.2, rough=.5)
look, dist, high, a0, a1 = (0, 0, .6), 9, 4.2, -1.95, -1.25

if kind == "hbm":  # 메모리를 층층이 쌓고 구멍으로 잇는다
    box((0, 0, -.35), (6.4, 4.4, .25), green)
    inter = box((0, 0, -.12), (5.6, 3.6, .16), mat((.12, .15, .28), metal=.8, rough=.3))
    g = box((1.35, 0, .16), (2.3, 2.7, .36), metal)
    text("GPU", (1.35, 0, .36), .72, glow["c"])
    base = box((-1.55, 0, .06), (1.8, 2.3, .18), dark)
    dram = mat((.03, .1, .42), metal=.55, rough=.25)
    last = None
    for i in range(8):
        z = .3 + i * .29
        e = empty()
        box((-1.55, 0, 0), (1.7, 2.2, .15), dram, e, .02)
        for x in range(5):
            for y in range(3):
                cyl((-1.55 - .56 + x * .28, -.5 + y * .5, -.12), .035, .16, glow["o"], e, 10)
        move(e, (0, 0, z + 4 + i * .5), (0, 0, z), 1 + i * 5, 26 + i * 5, fn=pop)
        last = e
    pulses([(-.6, -1.2, .02), (.2, -1.2, .02)], glow["c"], 2, .05, 30)
    pulses([(-.6, 0, .02), (.2, 0, .02)], glow["c"], 2, .05, 45)
    label("층층이 쌓은 D램", last, (-1.55, -1.1, 0)), label("층을 잇는 구멍(TSV)", last, (-2.1, -1.1, -1.05)), label("AI 칩(GPU)", g, (.4, -1.35, .1)), label("둘을 잇는 바닥판", inter, (.6, -1.8, 0))
    look, dist, high = (-.2, 0, .9), 9.2, 4.2
elif kind == "gpu":  # AI 칩 한 장을 층별로 분해
    b = box((0, 0, 0), (5.2, 5.2, .22), green)
    e1, e2, e3 = empty(), empty(), empty()
    box((0, 0, .2), (4.2, 4.2, .12), mat((.12, .15, .3), metal=.8, rough=.3), e1)
    box((0, 0, .38), (2.2, 2.6, .2), mat((.2, .26, .5), metal=1, rough=.16), e2)
    for x in range(5):
        for y in range(6):
            box((-.84 + x * .42, -1.02 + y * .41, .49), (.32, .31, .02), glow["c"], e2, 0)
    for s in (-1, 1):
        for y in range(3):
            box((s * 1.62, -1.15 + y * 1.15, .42), (.72, .92, .3), mat((.03, .1, .42), metal=.55, rough=.25), e2)
    lid = box((0, 0, .72), (4.5, 4.5, .16), mat((.32, .37, .5), metal=.9, rough=.34), e3, .06)
    move(e1, (0, 0, 0), (0, 0, .85), 14, 54), move(e2, (0, 0, 0), (0, 0, 1.75), 14, 54), move(e3, (0, 0, 0), (0, 0, 3.1), 14, 54)
    label("덮개(열을 퍼뜨림)", lid, (1.5, -2.2, 0)), label("계산하는 칩", e2, (0, -1.2, .45)), label("옆에 붙은 메모리", e2, (-1.7, -1.6, .45)), label("기판", b, (1.6, -2.6, 0))
    look, dist, high = (0, 0, 1.6), 11.2, 4.6
elif kind == "wafer":  # 둥근 판에서 칩을 잘라 낸다
    w = cyl((0, 0, 0), 3, .1, mat((.16, .19, .32), metal=.9, rough=.25), v=128)
    pal = [mat(c, metal=1, rough=.2) for c in ((.12, .3, .75), (.3, .2, .7), (.1, .5, .65), (.5, .3, .55))]
    pick = None
    for x in range(-6, 7):
        for y in range(-6, 7):
            px, py = x * .44, y * .44
            if max(math.hypot(px + sx * .2, py + sy * .2) for sx in (-1, 1) for sy in (-1, 1)) < 2.85:
                o = box((px, py, .07), (.4, .4, .05), pal[(x * 2 + y * 3) % 4], bevel=0)
                if (x, y) == (1, -2):
                    pick = o
                    move(o, (px, py, .07), (px + .5, py - .6, 1.5), 16, 56)
                    move(o, (1, 1, 1), (2.6, 2.6, 2.6), 16, 56, "scale")
    label("웨이퍼(실리콘 원판)", w, (-2.1, -1.6, 0)), label("잘라 낸 칩 하나", pick, (.15, -.2, .02))
    look, dist, high = (.2, 0, .4), 8.4, 5
elif kind == "rack":  # 서버 선반에서 계산 상자가 나온다
    box((0, 0, 2.3), (2.2, 2.4, 4.9), mat((.015, .018, .035), metal=.6, rough=.4))
    tray = None
    for u in range(12):
        z = .35 + u * .36
        e = empty()
        box((0, -1.12, z), (2, .3, .3), mat((.06, .07, .13), metal=.8, rough=.3), e)
        for k in range(8):
            box((-.8 + k * .13, -1.29, z), (.06, .03, .06), glow["gcgb"[(k + u) % 4]], e, 0)
        if u == 6:
            tray = e
            box((0, .1, z), (1.95, 2.2, .1), green, e)
            for x in (-.5, .5):
                for y in (-.55, .4):
                    box((x, y, z + .13), (.72, .7, .16), metal, e)
            move(e, (0, 0, 0), (0, -2, 0), 14, 54)
    pipe = tube((1.3, -1.1, .1), (1.3, -1.1, 4.7), .06, glow["b"])
    tube((-1.3, -1.1, .1), (-1.3, -1.1, 4.7), .06, glow["r"])
    pulses([(1.3, -1.1, .1), (1.3, -1.1, 4.7)], glow["w"], 3, .08, 45)
    label("AI 칩이 든 서버", tray, (-.5, -.55, 2.7)), label("식히는 물이 도는 관", pipe, (0, 0, -.9)), label("서버를 층층이 꽂는 랙", tray, (.95, .85, 4.2))
    look, dist, high = (0, -.6, 2.3), 10.2, 2.4
elif kind == "power":  # 발전소 → 송전탑 → 데이터센터
    steel = mat((.35, .42, .6), metal=1, rough=.35)
    tops = []
    for x in (-1.5, 1.1):
        for sx in (-1, 1):
            for sy in (-1, 1):
                tube((x + sx * .34, sy * .34, 0), (x + sx * .06, sy * .06, 2.7), .028, steel)
        for k in range(5):
            z0, z1 = k * .48, (k + 1) * .48
            w0, w1 = .34 - .28 * z0 / 2.7, .34 - .28 * z1 / 2.7
            for q in (-1, 1):
                tube((x - w0, q * w0, z0), (x + w1, q * w1, z1), .014, steel), tube((x + w0, q * w0, z0), (x - w1, q * w1, z1), .014, steel)
                tube((x + q * w0, -w0, z0), (x + q * w1, w1, z1), .014, steel)
        for z, w in ((1.9, .75), (2.35, .55)):
            tube((x, -w, z), (x, w, z), .03, steel)
        tops.append((x, -.7, 1.88))
    for i, h in enumerate((1.35, 1.35)):
        t = cyl((-3.9, -.7 + i * 1.4, h / 2), .52, h, mat((.5, .54, .62), rough=.6))
    plant = t
    dc = box((3.7, 0, .55), (1.9, 2.6, 1.1), dark, bevel=.05)
    for k in range(9):
        for z in (.35, .75):
            box((2.74, -1.1 + k * .27, z), (.03, .15, .1), glow["cgb"[k % 3]], bevel=0)
    path = [(-3.5, -.7, 1.3), tops[0], tops[1], (2.9, -.7, 1.1)]
    for a, b in zip(path, path[1:]):
        tube(a, b, .018, glow["o"])
    pulses(path, glow["o"], 6, .075, 90)
    for o, f in ((dc, 1),):
        move(o, (3.7, 0, -.8), (3.7, 0, .55), 1, 34, fn=pop)
    label("발전소", plant, (0, -.4, .7)), label("송전망", empty((-.2, -.7, 1.9))), label("데이터센터", dc, (-.6, -1.3, .5))
    look, dist, high = (-.1, 0, .9), 11.8 if W > H else 14.5, 3.4
elif kind == "blocks":  # 블록이 사슬로 이어진다
    glass = mat((.05, .14, .5), .25, .3, .15)
    o = None
    link = None
    for i in range(5):
        x = -3.4 + i * 1.7
        e = empty()
        o2 = box((0, 0, 0), (1.05, 1.05, 1.05), glass if i < 4 else mat(GOLD, .5, .6, .25), e, .08)
        for z in (.22, 0, -.22):
            box((0, -.55, z), (.66 - abs(z), .03, .08), glow["c" if i < 4 else "w"], e, 0)
        move(e, (x, 0, 3.6), (x, 0, .7), 1 + i * 8, 24 + i * 8, fn=pop)
        o = e
        if i:
            link = tube((x - 1.17, 0, .7), (x - .53, 0, .7), .07, glow["o"])
            move(link, (0, 0, 0), (1, 1, 1), 16 + i * 8, 26 + i * 8, "scale")
    first = empty((-3.4, -.5, 1.2))
    label("거래 기록 묶음", first), label("앞 블록의 지문으로 연결", link, (-1.7, 0, 0)), label("새 블록", o, (0, -.5, .5))
    look, dist, high, a0, a1 = (0, 0, .7), 9.4 if W > H else 13, 2.6, -1.8, -1.35
elif kind == "scale":  # 물가와 금리의 저울
    st = mat((.5, .55, .68), metal=1, rough=.25)
    cyl((0, 0, .1), 1, .2, st), tube((0, 0, .1), (0, 0, 3.1), .08, st), ball((0, 0, 3.15), .16, gold)
    beam = empty((0, 0, 3.1))
    tube((-2.3, 0, 0), (2.3, 0, 0), .06, st, beam)
    pans = []
    for s in (-1, 1):
        p = empty()
        cyl((0, 0, -1.7), .95, .08, st, p)
        for k in range(3):
            a = k * math.tau / 3
            tube((0, 0, 0), (.85 * math.cos(a), .85 * math.sin(a), -1.68), .014, st, p)
        pans.append(p)
    for x, y, n in ((-.38, -.1, 6), (.36, -.22, 4), (.05, .4, 8)):
        for i in range(n):
            cyl((x + random.uniform(-.02, .02), y, -1.6 + i * .1), .33, .085, gold, pans[0], 48)
    box((0, 0, -1.3), (.95, .95, .72), mat(BLUE, .5, .5, .25), pans[1], .06)
    text("%", (0, -.49, -1.3), .62, glow["w"], pans[1], (math.pi / 2, 0, 0))
    for f in range(1, N + 1, 2):
        t = .27 * math.cos(f / 60 * math.pi * 1.25) * math.exp(-f / 13) + .04 * math.sin(math.tau * (f - 60) / 90)
        beam.rotation_euler = (0, t, 0)
        beam.keyframe_insert("rotation_euler", frame=f)
        for s, p in zip((-1, 1), pans):
            p.location = (s * 2.3 * math.cos(t), 0, 3.1 - s * 2.3 * math.sin(t))
            p.keyframe_insert("location", frame=f)
    label("풀린 돈·물가", pans[0], (0, -.4, -1.2)), label("금리", pans[1], (0, -.5, -1))
    look, dist, high, a0, a1 = (0, 0, 1.9), 8.6 if W > H else 11, 1.7, -1.85, -1.3
elif kind == "basket":  # 여러 종목을 한 바구니에
    wire = mat((.7, .75, .9), metal=1, rough=.25)
    for z, r in ((0, 1.35), (.55, 1.55), (1.1, 1.75)):
        bpy.ops.mesh.primitive_torus_add(major_radius=r, minor_radius=.045, location=(0, 0, z), major_segments=72)
        put(bpy.context.object, wire)
    for k in range(22):
        a = k * math.tau / 22
        tube((1.35 * math.cos(a), 1.35 * math.sin(a), 0), (1.75 * math.cos(a), 1.75 * math.sin(a), 1.1), .02, wire)
    cyl((0, 0, -.03), 1.35, .06, dark)
    rim = empty((-1.3, -1.15, 1.1))
    cs = [mat(c, .35, .3, .25) for c in (BLUE, CYAN, GOLD, GREEN, RED, (.5, .15, 1))]
    top = None
    for i in range(12):
        a, r, z = i * 2.4, .72 if i < 10 else .2, .35 + (i // 5) * .62
        o = box((0, 0, 0), (.62, .62, .62), cs[i % 6], bevel=.07)
        o.rotation_euler = (0, 0, i * .7)
        move(o, (r * math.cos(a), r * math.sin(a), z + 5), (r * math.cos(a), r * math.sin(a), z), 1 + i * 3, 20 + i * 3, fn=pop)
        top = o
    label("여러 회사의 주식", top, (0, -.2, .2)), label("바구니째 사고파는 ETF", rim)
    look, dist, high = (0, 0, .9), 8, 3.4
else:  # euv: 빛으로 회로를 새긴다
    m1 = mat((.35, .45, .75), metal=.9, rough=.18)
    src = ball((-3, 0, 3.4), .28, glow["w"])
    mk = box((0, 0, 4.1), (1.7, 1.2, .1), mat((.25, .15, .5), metal=.9, rough=.15))
    mirs = []
    for a, b, c in (((-3, 0, 3.4), (-1.5, 0, 2), (0, 0, 4.05)), ((0, 0, 4.05), (1.55, 0, 2.35), (0, 0, .2))):
        a, b, c = Vector(a), Vector(b), Vector(c)
        n = ((a - b).normalized() + (c - b).normalized()).normalized()
        mirs.append(cyl(b - n * .07, .62, .12, m1, rot=n.to_track_quat("Z", "Y").to_euler()))
    wf = cyl((0, 0, .1), 1.9, .09, mat((.3, .34, .5), metal=1, rough=.12), v=96)
    for x in range(-3, 4):
        for y in range(-3, 4):
            if math.hypot(x, y) < 3.4:
                o = box((x * .44, y * .44, .16), (.38, .38, .02), mat((.15, .1, .6), metal=.8, rough=.3) if (x + y) % 2 else glow["b"], bevel=0)
                f = 14 + ((y + 3) * 7 + x + 3)
                move(o, (0, 0, 0), (1, 1, 1), f, f + 5, "scale")
    path = [(-3, 0, 3.4), (-1.5, 0, 2), (0, 0, 4.05), (1.55, 0, 2.35), (0, 0, .2)]
    beam = mat((.45, .2, 1), 5, alpha=.55)
    for a, b in zip(path, path[1:]):
        tube(a, b, .06, beam)
    pulses(path, glow["w"], 5, .08, 45)
    label("아주 짧은 빛(EUV)", src, (0, 0, 0)), label("회로 그림판", mk, (.5, -.6, 0)), label("거울", mirs[1], (.4, -.5, 0)), label("웨이퍼에 새겨짐", wf, (-.9, -1.5, 0))
    look, dist, high = (-.4, 0, 2), 9.6 if W > H else 12.5, 1.6

target = empty(look)
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam"))
sc.collection.objects.link(cam)
sc.camera = cam
cam.constraints.new("TRACK_TO").target = target
cam.data.lens = 46
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = W, H, 100
cam.data.sensor_fit = "HORIZONTAL"
SAFE = (.1, .9, .3, .67) if H > W else (.13, .87, .21, .8)  # 제목과 자막 사이 (왼, 오른, 위, 아래)
things = [o for o in sc.objects if o.type in ("MESH", "FONT") and o.dimensions.length < 14]


def seat(f, mul):
    a = (a0 + a1) / 2 + (a1 - a0) / 2 * math.sin(math.tau * (f - 60) / 90)
    k = mul * (1.14 - .14 * ease(f / 50))
    cam.location = (look[0] + dist * k * math.cos(a), look[1] + dist * k * math.sin(a), look[2] + high * k)


mul = 1.0
for _ in range(7):  # 다 나온 뒤의 물건이 안전 영역에 꼭 차도록 거리와 높낮이를 맞춘다
    xs, ys = [], []
    for f in (60, 82, 105, 127):
        sc.frame_set(f)
        seat(f, mul)
        bpy.context.view_layer.update()
        for o in things:
            for c in o.bound_box:
                v = world_to_camera_view(sc, cam, o.matrix_world @ Vector(c))
                xs.append(v.x), ys.append(1 - v.y)
    need = max((max(xs) - min(xs)) / (SAFE[1] - SAFE[0]), (max(ys) - min(ys)) / (SAFE[3] - SAFE[2]))
    mul *= need
    cam.data.shift_x += (max(xs) + min(xs)) / 2 - (SAFE[0] + SAFE[1]) / 2
    cam.data.shift_y -= ((max(ys) + min(ys)) / 2 - (SAFE[2] + SAFE[3]) / 2) * H / W
print("FIT", round(mul, 2), [round(v, 2) for v in (min(xs), max(xs), min(ys), max(ys))])
for f in range(1, N + 1):
    seat(f, mul)
    cam.keyframe_insert("location", frame=f)
for loc, p, c, s in (((5, -7, 8), 1150, (.85, .9, 1), 6), ((-7, -4, 4), 900, (.5, .5, 1), 5), ((1, 7, 6), 420, (.1, .6, 1), 6), ((0, -3, 9), 480, (1, .88, .7), 5)):
    d = bpy.data.lights.new("a", "AREA")
    d.energy, d.color, d.size = p, c, s
    o = bpy.data.objects.new("a", d)
    sc.collection.objects.link(o)
    o.location = loc
    o.constraints.new("TRACK_TO").target = target
fl = mat((.008, .012, .028), metal=.75, rough=.28)
box((0, 0, {"hbm": -.62, "power": -.06, "blocks": -.1}.get(kind, -.2)), (160, 160, .1), fl, bevel=0)
w = bpy.data.worlds.new("w")
sc.world = w
w.use_nodes = True
next(n for n in w.node_tree.nodes if n.type == "BACKGROUND").inputs[0].default_value = (.004, .007, .02, 1)
sc.render.engine = "BLENDER_EEVEE"
sc.eevee.taa_render_samples = 24
sc.eevee.use_raytracing = True
ng = bpy.data.node_groups.new("comp", "CompositorNodeTree")
sc.compositing_node_group = ng
rl, gl, go = ng.nodes.new("CompositorNodeRLayers"), ng.nodes.new("CompositorNodeGlare"), ng.nodes.new("NodeGroupOutput")
ng.interface.new_socket("Image", in_out="OUTPUT", socket_type="NodeSocketColor")
gl.inputs["Type"].default_value = "Bloom"
gl.inputs["Strength"].default_value = .35
ng.links.new(rl.outputs["Image"], gl.inputs["Image"])
ng.links.new(gl.outputs["Image"], go.inputs[0])
sc.render.resolution_x, sc.render.resolution_y, sc.render.resolution_percentage = W, H, 100
sc.render.image_settings.file_format = "JPEG"
sc.render.image_settings.quality = 90
sc.view_settings.look = "AgX - Medium High Contrast"
sc.frame_start, sc.frame_end, sc.render.fps = 1, N, 30


def spots():
    bpy.context.view_layer.update()
    r = []
    for _, o, off in labels:
        v = world_to_camera_view(sc, cam, o.matrix_world @ off)
        r.append([round(v.x, 4), round(1 - v.y, 4)])
    return r


if rest:
    sc.frame_set(int(rest[0]))
    print("SPOTS", json.dumps(dict(zip([l[0] for l in labels], spots())), ensure_ascii=False))
    sc.render.filepath = f"{out}/{kind}.jpg"
    bpy.ops.render.render(write_still=True)
else:
    at = []
    for f in range(1, N + 1):
        sc.frame_set(f)
        at.append(spots())
    json.dump({"labels": [l[0] for l in labels], "at": at}, open(f"{out}/parts.json", "w"), ensure_ascii=False)
    sc.render.filepath = f"{out}/####"
    bpy.ops.render.render(animation=True)
