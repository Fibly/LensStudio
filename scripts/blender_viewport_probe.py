"""Owned factory-startup GUI Blender, driven by its real event loop."""
import json
import os
from pathlib import Path
import sys
import traceback
import bpy

root=Path(__file__).resolve().parents[1]
output=Path(os.environ['LENSSTUDIO_VIEWPORT_PROBE']).resolve()
sys.path.insert(0,str(root/'blender_addon'))
extensions = os.environ.get('LENSSTUDIO_BLENDER_EXTENSIONS')
if extensions:
    sys.path.insert(0, extensions)
else:
    sys.path.insert(0, str(Path(bpy.utils.user_resource('EXTENSIONS')) / 'user_default'))
connection=json.loads((output/'connection.json').read_text())
phase=0
try:
    assert Path(bpy.utils.user_resource('CONFIG')).resolve().is_relative_to(output)
    bpy.ops.preferences.addon_enable(module='lens_sim')
    import lens_sim
    lens_sim.get_user_lenses_path=lambda:str(output/'lenses')
    import lens_studio_bridge as bridge
    bridge.register()
    scene=bpy.context.scene;scene.render.engine='CYCLES';scene.cycles.samples=4
    if os.environ.get('LENSSTUDIO_VIEWPORT_BACKEND')=='cuda':
        prefs=bpy.context.preferences.addons['cycles'].preferences;prefs.compute_device_type='OPTIX';prefs.get_devices()
        for device in prefs.devices:device.use=device.type=='OPTIX'
        scene.cycles.device='GPU'
    bpy.ops.object.camera_add(location=(0,0,3))
    camera=bpy.context.object;scene.camera=camera
    lens_sim.create_camera(None,bpy.context,camera,compile=False)
    settings=scene.lens_studio
    settings.port=connection['port'];settings.token=connection['token'];settings.camera=camera
    spaces=[area.spaces.active for window in bpy.context.window_manager.windows for area in window.screen.areas if area.type=='VIEW_3D']
    assert spaces,'GUI Blender must have a real viewport'
    def phase_tick():
        global phase
        try:
            instruction=output/f'phase-{phase}.request'
            if not instruction.exists():return .1
            action=instruction.read_text()
            if action=='connect':
                for space in spaces:space.shading.type='SOLID'
                bpy.ops.lens_studio.connect()
            elif action in ('RENDERED','SOLID','MATERIAL'):
                for space in spaces:space.shading.type=action
            elif action=='disconnect':bpy.ops.lens_studio.disconnect()
            elif action=='quit':
                (output/'blender-report.json').write_text(json.dumps({'passed':True,'blender_version':bpy.app.version_string,'gui':not bpy.app.background,'viewport_count':len(spaces),'cycles_device':scene.cycles.device,'companion_version':bridge.bl_info['version']}))
                bpy.ops.wm.quit_blender();return None
            else:raise ValueError(action)
            (output/f'phase-{phase}.done').write_text(action);phase+=1
            return .1
        except BaseException:
            (output/'blender-error.txt').write_text(traceback.format_exc());bpy.ops.wm.quit_blender();return None
    bpy.app.timers.register(phase_tick,first_interval=.5)
    (output/'ready').write_text('ready')
except BaseException:
    (output/'blender-error.txt').write_text(traceback.format_exc());bpy.ops.wm.quit_blender()
