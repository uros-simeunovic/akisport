"""
Makes a human mannequin with MPFB (MakeHuman for Blender) for the jersey cloth simulation.

  blender -b --factory-startup --addons bl_ext.user_default.mpfb -P make_mannequin.py -- OUT.blend [key=value ...]

Macro values (0..1, MakeHuman sliders): gender, age, muscle, weight, height, proportions.
Prints body measurements (height, chest girth, shoulder height) so the size can be matched to
a pattern size (L: chest about 102 cm).
"""
import bpy, bmesh, sys, math, os
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:]
OUT = os.path.abspath(argv[0])
macro = {"gender": 1.0, "age": 0.5, "muscle": 0.55, "weight": 0.5, "height": 0.55, "proportions": 0.6,
         "cupsize": 0.5, "firmness": 0.5}
for kv in argv[1:]:
    k, v = kv.split("=")
    macro[k] = float(v)
macro["race"] = {"asian": 0.0, "caucasian": 1.0, "african": 0.0}

import addon_utils
# enable MPFB for this run only (works even if it is switched off in the preferences)
addon_utils.enable("bl_ext.user_default.mpfb", default_set=True)  # background mode never saves prefs
from bl_ext.user_default.mpfb.services.humanservice import HumanService

for o in list(bpy.data.objects):
    bpy.data.objects.remove(o, do_unlink=True)

human = HumanService.create_human(mask_helpers=True, detailed_helpers=False, extra_vertex_groups=True,
                                  feet_on_ground=True, scale=0.1, macro_detail_dict=macro)

# Bake shape keys and the helper mask into a plain mesh
dg = bpy.context.evaluated_depsgraph_get()
me = bpy.data.meshes.new_from_object(human.evaluated_get(dg))
body = bpy.data.objects.new("Covek", me)
bpy.context.scene.collection.objects.link(body)
bpy.data.objects.remove(human, do_unlink=True)

# ---- measurements
vs = [body.matrix_world @ v.co for v in me.vertices]
height = max(v.z for v in vs)

def girth(z, max_x=0.24):
    # convex hull perimeter of the torso slice at height z (arms excluded by |x|)
    pts = [(v.x, v.y) for v in vs if abs(v.z - z) < 0.006 and abs(v.x) < max_x]
    if len(pts) < 3: return 0
    pts = sorted(set(pts))
    def cross(o, a, b): return (a[0]-o[0])*(b[1]-o[1]) - (a[1]-o[1])*(b[0]-o[0])
    lo, hi = [], []
    for p in pts:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 0: lo.pop()
        lo.append(p)
    for p in reversed(pts):
        while len(hi) >= 2 and cross(hi[-2], hi[-1], p) <= 0: hi.pop()
        hi.append(p)
    hull = lo[:-1] + hi[:-1]
    return sum(math.dist(hull[i], hull[(i + 1) % len(hull)]) for i in range(len(hull)))

# torso girths (arms excluded by |x| < 0.21; MakeHuman A-pose keeps the arms away from the torso)
chest = max(girth(height * f / 1000, 0.21) for f in range(700, 740, 5))
waist = min(girth(height * f / 1000, 0.21) for f in range(580, 640, 5))
hips = max(girth(height * f / 1000, 0.21) for f in range(480, 540, 5))
print("MEASURE height %.2f m, chest %.0f cm, waist %.0f cm, hips %.0f cm" % (height, chest * 100, waist * 100, hips * 100))

bpy.ops.wm.save_as_mainfile(filepath=OUT)
print("SAVED", OUT)
