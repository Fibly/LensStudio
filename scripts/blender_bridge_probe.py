"""Child launched exclusively by qualify_blender_bridge.py."""

import json
import os
from pathlib import Path
import sys
import traceback
import bpy

root = Path(__file__).resolve().parents[1]
output = Path(os.environ["LENSSTUDIO_BRIDGE_PROBE"]).resolve()
sys.path.insert(0, str(root / "blender_addon"))
sys.path.insert(0, os.environ["LENSSTUDIO_LENS_SIM_ROOT"])
report = {}
try:
    assert Path(bpy.utils.user_resource("CONFIG")).resolve().is_relative_to(output)
    bpy.ops.object.select_all(action="SELECT")
    bpy.ops.object.delete(use_global=False)
    bpy.ops.preferences.addon_enable(module="lens_sim")
    import lens_sim

    lens_sim.get_user_lenses_path = lambda: str(output / "lenses")
    import lens_studio_bridge

    lens_studio_bridge.register()
    bpy.context.scene.render.engine = "CYCLES"
    bpy.ops.object.camera_add(location=(0, 0, 3))
    camera = bpy.context.object
    bpy.context.scene.camera = camera
    lens_sim.create_camera(None, bpy.context, camera, compile=False)
    state = json.loads((output / "state.json").read_text())
    lens_studio_bridge.apply_state(state, camera)
    report.update(
        applied=True,
        camera_type=camera.data.type,
        radius=lens_sim.get_prop("r1", cam=camera),
        blender_version=bpy.app.version_string,
    )
    scene = bpy.context.scene
    scene.cycles.samples = 8
    scene.render.resolution_x = 128
    scene.render.resolution_y = 128
    scene.render.resolution_percentage = 100
    scene.world.color = (0.3, 0.3, 0.3)
    bpy.ops.mesh.primitive_plane_add(size=8)
    plane = bpy.context.object
    material = bpy.data.materials.new("First-party checker")
    material.use_nodes = True
    nodes = material.node_tree.nodes
    nodes.clear()
    target = nodes.new("ShaderNodeOutputMaterial")
    emission = nodes.new("ShaderNodeEmission")
    checker = nodes.new("ShaderNodeTexChecker")
    checker.inputs["Scale"].default_value = 8
    checker.inputs["Color1"].default_value = (0.01, 0.01, 0.01, 1)
    checker.inputs["Color2"].default_value = (0.8, 0.8, 0.8, 1)
    material.node_tree.links.new(checker.outputs["Color"], emission.inputs["Color"])
    material.node_tree.links.new(emission.outputs[0], target.inputs["Surface"])
    plane.data.materials.append(material)
    for device in ("CPU", "OPTIX"):
        if device == "OPTIX":
            prefs = bpy.context.preferences.addons["cycles"].preferences
            prefs.compute_device_type = "OPTIX"
            prefs.get_devices()
            for item in prefs.devices:
                item.use = item.type == "OPTIX"
            scene.cycles.device = "GPU"
        else:
            scene.cycles.device = "CPU"
        scene.render.filepath = str(output / (device + ".png"))
        bpy.ops.render.render(write_still=True)
        report[device] = "rendered"
except BaseException:
    report["error"] = traceback.format_exc()
finally:
    (output / "report.json").write_text(json.dumps(report, indent=2), encoding="utf8")
if "error" in report:
    raise RuntimeError(report["error"])
