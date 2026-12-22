"""Playback observer only. Open the baked file with automatic execution disabled."""
import bpy
import json
from pathlib import Path
from mathutils import Matrix

out = Path(bpy.data.filepath).parent
usage = out/"runtime_interface_usage.json"
records = json.loads(usage.read_text())
scene = bpy.context.scene
sword = bpy.data.objects.get("Sword.R")
arm = bpy.data.objects["CharacterArmature"]
root = bpy.data.objects["CharacterRoot"]
objects = (root, arm, sword) if sword else (root, arm)
evidence = dict(actions=[o.animation_data.action.name for o in (arm,root)],
                constraints=[c.name for item in [arm,root,*arm.pose.bones] for c in item.constraints],
                drivers=[d.data_path for o in (arm,root) for d in o.animation_data.drivers],
                parent=[sword.parent.name,sword.parent_type,sword.parent_bone] if sword else None)
errors = {}
relative = []
for f,source in records["source_world"].items():
    scene.frame_set(int(f))
    transforms = {o.name:o.matrix_world for o in objects}
    transforms.update({b.name:arm.matrix_world @ b.matrix for b in arm.pose.bones})
    if sword:
        relative.append(transforms['hand.R'].inverted() @ sword.matrix_world)
    for k,m in transforms.items():
        errors[k] = max(errors.get(k,0.),max(abs(x) for row in (m-Matrix(source[k])) for x in row))
evidence["max_abs_world_matrix_delta"] = errors
evidence["grip_delta"] = max(abs(x) for m in relative for row in (m-relative[0]) for x in row) if sword else None
records["reopened"] = evidence
print(evidence,flush=True)
usage.write_text(json.dumps(records,indent=2))
scene.frame_set(scene.frame_start)
seen = []

# [2026-12-23T00:36:36.0663197+08:00] COMBAT-01/02/03 observe records actual timeline changes to distinguish playback from manual sampling.
def observe(current, graph):
    if any(w.screen.is_animation_playing for w in bpy.context.window_manager.windows):
        seen.append(current.frame_current)

# [2026-12-23T00:36:36.0663197+08:00] COMBAT-01/02/03 playback starts the timeline once the UI is ready and detaches the observer after a loop.
def playback():
    if observe not in bpy.app.handlers.frame_change_post:
        bpy.app.handlers.frame_change_post.append(observe)
        scene.sync_mode = 'NONE'
        window = bpy.context.window_manager.windows[0]
        with bpy.context.temp_override(window=window):
            bpy.ops.screen.animation_play()
        return .1
    if len(set(seen)) < scene.frame_end-scene.frame_start+1:
        return .1
    bpy.app.handlers.frame_change_post.remove(observe)
    evidence["timeline"] = seen
    usage.write_text(json.dumps(records,indent=2))
    print("PLAYBACK", seen, flush=True)
    bpy.ops.wm.quit_blender()
    return None

bpy.app.timers.register(playback,first_interval=.7)
