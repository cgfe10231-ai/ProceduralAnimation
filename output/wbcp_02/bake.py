"""Open the saved source in a separate process. Only save the baked copy."""
import sys
import bpy
import json
from pathlib import Path

out = Path(bpy.data.filepath).parent
scene = bpy.context.scene
hammer = bpy.data.objects.get("Hammer.R")
arm = bpy.data.objects["CharacterArmature"]
root = bpy.data.objects["CharacterRoot"]
objects = (root, arm, hammer) if hammer else (root, arm)
usage = out/"runtime_interface_usage.json"
records = json.loads(usage.read_text())
samples = {}
records["grip_local_m"] = {}
for f in range(scene.frame_start,scene.frame_end+1):
    scene.frame_set(f)
    if hammer:
        records["grip_local_m"][f] = {s:list(hammer.matrix_world.inverted() @
            bpy.data.objects["Palm."+s].matrix_world.translation) for s in "LR"}
    transforms = {o.name:o.matrix_world for o in objects}
    transforms.update({b.name:arm.matrix_world @ b.matrix for b in arm.pose.bones})
    samples[f] = {k:[list(row) for row in m] for k,m in transforms.items()}
records["source_world"] = samples
usage.write_text(json.dumps(records,indent=2))
scene.frame_set(scene.frame_start)
clip = sys.argv[-1]
for obj,types,name in [(arm,{'POSE','OBJECT'},clip),(root,{'OBJECT'},clip+'_Root')]:
    bpy.ops.object.select_all(action='DESELECT')
    obj.hide_select = False
    obj.hide_set(False)
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    old = obj.animation_data.action
    old.use_fake_user = True
    result = bpy.ops.nla.bake(frame_start=scene.frame_start,frame_end=scene.frame_end,step=1,
        only_selected=False,visual_keying=True,clear_constraints=True,clear_parents=False,
        use_current_action=False,clean_curves=False,bake_types=types)
    if 'FINISHED' not in result or obj.animation_data.action == old:
        raise RuntimeError((obj.name,result))
    obj.animation_data.action.name = name
    for driver in list(obj.animation_data.drivers):
        print("Baked driver",driver.data_path)
        obj.animation_data.drivers.remove(driver)
    for track in obj.animation_data.nla_tracks:
        track.mute = True
    print("\033[36mVisual bake",old.name,"->",obj.animation_data.action.name,"\033[0m")
bpy.ops.object.select_all(action='DESELECT')
scene.frame_set(scene.frame_start)
bpy.ops.wm.save_as_mainfile(filepath=str(out/"Baked.blend"))


