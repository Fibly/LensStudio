# Installed as a Blender extension (blender_manifest.toml); bl_info keeps the
# version for the compatibility handshake and for legacy add-on installs.
bl_info={'name':'Lens Studio Bridge','author':'Lens Studio','version':(0,3,0),'blender':(4,5,0),'category':'Camera'}
import bpy,json,urllib.request,urllib.error,threading,queue,sys,uuid,os,re,time
from pathlib import Path
from bpy.props import StringProperty,IntProperty,PointerProperty
_queue=queue.Queue(maxsize=1);_stop=threading.Event();_thread=None;_last=-1;_report='';_credentials=None;_last_camera=None
_status_snapshot={'status':'Connecting','applied_revision':-1,'viewport_rendered':False,'connected':False}
_status_time=0.
# A viewport report older than this no longer holds Lens Studio's preview pause.
_STALE_SECONDS=2.
_capabilities={}

def _handshake(port,token):
    request=urllib.request.Request(f'http://127.0.0.1:{port}/capabilities',headers={'Authorization':'Bearer '+token})
    try:
        with urllib.request.urlopen(request,timeout=2) as response:capabilities=json.loads(response.read(16384))
    except urllib.error.HTTPError as error:
        if error.code!=404:raise
        return {'protocols':[1],'studio_version':'legacy protocol 1','legacy':True}
    if not isinstance(capabilities,dict) or 1 not in capabilities.get('protocols',[]):raise ValueError('Lens Studio and the bridge use incompatible protocols. Update Lens Studio or the bridge.')
    minimum=tuple(int(value) for value in capabilities.get('minimum_companion','0.1.1').split('.'))
    if bl_info['version']<minimum:raise ValueError('Lens Studio requires bridge version '+capabilities['minimum_companion']+' or newer')
    units=capabilities.get('units',{})
    if units.get('length')!='mm' or units.get('angle') not in ('deg','degrees'):raise ValueError('Lens Studio supplied unsupported camera units')
    return capabilities

def _publish(path,data):
    temporary=path.with_name('.'+path.name+'.'+uuid.uuid4().hex+'.tmp')
    try:
        with temporary.open('xb') as stream:stream.write(data);stream.flush();os.fsync(stream.fileno())
        os.replace(temporary,path)
    finally:temporary.unlink(missing_ok=True)

def _send_status(port,token,status):
    req=urllib.request.Request(f'http://127.0.0.1:{port}/status',data=json.dumps(status).encode(),headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
    with urllib.request.urlopen(req,timeout=2):pass

def _network(port,token):
    global _report,_capabilities
    _capabilities={}
    # This worker only handles immutable Python snapshots, never Blender RNA.
    try:
        while not _stop.is_set():
            try:
                if not _capabilities:_capabilities=_handshake(port,token)
                req=urllib.request.Request(f'http://127.0.0.1:{port}/state',headers={'Authorization':'Bearer '+token})
                with urllib.request.urlopen(req,timeout=2) as response:state=json.loads(response.read(1024*1024))
                try:_queue.get_nowait()
                except queue.Empty:pass
                _queue.put_nowait(state)
                if not _stop.is_set():
                    snapshot,stamp=_status_snapshot,_status_time
                    # A stalled main thread must not keep renewing the pause.
                    if time.monotonic()-stamp>_STALE_SECONDS and snapshot.get('viewport_rendered'):snapshot={**snapshot,'viewport_rendered':False}
                    _send_status(port,token,snapshot)
            except Exception as e:_capabilities={};_report='Disconnected: '+str(e)
            _stop.wait(.3)
    finally:
        try:_send_status(port,token,{'status':'Disconnected','applied_revision':_last,'viewport_rendered':False,'connected':False})
        except Exception:pass  # The Studio lease also expires if networking fails.

def _rendered_viewport(camera):
    if camera is None or camera.type!='CAMERA':return False
    modules=[m for name,m in sys.modules.items() if name=='lens_sim' or name.endswith('.lens_sim')]
    valid=False
    for addon in modules:
        try:valid=valid or bool(addon.is_LensSimCameraCheckOnly(camera))
        except (AttributeError,ReferenceError,RuntimeError):pass
    if not valid:return False
    manager=getattr(bpy.context,'window_manager',None)
    for window in getattr(manager,'windows',()):
        for area in window.screen.areas:
            if area.type!='VIEW_3D':continue
            space=area.spaces.active
            receiver=space.camera if getattr(space,'use_local_camera',False) else window.scene.camera
            if receiver==camera and space.shading.type=='RENDERED':return True
    return False

def apply_state(state,camera):
    if state.get('protocol')!=1:raise ValueError('Unsupported bridge protocol')
    modules=[m for name,m in sys.modules.items() if name.endswith('.lens_sim') or name=='lens_sim']
    modules=[m for m in modules if hasattr(m,'set_prop') and hasattr(m,'force_build_lens_system')]
    if not modules:raise ValueError('Enable Lens Sim 4 before connecting')
    addon=modules[0]
    required=('LensSim_MaxLenses','LensSim_MaxAsphereSurfaces','is_LensSimCameraCheckOnly','prop_exists','get_user_lenses_path','get_lenses_items','get_prop','compile_osl_shader')
    missing=[name for name in required if not hasattr(addon,name)]
    if missing:raise ValueError('Unsupported Lens Sim API: '+', '.join(missing))
    if not camera or camera.type!='CAMERA' or not addon.is_LensSimCameraCheckOnly(camera):raise ValueError('Select an existing Lens Sim camera')
    values=dict(state['values']);count=int(state['surface_count'])
    design_name=values['lens name']
    identifier=camera.get('lens_studio_identifier') or uuid.uuid4().hex
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',str(identifier)):raise ValueError('Unsafe Lens Studio camera identifier')
    values['lens name']='Lens Studio '+identifier
    if count>addon.LensSim_MaxLenses*2:raise ValueError('Prescription exceeds this Lens Sim version capacity')
    for name,value in values.items():
        if not addon.prop_exists(name,cam=camera):raise ValueError('Unsupported Lens Sim property: '+name)
    preset_dir=Path(addon.get_user_lenses_path());preset_dir.mkdir(parents=True,exist_ok=True)
    preset_path=preset_dir/(values['lens name']+'.txt');old_preset=preset_path.read_bytes() if preset_path.exists() else None
    original=camera.data;previous=addon.LensSim_Camera;candidate=None;shader_copy=None
    old_identifier=camera.get('lens_studio_identifier')
    try:
        _publish(preset_path,'\n'.join(f'{k} = {str(v).replace(chr(10)," ").replace(chr(13)," ")}' for k,v in values.items()).encode('utf8'))
        addon.get_lenses_items()
        # Compilation and all receiver mutations use a private camera revision.
        candidate=original.copy()
        shader=addon.get_prop('osl camera shader',cam=camera,ignore_missing=True)
        shader_copy=shader.copy() if shader else None
        if shader_copy:candidate['lens sim osl camera shader']=shader_copy
        camera.data=candidate;addon.LensSim_Camera=camera
        for i in range(1,addon.LensSim_MaxLenses*2+1):
            for prefix in ('r','d','dia'):addon.set_prop(prefix+str(i),0.,cam=camera)
        for i in range(1,addon.LensSim_MaxLenses+1):
            for prefix in ('t','rot','ior','V'):addon.set_prop(prefix+str(i),0,cam=camera)
        for i in range(1,addon.LensSim_MaxAsphereSurfaces+1):addon.set_prop('asphere surface idx '+f'{i:02}',0,cam=camera)
        neutral=['rack focus idx','sensor offset','sensor offset d min','sensor offset d max','sensor offset to max','focus sample d min','focus sample d max','focus sample h','focus sample h to max','rack focus aperture d min','rack focus aperture d max','zoom aperture d min','zoom aperture d max']
        for prefix,count in (('zoom',6),('rack focus',5)):
            neutral.extend(f'{prefix}{i:02} {key}' for i in range(1,count+1) for key in ('idx','min','max'))
        for name in neutral:
            if addon.prop_exists(name,cam=camera):addon.set_prop(name,0,cam=camera)
        for name,value in values.items():addon.set_prop(name,value,cam=camera)
        addon.compile_osl_shader()
        camera['lens_studio_identifier']=identifier;camera.data['lens studio design']=design_name
        camera.update_tag()
    except Exception:
        camera.data=original
        if candidate is not None:bpy.data.cameras.remove(candidate)
        if shader_copy:bpy.data.texts.remove(shader_copy)
        if old_identifier is None:camera.pop('lens_studio_identifier',None)
        else:camera['lens_studio_identifier']=old_identifier
        if old_preset is None:preset_path.unlink(missing_ok=True)
        else:_publish(preset_path,old_preset)
        try:addon.get_lenses_items()
        except Exception:pass
        raise
    finally:addon.LensSim_Camera=previous
    # The user's original camera datablock stays recoverable. Intermediate
    # Lens Studio revisions are removed once replaced, so live editing does
    # not accumulate orphaned cameras and shader texts.
    if original.get('lens studio design') is not None and original.users==0:
        old_shader=original.get('lens sim osl camera shader')
        bpy.data.cameras.remove(original)
        if old_shader is not None and getattr(old_shader,'users',1)==0:bpy.data.texts.remove(old_shader)

def _tick():
    global _last,_report,_last_camera,_status_snapshot,_status_time
    if _stop.is_set():return None
    settings=bpy.context.scene.lens_studio
    if settings.camera is not _last_camera:_last=-1;_last_camera=settings.camera;_report='Waiting for state for the selected camera'
    try:
        state=_queue.get_nowait()
        if state.get('revision',-1)>_last:
            apply_state(state,settings.camera);_last=state['revision'];_report=f'Applied revision {_last}'
    except queue.Empty:pass
    except Exception as e:_report='Update rejected: '+str(e)
    # Writing an unchanged property would still tag the scene for update
    # ten times a second; only a changed status is written.
    if settings.status!=_report:settings.status=_report
    _status_snapshot={'status':_report+' · Studio '+str(_capabilities.get('studio_version','connecting'))+' · protocol 1','applied_revision':_last,'viewport_rendered':_rendered_viewport(settings.camera),'connected':True,'companion_version':'.'.join(map(str,bl_info['version'])),'blender_version':getattr(getattr(bpy,'app',None),'version_string',''),'camera_identity':getattr(settings.camera,'name_full',getattr(settings.camera,'name','')) if settings.camera else ''}
    _status_time=time.monotonic()
    return .1

class Settings(bpy.types.PropertyGroup):
    port:IntProperty(name='Port',default=0,min=0,max=65535)
    token:StringProperty(name='Session token',subtype='PASSWORD')
    camera:PointerProperty(name='Camera',type=bpy.types.Object,poll=lambda s,o:o.type=='CAMERA')
    status:StringProperty(default='Disconnected')

class Connect(bpy.types.Operator):
    bl_idname='lens_studio.connect';bl_label='Connect'
    def execute(self,context):
        global _thread,_last
        if _thread and _thread.is_alive():self.report({'WARNING'},'Already connected');return {'CANCELLED'}
        s=context.scene.lens_studio
        if not s.port or not s.token or not s.camera:self.report({'ERROR'},'Select a camera and enter the port and session token');return {'CANCELLED'}
        _last=-1
        while not _queue.empty():
            try:_queue.get_nowait()
            except queue.Empty:break
        _stop.clear();_tick()
        if bpy.app.timers.is_registered(_tick):bpy.app.timers.unregister(_tick)
        bpy.app.timers.register(_tick)
        _thread=threading.Thread(target=_network,args=(s.port,s.token),daemon=True);_thread.start();return {'FINISHED'}

class Disconnect(bpy.types.Operator):
    bl_idname='lens_studio.disconnect';bl_label='Disconnect'
    def execute(self,context):
        _stop.set()
        # The worker finishes its current request (at most a 2 s timeout) and
        # reports the disconnect, so Connect can follow immediately.
        if _thread is not None:_thread.join(timeout=5)
        if bpy.app.timers.is_registered(_tick):bpy.app.timers.unregister(_tick)
        if _thread is not None and _thread.is_alive():
            context.scene.lens_studio.status='Disconnecting; try again in a moment'
            self.report({'WARNING'},'Still disconnecting from Lens Studio');return {'CANCELLED'}
        context.scene.lens_studio.status='Disconnected';return {'FINISHED'}

class Panel(bpy.types.Panel):
    bl_label='Lens Studio';bl_idname='CAMERA_PT_lens_studio';bl_space_type='PROPERTIES';bl_region_type='WINDOW';bl_context='data'
    def draw(self,context):
        s=context.scene.lens_studio;l=self.layout
        for k in ('port','token','camera'):l.prop(s,k)
        l.operator('lens_studio.connect');l.operator('lens_studio.disconnect');l.label(text=s.status)

classes=(Settings,Connect,Disconnect,Panel)
def register():
    for c in classes:bpy.utils.register_class(c)
    bpy.types.Scene.lens_studio=PointerProperty(type=Settings)
def unregister():
    _stop.set()
    if bpy.app.timers.is_registered(_tick):bpy.app.timers.unregister(_tick)
    del bpy.types.Scene.lens_studio
    for c in reversed(classes):bpy.utils.unregister_class(c)
