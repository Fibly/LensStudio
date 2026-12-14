"""Static glTF subjects, OptiX visibility, diffuse preview shading."""
from pathlib import Path
import ctypes,os
import numpy as np
from .optics import ray_arrays

class MeshScene:
    def __init__(self,vertices,colors,uv,textures,*,cpu=False):
        from .services.resources import BUDGET,release_orphans
        release_orphans()
        self.lock=BUDGET.gpu;self.closed=False;self.handle=None;self.backend='CPU';self.backend_reason=None
        self.vertices=np.array(vertices,dtype=float,order='C',copy=True);self.colors=np.array(colors,dtype=float,copy=True);self.uv=np.array(uv,dtype=float,copy=True)
        if self.vertices.ndim!=3 or self.vertices.shape[1:]!=(3,3) or not len(self.vertices) or len(self.vertices)>np.iinfo(np.int32).max//9 or not np.isfinite(self.vertices).all():raise ValueError('Expected finite triangle vertices (N, 3, 3)')
        if self.colors.shape!=(len(self.vertices),3) or self.uv.shape!=(len(self.vertices),3,2) or len(textures)!=len(self.vertices):raise ValueError('Triangle material arrays must match the geometry')
        if not np.isfinite(self.colors).all() or np.any(self.colors<0) or not np.isfinite(self.uv).all():raise ValueError('Scene colors and texture coordinates must be finite')
        owned={};self.textures=[]
        for texture in textures:
            if texture is None:self.textures.append(None);continue
            if id(texture) not in owned:
                snapshot=np.array(texture,dtype=float,copy=True)
                if snapshot.ndim!=3 or snapshot.shape[2]!=3 or min(snapshot.shape[:2])<1 or not np.isfinite(snapshot).all() or np.any(snapshot<0):raise ValueError('Scene texture must be finite, nonempty RGB')
                snapshot.setflags(write=False);owned[id(texture)]=snapshot
            self.textures.append(owned[id(texture)])
        for a in (self.vertices,self.colors,self.uv):a.setflags(write=False)
        self.bvh=None
        if cpu or os.environ.get('LENSSTUDIO_BACKEND')=='cpu':self.backend_reason='CPU forced';return
        try:self.lib=ctypes.CDLL(str(Path(__file__).with_name('lens_gpu.dll')))
        except OSError as e:self.backend_reason=str(e);return
        self.lib.scene_abi_version.restype=ctypes.c_int
        from .optical_layout import ABI_VERSION
        if self.lib.scene_abi_version()!=ABI_VERSION:raise RuntimeError('OptiX optics ABI mismatch')
        ptr=ctypes.c_void_p;self.lib.scene_create.argtypes=[ptr,ctypes.c_int,ctypes.c_char_p];self.lib.scene_create.restype=ptr;self.lib.scene_destroy.argtypes=[ptr];self.lib.scene_destroy.restype=None;self.lib.scene_trace.argtypes=[ptr,ptr,ptr,ptr,ctypes.c_int];self.lib.scene_error.restype=ctypes.c_char_p
        v=np.ascontiguousarray(self.vertices.reshape(-1,3),dtype=np.float32)
        if not np.isfinite(v).all():raise ValueError('Triangle vertices exceed OptiX float range')
        self.handle=self.lib.scene_create(v.ctypes.data,len(v),str(Path(__file__).with_name('query.ptx')).encode())
        if self.handle:
            self.backend='OptiX';self.upload_materials()
        else:self.backend_reason=self.lib.scene_error().decode(errors='replace')
    def upload_materials(self):
        unique={};ids=np.full(len(self.textures),-1,np.int32);meta=[];data=[];offset=0
        for j,texture in enumerate(self.textures):
            if texture is None:continue
            key=id(texture)
            if key not in unique:
                texture=np.ascontiguousarray(texture,dtype=np.float32)
                if texture.ndim!=3 or texture.shape[2]!=3 or not np.isfinite(texture).all():raise ValueError('Invalid scene texture')
                unique[key]=len(meta);meta.append([offset,texture.shape[1],texture.shape[0]]);data.append(texture.ravel());offset+=texture.size
                if offset>np.iinfo(np.int32).max:raise ValueError('Scene texture data exceeds native indexing limit')
            ids[j]=unique[key]
        metadata=np.ascontiguousarray(meta,dtype=np.int32).reshape(-1,3);texels=np.concatenate(data) if data else np.empty(0,np.float32)
        colors=np.ascontiguousarray(self.colors,dtype=float);uv=np.ascontiguousarray(self.uv,dtype=float)
        ptr=ctypes.c_void_p;i=ctypes.c_int;self.lib.scene_materials.argtypes=[ptr,ptr,ptr,ptr,ptr,i,ptr,i,ptr,i];self.lib.scene_materials.restype=i
        code=self.lib.scene_materials(self.handle,self.vertices.ctypes.data,colors.ctypes.data,uv.ctypes.data,ids.ctypes.data,len(ids),metadata.ctypes.data,len(metadata),texels.ctypes.data,len(texels))
        if code:
            self.backend_reason=self.lib.scene_error().decode(errors='replace');self.lib.scene_destroy(self.handle);self.handle=None;self.backend='CPU'
    def intersect(self,o,d,cancel=None):
        o,d=ray_arrays(o,d)
        with self.lock:
            if self.closed:raise RuntimeError('Scene is closed')
            if not len(o):return np.empty((0,4))
            if not self.handle:return self.cpu_intersect(o,d,cancel)
            out=np.empty((len(o),4))
            from .pupil_sampling import batch_slices
            for tile in batch_slices(len(o),cancel,128,max_size=8192):
                if self.lib.scene_trace(self.handle,o[tile].ctypes.data,d[tile].ctypes.data,out[tile].ctypes.data,len(o[tile])):
                    self.backend_reason=self.lib.scene_error().decode(errors='replace')
                    self.lib.scene_destroy(self.handle);self.handle=None;self.backend='CPU'
                    return self.cpu_intersect(o,d,cancel)
            return out
    def cpu_intersect(self,o,d,cancel=None):
        from .pupil_sampling import batch_slices
        if self.bvh is None:
            from .optics import _core
            self.bvh=_core.SceneBVH(self.vertices)
        return np.concatenate([self.bvh.intersect(o[t],d[t]) for t in batch_slices(len(o),cancel,128,max_size=8192)]) if len(o) else np.empty((0,4))
    def close(self):
        with self.lock:
            if self.handle:self.lib.scene_destroy(self.handle);self.handle=None
            self.closed=True
    def __del__(self):
        handle=getattr(self,'handle',None)
        if not handle:return
        try:
            from .services.resources import adopt_orphan
            lib=self.lib;lock=self.lock
            def release():
                with lock:lib.scene_destroy(handle)
            adopt_orphan(release)
        except Exception:pass

def normalized_vertices(vertices,options=None):
    options=options or {};mode=options.get('mode','fit');unit=options.get('source_unit','mm');scale=float(options.get('scale',1.));center=options.get('center',True)
    factors={'mm':1.,'cm':10.,'m':1000.,'um':.001}
    translation=np.asarray(options.get('translation_mm',[0.,0.,0.]),float)
    if mode not in ('fit','preserve') or unit not in factors or not np.isfinite(scale) or scale<=0 or type(center) is not bool or translation.shape!=(3,) or not np.isfinite(translation).all():raise ValueError('Scene normalization needs explicit valid units, positive scale and finite XYZ translation')
    v=np.array(vertices,float,copy=True)
    if v.ndim!=3 or v.shape[1:]!=(3,3) or not len(v) or not np.isfinite(v).all():raise ValueError('Subject requires finite triangle geometry')
    centroid=np.mean(v.reshape(-1,3),axis=0) if center else np.zeros(3)
    v-=centroid;extent=float(np.ptp(v.reshape(-1,3),axis=0).max())
    if extent<=0:raise ValueError('Degenerate subject')
    target=float(options.get('extent_mm',400.))
    if not np.isfinite(target) or target<=0:raise ValueError('Scene fit extent must be positive and finite')
    factor=(target/extent if mode=='fit' else factors[unit])*scale
    v*=factor;v+=translation
    return v,{'mode':mode,'source_unit':unit,'center':center,'source_centroid':centroid.tolist(),'source_extent':extent,'scale_to_mm':factor,'translation_mm':translation.tolist(),'extent_mm':target}


def _decoded_resolver(path):
    """Local glTF resources may be named with percent-encoding (buffer%200.bin for 'buffer 0.bin')."""
    from urllib.parse import unquote
    from trimesh.resolvers import FilePathResolver

    class Decoded(FilePathResolver):
        def get(self,name):
            try:return super().get(name)
            except (OSError,ValueError,KeyError):
                if unquote(name)==name:raise
                return super().get(unquote(name))
    return Decoded(path)


def _check_gltf(path):
    """A damaged glTF is rejected before loading; otherwise the loader can fall back to another file in its folder."""
    from pathlib import Path
    import json
    suffix=Path(path).suffix.lower()
    if suffix=='.gltf':
        try:data=json.loads(Path(path).read_text(encoding='utf-8-sig'))
        except (ValueError,UnicodeDecodeError):raise ValueError(f'{Path(path).name} is damaged or incomplete and cannot be imported.') from None
        if not isinstance(data,dict) or 'asset' not in data:raise ValueError(f'{Path(path).name} is not a glTF file.')
    elif suffix=='.glb':
        with open(path,'rb') as stream:header=stream.read(12)
        if len(header)<12 or header[:4]!=b'glTF':raise ValueError(f'{Path(path).name} is damaged or is not a binary glTF file.')


def load_scene(path,options=None,cancel=None,*,cpu=False):
    import trimesh
    _check_gltf(path)
    scene=trimesh.load(path,force='scene',resolver=_decoded_resolver(path));vertices=[];colors=[];uvs=[];textures=[];decoded_textures={}
    for node in scene.graph.nodes_geometry:
        if cancel is not None and cancel.is_set():raise InterruptedError('Scene import cancelled')
        matrix,key=scene.graph[node];mesh=scene.geometry[key]
        faces=getattr(mesh,'faces',None)
        if faces is None or not len(faces):continue  # point clouds and paths carry no surfaces to render
        v=trimesh.transform_points(mesh.vertices,matrix);tri=v[faces]
        # Degenerate triangles have no normal; they would only produce NaN shading.
        area=np.linalg.norm(np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]),axis=1);keep=np.isfinite(area)&(area>0)
        if not keep.any():continue
        tri=tri[keep];faces=np.asarray(faces)[keep];vertices.extend(tri)
        material=getattr(mesh.visual,'material',None);color=getattr(material,'baseColorFactor',None)
        if color is None:color=getattr(material,'diffuse',[180,190,200,255])
        color=np.asarray(color)[:3]
        # Integer colors are 8-bit; float factors are linear and may exceed 1.
        color=color.astype(float)/255 if np.issubdtype(color.dtype,np.integer) else np.maximum(color.astype(float),0)
        uv=getattr(mesh.visual,'uv',None)
        if uv is not None and (np.ndim(uv)!=2 or len(uv)!=len(mesh.vertices) or np.shape(uv)[1]!=2):uv=None
        colors.extend([color]*len(tri));uvs.extend(np.asarray(uv)[faces] if uv is not None else np.zeros((len(tri),3,2)))
        image=getattr(material,'baseColorTexture',None)
        if image is None:image=getattr(material,'image',None)
        if uv is None:image=None
        texture=None
        if image is not None:
            # Instanced nodes share a material image. Preserve that identity so
            # MeshScene owns and uploads a single immutable texture snapshot.
            key=id(image)
            if key not in decoded_textures:decoded_textures[key]=np.asarray(image.convert('RGB'))/255
            texture=decoded_textures[key]
        textures.extend([texture]*len(tri))
    if not vertices:raise ValueError('No triangle geometry in this glTF')
    v,normalization=normalized_vertices(vertices,options)
    if cancel is not None and cancel.is_set():raise InterruptedError('Scene import cancelled')
    result=MeshScene(v,np.asarray(colors),np.asarray(uvs),textures,cpu=cpu);result.normalization=normalization;result.normalization_options=options or {};return result

def cpu_intersect(vertices,origins,directions,cancel=None):
    """Bounded-memory Moller-Trumbore reference fallback; large scenes are slow."""
    vertices=np.asarray(vertices,dtype=float);origins,directions=ray_arrays(origins,directions);result=np.zeros((len(origins),4));result[:,0]=-1;result[:,1]=np.inf
    for start in range(0,len(origins),128):
        if cancel and cancel.is_set():raise InterruptedError('CPU scene trace cancelled')
        o=origins[start:start+128];d=directions[start:start+128];best=result[start:start+128]
        for first in range(0,len(vertices),256):
            if cancel and cancel.is_set():raise InterruptedError('CPU scene trace cancelled')
            tri=vertices[first:first+256];e1=tri[:,1]-tri[:,0];e2=tri[:,2]-tri[:,0];h=np.cross(d[:,None,:],e2);det=np.einsum('tj,rtj->rt',e1,h);inv=np.divide(1.,det,out=np.zeros_like(det),where=abs(det)>1e-12);s=o[:,None,:]-tri[None,:,0];u=np.sum(s*h,axis=2)*inv;q=np.cross(s,e1);v=np.sum(d[:,None,:]*q,axis=2)*inv;t=np.sum(e2*q,axis=2)*inv
            valid=(abs(det)>1e-12)&(u>=0)&(v>=0)&(u+v<=1)&(t>1e-6);t=np.where(valid,t,np.inf);index=np.argmin(t,axis=1);row=np.arange(len(o));distance=t[row,index];update=distance<best[:,1];best[update,0]=first+index[update];best[update,1]=distance[update];best[update,2]=u[row[update],index[update]];best[update,3]=v[row[update],index[update]]
    return result

def render_scene(p,scene,width,height,sample,gpu=None,cancel=None,diagnostics=False,device=True):
    from .physical_models import render_project,weighting_enabled
    p,warnings=render_project(p)
    if device and gpu is not None:
        from .render import DeviceError
        if not scene.handle:
            raise DeviceError(scene.backend_reason or 'The subject has no OptiX acceleration structure')
        if weighting_enabled(p):
            raise ValueError('Use the GPU frame renderer for a subject with physical weighting enabled')
        return gpu.render_scene(p,scene,width,height,sample,cancel,diagnostics,warnings)
    # Explicit CPU reference for offline audits and independent optimizer checks.
    from .pupil_sampling import sensor_origins,sample_rays,batch_slices,prepare_importance
    from .optics import packed,system_trace
    from .render import ray_status_summary,render_dimensions
    render_dimensions(width,height);N=width*height;o=sensor_origins(p,width,height)
    wavelength=p.wavelengths[sample%len(p.wavelengths)];s=packed(p,wavelength)
    prepare_importance(p,s,wavelength,cancel,gpu=gpu)
    directions,angular,sampler_report=sample_rays(p,s,o,sample)
    rays=[];statuses=[]
    for tile in batch_slices(N,cancel,64 if weighting_enabled(p) else 256):
        if gpu:
            detail=gpu.trace_weighted(p,s,np.ascontiguousarray(o[tile]),directions[tile],float('nan'),wavelength,reverse=True,cancel=cancel,endpoint=True)[0] if weighting_enabled(p) else gpu.trace_diagnostic(s,np.ascontiguousarray(o[tile]),directions[tile],reverse=True,p=p,cancel=cancel)
            result=detail[:,:9];status=detail[:,9].astype(int)
        else:
            detail=system_trace(p,s,o[tile],directions[tile],float('nan'),reverse=True,endpoint=True,wavelength=wavelength)[0];result=detail[:,:9];status=detail[:,9].astype(int)
        rays.append(result);statuses.append(status)
    r=np.concatenate(rays);report={**ray_status_summary(np.concatenate(statuses)),**sampler_report,'model_warnings':warnings,'native_abi':_core_abi(),'sample':sample,'backend':('CUDA' if gpu else 'CPU physical models' if weighting_enabled(p) else 'CPU')+' / '+scene.backend}
    if diagnostics:
        report['estimate']=False
    if cancel and cancel.is_set():raise InterruptedError()
    angle=np.deg2rad(p.preview.get('subject_rotation_y',0));rotation=np.array([[np.cos(angle),0,np.sin(angle)],[0,1,0],[-np.sin(angle),0,np.cos(angle)]]);scale=float(p.preview.get('subject_scale',1));center=np.array([p.preview.get('subject_x',0),p.preview.get('subject_y',0),-p.preview['distance']]);origin=(r[:,:3]-center)@rotation/scale;direction=r[:,3:6]@rotation;hit=scene.intersect(origin,direction,cancel);valid=(hit[:,0]>=0)&(r[:,8]>0);idx=np.flatnonzero(valid);faces=hit[idx,0].astype(int)
    environment=float(p.preview.get('environment_strength',.15));result=np.tile(np.array([.16,.23,.36])*environment,(N,1));result[r[:,8]==0]=0
    if len(idx):
        u=hit[idx,2];v=hit[idx,3];bary=np.column_stack([1-u-v,u,v]);colors=scene.colors[faces].copy();uv=(scene.uv[faces]*bary[:,:,None]).sum(1)
        # Group samples by texture identity without per-ray Python loops.
        ids=getattr(scene,'texture_ids',None)
        if ids is None:
            unique={};scene.texture_list=[]
            ids=np.full(len(scene.textures),-1,dtype=np.int64)
            for face,texture in enumerate(scene.textures):
                if texture is None:continue
                key=id(texture)
                if key not in unique:unique[key]=len(scene.texture_list);scene.texture_list.append(texture)
                ids[face]=unique[key]
            scene.texture_ids=ids
        sample_ids=ids[faces]
        for number in np.unique(sample_ids[sample_ids>=0]):
            texture=scene.texture_list[int(number)];ii=np.nonzero(sample_ids==number)[0];tx=(uv[ii,0]%1*(texture.shape[1]-1)).astype(int);ty=((1-uv[ii,1])%1*(texture.shape[0]-1)).astype(int);tex=texture[ty,tx];colors[ii]*=np.where(tex<=.04045,tex/12.92,((tex+.055)/1.055)**2.4)
        triangles=scene.vertices[faces];normal=np.cross(triangles[:,1]-triangles[:,0],triangles[:,2]-triangles[:,0]);normal/=np.maximum(np.linalg.norm(normal,axis=1),1e-300)[:,None]
        light=np.array([p.preview.get('light_x',.1),p.preview.get('light_y',.05),1.])@rotation;light/=np.linalg.norm(light);position=origin[idx]+direction[idx]*hit[idx,1,None];shadow=scene.intersect(position+light*1e-3,np.tile(light,(len(idx),1)),cancel);visible=shadow[:,0]<0
        illum=environment+float(p.preview.get('light_intensity',.85))*np.maximum(0,normal@light)*visible
        result[idx]=colors*illum[:,None]
    from .render import spectral_weights
    result*=r[:,7,None]*angular[:,None]*spectral_weights(p.wavelengths)[sample%len(p.wavelengths)]
    image=result.reshape(height,width,3).astype('float32');return (image,report) if diagnostics else image


def _core_abi():
    from .optical_layout import ABI_VERSION
    return ABI_VERSION
