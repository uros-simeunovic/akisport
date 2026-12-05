"""
Ready-made designs for the 3D jersey on the site, made from sublimation print files (pieces
packed on paper, some rotated, often several players or customers on one sheet).

1) Find every size L football jersey in some print PDFs and make a contact sheet:

     python 3d/design_from_print.py scan PRINT.pdf [PRINT2.pdf ...]

   -> build-3d/dizajni/pregled.png  (numbered previews: front and back of each jersey found)
      build-3d/dizajni/pregled.json (what each number refers to)

2) Add one of them to the site by its number:

     python 3d/design_from_print.py add N DESIGN_ID --label "Naziv"

   -> build-3d/dizajni/DESIGN_ID.pdf         one jersey, pieces upright, in the atlas layout
      public/dres-3d/dizajni/DESIGN_ID.webp  texture 4096 px (and -2k.webp, 2048 px)
      public/dres-3d/dizajni/DESIGN_ID-maska.png  recolor mask: R = main color, G = second
      public/dres-3d/dizajni/DESIGN_ID-3d.webp    3D picture of the jersey (rendered in Blender)
      and the design is added to (or updated in) src/lib/jersey-designs.json.

   Remove one: python 3d/design_from_print.py remove DESIGN_ID

Pieces are recognized by shape: every closed outline in the print is matched against the size L
pattern (build-3d/pieces.json) to 0.5 cm, so other sizes are skipped. A front is paired with the
nearest back and sleeves on the same sheet, so customers packed together do not get mixed.
Uses build-3d/out/layout.json (the UV atlas from build_jersey.py; LAYOUT=path to override).
Needs PyMuPDF, numpy, Pillow, scipy; the 3D picture needs Blender (BLENDER=path to override).
"""
import json, math, os, subprocess, sys
import numpy as np
import pymupdf
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WORK = os.path.join(ROOT, "build-3d", "dizajni")
PUB = os.path.join(ROOT, "public", "dres-3d", "dizajni")
LIST = os.path.join(ROOT, "src", "lib", "jersey-designs.json")
BLENDER = os.environ.get("BLENDER", r"C:\Program Files\Blender Foundation\Blender 5.1\blender.exe")
PT = 2.54 / 72
raw = json.load(open(os.path.join(ROOT, "build-3d", "pieces.json")))
layout = json.load(open(os.environ.get("LAYOUT", os.path.join(ROOT, "build-3d", "out", "layout.json"))))
ATLAS = layout["atlasCm"]
TEX = 4096
PX = TEX / ATLAS

def bbox(pts):
    xs = [p[0] for p in pts]; ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)

# pattern bounding boxes as used by build_jersey.py for the atlas
fold_y = raw[2][1][1]
SLEEVE_BB = bbox([p for p in raw[2] if p[1] >= fold_y - 0.05])
PIECE = {  # atlas piece: (pattern index, bbox origin used in the atlas)
    "back": (0, bbox(raw[0])),
    "front": (1, bbox(raw[1])),
    "sleeve_r": (2, SLEEVE_BB),
    "sleeve_l": (2, SLEEVE_BB),
}
KIND = {0: "back", 1: "front", 2: "sleeve"}

# ------------------------------------------------------------------ finding pieces

def outline(dr):
    return [(it[1].x * PT, -it[1].y * PT) for it in dr["items"] if it[0] in ("l", "c")]

def rotate(p, rot):
    """Rotate a point (y up) counterclockwise by rot degrees (a multiple of 90)."""
    x, y = p
    return {0: (x, y), 90: (-y, x), 180: (-x, -y), 270: (y, -x)}[rot % 360]

def fit(P, Q):
    """Best rotation (0/90/180/270) of pattern Q onto print outline P (no mirroring: the print
    is seen from the outside like the pattern). Returns (error cm, rot, (cx, cy))."""
    best = None
    for rot in (0, 90, 180, 270):
        Tq = [rotate(q, rot) for q in Q]
        cx = sum(x for x, _ in P) / len(P) - sum(x for x, _ in Tq) / len(Tq)
        cy = sum(y for _, y in P) / len(P) - sum(y for _, y in Tq) / len(Tq)
        err = sum(min(math.dist((x + cx, y + cy), p) for p in P) for x, y in Tq[::3]) / len(Tq[::3])
        if best is None or err < best[0]:
            best = (err, rot, (cx, cy))
    return best

def page_pieces(page):
    """All size L jersey pieces and neckband strips on a page."""
    pieces, strips = [], []
    for dr in page.get_drawings(extended=True):
        if dr["type"] == "clip" and dr.get("level") == 1:
            P = outline(dr)
            for k in (0, 1, 2):
                if abs(len(P) - len(raw[k])) > 2:
                    continue
                err, rot, c = fit(P, raw[k])
                if err < 0.5:  # some prints add about 3 mm around the pattern; sizes differ by ~2 cm
                    r = pymupdf.Rect(dr["scissor"])
                    if any(q["kind"] == KIND[k] and pymupdf.Rect(q["rect"]) == r for q in pieces):
                        break  # the same outline drawn twice
                    pieces.append(dict(kind=KIND[k], rect=list(r), rot=rot, c=list(c), outline=P))
                    break
        elif dr["type"] == "s" and dr["rect"].width * PT > 60 and 4 < dr["rect"].height * PT < 9:
            strips.append(list(dr["rect"]))  # neckband strip (TRAKA): long, about 6.5 cm high
    return pieces, strips

def center(r):
    return ((r[0] + r[2]) / 2, (r[1] + r[3]) / 2)

def group(pieces, strips):
    """Pair each front with the nearest back, two nearest sleeves and the nearest strip."""
    fronts = [p for p in pieces if p["kind"] == "front"]
    backs = [p for p in pieces if p["kind"] == "back"]
    sleeves = [p for p in pieces if p["kind"] == "sleeve"]
    used_b, used_s, out = set(), set(), []
    for f in fronts:
        cf = center(f["rect"])
        cand = [i for i in range(len(backs)) if i not in used_b] or list(range(len(backs)))
        if not cand:
            continue
        b = min(cand, key=lambda i: math.dist(cf, center(backs[i]["rect"])))
        used_b.add(b)
        mid = ((cf[0] + center(backs[b]["rect"])[0]) / 2, (cf[1] + center(backs[b]["rect"])[1]) / 2)
        cand = [i for i in range(len(sleeves)) if i not in used_s] or list(range(len(sleeves)))
        cand.sort(key=lambda i: math.dist(mid, center(sleeves[i]["rect"])))
        s = (cand + cand)[:2]
        used_s.update(s)
        strip = min(strips, key=lambda r: math.dist(mid, center(r))) if strips else None
        # sleeves that are not printed (plain fabric) are None: painted in the body's color
        out.append(dict(front=f, back=backs[b], sleeve_r=sleeves[s[0]] if s else None,
                        sleeve_l=sleeves[s[1]] if s else None, traka=strip))
    return out

def piece_image(doc, pno, p, dpi):
    pix = doc[pno].get_pixmap(clip=pymupdf.Rect(p["rect"]), dpi=dpi, alpha=False)
    im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    return im.rotate(-p["rot"], expand=True) if p["rot"] else im

def scan(paths):
    os.makedirs(WORK, exist_ok=True)
    found, tiles = [], []
    for path in paths:
        doc = pymupdf.open(path)
        for pno in range(len(doc)):
            pieces, strips = page_pieces(doc[pno])
            for j in group(pieces, strips):
                n = len(found) + 1
                found.append(dict(n=n, pdf=os.path.abspath(path), page=pno, **j))
                f, b = piece_image(doc, pno, j["front"], 14), piece_image(doc, pno, j["back"], 14)
                tile = Image.new("RGB", (f.width + b.width + 30, max(f.height, b.height) + 46), "white")
                tile.paste(f, (0, 0)); tile.paste(b, (f.width + 30, 0))
                ImageDraw.Draw(tile).text((4, tile.height - 40), "#%d  %s  str. %d" % (
                    n, os.path.basename(path), pno + 1), fill="black", font=FONT)
                tiles.append(tile)
                print("#%d  %s page %d" % (n, os.path.basename(path), pno + 1))
    json.dump(found, open(os.path.join(WORK, "pregled.json"), "w"), indent=1)
    if not tiles:
        print("no size L football jerseys found")
        return
    cols = 4
    w = max(t.width for t in tiles) + 20
    h = max(t.height for t in tiles) + 20
    sheet = Image.new("RGB", (w * cols, h * math.ceil(len(tiles) / cols)), (235, 235, 235))
    for i, t in enumerate(tiles):
        sheet.paste(t, ((i % cols) * w + 10, (i // cols) * h + 10))
    sheet.save(os.path.join(WORK, "pregled.png"))
    print("contact sheet:", os.path.join(WORK, "pregled.png"))

try:
    FONT = ImageFont.truetype("arial.ttf", 30)
except OSError:
    FONT = ImageFont.load_default()

# ------------------------------------------------------------------ building a design

ROT_SIGN = 1  # direction of show_pdf_page's rotate relative to the print's rotation

def to_atlas(found, name, P):
    """Print point (cm, y up) -> atlas (cm, y up)."""
    f = found[name]
    _, bb = PIECE[name]
    ox, oy = layout["pieces"][name]["atlas"]
    x, y = rotate((P[0] - f["c"][0], P[1] - f["c"][1]), -f["rot"])
    return x - bb[0] + ox, y - bb[1] + oy

def color_mask(im2, inside2):
    """Weights of the design's two main colors, each one of: a hue family, near-black, near-white;
    picked by how much of the jersey they cover. Returns (w_main, w_second, info)."""
    a = np.asarray(im2, np.float32) / 255
    mx, mn = a.max(2), a.min(2)
    sat = np.where(mx > 0, (mx - mn) / np.maximum(mx, 1e-6), 0)
    d = np.maximum(mx - mn, 1e-6)
    r_, g_, b_ = a[..., 0], a[..., 1], a[..., 2]
    hue = np.where(mx == r_, ((g_ - b_) / d) % 6, np.where(mx == g_, (b_ - r_) / d + 2, (r_ - g_) / d + 4)) * 60
    smooth = lambda x, e0, e1: np.clip((x - e0) / (e1 - e0), 0, 1)
    colored = (sat > 0.35) & (mx > 0.25) & inside2
    cands = {
        "dark": (1 - smooth(mx, 0.12, 0.3)),
        "light": smooth(mx, 0.8, 0.9) * (1 - smooth(sat, 0.12, 0.25)),
        "gray": smooth(mx, 0.3, 0.4) * (1 - smooth(mx, 0.8, 0.9)) * (1 - smooth(sat, 0.12, 0.25)),
    }
    if colored.any():
        hist, edges = np.histogram(hue[colored], bins=72, range=(0, 360))
        peaks = []
        for k in np.argsort(hist)[::-1]:
            h = edges[k] + 2.5
            if hist[k] < colored.sum() * 0.03 or len(peaks) == 2:
                break
            if all(abs((h - p + 180) % 360 - 180) > 40 for p in peaks):
                peaks.append(h)
        for h in peaks:
            dh = np.abs((hue - h + 180) % 360 - 180)
            cands["hue%.0f" % h] = smooth(dh, 36, 20) * smooth(sat, 0.2, 0.4) * smooth(mx, 0.06, 0.16)
    area = {k: float((w * inside2).sum()) for k, w in cands.items()}
    order = sorted(area, key=area.get, reverse=True)
    main, second = order[0], order[1]
    w_main = cands[main]
    w_second = cands[second] * (1 - w_main)
    lin = np.where(a <= 0.04045, a / 12.92, ((a + 0.055) / 1.055) ** 2.4)
    lum = lin @ np.array([0.2126, 0.7152, 0.0722])
    core_m = (w_main > 0.95) & inside2
    core_s = (w_second > 0.95) & inside2
    base_lum = float(np.percentile(lum[core_m], 80)) if core_m.any() else 0.5
    main_col = np.median(a[core_m & (lum >= base_lum * 0.85)], axis=0) if core_m.any() else np.zeros(3)
    second_col = np.median(a[core_s], axis=0) if core_s.any() else np.zeros(3)
    hexc = lambda c: "#%02x%02x%02x" % tuple(int(round(v * 255)) for v in c)
    return w_main, w_second, dict(primary=hexc(main_col), secondary=hexc(second_col),
                                  baseLum=round(max(base_lum, 0.002), 4), kinds=(main, second))

def build(j, design_id, label):
    doc = pymupdf.open(j["pdf"])
    pno = j["page"]
    found = {k: j[k] for k in PIECE if j[k]}
    out = pymupdf.open()
    W = ATLAS / PT
    page = out.new_page(width=W, height=W)
    pt = lambda a: pymupdf.Point(a[0] / PT, (ATLAS - a[1]) / PT)  # atlas cm -> page pt (y down)
    for name in found:
        f = found[name]
        r = pymupdf.Rect(f["rect"])
        corners = [to_atlas(found, name, (x * PT, -y * PT)) for x, y in ((r.x0, r.y0), (r.x1, r.y1))]
        target = pymupdf.Rect(pt(corners[0]), pt(corners[1])).normalize()
        page.show_pdf_page(target, doc, pno, clip=r, rotate=ROT_SIGN * f["rot"])
        # hide anything of the neighboring pieces that falls inside this piece's rectangle
        poly = [pt(to_atlas(found, name, p)) for p in f["outline"]]
        sh = page.new_shape()
        sh.draw_rect(pymupdf.Rect(target.x0 - 9, target.y0 - 9, target.x1 + 9, target.y1 + 9))
        sh.draw_polyline(poly + [poly[0]])
        sh.finish(color=None, fill=(1, 1, 1), even_odd=True)
        sh.commit()
    collar = layout["collar"]
    cx, cy = collar["atlas"]; L, H = collar["size"]
    if j["traka"]:
        r = pymupdf.Rect(j["traka"])
        mid = (r.y0 + r.y1) / 2
        clip = pymupdf.Rect(r.x0 + 0.5 / PT, mid - H / 2 / PT, r.x0 + (0.5 + L) / PT, mid + H / 2 / PT)
        page.show_pdf_page(pymupdf.Rect(pt((cx, cy + H)), pt((cx + L, cy))), doc, pno, clip=clip)
    os.makedirs(WORK, exist_ok=True)
    out.save(os.path.join(WORK, design_id + ".pdf"), deflate=True, garbage=3)

    pix = page.get_pixmap(matrix=pymupdf.Matrix(TEX / W, TEX / W), alpha=False)
    img = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, pix.n)[:TEX, :TEX, :3].copy()
    mask = Image.new("L", (TEX, TEX), 0)
    dr = ImageDraw.Draw(mask)
    px = lambda a: (a[0] * PX, (ATLAS - a[1]) * PX)
    for name in found:
        dr.polygon([px(to_atlas(found, name, p)) for p in found[name]["outline"]], fill=255)
    sl = lambda x0, y0, x1, y1: (slice(int((ATLAS - y1) * PX), int((ATLAS - y0) * PX)), slice(int(x0 * PX), int(x1 * PX)))
    for name in ("sleeve_r", "sleeve_l"):
        if name in found:
            continue
        # plain sleeve: the front's color next to the armhole
        fx, fy = layout["pieces"]["front"]["atlas"]
        arm = layout["landmarks"]["front"]["armL"]
        patch = img[sl(fx + arm[0] + 2, fy + arm[1] - 6, fx + arm[0] + 5, fy + arm[1] - 2)]
        ox, oy = layout["pieces"][name]["atlas"]; w, h = layout["pieces"][name]["size"]
        img[sl(ox, oy - layout["hems"]["sleeve"], ox + w, oy + h)] = np.median(patch.reshape(-1, 3), axis=0)
        dr.rectangle([px((ox, oy + h)), px((ox + w, oy - layout["hems"]["sleeve"]))], fill=255)
    pieces_only = ndimage.binary_erosion(np.array(mask) > 127, iterations=3)
    if not j["traka"]:
        # no neckband strip in the print: use the color at the top of the back, by the neckline
        nk = layout["landmarks"]["back"]
        bx, by = layout["pieces"]["back"]["atlas"]
        xm = bx + (nk["nkL"][0] + nk["nkR"][0]) / 2
        patch = img[sl(xm - 2, by + nk["nkL"][1] - 6, xm + 2, by + nk["nkL"][1] - 4)]
        img[sl(cx, cy, cx + L, cy + H)] = np.median(patch.reshape(-1, 3), axis=0)
    dr.rectangle([px((cx, cy + H)), px((cx + L, cy))], fill=255)
    # back neck tape: the neckband's darkest color
    strip = img[sl(cx, cy, cx + L, cy + H)].reshape(-1, 3)
    tape_col = strip[np.argmin(strip.astype(int).sum(1))]
    tx, ty = layout["backTape"]["atlas"]; tl, th = layout["backTape"]["size"]
    img[sl(tx, ty, tx + tl, ty + th)] = tape_col
    dr.rectangle([px((tx, ty + th)), px((tx + tl, ty))], fill=255)
    inside = ndimage.binary_erosion(np.array(mask) > 127, iterations=3)
    # fill everything outside the pieces with the nearest piece color, so texture filtering at
    # the seams never picks up white paper or the cutting line
    _, (iy, ix) = ndimage.distance_transform_edt(~inside, return_indices=True)
    img = img[iy, ix]

    os.makedirs(PUB, exist_ok=True)
    im = Image.fromarray(img)
    im.save(os.path.join(PUB, design_id + ".webp"), quality=86, method=6)
    im2 = im.resize((2048, 2048), Image.LANCZOS)
    im2.save(os.path.join(PUB, design_id + "-2k.webp"), quality=86, method=6)

    inside2 = np.array(Image.fromarray(pieces_only).resize((2048, 2048))) > 0
    w_main, w_second, info = color_mask(im2, inside2)
    m = np.zeros((2048, 2048, 3), np.uint8)
    m[..., 0] = (w_main * 255).astype(np.uint8)
    m[..., 1] = (w_second * 255).astype(np.uint8)
    Image.fromarray(m).save(os.path.join(PUB, design_id + "-maska.png"), optimize=True)
    print("colors: main %s (%s), second %s (%s)" % (info["primary"], info["kinds"][0],
                                                   info["secondary"], info["kinds"][1]))

    # 3D picture for the design list
    tex_path = os.path.join(PUB, design_id + "-2k.webp")
    shot = os.path.join(WORK, design_id + "-3d.png")
    subprocess.run([BLENDER, "-b", "--factory-startup", "-P", os.path.join(ROOT, "3d", "render_design.py"),
                    "--", os.path.join(ROOT, "build-3d", "out", "jersey.blend"), tex_path, shot],
                   check=True, stdout=subprocess.DEVNULL)
    pic = Image.open(shot)
    box = pic.getchannel("A").point(lambda v: 255 if v > 4 else 0).getbbox()
    pad = 12
    pic = pic.crop((max(box[0] - pad, 0), max(box[1] - pad, 0), min(box[2] + pad, pic.width), min(box[3] + pad, pic.height)))
    pic.save(os.path.join(PUB, design_id + "-3d.webp"), quality=88, method=6)

    entry = {
        "id": design_id, "label": label,
        "texture": "/dres-3d/dizajni/%s.webp" % design_id,
        "texture2k": "/dres-3d/dizajni/%s-2k.webp" % design_id,
        "mask": "/dres-3d/dizajni/%s-maska.png" % design_id,
        "thumb": "/dres-3d/dizajni/%s-3d.webp" % design_id,
        "primary": info["primary"], "secondary": info["secondary"], "baseLum": info["baseLum"],
    }
    designs = json.load(open(LIST, encoding="utf-8")) if os.path.exists(LIST) else []
    designs = [d for d in designs if d["id"] != design_id] + [entry]
    json.dump(designs, open(LIST, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("added %s to %s" % (design_id, os.path.relpath(LIST, ROOT)))

# ------------------------------------------------------------------ command line

args = sys.argv[1:]
if not args or args[0] not in ("scan", "add", "remove"):
    sys.exit(__doc__)
if args[0] == "scan":
    scan(args[1:])
elif args[0] == "add":
    n, design_id = int(args[1]), args[2]
    label = args[args.index("--label") + 1] if "--label" in args else design_id
    found = json.load(open(os.path.join(WORK, "pregled.json")))
    build(next(j for j in found if j["n"] == n), design_id, label)
else:
    design_id = args[1]
    designs = json.load(open(LIST, encoding="utf-8"))
    json.dump([d for d in designs if d["id"] != design_id], open(LIST, "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    for suffix in (".webp", "-2k.webp", "-maska.png", "-3d.webp", "-sl.webp"):
        p = os.path.join(PUB, design_id + suffix)
        if os.path.exists(p):
            os.remove(p)
    print("removed", design_id)
