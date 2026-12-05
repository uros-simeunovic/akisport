import re, zlib, sys, json, math
data = open(sys.argv[1], 'rb').read()
PT = 2.54 / 72  # cm per PDF point
pieces = []
for m in re.finditer(rb'stream\r?\n(.*?)endstream', data, re.S):
    s = zlib.decompress(m.group(1)).decode('latin1')
    pts = [(float(a), float(b)) for a, b, op in re.findall(r'([-\d.]+) ([-\d.]+) ([ml])\b', s)]
    if len(pts) > 10:
        if pts[0] == pts[-1] or math.dist(pts[0], pts[-1]) < 0.01: pts = pts[:-1]
        pieces.append([(round(x * PT, 3), round(y * PT, 3)) for x, y in pts])
for i, p in enumerate(pieces):
    xs = [x for x, _ in p]; ys = [y for _, y in p]
    print(i, len(p), 'pts  w=%.1f cm  h=%.1f cm' % (max(xs) - min(xs), max(ys) - min(ys)))
json.dump(pieces, open(sys.argv[2], 'w'))
