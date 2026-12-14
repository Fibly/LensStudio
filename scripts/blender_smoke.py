"""Run with factory-startup Blender; never saves preferences or edits an existing scene."""
import sys,json,traceback
from pathlib import Path
import bpy
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'blender_addon'))
import os
extensions = os.environ.get('LENSSTUDIO_BLENDER_EXTENSIONS')
if extensions:
    sys.path.insert(0, extensions)
else:
    sys.path.insert(0, str(Path(bpy.utils.user_resource('EXTENSIONS')) / 'user_default'))
result={}
try:
    bpy.ops.object.select_all(action='SELECT');bpy.ops.object.delete(use_global=False)
    bpy.ops.preferences.addon_enable(module='lens_sim')
    import lens_sim
    lens_sim.get_user_lenses_path=lambda:str(root/'validation/blender-lenses')
    import lens_studio_bridge
    lens_studio_bridge.register()
    bpy.context.scene.render.engine='CYCLES'
    bpy.ops.object.camera_add(location=(0,0,3));camera=bpy.context.object;bpy.context.scene.camera=camera
    lens_sim.create_camera(None,bpy.context,camera,compile=False)
    state=json.loads((root/'validation/bridge-state.json').read_text())
    case=state.get('case','base')
    lens_studio_bridge.apply_state(state,camera)
    result['applied']=True;result['camera_type']=camera.data.type
    result['radius']=lens_sim.get_prop('r1',cam=camera)
    scene=bpy.context.scene;scene.render.engine='CYCLES';scene.cycles.samples=8;scene.render.resolution_x=128;scene.render.resolution_y=128;scene.render.resolution_percentage=100
    scene.world.color=(.3,.3,.3)
    bpy.ops.mesh.primitive_plane_add(size=8);plane=bpy.context.object
    material=bpy.data.materials.new('Test checker');material.use_nodes=True;nodes=material.node_tree.nodes;nodes.clear();output=nodes.new('ShaderNodeOutputMaterial');emission=nodes.new('ShaderNodeEmission');checker=nodes.new('ShaderNodeTexChecker');checker.inputs['Scale'].default_value=8;checker.inputs['Color1'].default_value=(.01,.01,.01,1);checker.inputs['Color2'].default_value=(.8,.8,.8,1);material.node_tree.links.new(checker.outputs['Color'],emission.inputs['Color']);material.node_tree.links.new(emission.outputs[0],output.inputs['Surface']);plane.data.materials.append(material)
    for device in ('CPU','OPTIX'):
        if device=='OPTIX':
            prefs=bpy.context.preferences.addons['cycles'].preferences;prefs.compute_device_type='OPTIX';prefs.get_devices()
            for d in prefs.devices:d.use=d.type=='OPTIX'
            scene.cycles.device='GPU'
        else:scene.cycles.device='CPU'
        scene.render.filepath=str(root/'validation'/('blender-'+case+'-'+device+'.png'));bpy.ops.render.render(write_still=True);result[device]='rendered'
except Exception:
    result['error']=traceback.format_exc();print(result['error'])
(root/'validation'/('blender-'+locals().get('case','base')+'-result.json')).write_text(json.dumps(result,indent=2))
if 'error' in result:sys.exit(1)
