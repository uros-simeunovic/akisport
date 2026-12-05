"""
Builds a 3D jersey from flat pattern pieces with Blender's cloth simulation (sewing springs).

  blender -b --factory-startup -P build_jersey.py -- pieces.json OUT_DIR [sew_frames]

Two passes: (1) the pieces start wrapped around the mannequin with their seams almost
touching, and sewing springs close the seams without gravity; (2) the seams are welded and the
closed garment drapes on the mannequin under gravity. Optional env vars: DRAPE (frames, 90),
BEND (bending stiffness, 0.6), SMOOTH (smoothing passes, 3), SNAPS (frames to render, "10,30").

pieces.json: list of outlines in cm (as extracted from the pattern PDF):
  [0] back, [1] front, [2] sleeve (with hem allowance), others ignored.
Outputs in OUT_DIR: jersey.glb, layout.json (UV atlas layout for the web painter),
jersey.blend, preview_*.png.
"""
import bpy, bmesh, json, math, sys, os, time
sys.stdout.reconfigure(line_buffering=True)  # progress shows up even when piped
T0 = time.time()
def stage(msg):
    print("[%5.0fs] %s" % (time.time() - T0, msg))
from mathutils import Vector, geometry

argv = sys.argv[sys.argv.index("--") + 1:]
PIECES, OUT = argv[0], os.path.abspath(argv[1])
NOBODY = os.environ.get("NOBODY") == "1"
SNAPS = [int(x) for x in os.environ.get("SNAPS", "").split(",") if x]
FRAMES = int(argv[2]) if len(argv) > 2 else 30
os.makedirs(OUT, exist_ok=True)

H = 1.15          # target mesh edge length, cm
CM = 0.01
ATLAS = 130.0     # atlas side, cm (UV 0..1 covers ATLAS x ATLAS cm)
Z0 = 0.03         # initial hem height, m
ARM_ANGLE = math.radians(32)
BODY = os.environ.get("BODY")  # .blend with a human mannequin object (see make_mannequin.py)
SHOULDER_GAP = 0.02            # sleeve axis sits this much above the arm axis

# ---------------------------------------------------------------- human mannequin (optional)

human = None
ARM_DIR = Vector((math.cos(ARM_ANGLE), 0, -math.sin(ARM_ANGLE)))  # left arm (+x), outward and down
if BODY:
    with bpy.data.libraries.load(BODY) as (src, dst):
        dst.objects = [n for n in src.objects]
    human = next(o for o in dst.objects if o and o.type == "MESH")
    hv = [human.matrix_world @ v.co for v in human.data.vertices]
    # upper arm axis: centroids of thin slices of the left arm between shoulder and elbow
    cents = []
    for k in range(7):
        x0 = 0.23 + k * 0.02
        sl = [v for v in hv if x0 <= v.x < x0 + 0.01 and v.z > 1.0]
        if sl:
            cents.append(sum(sl, Vector()) / len(sl))
    ARM_DIR = (cents[-1] - cents[0]).normalized()
    ARM_POINT = cents[0]
    print("human arm: %.0f deg below horizontal, %.0f deg forward" % (
        math.degrees(math.asin(-ARM_DIR.z)), math.degrees(math.atan2(-ARM_DIR.y, ARM_DIR.x))))

raw = json.load(open(PIECES))

# ---------------------------------------------------------------- 2D helpers

def seg(poly, i, j):
    out = [poly[i]]
    k = i
    while k != j:
        k = (k + 1) % len(poly)
        out.append(poly[k])
    return out

def plen(pl):
    return sum(math.dist(pl[k], pl[k + 1]) for k in range(len(pl) - 1))

def resample(pl, n):
    cum = [0.0]
    for k in range(len(pl) - 1):
        cum.append(cum[-1] + math.dist(pl[k], pl[k + 1]))
    L = cum[-1]
    out, j = [], 0
    for s in range(n + 1):
        t = L * s / n
        while j < len(pl) - 2 and cum[j + 1] < t:
            j += 1
        f = (t - cum[j]) / ((cum[j + 1] - cum[j]) or 1)
        out.append((pl[j][0] + (pl[j + 1][0] - pl[j][0]) * f, pl[j][1] + (pl[j + 1][1] - pl[j][1]) * f))
    return out

def inside(pt, poly):
    x, y = pt
    c = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            c = not c
    return c

def seg_dist(p, a, b):
    ax, ay = a; bx, by = b; px, py = p
    dx, dy = bx - ax, by - ay
    t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / ((dx * dx + dy * dy) or 1)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)

# ---------------------------------------------------------------- pattern landmarks

def bodice(poly):
    n = len(poly)
    xs = [p[0] for p in poly]; ys = [p[1] for p in poly]
    armL = min(range(n), key=lambda i: xs[i])
    armR = max(range(n), key=lambda i: xs[i])
    ymax, ymin = max(ys), min(ys)
    tops = sorted([i for i in range(n) if ymax - ys[i] < 0.05], key=lambda i: xs[i])
    nkL, nkR = tops[0], tops[-1]
    shL, shR = (nkL - 1) % n, (nkR + 1) % n
    hemR = max([i for i in range(n) if ys[i] - ymin < 0.1], key=lambda i: xs[i])
    return {
        "side_l": seg(poly, 0, armL), "arm_l": seg(poly, armL, shL), "sh_l": seg(poly, shL, nkL),
        "neck": seg(poly, nkL, nkR), "sh_r": seg(poly, nkR, shR), "arm_r": seg(poly, shR, armR),
        "side_r": seg(poly, armR, hemR), "hem": seg(poly, hemR, 0),
    }, {"armL": poly[armL], "armR": poly[armR], "shL": poly[shL], "shR": poly[shR],
        "nkL": poly[nkL], "nkR": poly[nkR]}

def sleeve(poly):
    n = len(poly)
    xs = [p[0] for p in poly]; ys = [p[1] for p in poly]
    capL = min(range(n), key=lambda i: xs[i])
    capR = max(range(n), key=lambda i: xs[i])
    top = max(range(n), key=lambda i: ys[i])
    fy = ys[1]  # hem fold line (the pattern draws the hem allowance below it)
    folds = sorted([i for i in range(n) if abs(ys[i] - fy) < 0.05], key=lambda i: xs[i])
    foldL, foldR = folds[0], folds[-1]
    return {
        "side_r": seg(poly, foldR, capR), "cap_r": seg(poly, capR, top), "cap_l": seg(poly, top, capL),
        "side_l": seg(poly, capL, foldL), "cuff": [poly[foldL], poly[foldR]],
    }, {"top": poly[top], "capL": poly[capL], "capR": poly[capR]}

# Hems. The body pattern's bottom edge is the raw cut edge; HEM_BODY cm of it get folded inside,
# so the outer garment starts at y = ymin + HEM_BODY. The sleeve pattern already draws its hem
# allowance below the fold line (SLEEVE_HEM). The folded strips are added after the simulation.
HEM_BODY = float(os.environ.get("HEM_BODY", "2.5"))

def clip_above(poly, yc):
    """Part of a closed polygon with y >= yc (Sutherland-Hodgman), starting at its bottom-left
    point and keeping the orientation."""
    out = []
    for i in range(len(poly)):
        a, b = poly[i - 1], poly[i]
        ina, inb = a[1] >= yc, b[1] >= yc
        if ina != inb:
            t = (yc - a[1]) / (b[1] - a[1])
            out.append((a[0] + (b[0] - a[0]) * t, yc))
        if inb:
            out.append(tuple(b))
    start = min((i for i in range(len(out)) if abs(out[i][1] - yc) < 1e-9), key=lambda i: out[i][0])
    return out[start:] + out[:start]

raw_full = [list(map(tuple, p)) for p in raw]
body_raw = [clip_above(raw[k], min(p[1] for p in raw[k]) + HEM_BODY) if HEM_BODY > 0 else raw[k]
            for k in (0, 1)]
back_seg, back_lm = bodice(body_raw[0])
front_seg, front_lm = bodice(body_raw[1])
slv_seg, slv_lm = sleeve(raw[2])
SLEEVE_HEM = slv_seg["cuff"][0][1] - min(p[1] for p in raw[2])
print("hems: body %.2f cm, sleeve %.2f cm" % (HEM_BODY, SLEEVE_HEM))

# ---------------------------------------------------------------- seam counts

def count(*segs):
    return max(2, round(sum(plen(s) for s in segs) / len(segs) / H))

N = {}
# wearer's right is -x. Front piece: pattern left = wearer right. Back piece: pattern left = wearer left.
N["side_wr"] = count(front_seg["side_l"], back_seg["side_r"])
N["side_wl"] = count(front_seg["side_r"], back_seg["side_l"])
N["sh_wr"] = count(front_seg["sh_l"], back_seg["sh_r"])
N["sh_wl"] = count(front_seg["sh_r"], back_seg["sh_l"])
N["arm_wr_f"] = count(front_seg["arm_l"], slv_seg["cap_r"])
N["arm_wr_b"] = count(back_seg["arm_r"], slv_seg["cap_l"])
N["arm_wl_b"] = count(back_seg["arm_l"], slv_seg["cap_r"])
N["arm_wl_f"] = count(front_seg["arm_r"], slv_seg["cap_l"])
N["under"] = count(slv_seg["side_r"], slv_seg["side_l"])

def free(s):
    return max(2, round(plen(s) / H))

pieces = {
    "front": [("side_l", front_seg["side_l"], N["side_wr"]), ("arm_l", front_seg["arm_l"], N["arm_wr_f"]),
              ("sh_l", front_seg["sh_l"], N["sh_wr"]), ("neck", front_seg["neck"], free(front_seg["neck"])),
              ("sh_r", front_seg["sh_r"], N["sh_wl"]), ("arm_r", front_seg["arm_r"], N["arm_wl_f"]),
              ("side_r", front_seg["side_r"], N["side_wl"]), ("hem", front_seg["hem"], free(front_seg["hem"]))],
    "back": [("side_l", back_seg["side_l"], N["side_wl"]), ("arm_l", back_seg["arm_l"], N["arm_wl_b"]),
             ("sh_l", back_seg["sh_l"], N["sh_wl"]), ("neck", back_seg["neck"], free(back_seg["neck"])),
             ("sh_r", back_seg["sh_r"], N["sh_wr"]), ("arm_r", back_seg["arm_r"], N["arm_wr_b"]),
             ("side_r", back_seg["side_r"], N["side_wr"]), ("hem", back_seg["hem"], free(back_seg["hem"]))],
    # Right sleeve (wearer right): pattern right edge faces the front
    "sleeve_r": [("side_r", slv_seg["side_r"], N["under"]), ("cap_r", slv_seg["cap_r"], N["arm_wr_f"]),
                 ("cap_l", slv_seg["cap_l"], N["arm_wr_b"]), ("side_l", slv_seg["side_l"], N["under"]),
                 ("cuff", slv_seg["cuff"], free(slv_seg["cuff"]))],
    # Left sleeve: pattern right edge faces the back
    "sleeve_l": [("side_r", slv_seg["side_r"], N["under"]), ("cap_r", slv_seg["cap_r"], N["arm_wl_b"]),
                 ("cap_l", slv_seg["cap_l"], N["arm_wl_f"]), ("side_l", slv_seg["side_l"], N["under"]),
                 ("cuff", slv_seg["cuff"], free(slv_seg["cuff"]))],
}

# ---------------------------------------------------------------- placement

def bbox(pts):
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)

# bounding boxes of the full (uncut) pieces, so the atlas layout does not depend on the hem
body_bb = bbox(raw_full[0])
front_bb = bbox(raw_full[1])
slv_outline = [p for _, s, _ in pieces["sleeve_r"] for p in s]
slv_bb = bbox(slv_outline)

ATLAS_POS = {"back": (1.0, 49.0), "front": (65.5, 49.0), "sleeve_r": (1.0, 22.0), "sleeve_l": (56.0, 22.0)}
PIECE_BB = {"back": body_bb, "front": front_bb, "sleeve_r": slv_bb, "sleeve_l": slv_bb}

# Body pieces are wrapped (by arc length) on an elliptic cylinder, then their tops are folded
# back over the shoulders so the front and back shoulder seams start out on top of each other.
ELL_A, ELL_B = 0.237, 0.152
_ell = [(0.0, -math.pi / 2)]
for k in range(1, 4001):
    psi = -math.pi / 2 + math.pi * k / 4000
    prev = _ell[-1][1]
    ds = math.hypot(ELL_A * (math.cos(psi) - math.cos(prev)), ELL_B * (math.sin(psi) - math.sin(prev)))
    _ell.append((_ell[-1][0] + ds, psi))

def ell(s):
    lo, hi = 0, len(_ell) - 1
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if _ell[mid][0] < s: lo = mid
        else: hi = mid
    psi = _ell[hi][1]
    return ELL_A * math.cos(psi), ELL_B * math.sin(psi)

def local(p, bb):
    return (p[0] - (bb[0] + bb[2]) / 2) * CM, (p[1] - bb[1]) * CM

SH_X, SH_Y = (abs(v) for v in local(front_lm["shL"], front_bb))
NK_X, NK_Y = (abs(v) for v in local(front_lm["nkL"], front_bb))

def shoulder_y(xabs):
    t = (min(max(xabs, NK_X), SH_X) - NK_X) / (SH_X - NK_X)
    return NK_Y + (SH_Y - NK_Y) * t

def wrap_torso(p, bb, front):
    X, Y = local(p, bb)
    xb, yb = ell(abs(X))
    x = math.copysign(xb, X)
    d = max(-yb, 0.02)
    yf = shoulder_y(abs(X)) - math.pi / 2 * d
    t = Y - yf
    if t <= 0:
        y, z = yb, Y
    elif t / d <= math.pi / 2:
        y, z = -d * math.cos(t / d), yf + d * math.sin(t / d)
    else:
        y, z = 0.0, yf + d + (t - d * math.pi / 2)
    if front:
        return Vector((x, y, z + Z0))
    return Vector((-x, -y, z + Z0))

sh_front = wrap_torso(front_lm["shL"], front_bb, True)
SLEEVE_R = (slv_lm["capR"][0] - slv_lm["capL"][0]) * CM / (2 * math.pi)

def wrap_sleeve(p, sgn):
    # sgn -1: wearer right (-x), +1: wearer left
    S = Vector((sgn * abs(sh_front.x), 0.0, sh_front.z))
    d = Vector((sgn * ARM_DIR.x, ARM_DIR.y, ARM_DIR.z))
    up = Vector((0, 0, 1))
    u = (up - d * up.dot(d)).normalized()
    w = u.cross(d).normalized()
    if (sgn < 0) != (w.y < 0):  # pattern +x faces the front on the right sleeve, the back on the left
        w = -w
    Xs = (p[0] - slv_lm["top"][0]) * CM
    Ys = (slv_lm["top"][1] - p[1]) * CM
    th = Xs / SLEEVE_R
    return S - u * SLEEVE_R + d * Ys + (u * math.cos(th) + w * math.sin(th)) * SLEEVE_R

def place(name, p):
    if name == "front": return wrap_torso(p, front_bb, True)
    if name == "back": return wrap_torso(p, body_bb, False)
    return wrap_sleeve(p, -1 if name == "sleeve_r" else 1)

def atlas_uv(name, p):
    bb = PIECE_BB[name]
    ox, oy = ATLAS_POS[name]
    return ((p[0] - bb[0] + ox) / ATLAS, (p[1] - bb[1] + oy) / ATLAS)

# ---------------------------------------------------------------- build cloth mesh

verts3, flat, uvs, faces = [], [], [], []
seam_idx = {}  # (piece, segment) -> list of global vertex indices along the segment
FLAT_OFFSET = {"back": (0, 0), "front": (0, 0), "sleeve_r": (0, -40), "sleeve_l": (60, -40)}

for name, segs in pieces.items():
    boundary, ranges = [], []
    for key, pl, n in segs:
        pts = resample(pl, n)
        start = len(boundary)
        boundary.extend(pts[:-1])
        ranges.append((key, start, n))
    nb = len(boundary)

    # interior points on a triangular lattice, kept away from the outline
    x0, y0, x1, y1 = bbox(boundary)
    interior = []
    dy = H * math.sqrt(3) / 2
    row = 0
    y = y0 + dy / 2
    while y < y1:
        x = x0 + (H / 2 if row % 2 else 0)
        while x < x1:
            if inside((x, y), boundary):
                if min(seg_dist((x, y), boundary[i], boundary[(i + 1) % nb]) for i in range(nb)) > 0.6 * H:
                    interior.append((x, y))
            x += H
        y += dy
        row += 1

    pts2d = boundary + interior
    edges = [(i, (i + 1) % nb) for i in range(nb)]
    out = geometry.delaunay_2d_cdt([Vector(p) for p in pts2d], edges, [list(range(nb))], 1, 1e-6)
    out_verts, _, out_faces, orig_verts = out[0], out[1], out[2], out[3]
    remap = {}
    for oi, origs in enumerate(orig_verts):
        if origs:
            remap[oi] = origs[0]
    base = len(verts3)
    for p in pts2d:
        verts3.append(place(name, p))
        fo = FLAT_OFFSET[name]
        flat.append(Vector(((p[0] + fo[0] * 1) * CM, (p[1] + fo[1]) * CM, 0)))
        uvs.append(atlas_uv(name, p))
    for f in out_faces:
        if any(v not in remap for v in f):
            continue
        tri = [remap[v] for v in f]
        if len(tri) != 3 or len(set(tri)) != 3:
            continue
        (x1, y1), (x2, y2), (x3, y3) = (pts2d[v] for v in tri)
        if abs((x2 - x1) * (y3 - y1) - (x3 - x1) * (y2 - y1)) < 1e-6:
            continue
        faces.append([base + v for v in tri])

    for key, start, n in ranges:
        seam_idx[(name, key)] = [base + (start + k) % nb for k in range(n + 1)]

print("cloth verts", len(verts3), "tris", len(faces))

# sewing pairs: (pieceA, segA, pieceB, segB, reverseB)
SEWS = [
    ("front", "side_l", "back", "side_r", True), ("front", "side_r", "back", "side_l", True),
    ("front", "sh_l", "back", "sh_r", True), ("front", "sh_r", "back", "sh_l", True),
    ("front", "arm_l", "sleeve_r", "cap_r", False), ("back", "arm_r", "sleeve_r", "cap_l", False),
    ("back", "arm_l", "sleeve_l", "cap_r", False), ("front", "arm_r", "sleeve_l", "cap_l", False),
    ("sleeve_r", "side_r", "sleeve_r", "side_l", True), ("sleeve_l", "side_r", "sleeve_l", "side_l", True),
]
sew_edges = set()
for pa, sa, pb, sb, rev in SEWS:
    A = seam_idx[(pa, sa)]
    B = seam_idx[(pb, sb)]
    if rev: B = B[::-1]
    assert len(A) == len(B), (pa, sa, pb, sb, len(A), len(B))
    for a, b in zip(A, B):
        if a != b:
            sew_edges.add((min(a, b), max(a, b)))

_edges = set()
for f in faces:
    for k in range(3):
        a, b = f[k], f[(k + 1) % 3]
        _edges.add((min(a, b), max(a, b)))
_bad = 0
for key, lst in seam_idx.items():
    for a, b in zip(lst, lst[1:]):
        if (min(a, b), max(a, b)) not in _edges:
            _bad += 1
print("seam neighbours without an edge:", _bad, "of", sum(len(l) - 1 for l in seam_idx.values()))
from collections import Counter
_gs = {}
_par = {}
def _f(a):
    while _par.get(a, a) != a: a = _par[a]
    return a
for a, b in sew_edges: _par[_f(a)] = _f(b)
print("group sizes", Counter(Counter(_f(v) for e in sew_edges for v in e).values()))
mesh = bpy.data.meshes.new("Dres")
mesh.from_pydata([tuple(v) for v in verts3], sorted(sew_edges), faces)
mesh.update()
uv_layer = mesh.uv_layers.new(name="UVMap")
for loop in mesh.loops:
    uv_layer.data[loop.index].uv = uvs[loop.vertex_index]

scene = bpy.context.scene
for o in list(scene.objects):
    bpy.data.objects.remove(o, do_unlink=True)
cloth = bpy.data.objects.new("Dres", mesh)
scene.collection.objects.link(cloth)

cloth.shape_key_add(name="Basis")
flat_key = cloth.shape_key_add(name="Flat")
for i, v in enumerate(flat):
    flat_key.data[i].co = v
flat_key.value = 0.0

# ---------------------------------------------------------------- mannequin (collision only)

def body_mesh():
    keys = [(-0.35, .17, .115), (0.0, .165, .11), (0.2, .155, .105), (0.38, .17, .115), (0.48, .18, .12),
            (0.58, .185, .115), (0.64, .185, .11), (0.68, .175, .10), (0.70, .15, .09), (0.715, .11, .075),
            (0.73, .07, .062), (0.76, .06, .058), (0.95, .058, .056)]
    def prof(z):
        for i in range(1, len(keys)):
            if z <= keys[i][0]:
                f = (z - keys[i - 1][0]) / (keys[i][0] - keys[i - 1][0])
                return [keys[i - 1][k] + (keys[i][k] - keys[i - 1][k]) * f for k in (1, 2)]
        return keys[-1][1:]
    bm = bmesh.new()
    cols = 72
    rows = []
    z = keys[0][0]
    while z <= keys[-1][0] + 1e-6:
        a, b = prof(z)
        ring = []
        for c in range(cols):
            t = 2 * math.pi * c / cols
            cx, sy = math.cos(t), math.sin(t)
            ring.append(bm.verts.new((a * math.copysign(abs(cx) ** 0.8, cx), b * math.copysign(abs(sy) ** 0.8, sy), z)))
        rows.append(ring)
        z += 0.01
    for r in range(len(rows) - 1):
        for c in range(cols):
            bm.faces.new((rows[r][c], rows[r][(c + 1) % cols], rows[r + 1][(c + 1) % cols], rows[r + 1][c]))
    for sgn in (-1, 1):
        d = Vector((sgn * math.cos(ARM_ANGLE), 0, -math.sin(ARM_ANGLE)))
        u = Vector((sgn * math.sin(ARM_ANGLE), 0, math.cos(ARM_ANGLE)))
        w = Vector((0, 1, 0))
        # along the sleeve axis, a little lower so the sleeve rests on the arm
        A = Vector((sgn * abs(sh_front.x), 0, sh_front.z)) - u * SLEEVE_R - Vector((0, 0, 0.03)) - d * 0.08
        rings = []
        for k in range(40):
            t = k * 0.015
            rad = 0.045 - 0.008 * (t / 0.6)
            rings.append([bm.verts.new(A + d * t + (u * math.cos(2 * math.pi * c / 32) + w * math.sin(2 * math.pi * c / 32)) * rad)
                          for c in range(32)])
        for r in range(len(rings) - 1):
            for c in range(32):
                bm.faces.new((rings[r][c], rings[r][(c + 1) % 32], rings[r + 1][(c + 1) % 32], rings[r + 1][c]))
    # all collider normals must point outward: cloth is pushed to the normal side
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.normal_update()
    me = bpy.data.meshes.new("Telo")
    bm.to_mesh(me)
    bm.free()
    return me

from mathutils import Matrix
if human:
    # Move the human so its upper arm axis runs just under the sleeve axis
    S = Vector((abs(sh_front.x), 0.0, sh_front.z))
    d = ARM_DIR
    u = (Vector((0, 0, 1)) - d * d.z).normalized()
    P0 = S - u * SLEEVE_R - Vector((0, 0, SHOULDER_GAP))
    on_axis = ARM_POINT + d * ((P0.x - ARM_POINT.x) / d.x)
    shift = P0 - on_axis
    shift.x = 0
    me_h = human.data.copy()
    me_h.transform(human.matrix_world)
    me_h.transform(Matrix.Translation(shift))
    body = bpy.data.objects.new("Telo", me_h)
    scene.collection.objects.link(body)
    print("human moved by (%.3f, %.3f, %.3f)" % tuple(shift))
else:
  body_me = body_mesh()
  body_me.transform(Matrix.Translation((0, 0, -0.45)))
  body = bpy.data.objects.new("Telo", body_me)
  body.location = (0, 0, 0.45)
  scene.collection.objects.link(body)
# The mannequin starts small inside the garment and grows while the seams close,
# so the cloth never starts out intersecting it
GROW = float(os.environ.get("GROW", "1"))
if GROW < 1:
    body.scale = (GROW, GROW, GROW)
    body.keyframe_insert("scale", frame=1)
    body.keyframe_insert("scale", frame=8)
    body.scale = (1, 1, 1)
    body.keyframe_insert("scale", frame=60)
body.modifiers.new("Collision", "COLLISION")
body.collision.thickness_outer = 0.006
body.collision.cloth_friction = 8

# ---------------------------------------------------------------- cloth settings

mod = cloth.modifiers.new("Cloth", "CLOTH")
cs = mod.settings
cs.quality = 10
cs.mass = 0.18
cs.air_damping = 3.0
cs.tension_stiffness = 18
cs.compression_stiffness = 18
cs.shear_stiffness = 6
cs.bending_stiffness = float(os.environ.get("BEND", "0.6"))
cs.use_sewing_springs = os.environ.get("NOSEW") != "1"
cs.sewing_force_max = float(os.environ.get("SEWF", "1.5"))
if os.environ.get("NOREST") != "1": cs.rest_shape_key = flat_key
cc = mod.collision_settings
cc.use_self_collision = False
cc.distance_min = 0.004
cc.collision_quality = 4
mod.point_cache.frame_start = 1
mod.point_cache.frame_end = FRAMES
scene.frame_start, scene.frame_end = 1, FRAMES

# pass 1: sewing only, no gravity
cs.effector_weights.gravity = 0.0
DRAPE = int(os.environ.get("DRAPE", "90"))

if NOBODY:
    body.modifiers.remove(body.modifiers["Collision"])
    body.hide_render = True

def snap_setup():
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.shading.light = "STUDIO"
    scene.display.shading.color_type = "SINGLE"
    scene.display.shading.single_color = (0.85, 0.45, 0.2)
    scene.render.resolution_x = scene.render.resolution_y = 600
    cd = bpy.data.cameras.new("SnapCam"); cd.type = "ORTHO"; cd.ortho_scale = 1.4
    c = bpy.data.objects.new("SnapCam", cd); scene.collection.objects.link(c); scene.camera = c
    loc = Vector((-2.2, -2.2, 0.9)); c.location = loc
    c.rotation_euler = (Vector((0, 0, 0.36)) - loc).to_track_quat("-Z", "Y").to_euler()
if SNAPS: snap_setup()

for f in range(1, FRAMES + 1):
    scene.frame_set(f)
    if f in SNAPS:
        scene.render.filepath = os.path.join(OUT, "snap_%03d.png" % f)
        bpy.ops.render.render(write_still=True)
    if f % 25 == 0:
        print("frame", f, flush=True)

# ---------------------------------------------------------------- bake result into a clean mesh

dg = bpy.context.evaluated_depsgraph_get()
res = bpy.data.meshes.new_from_object(cloth.evaluated_get(dg))
bm = bmesh.new()
bm.from_mesh(res)
bm.verts.ensure_lookup_table()

# weld sewn vertices: union-find over sewing edges, move each group to its average
parent = list(range(len(bm.verts)))
def find(a):
    while parent[a] != a:
        parent[a] = parent[parent[a]]
        a = parent[a]
    return a
for pa, sa, pb, sb, rev in SEWS:
    A = seam_idx[(pa, sa)]; B = seam_idx[(pb, sb)][::-1] if rev else seam_idx[(pb, sb)]
    g = [(bm.verts[a].co - bm.verts[b].co).length for a, b in zip(A, B)]
    print("  seam %s.%s-%s.%s max %.3f" % (pa, sa, pb, sb, max(g)))
gaps = []
for a, b in sew_edges:
    gaps.append((bm.verts[a].co - bm.verts[b].co).length)
    parent[find(a)] = find(b)
print("seam gap max %.4f m, mean %.4f m" % (max(gaps), sum(gaps) / len(gaps)))
groups = {}
for a, b in sew_edges:
    for v in (a, b):
        groups.setdefault(find(v), set()).add(v)
targetmap = {}
for g in groups.values():
    g = sorted(g)
    c = sum((bm.verts[i].co for i in g), Vector()) / len(g)
    for i in g:
        bm.verts[i].co = c
        if i != g[0]:
            targetmap[bm.verts[i]] = bm.verts[g[0]]
bmesh.ops.weld_verts(bm, targetmap=targetmap)
bmesh.ops.delete(bm, geom=[e for e in bm.edges if not e.link_faces], context="EDGES")
bm.verts.ensure_lookup_table(); bm.edges.ensure_lookup_table()
bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
print("non-manifold edges", sum(1 for e in bm.edges if len(e.link_faces) > 2))

stage("sewn")
# ---------------------------------------------------------------- pass 2: drape the sewn garment

sewn = bpy.data.meshes.new("DresSewn")
bm.to_mesh(sewn)
bm.free()
bpy.data.objects.remove(cloth, do_unlink=True)
garment = bpy.data.objects.new("DresSewn", sewn)
scene.collection.objects.link(garment)
mod2 = garment.modifiers.new("Cloth", "CLOTH")
c2 = mod2.settings
for attr in ("quality", "mass", "air_damping", "tension_stiffness", "compression_stiffness",
             "shear_stiffness", "bending_stiffness"):
    setattr(c2, attr, getattr(cs, attr))
c2.use_sewing_springs = False
c2.effector_weights.gravity = 0.0
c2.effector_weights.keyframe_insert("gravity", frame=1)
c2.effector_weights.gravity = 1.0
c2.effector_weights.keyframe_insert("gravity", frame=20)
mod2.collision_settings.use_self_collision = False
mod2.collision_settings.distance_min = 0.004
mod2.collision_settings.collision_quality = 4
mod2.point_cache.frame_start = 1
mod2.point_cache.frame_end = DRAPE
scene.frame_end = DRAPE
scene.frame_set(1)
for f in range(1, DRAPE + 1):
    scene.frame_set(f)
    if f in SNAPS:
        scene.render.filepath = os.path.join(OUT, "drape_%03d.png" % f)
        bpy.ops.render.render(write_still=True)
dg = bpy.context.evaluated_depsgraph_get()
res2 = bpy.data.meshes.new_from_object(garment.evaluated_get(dg))
bm = bmesh.new()
bm.from_mesh(res2)
garment.hide_render = True
stage("draped")
mod2.show_viewport = mod2.show_render = False

# ---------------------------------------------------------------- swing (baked physics)
# The draped jersey is spun around the body axis at SWING_W rad/s, with its upper torso pinned
# so it turns with the body; the hem and sleeves lag behind and flare out. The displacement
# (in the body's frame, compared with a run that does not turn) becomes two morph targets,
# SwingL (turning to the wearer's left, counterclockwise seen from above) and SwingR. The site
# blends them by how fast the viewer turns the jersey, with a spring, so it sways and settles.
SWING_W = float(os.environ.get("SWING_W", "4"))
SWING_F = 25  # frames at 24 fps
swing = {}
if os.environ.get("SWING", "1") == "1":
    rest_co = [v.co.copy() for v in bm.verts]
    zmax = max(c.z for c in rest_co)
    def run_swing(omega):
        me = res2.copy()
        ob = bpy.data.objects.new("Swing", me)
        scene.collection.objects.link(ob)
        vg = ob.vertex_groups.new(name="Pin")
        for i, c in enumerate(rest_co):
            if abs(c.x) < 0.22:
                w = min(max((c.z - (zmax - 0.26)) / 0.16, 0), 1)
                if w > 0:
                    vg.add([i], w, "REPLACE")
        m = ob.modifiers.new("Cloth", "CLOTH")
        for attr in ("quality", "mass", "air_damping", "tension_stiffness", "compression_stiffness",
                     "shear_stiffness", "bending_stiffness"):
            setattr(m.settings, attr, getattr(cs, attr))
        m.settings.vertex_group_mass = "Pin"
        m.settings.pin_stiffness = 1.0
        m.collision_settings.use_self_collision = False
        m.collision_settings.distance_min = 0.004
        m.collision_settings.collision_quality = 4
        m.point_cache.frame_start = 1
        m.point_cache.frame_end = SWING_F
        scene.frame_end = SWING_F
        def angle(f):
            t = (f - 1) / 24
            ramp = 4 / 24  # ease in over 4 frames
            return omega * (t * t / (2 * ramp) if t < ramp else t - ramp / 2)
        for f in range(1, SWING_F + 1):
            for o in (ob,):
                o.rotation_euler = (0, 0, angle(f))
                o.keyframe_insert("rotation_euler", frame=f)
        for f in range(1, SWING_F + 1):
            scene.frame_set(f)
        stage("swing run %.1f rad/s done" % omega)
        dg = bpy.context.evaluated_depsgraph_get()
        out = bpy.data.meshes.new_from_object(ob.evaluated_get(dg))
        cos = [v.co.copy() for v in out.vertices]  # object space = the body's frame
        bpy.data.objects.remove(ob, do_unlink=True)
        return cos
    def stable(cos, ref, limit):
        return all(math.isfinite(c.x) and math.isfinite(c.y) and math.isfinite(c.z) for c in cos) and             max((a - b).length for a, b in zip(cos, ref)) < limit
    # no collisions while swinging: the solver is much more stable and faster that way, and the
    # still run, which is subtracted, sags the same way
    body.modifiers["Collision"].show_viewport = False
    for attempt in range(3):
        still = run_swing(0.0)
        if stable(still, rest_co, 0.1):
            break
        print("still: unstable run, again")
    else:
        still = None
        print("WARNING swing skipped: the cloth solver was unstable")
    # Only the turn to the left is simulated; the turn to the right is its mirror image (the
    # jersey is symmetric), which also avoids a second run of the solver.
    for attempt in range(5 if still else 0):
        moved = run_swing(SWING_W)
        if stable(moved, still, 0.2):
            break
        print("SwingL: unstable run, again")
    else:
        moved = None
        print("WARNING swing skipped: the cloth solver was unstable")
    if moved:
        d = [moved[i] - still[i] for i in range(len(rest_co))]
        # light smoothing of the displacement field over the mesh
        bm.verts.ensure_lookup_table()
        for _ in range(2):
            d = [(d[v.index] + sum((d[e.other_vert(v).index] for e in v.link_edges), Vector()))
                 / (1 + len(v.link_edges)) for v in bm.verts]
        from mathutils import kdtree
        kd_m = kdtree.KDTree(len(rest_co))
        for i, c in enumerate(rest_co):
            kd_m.insert(c, i)
        kd_m.balance()
        mirror = [kd_m.find(Vector((-c.x, c.y, c.z)))[1] for c in rest_co]
        swing["SwingL"] = d
        swing["SwingR"] = [Vector((-d[j].x, d[j].y, d[j].z)) for j in mirror]
        L = sorted(x.length for x in d)
        print("SwingL: displacement median %.1f, 99%% %.1f, max %.1f cm" % (
            L[len(L) // 2] * 100, L[int(len(L) * 0.99)] * 100, L[-1] * 100))
    body.modifiers["Collision"].show_viewport = True
    scene.frame_set(1)
N_SIM = len(bm.verts)

# iron out simulation noise (small crinkles), keeping the larger folds
inner = [v for v in bm.verts if not v.is_boundary]
for _ in range(int(os.environ.get("SMOOTH", "3"))):
    bmesh.ops.smooth_vert(bm, verts=inner, factor=0.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)

# boundary loops: neckline, bottom hem, two cuffs
bm.edges.ensure_lookup_table()
bnd = [e for e in bm.edges if e.is_boundary]
loops, seen = [], set()
for e in bnd:
    if e in seen: continue
    loop = [e.verts[0]]
    cur, prev_e = e.verts[1], e
    seen.add(e)
    while cur is not loop[0]:
        loop.append(cur)
        nxt = [x for x in cur.link_edges if x.is_boundary and x is not prev_e and x not in seen]
        if not nxt: break
        prev_e = nxt[0]; seen.add(prev_e)
        cur = prev_e.other_vert(cur)
    loops.append(loop)
neck = max(loops, key=lambda l: sum(v.co.z for v in l) / len(l))
print("boundary loops", len(loops), [(len(l), round(sum(v.co.z for v in l) / len(l), 3)) for l in loops])
if len(set(neck)) != len(neck):
    print("WARNING neck loop repeats vertices")
stage("swing done")
# Seams: the sewing simulation leaves the welded seam lines zigzagging (alternate vertices pulled
# to either side, several mm). Each seam line is smoothed along its own length, and the fabric
# next to it is relaxed so it follows. Seam vertices are where UV islands meet; points where more
# than two seam lines meet (underarm) and the openings stay put.
def seam_smooth(passes):
    uvs = bm.loops.layers.uv.active
    key = lambda l: (round(l[uvs].uv.x, 5), round(l[uvs].uv.y, 5))
    on = [v for v in bm.verts if not v.is_boundary and len({key(l) for l in v.link_loops}) > 1]
    S = set(on)
    chain = {v: [e.other_vert(v) for e in v.link_edges if e.other_vert(v) in S] for v in on}
    line = [v for v in on if len(chain[v]) == 2]
    near = list({e.other_vert(v) for v in line for e in v.link_edges} - S - {w for w in bm.verts if w.is_boundary})
    for _ in range(passes):
        new = {v: v.co * 0.4 + (chain[v][0].co + chain[v][1].co) * 0.3 for v in line}
        for v, c in new.items():
            v.co = c
        bmesh.ops.smooth_vert(bm, verts=near, factor=0.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)
    print("seams smoothed:", len(line), "seam vertices,", len(near), "next to them")
seam_smooth(int(os.environ.get("SEAM_SMOOTH", "12")))
# Tidy the sleeve openings: the cuff edge is laid in a plane and smoothed along its length, and
# a band of fabric above it is ironed out more, so the cuff does not look crumpled where the
# underarm seam was pulled shut. The bottom hem only gets its edge smoothed (its waves are real
# drape).
def tidy_opening(loop, planar, rings, passes, roundness=0.5):
    n = len(loop)
    c = sum((v.co for v in loop), Vector()) / n
    old = {v: v.co.copy() for v in loop}
    if planar:
        nrm = Vector()
        for i in range(n):  # Newell's method
            a, b = loop[i].co - c, loop[(i + 1) % n].co - c
            nrm += a.cross(b)
        nrm.normalize()
        for v in loop:
            v.co -= nrm * (v.co - c).dot(nrm)
        # keep only the overall (elliptic) shape of the opening: radius around the center as a
        # low-order Fourier series of the angle, so dents at the underarm seam go away; then
        # make it rounder (a sleeve squashed against the arm in the simulation)
        import numpy as np
        e1 = (loop[0].co - c).normalized()
        e2 = nrm.cross(e1).normalized()
        th = np.array([math.atan2((v.co - c).dot(e2), (v.co - c).dot(e1)) for v in loop])
        r = np.array([(v.co - c).length for v in loop])
        A = np.stack([np.ones_like(th), np.cos(th), np.sin(th), np.cos(2 * th), np.sin(2 * th)], 1)
        coef = np.linalg.lstsq(A, r, rcond=None)[0]
        coef[3:] *= 1 - roundness
        rs = A @ coef
        for v, t, rr in zip(loop, th, rs):
            v.co = c + e1 * (rr * math.cos(t)) + e2 * (rr * math.sin(t))
    for _ in range(6):
        pts = [v.co.copy() for v in loop]
        for i, v in enumerate(loop):
            v.co = (pts[i - 1] + pts[i] * 2 + pts[(i + 1) % n]) / 4
    # carry the change of the edge up into the fabric, fading out over `rings` rows, so the
    # sleeve follows its new opening instead of only the edge moving
    delta = {v: v.co - old[v] for v in loop}
    src = {v: v for v in loop}
    band, front_ = [], list(loop)
    for k in range(1, rings + 1):
        nxt = []
        for v in front_:
            for e in v.link_edges:
                w = e.other_vert(v)
                if w not in src:
                    src[w] = src[v]
                    nxt.append(w)
        fall = (1 - k / (rings + 1)) ** 2
        for w in nxt:
            if not w.is_boundary:
                w.co += delta[src[w]] * fall
        band += [w for w in nxt if not w.is_boundary]
        front_ = nxt
    for _ in range(passes):
        bmesh.ops.smooth_vert(bm, verts=band, factor=0.6, use_axis_x=True, use_axis_y=True, use_axis_z=True)

_others = [l for l in loops if l is not neck]
_hem = min(_others, key=lambda l: sum(v.co.z for v in l) / len(l))
for l in _others:
    if l is _hem:
        tidy_opening(l, planar=False, rings=2, passes=2)
    else:
        tidy_opening(l, planar=True, rings=int(os.environ.get("CUFF_RINGS", "8")), passes=10)

# the openings were moved above; smooth the seams again where they reach them
seam_smooth(int(os.environ.get("SEAM_SMOOTH", "12")))
stage("openings tidied")
# Neckband: a strip of the same printed fabric, folded in half lengthwise (COLLAR_H finished
# height) and sewn onto the neckline. It is cut COLLAR_RATIO times the neckline length and
# stretched while sewing, so its folded top edge is shorter and leans in toward the neck.
COLLAR_H = float(os.environ.get("COLLAR_H", "2.0"))    # finished height, cm
COLLAR_RATIO = 0.88
COLLAR_GAP = 0.25                                      # between the two layers, cm
COLLAR_POS = (1.0, 2.0)   # atlas: outer layer y 0..H (seam at 0, fold at H), inner layer H..2H
uvl = bm.loops.layers.uv.active
n = len(neck)
c = sum((v.co for v in neck), Vector()) / n
lengths = [0.0]
for i in range(1, n + 1):
    lengths.append(lengths[-1] + (neck[i % n].co - neck[i - 1].co).length)
neck_len_cm = lengths[-1] * 100
neck_pts3 = [v.co.copy() for v in neck]
collar_len_cm = neck_len_cm * COLLAR_RATIO

# cross-section of the band: (up along the band, toward the neck) in cm, from the seam on the
# outside, over the rounded fold, back down on the inside
r = COLLAR_GAP / 2
prof = [(0, 0), (0.5, 0), (1.0, 0), (COLLAR_H - r - 0.2, 0)]
prof += [(COLLAR_H - r + r * math.sin(a), r - r * math.cos(a))
         for a in (math.pi * k / 6 for k in range(7))]
prof += [(1.0, COLLAR_GAP), (0.5, COLLAR_GAP), (0.15, COLLAR_GAP)]
plen_cm = [0.0]
for k in range(1, len(prof)):
    plen_cm.append(plen_cm[-1] + math.dist(prof[k], prof[k - 1]))
# the profile's arc length maps onto the atlas: fold at y = H
plen_cm = [x * (2 * COLLAR_H) / plen_cm[-1] for x in plen_cm]

# taken before the band is added: body neighbors of each neckline vertex, and which ones belong
# to the back piece (by their UVs; the back is the atlas' left half)
neck_set = set(neck)
body_nb = {v: [e.other_vert(v) for e in v.link_edges if e.other_vert(v) not in neck_set] for v in neck}
on_back = {v: any(l[uvl].uv.x * ATLAS < ATLAS_POS["front"][0] - 0.5 for l in v.link_loops) for v in neck}
up = Vector((0, 0, 1))
rings = []
for i, v in enumerate(neck):
    tan = (neck[(i + 1) % n].co - neck[i - 1].co).normalized()
    nb = body_nb[v]
    cont = -sum(((w.co - v.co).normalized() for w in nb), Vector())  # surface continued past the edge
    cont = (cont - tan * cont.dot(tan)).normalized()
    rad = v.co - c
    rad.z = 0
    rad = rad.normalized()
    d = (cont * 0.5 + up).normalized()
    d = d - rad * d.dot(rad) - rad * 0.32                  # lean in toward the neck
    d = (d - tan * d.dot(tan)).normalized()
    inn = -(rad - d * rad.dot(d) - tan * rad.dot(tan)).normalized()  # across the band, toward the neck
    ring = [v] + [bm.verts.new(v.co + (d * a + inn * b) * CM) for a, b in prof[1:]]
    rings.append(ring)
for i in range(n):
    j = (i + 1) % n
    a, b = neck[i], neck[j]
    e = next(x for x in a.link_edges if x.other_vert(a) is b)
    a_to_b = any(l.vert is a and l.link_loop_next.vert is b for l in e.link_faces[0].loops)
    u0 = (COLLAR_POS[0] + lengths[i] / lengths[-1] * collar_len_cm) / ATLAS
    u1 = (COLLAR_POS[0] + lengths[i + 1] / lengths[-1] * collar_len_cm) / ATLAS
    for k in range(len(prof) - 1):
        pa, pb, qa, qb = rings[i][k], rings[j][k], rings[i][k + 1], rings[j][k + 1]
        quad = (pb, pa, qa, qb) if a_to_b else (pa, pb, qb, qa)
        f = bm.faces.new(quad)
        v0 = (COLLAR_POS[1] + plen_cm[k]) / ATLAS
        v1 = (COLLAR_POS[1] + plen_cm[k + 1]) / ATLAS
        for l in f.loops:
            l[uvl].uv = (u0 if l.vert in (pa, qa) else u1, v0 if l.vert in (pa, pb) else v1)

# back neck tape: covers the neckband seam inside the back, shoulder to shoulder
TAPE_W = 1.0   # cm
TAPE_POS = (1.0, 8.0)
back_idx = [i for i in range(n) if on_back[neck[i]]]
torso_in = Vector((0, c.y, c.z - 0.15))  # a point inside the chest, below the neckline
if back_idx and len(back_idx) < n:
    start = next(i for i in back_idx if (i - 1) % n not in back_idx)
    run = []
    k = start
    while k in back_idx:
        run.append(k); k = (k + 1) % n
    tape = []
    for i in run:
        v = neck[i]
        tan = (neck[(i + 1) % n].co - neck[i - 1].co).normalized()
        nb = body_nb[v]
        down = sum(((w.co - v.co).normalized() for w in nb), Vector())
        down = (down - tan * down.dot(tan)).normalized()
        nrm = tan.cross(down).normalized()
        if nrm.dot(torso_in - v.co) < 0:
            nrm = -nrm
        in_off = nrm * 0.0018
        tape.append((bm.verts.new(v.co + in_off), bm.verts.new(v.co + in_off + down * TAPE_W * CM)))
    s_cm = [0.0]
    for k in range(1, len(run)):
        s_cm.append(s_cm[-1] + (neck[run[k]].co - neck[run[k - 1]].co).length * 100)
    for k in range(len(run) - 1):
        f = bm.faces.new((tape[k][0], tape[k + 1][0], tape[k + 1][1], tape[k][1]))
        for l, uv in zip(f.loops, [(s_cm[k], TAPE_W), (s_cm[k + 1], TAPE_W), (s_cm[k + 1], 0), (s_cm[k], 0)]):
            l[uvl].uv = ((TAPE_POS[0] + uv[0]) / ATLAS, (TAPE_POS[1] + uv[1]) / ATLAS)
    tape_len_cm = s_cm[-1]
else:
    tape_len_cm = 0.0
print("neckline %.1f cm, neckband %.1f x %.1f cm, back tape %.1f cm" % (neck_len_cm, collar_len_cm, 2 * COLLAR_H, tape_len_cm))

# Hems: the allowance at the bottom and at the cuffs is folded inside. Each hem gets a rounded
# fold edge and an inner layer of the allowance's width, lying just inside the outer fabric.
# The inner layer's UVs continue from the fold into the allowance area of the pattern piece, so
# the print and the stitching drawn there show up on the inside, like on the cut fabric.
others = [l for l in loops if l is not neck]
hem_loop = min(others, key=lambda l: sum(v.co.z for v in l) / len(l))
FOLD = [(0.0012, 0.0006, -0.0010), (0.0045, 0.0026, -0.0006)]  # (fold dist m, inward m, along t m)
INNER = 0.0028  # gap between outer fabric and the inner layer, m
OPEN_RINGS = 8  # rings of fabric next to the cuffs and hem whose swing is ironed out
INNER_ROWS = 4  # rows of the inner layer along its width
inner_layer = []  # the hems' inner layer vertices, kept under the outer fabric in the morphs too

# the outer fabric (simulated part), to lay the hems' inner layers just under it
from mathutils.bvhtree import BVHTree
bm.verts.index_update()
_sim_faces = [[v.index for v in f.verts] for f in bm.faces if all(v.index < N_SIM for v in f.verts)]
outer_bvh = BVHTree.FromPolygons([v.co.copy() for v in bm.verts], _sim_faces)

def fold_strip(loop, depth_cm, axis=None):
    """axis: one direction for the whole fold (into the garment), so the inner layer stays
    straight even where the simulated fabric next to the edge is uneven."""
    n = len(loop)
    in_loop = set(loop)
    c = sum((v.co for v in loop), Vector()) / n
    rings = []
    for i, v in enumerate(loop):
        tan = (loop[(i + 1) % n].co - loop[i - 1].co).normalized()
        nb = [e.other_vert(v) for e in v.link_edges if e.other_vert(v) not in in_loop]
        t = axis.copy() if axis else (sum(((w.co - v.co).normalized() for w in nb), Vector()) if nb else Vector((0, 0, 1)))
        t = (t - tan * t.dot(tan)).normalized()          # along the fabric, away from the edge
        inw = c - v.co
        inw = (inw - t * inw.dot(t) - tan * inw.dot(tan)).normalized()  # toward the body
        ring = [v.co - t * along + inw * dn for _, dn, along in FOLD]
        # inner layer: several rows, each placed just under the outer fabric (nearest point on it,
        # pushed in along its normal), so it follows the sleeve's taper and curve instead of
        # cutting through it as one flat strip
        for k in range(1, INNER_ROWS + 1):
            s_ = depth_cm * CM * k / INNER_ROWS
            p = v.co + t * s_
            loc, nrm, _, _ = outer_bvh.find_nearest(p)
            if loc is None:
                ring.append(p + inw * INNER)
                continue
            into = (c + t * s_) - loc
            nrm = nrm if nrm.dot(into) > 0 else -nrm
            ring.append(loc + nrm * INNER)
        made = [bm.verts.new(p) for p in ring]
        inner_layer.extend(made[len(FOLD):])
        rings.append(made)
    dists = [d for d, _, _ in FOLD] + [depth_cm * CM * k / INNER_ROWS for k in range(1, INNER_ROWS + 1)]
    for i in range(n):
        a, b = loop[i], loop[(i + 1) % n]
        e = next(x for x in a.link_edges if x.other_vert(a) is b)
        face = e.link_faces[0]
        uv = {l.vert: l[uvl].uv.copy() for l in face.loops}
        a_to_b = any(l.vert is a and l.link_loop_next.vert is b for l in face.loops)
        prev = (a, b)
        ring_a, ring_b = rings[i], rings[(i + 1) % n]
        for k in range(len(dists)):
            cur = (ring_a[k], ring_b[k])
            # wind against the outer face so the normals stay consistent across the fold
            quad = (prev[1], prev[0], cur[0], cur[1]) if a_to_b else (prev[0], prev[1], cur[1], cur[0])
            f = bm.faces.new(quad)
            d0 = 0.0 if k == 0 else dists[k - 1]
            d1 = dists[k]
            for l in f.loops:
                d = d1 if l.vert in (ring_a[k], ring_b[k]) else d0
                base = uv[a] if l.vert in (a, ring_a[k]) or (k > 0 and l.vert is ring_a[k - 1]) else uv[b]
                l[uvl].uv = (base.x, base.y - d / CM / ATLAS)
            prev = cur

hem_pts = [v.co.copy() for v in hem_loop]
cuff_r_pts = [v.co.copy() for v in min((l for l in others if l is not hem_loop),
                                       key=lambda l: sum(v.co.x for v in l))]
cuff_pts = [v.co.copy() for v in max((l for l in others if l is not hem_loop),
                                     key=lambda l: sum(v.co.x for v in l))]
def opening_axis(loop):
    """Normal of the opening's plane, pointing into the garment."""
    n = len(loop)
    c = sum((v.co for v in loop), Vector()) / n
    nrm = Vector()
    for i in range(n):
        nrm += (loop[i].co - c).cross(loop[(i + 1) % n].co - c)
    nrm.normalize()
    g = sum((v.co for v in bm.verts[:N_SIM]), Vector()) / N_SIM
    return nrm if nrm.dot(g - c) > 0 else -nrm

bm.verts.ensure_lookup_table()
fold_strip(hem_loop, HEM_BODY, axis=Vector((0, 0, 1)))
for l in others:
    if l is not hem_loop:
        fold_strip(l, SLEEVE_HEM, axis=opening_axis(l))

for f in bm.faces:
    f.smooth = True
bm.normal_update()
bm.verts.index_update()
inner_idx = [v.index for v in inner_layer]
final = bpy.data.meshes.new("DresFinal")
bm.to_mesh(final)
bm.free()
jersey = bpy.data.objects.new("DresFinal", final)
scene.collection.objects.link(jersey)
garment.hide_viewport = True

if swing:
    # Vertices added after the simulation (neckband, hem folds, tape) are tied to the nearest
    # simulated vertex in its local frame (surface normal + direction to a neighbour), so they
    # turn with the fabric: a hem's inner layer stays inside the outer one when the hem flares.
    import numpy as np
    from mathutils import kdtree
    kd = kdtree.KDTree(N_SIM)
    for i in range(N_SIM):
        kd.insert(final.vertices[i].co, i)
    kd.balance()
    nv = len(final.vertices)
    src = [kd.find(final.vertices[i].co)[1] for i in range(N_SIM, nv)]
    tris = []
    for poly in final.polygons:
        vs = poly.vertices[:]
        if max(vs) < N_SIM:
            tris += [(vs[0], vs[k], vs[k + 1]) for k in range(1, len(vs) - 1)]
    tris = np.array(tris)
    nbr = np.zeros(N_SIM, int)
    for e in final.edges:
        a, b = e.vertices
        if a < N_SIM and b < N_SIM:
            nbr[a], nbr[b] = b, a
    def frames(P):
        fn = np.cross(P[tris[:, 1]] - P[tris[:, 0]], P[tris[:, 2]] - P[tris[:, 0]])
        N = np.zeros_like(P)
        for k in range(3):
            np.add.at(N, tris[:, k], fn)
        N /= np.linalg.norm(N, axis=1, keepdims=True) + 1e-12
        T = P[nbr] - P
        T -= N * (T * N).sum(1, keepdims=True)
        T /= np.linalg.norm(T, axis=1, keepdims=True) + 1e-12
        return np.stack([T, np.cross(N, T), N], axis=1)  # rows: t, b, n
    P0 = np.array([final.vertices[i].co[:] for i in range(N_SIM)])
    # The openings were ironed out at rest (tidy_opening); iron the swing displacement there too,
    # so the moving cuffs and hem stay smooth and their inner layer has a smooth surface to follow.
    adj = [[] for _ in range(N_SIM)]
    for e in final.edges:
        a_, b_ = e.vertices
        if a_ < N_SIM and b_ < N_SIM:
            adj[a_].append(b_); adj[b_].append(a_)
    edge_cnt = {}
    for poly in final.polygons:
        vs = poly.vertices[:]
        if max(vs) < N_SIM:
            for k in range(len(vs)):
                ek = tuple(sorted((vs[k], vs[(k + 1) % len(vs)])))
                edge_cnt[ek] = edge_cnt.get(ek, 0) + 1
    ring = {v for ek, c_ in edge_cnt.items() if c_ == 1 for v in ek}
    neck_z = max(P0[list(ring), 2])
    ring = {v for v in ring if P0[v, 2] < neck_z - 0.08}  # cuffs and hem, not the neckline
    depth = {v: 0 for v in ring}
    front = list(ring)
    for r in range(1, OPEN_RINGS + 1):
        nxt = []
        for v in front:
            for w in adj[v]:
                if w not in depth:
                    depth[w] = r; nxt.append(w)
        front = nxt
    band = np.array(sorted(depth))
    wgt = np.array([1 - depth[v] / (OPEN_RINGS + 1) for v in band])[:, None]
    nb_lists = [adj[v] for v in band]
    def iron(D):
        D = D.copy()
        for _ in range(12):
            avg = np.array([D[l].mean(0) for l in nb_lists])
            D[band] = D[band] * (1 - 0.6 * wgt) + avg * 0.6 * wgt
        return D
    X = np.array([final.vertices[i].co[:] for i in range(N_SIM, nv)])
    F0 = frames(P0)
    local_off = np.einsum("kij,kj->ki", F0[src], X - P0[src])
    jersey.shape_key_add(name="Basis", from_mix=False)
    for name, d in swing.items():
        key = jersey.shape_key_add(name=name, from_mix=False)
        key.value = 0.0  # new shape keys start fully on in Blender 5
        P1 = P0 + iron(np.array([d[i][:] for i in range(N_SIM)]))
        F1 = frames(P1)
        X1 = P1[src] + np.einsum("kji,kj->ki", F1[src], local_off)
        # the hems' inner layer: laid again just under the moved outer fabric, at its rest depth
        bvh1 = BVHTree.FromPolygons([Vector(p) for p in P1], _sim_faces)
        for j in inner_idx:
            loc0, n0, _, _ = outer_bvh.find_nearest(final.vertices[j].co)
            h0 = (final.vertices[j].co - loc0).dot(n0)
            k = j - N_SIM
            loc1, n1, _, _ = bvh1.find_nearest(Vector(X1[k]))
            if loc1 is not None:
                X1[k] = loc1 + n1 * h0
        co = np.concatenate([P1, X1]).ravel()
        key.data.foreach_set("co", co)
print("final verts", len(final.vertices), "tris", sum(len(p.vertices) - 2 for p in final.polygons))

mat = bpy.data.materials.new("Dres")
final.materials.append(mat)

stage("final mesh")
# ---------------------------------------------------------------- export

for o in scene.objects:
    o.select_set(o is jersey)
bpy.context.view_layer.objects.active = jersey
bpy.ops.export_scene.gltf(filepath=os.path.join(OUT, "jersey.glb"), export_format="GLB", use_selection=True,
                          export_apply=True, export_yup=True,
                          export_animations=False, export_morph=bool(swing), export_morph_normal=False)

def local_lm(lm, bb):
    return {k: [round(v[0] - bb[0], 2), round(v[1] - bb[1], 2)] for k, v in lm.items()}

layout = {
    "atlasCm": ATLAS,
    "pieces": {
        name: {
            "atlas": list(ATLAS_POS[name]),
            "size": [round(PIECE_BB[name][2] - PIECE_BB[name][0], 2), round(PIECE_BB[name][3] - PIECE_BB[name][1], 2)],
            "outline": [[round(p[0] - PIECE_BB[name][0], 2), round(p[1] - PIECE_BB[name][1], 2)]
                        for _, s, _ in pieces[name] for p in s[:-1]],
        } for name in pieces
    },
    "landmarks": {"front": local_lm(front_lm, front_bb), "back": local_lm(back_lm, body_bb),
                  "sleeve": local_lm(slv_lm, slv_bb)},
    # neckband as cut: outer layer y 0..H (seam at y = 0), fold at y = H, inner layer H..2H
    "collar": {"atlas": list(COLLAR_POS), "size": [round(collar_len_cm, 2), 2 * COLLAR_H]},
    "backTape": {"atlas": list(TAPE_POS), "size": [round(tape_len_cm, 2), TAPE_W]},
    # body: fold line at y = body (y 0..body folded inside); sleeves: fold at y = 0, allowance below
    "hems": {"body": HEM_BODY, "sleeve": round(SLEEVE_HEM, 2)},
}
json.dump(layout, open(os.path.join(OUT, "layout.json"), "w"), indent=1)

# ---------------------------------------------------------------- preview texture (Blender only)
# Plain color with a twin-needle coverstitch on every hem, outside and inside, so the hems can
# be looked at in Blender. Not exported: the site paints its own texture.
import numpy as np
TEX = 4096
PX = TEX / ATLAS
img = np.empty((TEX, TEX, 4), np.float32)
img[:] = (0.05, 0.11, 0.32, 1.0)
THREAD = (0.78, 0.8, 0.86, 1.0)

def stitch_row(x0, x1, y, dash=0.32, gap=0.12, width=0.07):
    r0, r1 = int((y - width) * PX), int((y + width) * PX) + 1
    x = x0
    while x < x1:
        img[r0:r1, int(x * PX):int(min(x + dash, x1) * PX)] = THREAD
        x += dash + gap

def twin_needle(x0, x1, fold_y, depth, up):
    # coverstitch through both layers, needles 0.6 cm apart, about 0.5 cm before the raw edge
    for s in (depth - 0.5, depth - 1.1):
        stitch_row(x0, x1, fold_y + s, gap=0.12)       # outside
        stitch_row(x0, x1, fold_y - s, dash=0.15, gap=0.05, width=0.05)  # inside (looper side)

for name in ("front", "back"):
    bb = PIECE_BB[name]; ox, oy = ATLAS_POS[name]
    twin_needle(ox, ox + bb[2] - bb[0], oy + HEM_BODY, HEM_BODY, True)
for name in ("sleeve_r", "sleeve_l"):
    bb = PIECE_BB[name]; ox, oy = ATLAS_POS[name]
    twin_needle(ox, ox + bb[2] - bb[0], oy, SLEEVE_HEM, True)
def stitch_curve(pts, offset, inside_poly, dash=0.32, gap=0.12, width=0.07):
    """Dashed stitch line parallel to a pattern polyline (cm), `offset` cm into the piece."""
    off = []
    for k in range(len(pts)):
        a, b = pts[max(k - 1, 0)], pts[min(k + 1, len(pts) - 1)]
        tx, ty = b[0] - a[0], b[1] - a[1]
        L = math.hypot(tx, ty) or 1
        nx, ny = -ty / L, tx / L
        p = pts[k]
        if not inside(((p[0] + nx * 0.3), (p[1] + ny * 0.3)), inside_poly):
            nx, ny = -nx, -ny
        off.append((p[0] + nx * offset, p[1] + ny * offset))
    s = 0.0
    w = max(1, int(width * PX))
    for k in range(len(off) - 1):
        (x0, y0), (x1, y1) = off[k], off[k + 1]
        L = math.dist(off[k], off[k + 1])
        steps = max(1, int(L / 0.02))
        for q in range(steps):
            if (s + L * q / steps) % (dash + gap) < dash:
                x = x0 + (x1 - x0) * q / steps; y = y0 + (y1 - y0) * q / steps
                img[int(y * PX) - w:int(y * PX) + w + 1, int(x * PX) - w:int(x * PX) + w + 1] = THREAD
        s += L

# neckband: twin-needle topstitch on the body, just below the band seam
for name, seg_, poly in (("front", front_seg, body_raw[1]), ("back", back_seg, body_raw[0])):
    bb = PIECE_BB[name]; ox, oy = ATLAS_POS[name]
    to_atlas = lambda p: (p[0] - bb[0] + ox, p[1] - bb[1] + oy)
    neck_pts = [to_atlas(p) for p in seg_["neck"]]
    poly_a = [to_atlas(p) for p in poly]
    for o in (0.5, 1.1):
        stitch_curve(neck_pts, o, poly_a)
# back neck tape in a contrasting color
img[int(TAPE_POS[1] * PX):int((TAPE_POS[1] + TAPE_W) * PX), int(TAPE_POS[0] * PX):int((TAPE_POS[0] + tape_len_cm) * PX)] = (0.75, 0.1, 0.12, 1)

tex = bpy.data.images.new("DresTekstura", TEX, TEX, alpha=False)
tex.pixels.foreach_set(img.ravel())
tex.pack()
mat.use_nodes = True
nt = mat.node_tree
bsdf = nt.nodes.get("Principled BSDF")
bsdf.inputs["Roughness"].default_value = 0.8
if "Sheen Weight" in bsdf.inputs:
    bsdf.inputs["Sheen Weight"].default_value = 0.3
tnode = nt.nodes.new("ShaderNodeTexImage")
tnode.image = tex
tnode.interpolation = "Cubic"
tnode.location = (-400, 300)
nt.links.new(tnode.outputs["Color"], bsdf.inputs["Base Color"])
mat.use_backface_culling = False

# ---------------------------------------------------------------- previews

scene.render.engine = "BLENDER_WORKBENCH"
scene.display.shading.light = "STUDIO"
scene.display.shading.color_type = "SINGLE"
scene.display.shading.single_color = (0.85, 0.45, 0.2)
scene.display.shading.show_cavity = True
scene.render.resolution_x = 900
scene.render.resolution_y = 900
scene.render.film_transparent = False
cam_data = bpy.data.cameras.new("Cam")
cam_data.type = "ORTHO"
cam_data.ortho_scale = 1.15
cam = bpy.data.objects.new("Cam", cam_data)
scene.collection.objects.link(cam)
scene.camera = cam
target = Vector((0, 0, 0.36))
views = {"front": Vector((0, -3, 0.45)), "back": Vector((0, 3, 0.45)), "side": Vector((-2.2, -2.2, 0.6)),
         "top": Vector((0.01, -0.6, 3))}
for show_body in (False, True):
    body.hide_render = not show_body
    for vname, loc in views.items():
        if show_body and vname not in ("front", "side"): continue
        cam.location = loc
        cam.rotation_euler = (target - loc).to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = os.path.join(OUT, "preview_%s%s.png" % (vname, "_body" if show_body else ""))
        bpy.ops.render.render(write_still=True)

# hem close-ups with the stitch texture: bottom hem from the front and from below (inside),
# and the left cuff
scene.display.shading.color_type = "TEXTURE"
body.hide_render = True
hem_c = sum(hem_pts, Vector()) / len(hem_pts)
cuff_c = sum(cuff_pts, Vector()) / len(cuff_pts)
neck_c = sum(neck_pts3, Vector()) / len(neck_pts3)
cuff_r_c = sum(cuff_r_pts, Vector()) / len(cuff_r_pts)
hem_front = Vector((hem_c.x + 0.08, min(p.y for p in hem_pts), hem_c.z))
closeups = {
    "hem_front": (hem_front + Vector((0.05, -0.45, 0.12)), hem_front + Vector((0, 0, 0.01)), 0.22),
    "hem_inside": (hem_c + Vector((0.02, -0.25, -0.5)), hem_front + Vector((0, 0.06, 0.02)), 0.3),
    "cuff": (cuff_c + Vector((0.35, -0.3, -0.05)), cuff_c, 0.26),
    "cuff_r": (cuff_r_c + Vector((-0.35, -0.3, -0.05)), cuff_r_c, 0.26),
    "cuff_under": (cuff_c + Vector((0.1, -0.25, -0.45)), cuff_c, 0.26),
    "neck_front": (neck_c + Vector((0.12, -0.55, 0.25)), neck_c + Vector((0, -0.03, -0.02)), 0.3),
    "neck_inside": (neck_c + Vector((0.0, -0.35, 0.6)), neck_c + Vector((0, 0.03, -0.02)), 0.3),
}
for cname, (loc, tgt, scale) in closeups.items():
    cam.data.ortho_scale = scale
    cam.location = loc
    cam.rotation_euler = (tgt - loc).to_track_quat("-Z", "Y").to_euler()
    scene.render.filepath = os.path.join(OUT, "closeup_%s.png" % cname)
    bpy.ops.render.render(write_still=True)
body.hide_render = False
cam.data.ortho_scale = 1.15

# show the texture in the viewport's Solid mode when the file is opened
for scr in bpy.data.screens:
    for area in scr.areas:
        if area.type == "VIEW_3D":
            for sp in area.spaces:
                if sp.type == "VIEW_3D":
                    sp.shading.type = "SOLID"
                    sp.shading.color_type = "TEXTURE"

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, "jersey.blend"))
print("DONE")
