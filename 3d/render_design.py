"""
3D picture of a ready-made design for the design list on the site.

  blender -b --factory-startup -P 3d/render_design.py -- jersey.blend TEXTURE OUT.png

Opens the jersey from build_jersey.py, puts the design's texture on it and renders it slightly
turned, on a transparent background (PNG).
"""
import bpy, sys, os, math
from mathutils import Vector

src, tex_path, out = sys.argv[sys.argv.index("--") + 1:]
bpy.ops.wm.open_mainfile(filepath=src)
scene = bpy.context.scene
LIGHT = float(os.environ.get("LIGHT", "0.5"))  # overall light strength

jersey = bpy.data.objects["DresFinal"]
for o in scene.objects:
    o.hide_render = o is not jersey and o.type == "MESH"
if jersey.data.shape_keys:
    for k in jersey.data.shape_keys.key_blocks[1:]:
        k.value = 0.0

mat = jersey.data.materials[0]
nt = mat.node_tree
img_node = next(n for n in nt.nodes if n.type == "TEX_IMAGE")
img_node.image = bpy.data.images.load(tex_path)
bsdf = next(n for n in nt.nodes if n.type == "BSDF_PRINCIPLED")
bsdf.inputs["Roughness"].default_value = 0.75

# soft studio light: a bright world plus a key light from the front left and a rim light
world = scene.world or bpy.data.worlds.new("World")
scene.world = world
world.node_tree.nodes["Background"].inputs["Color"].default_value = (0.55, 0.55, 0.58, 1)
world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.35 * LIGHT
for name, loc, energy in (("Key", (-1.6, -2.2, 2.0), 320), ("Rim", (1.8, 1.6, 1.6), 200)):
    ld = bpy.data.lights.new(name, "AREA")
    ld.energy = energy * LIGHT
    ld.size = 1.5
    lo = bpy.data.objects.new(name, ld)
    lo.location = loc
    lo.rotation_euler = (Vector((0, 0, 0.4)) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(lo)

# camera: front, turned a little to the jersey's left, framing the whole jersey
xs = [(jersey.matrix_world @ v.co) for v in jersey.data.vertices]
lo_ = Vector((min(v.x for v in xs), min(v.y for v in xs), min(v.z for v in xs)))
hi_ = Vector((max(v.x for v in xs), max(v.y for v in xs), max(v.z for v in xs)))
c = (lo_ + hi_) / 2
cd = bpy.data.cameras.new("Shot")
cd.lens = 85
cam = bpy.data.objects.new("Shot", cd)
scene.collection.objects.link(cam)
ang = math.radians(-22)
dist = 4.6
cam.location = c + Vector((math.sin(ang) * dist, -math.cos(ang) * dist, 0.25))
cam.rotation_euler = (c - cam.location).to_track_quat("-Z", "Y").to_euler()
scene.camera = cam

scene.render.engine = "BLENDER_EEVEE"
scene.render.film_transparent = True
scene.render.resolution_x = 640
scene.render.resolution_y = 720
scene.view_settings.view_transform = "Standard"
scene.view_settings.look = "None"
scene.render.image_settings.file_format = "PNG"
scene.render.image_settings.color_mode = "RGBA"
scene.render.filepath = out
bpy.ops.render.render(write_still=True)
print("RENDER saved", out)
