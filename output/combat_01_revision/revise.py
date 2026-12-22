"""Open the preserved COMBAT-01 source. Realign the static mesh once in grip space."""
from pathlib import Path
from math import atan2, degrees, radians
import bpy
import json
from mathutils import Matrix, Vector

out = Path(__file__).resolve().parent
scene = bpy.context.scene
sword = bpy.data.objects["Sword.R"]
sword.data = sword.data.copy()
# Original FBX: tip +Y, edge across X, face normals +/-Z. Original grip rings straddle Y=0.
basis = Matrix.Rotation(radians(54), 3, 'X')
axis = basis @ Vector((0,1,0))
edge = basis @ Vector((1,0,0))
face = basis @ Vector((0,0,1))
vertices = [v.co.copy() for v in sword.data.vertices]
span = max(v.dot(axis) for v in vertices)-min(v.dot(axis) for v in vertices)
# Opposite handle bands (FBX y = +/-0.041 and +/-0.050) surround the original grip origin.
band = [v.dot(axis) for v in vertices if abs(v.dot(axis)) < .04*span]
center = axis*((min(band)+max(band))*.5)
blade = [v-center for v in vertices if (v-center).dot(axis) > .29*span]
transforms = {}
for f in range(scene.frame_start,scene.frame_end+1):
    scene.frame_set(f)
    transforms[f] = sword.matrix_world.copy()
# Measure tangential motion at the outer part of the blade during the authored strike.
point = center + axis*(.67*span)
cuts = []
for f in range(17,23):
    velocity = (transforms[f+1] @ point - transforms[f-1] @ point)*(scene.render.fps/2)
    local = transforms[f].to_3x3().inverted() @ velocity
    cuts.append((f,local-axis*local.dot(axis)))
mean = sum((v for _,v in cuts),Vector((0,0,0)))
angle = atan2(-mean.dot(face),mean.dot(edge))
roll = Matrix.Rotation(angle,4,axis)
sword.data.transform(roll @ Matrix.Translation(-center))
new_edge = roll.to_3x3() @ edge
report = dict(source="combat_01/LightAttack_01_Source.blend", playback_fps=scene.render.fps,
              bone=sword.parent_bone, length_m=span, original_grip_local=tuple(center),
              blade_width_m=2*max(abs(v.dot(edge)) for v in blade),
              thickness_m=2*max(abs(v.dot(face)) for v in blade),
              axis=tuple(axis), original_edge=tuple(edge), corrected_edge=tuple(new_edge),
              corrected_face=tuple(roll.to_3x3() @ face), roll_deg=degrees(angle),
              strike=[dict(frame=f,transverse_speed=v.length,before=abs(v.normalized().dot(edge)),
                           after=abs(v.normalized().dot(new_edge))) for f,v in cuts])
print(report,flush=True)
(out/"runtime_interface_usage.json").write_text(json.dumps(report,indent=2))
scene.frame_set(scene.frame_start)
bpy.ops.wm.save_as_mainfile(filepath=str(out/"Source.blend"))
