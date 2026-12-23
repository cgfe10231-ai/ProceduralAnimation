"""Open A/Baked.blend. Append B and C with their baked actions intact."""
import bpy
import json
from pathlib import Path
from mathutils import Vector, Matrix

scene = bpy.context.scene
base = Path(bpy.data.filepath).parents[1]
camera = scene.camera
rotation = camera.rotation_euler.to_matrix()
width = 2.95 if base.name=="HeavyHammer" else 2.15
camera.data.ortho_scale = width*3
scene.render.resolution_x = 2160
scene.render.resolution_y = 950 if base.name=="HeavyHammer" else 980
for col in bpy.data.collections:
    if col.name.startswith("Playground"):
        col.hide_viewport = col.hide_render = True
summary = {}
for i, label in enumerate(("A - OFF","B - DEFAULT","C - STRONG")):
    group = label[0]
    folder = base/group
    if i:
        with bpy.data.libraries.load(str(folder/"Baked.blend"), link=False) as (src,dst):
            dst.collections = ["Character"]
        col = dst.collections[0]
        scene.collection.children.link(col)
    else:
        col = bpy.data.collections["Character"]
    col.name = label
    arm = next(o for o in col.all_objects if o.type=="ARMATURE")
    root = next(o for o in col.all_objects if o.name.startswith("CharacterRoot"))
    data = json.loads((folder/"runtime_interface_usage.json").read_text())
    errors = {}
    for f, sample in data["source_world"].items():
        scene.frame_set(int(f))
        for bone in arm.pose.bones:
            diff = arm.matrix_world @ bone.matrix - Matrix(sample[bone.name])
            errors[bone.name] = max(errors.get(bone.name,0.),max(abs(x) for row in diff for x in row))
    hammer = next(o for o in col.all_objects if o.name.startswith("Hammer.R"))
    palm = next(o for o in col.all_objects if o.name.startswith("Palm.L"))
    grip = {}
    for f in data["source_world"]:
        scene.frame_set(int(f))
        grip[f] = tuple(hammer.matrix_world.inverted() @ palm.matrix_world.translation)
    summary[group] = dict(baked_off_hand_local_m=grip, source_to_baked_max_abs=errors, action=arm.animation_data.action.name)
    if not i:
        original = data["source_world"]
    else:
        summary[group]["max_head_displacement_from_A_m"] = {
            bone.name:max((Matrix(sample[bone.name]).translation-Matrix(original[f][bone.name]).translation).length
                          for f,sample in data["source_world"].items()) for bone in arm.pose.bones}
    offset = rotation @ Vector(((i-1)*width,0,0))
    stage = bpy.data.objects.new(label,None)
    scene.collection.objects.link(stage)
    for obj in list(col.all_objects):
        if obj.parent is None:
            obj.parent = stage
    stage.location = offset
    font = bpy.data.curves.new(label,"FONT")
    font.body, font.align_x, font.size = label, "CENTER", .155
    text = bpy.data.objects.new(label,font)
    scene.collection.objects.link(text)
    text.location = camera.location + offset + rotation @ Vector((0,1.59 if base.name=="HeavyHammer" else 1.2,-4))
    text.rotation_euler = camera.rotation_euler
    mat = bpy.data.materials.new(label)
    mat.diffuse_color = ((.7,.79,.9,1),(.07,.84,.65,1),(1,.44,.08,1))[i]
    font.materials.append(mat)
scene.frame_set(scene.frame_start)
(base/"comparison.json").write_text(json.dumps(summary,indent=2))
bpy.ops.wm.save_as_mainfile(filepath=str(base/"Comparison.blend"))


