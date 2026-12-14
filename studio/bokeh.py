"""Sampled optical point-spread images and rigid built-in light scenes."""
from .errors import BlockedError
import math
import numpy as np
from .geometry import rotation
from functools import lru_cache

_TOPOLOGY_CACHE_MAX_ENTRIES=32
_TOPOLOGY_CACHE_MAX_BYTES=8*1024*1024
_TOPOLOGY_CACHE_ENTRY_BYTES=1024*1024


def _topology_cache_identity(data,count):
    import hashlib,json,sys
    from importlib.metadata import PackageNotFoundError,version
    try:scipy_version=version('scipy')
    except PackageNotFoundError:
        # Frozen distributions can omit package metadata; the lightweight root
        # package still supplies its version without importing scipy.spatial.
        from scipy import __version__ as scipy_version
    header={'format':1,'triangulator':'scipy.spatial.Delaunay',
            'qhull_options':None,'incremental':False,'furthest_site':False,
            'scipy':scipy_version,'numpy':np.__version__,
            'shape':[count,2],'dtype':np.dtype(np.float64).str,
            'platform':sys.platform,'byteorder':sys.byteorder,'index_bytes':np.dtype(np.intp).itemsize}
    key=hashlib.sha256(json.dumps(header,sort_keys=True,separators=(',',':')).encode())
    key.update(data)
    return key.hexdigest()


def _topology_cache_directory():
    from .runtime import user_directory
    directory=user_directory()/'bokeh-topology-v1'
    if directory.is_symlink() or directory.is_junction():return None
    directory.mkdir(exist_ok=True)
    return directory


def _regular_topology_file(path):
    import stat
    return stat.S_ISREG(path.stat(follow_symlinks=False).st_mode) and not path.is_junction()


def _valid_cached_triangles(triangles,targets):
    count=len(targets)
    if (triangles.ndim!=2 or triangles.shape[1]!=3 or not 0<len(triangles)<=2*count-5
            or triangles.dtype.kind not in 'iu' or np.any(triangles<0) or np.any(triangles>=count)):
        return False
    vertices=targets[triangles]
    a=vertices[:,1]-vertices[:,0];b=vertices[:,2]-vertices[:,0]
    cross=a[:,0]*b[:,1]-a[:,1]*b[:,0]
    # The unchanged lattice Qhull result can contain zero-area and tiny
    # clockwise simplices from roundoff. Preserve them exactly; their signed
    # determinants are fingerprinted below. Repeated indices remain invalid.
    ordered=np.sort(triangles,axis=1)
    return bool(np.isfinite(cross).all() and np.all(np.diff(ordered,axis=1)>0)
                and len(np.unique(ordered,axis=0))==len(triangles))


def _topology_geometry_checksum(triangles,targets):
    import hashlib
    vertices=targets[triangles]
    a=vertices[:,1]-vertices[:,0];b=vertices[:,2]-vertices[:,0]
    return hashlib.sha256(np.ascontiguousarray(a[:,0]*b[:,1]-a[:,1]*b[:,0]).tobytes()).hexdigest()


def _read_topology(directory,key,targets):
    import hashlib,json
    path=directory/(key+'.json')
    try:
        if not _regular_topology_file(path):return None
        with path.open('rb') as stream:payload=stream.read(_TOPOLOGY_CACHE_ENTRY_BYTES+1)
        if len(payload)>_TOPOLOGY_CACHE_ENTRY_BYTES:return None
        record=json.loads(payload)
        if not isinstance(record,dict) or record.get('identity')!=key:return None
        triangles=np.asarray(record['triangles'])
        if not _valid_cached_triangles(triangles,targets):return None
        triangles=np.ascontiguousarray(triangles,np.int32)
        if hashlib.sha256(triangles.tobytes()).hexdigest()!=record.get('checksum'):return None
        if _topology_geometry_checksum(triangles,targets)!=record.get('geometry_checksum'):return None
        return triangles
    except (OSError,ValueError,TypeError,KeyError,OverflowError):return None


def _prune_topologies(directory):
    # This directory contains only disposable topology records. Never traverse
    # links or delete another filename, temporary writer, or lock file.
    if directory.is_symlink() or directory.is_junction():return
    files=[]
    for path in directory.glob('*.json'):
        if len(path.stem)!=64 or any(c not in '0123456789abcdef' for c in path.stem):continue
        try:
            if _regular_topology_file(path):files.append((path.stat().st_mtime_ns,path,path.stat().st_size))
        except OSError:continue
    files.sort(key=lambda item:(item[0],item[1].name),reverse=True)
    retained=0;amount=0
    for _,path,size in files:
        if retained<_TOPOLOGY_CACHE_MAX_ENTRIES and amount+size<=_TOPOLOGY_CACHE_MAX_BYTES:
            retained+=1;amount+=size
        else:
            try:
                if _regular_topology_file(path):path.unlink()
            except OSError:pass


def _write_topology(directory,key,triangles,targets):
    import hashlib,json
    from .storage import atomic_destination,file_lock
    if not _valid_cached_triangles(triangles,targets):return
    record={'identity':key,'triangles':triangles.tolist(),
            'checksum':hashlib.sha256(triangles.tobytes()).hexdigest(),
            'geometry_checksum':_topology_geometry_checksum(triangles,targets)}
    payload=json.dumps(record,separators=(',',':')).encode()
    if len(payload)>min(_TOPOLOGY_CACHE_ENTRY_BYTES,_TOPOLOGY_CACHE_MAX_BYTES):return
    lock_path=directory/'.ls-topology.lock'
    if lock_path.is_symlink() or lock_path.is_junction():return
    lock=file_lock(lock_path)
    if not lock.mutex.acquire(blocking=False):return
    acquired=False
    try:
        # FileLock's OS timeout follows a blocking reentrant mutex acquisition.
        # Own that mutex without waiting before attempting the OS lock too.
        lock.acquire(timeout=0);acquired=True
        if directory.is_symlink() or directory.is_junction():return
        path=directory/(key+'.json')
        if path.is_symlink() or path.is_junction():return
        if path.exists() and not _regular_topology_file(path):return
        with atomic_destination(path) as temporary:temporary.write_bytes(payload)
        _prune_topologies(directory)
    except OSError:pass
    finally:
        try:
            if acquired:lock.__exit__(None,None,None)
        finally:lock.mutex.release()


@lru_cache(maxsize=32)
def _topology(data,count):
    targets=np.frombuffer(data,np.float64).reshape(count,2)
    directory=None;triangles=None
    try:
        key=_topology_cache_identity(data,count);directory=_topology_cache_directory()
        if directory is not None:triangles=_read_topology(directory,key,targets)
    except (OSError,ValueError):directory=None
    if triangles is None:
        from scipy.spatial import Delaunay
        triangles=np.ascontiguousarray(Delaunay(targets).simplices,np.int32)
        if directory is not None:
            try:_write_topology(directory,key,triangles,targets)
            except (OSError,ValueError,TypeError):pass
    vertices=targets[triangles];a=vertices[:,1]-vertices[:,0];b=vertices[:,2]-vertices[:,0]
    areas=np.ascontiguousarray(abs(a[:,0]*b[:,1]-a[:,1]*b[:,0])*.5)
    areas/=max(float(areas.sum()),1e-30)
    triangles.setflags(write=False);areas.setflags(write=False)
    return triangles,areas

def _prepare_bands(bands,prepared):
    from .barrel import packed_barrel
    from .physical_models import media,absorption
    from .render import spectral_weights
    barrel=packed_barrel(prepared.p);barrel.setflags(write=False)
    colors=spectral_weights([b['wavelength_um'] for b in bands]);colors.setflags(write=False)
    outgoing=media(prepared.p)[1][-1]
    for i,band in enumerate(bands):
        xy=np.ascontiguousarray(band['all_targets_mm'])
        band['triangles'],band['areas']=_topology(xy.tobytes(),len(xy))
        wavelength=band['wavelength_um']
        band['exit_index']=float(prepared.surfaces(wavelength)[-1,11])
        band['exit_absorption']=absorption(prepared.p.materials[outgoing],wavelength) if prepared.p.physics.get('absorption') else 0.
        band['barrel']=barrel;band['spectral_weight']=colors[i]
    return bands


def scene_settings(project):
    data=project.preview.get('bokeh_scene',{})
    result={key:np.asarray(data.get(key,[0.,0.,0.]),float) for key in
            ('camera_translation_mm','camera_rotation_deg','grid_translation_mm','grid_rotation_deg')}
    if any(v.shape!=(3,) or not np.isfinite(v).all() for v in result.values()):
        raise ValueError('Bokeh scene poses require finite XYZ values')
    result['spacing_mm']=float(data.get('spacing_mm',80.))
    result['radius_mm']=float(data.get('radius_mm',4.))
    if not all(math.isfinite(result[k]) and result[k]>0 for k in ('spacing_mm','radius_mm')):
        raise ValueError('Light spacing and radius must be positive and finite')
    return result


def light_grid(project):
    s=scene_settings(project);camera=rotation(s['camera_rotation_deg']);grid=rotation(s['grid_rotation_deg'])
    center=np.array([0.,0.,-project.preview['distance']])+s['grid_translation_mm']
    xy=np.array([(j*s['spacing_mm'],k*s['spacing_mm'],0.) for j in range(-3,4) for k in range(-2,3)])
    positions=(xy@grid.T+center-s['camera_translation_mm'])@camera
    colors=np.array([(12.,11.+j,11.+3*k) for j in range(-3,4) for k in range(-2,3)])
    return positions,colors,grid.T@camera,s['radius_mm']


def packed_grid(project):
    settings=scene_settings(project);camera=rotation(settings['camera_rotation_deg']);grid=rotation(settings['grid_rotation_deg'])
    center=(np.array([0.,0.,-project.preview['distance']])+settings['grid_translation_mm']-settings['camera_translation_mm'])@camera
    return np.ascontiguousarray(np.r_[(grid.T@camera).ravel(),center,settings['radius_mm'],settings['spacing_mm']])


def point_bundle(project,field=(0.,0.),*,distance=None,n=25,cancel=None,prepared=None,context=None):
    from .optics import PreparedOptics,system_trace
    from .pupil_launch import scientific_launch
    distance=project.preview['distance'] if distance is None else float(distance)
    owned=prepared is None and context is None
    prepared=prepared or (context.prepared(project,distance) if context is not None else PreparedOptics(project))
    prepared.cancel=cancel
    try:
        bands=[]
        for wavelength in project.wavelengths:
            if cancel and cancel.is_set():raise InterruptedError('Bokeh cancelled')
            launch=scientific_launch(project,field,distance,n,wavelength,prepared) if context is None else context.pupil_launch(project,field,distance,n,wavelength,prepared)
            targets,origin,direction=launch.targets,launch.origins,launch.directions
            # Keep the exit bundle: changing the observation plane must not refocus the optics.
            rays=launch.trace(prepared,wavelength,image=False,exit_only=True,context=context)
            valid=(rays[:,8]>0)&np.isfinite(rays).all(1)&(rays[:,5]>1e-12)
            invalid=~valid&launch.active
            if invalid.any():
                detail=system_trace(prepared.p,prepared.surfaces(wavelength),origin[invalid],direction[invalid],float('-inf'),wavelength=wavelength)[0]
                if np.isin(detail[:,9],[3,4,5,6,8,9,10,12]).any():
                    raise ValueError('Numerical ray failure in bokeh bundle')
            bands.append({'wavelength_um':float(wavelength),'rays':rays[valid],'all_rays':rays,
                          'all_targets_mm':targets,'targets_mm':targets[valid],'total_rays':len(rays),'valid_rays':int(valid.sum()),
                          'certified_absent_rays':int((~launch.active).sum()),'absence_certificates':launch.certificates})
        return _prepare_bands(bands,prepared)
    finally:
        if owned:prepared.close()


def preview_point_bundle(project,field=(0.,0.),*,distance=None,n=49,cancel=None,gpu=None):
    """Trace incident point-source light without a stop-coordinate inverse solve.

    Uniform front-surface coordinates carry their incident projected-area /
    solid-angle Jacobian. Clipping follows actual optical transport; scientific
    stop inversion and its qualification remain available through point_bundle.
    """
    from .optics import PreparedOptics,pupil,system_trace,_core
    from .physical_models import render_project
    p,warnings=render_project(project);prepared=PreparedOptics(p,distance=distance,gpu=gpu);prepared.cancel=cancel
    distance=p.preview['distance'] if distance is None else float(distance)
    if distance<=0 or np.isnan(distance):prepared.close();raise ValueError('Subject distance must be positive or infinity')
    angles=np.deg2rad(np.asarray(field if isinstance(field,(list,tuple,np.ndarray)) else [field,0.],float))
    infinite=np.isinf(distance);source=np.r_[np.tan(angles),1.] if infinite else np.r_[-distance*np.tan(angles),-distance]
    if infinite:source/=np.linalg.norm(source)
    bands=[]
    try:
        for wavelength in p.wavelengths:
            if cancel and cancel.is_set():raise InterruptedError('Bokeh cancelled')
            s=prepared.surfaces(wavelength);first=s[:1];radius=float(first[0,2]);xy=pupil(n,radius*.995)
            sag=_core.surface_sags(first,xy);rotation=first[0,13:22].reshape(3,3);origin=first[0,22:25]
            world=np.c_[xy,sag]@rotation.T+origin
            delta=np.tile(source,(len(xy),1)) if infinite else world-source
            lengths=np.linalg.norm(delta,axis=1);direction=delta/lengths[:,None]
            launch=float(np.min(s[:,24])-max(5.,2*radius))
            if not infinite and source[2]>=launch:raise ValueError('Object must be ahead of the launch plane')
            with np.errstate(divide='ignore',invalid='ignore'):origins=world+direction*((launch-world[:,2])/direction[:,2])[:,None]
            mask=np.isfinite(origins).all(1)&np.isfinite(direction).all(1)&(direction[:,2]>1e-12)
            rays=np.zeros((len(xy),9));rays[mask]=prepared.trace(origins[mask],direction[mask],wavelength,image=False,exit_only=True)
            # Preserve numerical failure evidence independently of ordinary
            # geometric clipping. The existing detailed transport classifies it.
            invalid=mask&(rays[:,8]<=0)
            if invalid.any():
                detail=system_trace(prepared.p,s,origins[invalid],direction[invalid],float('-inf'),wavelength=wavelength)[0]
                if np.isin(detail[:,9],[3,4,5,6,8,9,10,12]).any():raise ValueError('Numerical ray failure in incident bokeh transport')
            h=max(radius*1e-5,1e-6)
            dx=(_core.surface_sags(first,xy+[h,0])-_core.surface_sags(first,xy-[h,0]))/(2*h)
            dy=(_core.surface_sags(first,xy+[0,h])-_core.surface_sags(first,xy-[0,h]))/(2*h)
            area_vector=np.c_[-dx,-dy,np.ones(len(xy))]@rotation.T
            flux=np.abs(np.einsum('ni,ni->n',direction,area_vector))
            if not infinite:flux*=distance*distance/np.maximum(lengths*lengths,1e-30)
            rays[:,7]*=np.where(np.isfinite(flux),flux,0)
            valid=(rays[:,8]>0)&np.isfinite(rays).all(1)&(rays[:,5]>1e-12)
            bands.append({'wavelength_um':float(wavelength),'rays':rays[valid],'all_rays':rays,
                          'all_targets_mm':xy,'targets_mm':xy[valid],'total_rays':len(rays),'valid_rays':int(valid.sum()),
                          'launch_origins':origins[valid],'launch_directions':direction[valid],
                          'all_launch_origins':origins,'all_launch_directions':direction,'incident_weights':flux,
                          'sampler':'entrance_projection','backend':prepared.backend,'model_warnings':warnings})
        return _prepare_bands(bands,prepared)
    finally:prepared.close()


class PointBundleCache:
    """Bounded immutable exit transport, independent of the observation plane."""
    def __init__(self,max_entries=16,max_bytes=32*1024*1024):
        from collections import OrderedDict
        import threading
        self.entries=OrderedDict();self.lock=threading.RLock()
        from .trace_cache import SharedTraceJobs
        self.jobs=SharedTraceJobs()
        self.max_entries=max(1,int(max_entries));self.max_bytes=max(1,int(max_bytes));self.bytes=0

    def trace(self,project,field=(0.,0.),*,distance=None,n=49,cancel=None,gpu=None):
        import hashlib,json,os
        from types import MappingProxyType
        from .optics import _pack
        from .barrel import packed_barrel
        from .physical_models import render_project
        if cancel and cancel.is_set():raise InterruptedError('Bokeh cancelled')
        p,warnings=render_project(project);p.validate()
        distance=float(p.preview['distance'] if distance is None else distance)
        field=np.asarray(field if isinstance(field,(list,tuple,np.ndarray)) else [field,0.],float)
        if field.shape!=(2,) or not np.isfinite(field).all():raise ValueError('Bokeh field requires finite X/Y angles')
        if distance<=0 or np.isnan(distance):raise ValueError('Subject distance must be positive or infinity')
        # Resolved packing includes dependencies, focus groups and transforms.
        # A sensor edit that moves a linked optical surface therefore misses.
        positions=p.positions(distance=distance)
        header={'physics':p.physics,'coatings':p.coatings,
                'surface_media':[(s.material,s.coating) for s in p.surfaces],
                'absorption':{name:m.absorption for name,m in p.materials.items()},
                'warnings':warnings,'backend':p.analysis.get('backend','auto'),
                'gpu':gpu is not None,'forced_backend':os.environ.get('LENSSTUDIO_BACKEND')}
        h=hashlib.sha256(json.dumps(header,sort_keys=True).encode())
        h.update(np.asarray([*field,distance,n,*p.wavelengths],np.float64).tobytes())
        for wavelength in p.wavelengths:h.update(_pack(p,wavelength,positions).tobytes())
        from .trace_cache import TraceKey,RayBundle
        h.update(packed_barrel(p).tobytes());key=TraceKey(h.digest())
        with self.lock:
            if cancel and cancel.is_set():raise InterruptedError('Bokeh cancelled')
            if key in self.entries:
                bands,amount=self.entries.pop(key);self.entries[key]=(bands,amount)
                return bands,True
        def compute(shared_cancel):
            result=preview_point_bundle(project,field,distance=distance,n=n,cancel=shared_cancel,gpu=gpu)
            bands=[];amount=0
            for band in result:
                frozen=dict(band)
                for value in frozen.values():
                    if isinstance(value,np.ndarray):value.setflags(write=False);amount+=value.nbytes
                frozen['model_warnings']=tuple(frozen.get('model_warnings',()))
                bands.append(MappingProxyType(frozen))
            bands=tuple(bands)
            if shared_cancel.is_set():raise InterruptedError('Bokeh cancelled')
            bundle=RayBundle(key,bands)
            with self.lock:
                if amount<=self.max_bytes:
                    while self.entries and (len(self.entries)>=self.max_entries or self.bytes+amount>self.max_bytes):
                        _,(_,removed)=self.entries.popitem(last=False);self.bytes-=removed
                    self.entries[key]=(bundle.bands,amount);self.bytes+=amount
            return bundle.bands
        return self.jobs.run(key,compute,cancel),False

    def close(self):self.jobs.close()


def plane_points(band,z):
    rays=project_band(band,z)
    return rays[rays[:,8]>0,:2]

def project_band(band,z):
    from .optics import _core
    return _core.project_exit(band['all_rays'],float(z),band.get('exit_index',1.),band.get('exit_absorption',0.),band.get('barrel',np.empty((0,4))))


def splat(points,weights,width,height,bounds):
    """Bilinear, energy-conserving reconstruction; out-of-window energy stays out."""
    xmin,xmax,ymin,ymax=bounds
    p=np.asarray(points,float);w=np.asarray(weights,float)
    x=(xmax-p[:,0])/(xmax-xmin)*width-.5;y=(p[:,1]-ymin)/(ymax-ymin)*height-.5
    ix=np.floor(x).astype(np.int64);iy=np.floor(y).astype(np.int64);tx=x-ix;ty=y-iy
    image=np.zeros((height,width,w.shape[1]),np.float32)
    for dx,dy,factor in [(0,0,(1-tx)*(1-ty)),(1,0,tx*(1-ty)),(0,1,(1-tx)*ty),(1,1,tx*ty)]:
        xx,yy=ix+dx,iy+dy;valid=(xx>=0)&(xx<width)&(yy>=0)&(yy<height)
        flat=(yy[valid]*image.shape[1]+xx[valid]);contribution=w[valid]*factor[valid,None]
        for c in range(image.shape[2]):image[:,:,c]+=np.bincount(flat,contribution[:,c],minlength=image.shape[0]*image.shape[1]).reshape(image.shape[:2])
    return image


def bundle_image(project,bands,*,z=None,pixels=160,bounds=None,gpu=None):
    from .render import spectral_weights
    z=project.image_plane() if z is None else float(z)
    projected=[project_band(b,z) for b in bands]
    points=[r[r[:,8]>0,:2] for r in projected]
    nonempty=[p for p in points if len(p)]
    if not nonempty:raise BlockedError('No transmitted rays at this field')
    all_points=np.concatenate(nonempty)
    if bounds is None:
        center=np.mean(all_points,axis=0);extent=max(float(np.max(abs(all_points-center)))*1.08,.001)
        bounds=(center[0]-extent,center[0]+extent,center[1]-extent,center[1]+extent)
    image=np.zeros((pixels,pixels,3),np.float32);colors=spectral_weights(project.wavelengths)
    reconstruct='CPU';fallback=None
    if gpu is not None and len({len(b['all_rays']) for b in bands})==1 and all(np.array_equal(b['triangles'],bands[0]['triangles']) for b in bands):
        try:image=gpu.bokeh_reconstruct(bands,z,bounds,pixels);reconstruct='CUDA'
        except RuntimeError as error:fallback=str(error)
    for i,(band,p) in enumerate(zip(bands,points)):
        if reconstruct=='CUDA':break
        if not len(p):continue
        from .optics import _core
        triangles=band['triangles'];areas=band['areas'];rays=projected[i][None].copy()
        rays[0,:,0]-=(bounds[0]+bounds[1])/2;rays[0,:,1]-=(bounds[2]+bounds[3])/2
        sx=bounds[1]-bounds[0];sy=bounds[3]-bounds[2]
        image+=_core.raster_footprints(rays,triangles,areas,colors[i],pixels,pixels,sx,sy)*sx*sy/(pixels*pixels)
    return image,{'bounds_mm':list(map(float,bounds)),'plane_z_mm':z,'field_sampling':'physical stop disk',
                  'rays':sum(b['total_rays'] for b in bands),'valid_rays':sum(int((r[:,8]>0).sum()) for r in projected),
                  'reconstruction_backend':reconstruct,'reconstruction_fallback':fallback,
                  'method':'sampled geometric point-spread irradiance','sampling_qualified':None,
                  **({'sampler':'entrance_projection','field_sampling':'front surface disk with incident solid-angle weights',
                      'backend':bands[0]['backend'],'model_warnings':bands[0]['model_warnings']} if bands[0].get('sampler')=='entrance_projection' else {})}


def simulated_bokeh(project,field=(0.,0.),*,n=33,pixels=160,cancel=None,z=None,sampler='stop',gpu=None):
    if sampler not in ('stop','entrance'):raise ValueError('Bokeh sampler must be stop or entrance')
    bands=preview_point_bundle(project,field,n=n,cancel=cancel,gpu=gpu) if sampler=='entrance' else point_bundle(project,field,n=n,cancel=cancel)
    image,report=bundle_image(project,bands,z=z,pixels=pixels,gpu=gpu)
    report['field_deg']=list(np.asarray(field if isinstance(field,(tuple,list,np.ndarray)) else [field,0.],float))
    return image,report


def render_lights(project,width,height,*,n=17,emitter_samples=7,cancel=None):
    from .optics import PreparedOptics
    from .render import spectral_weights
    centers,colors,basis,radius=light_grid(project)
    # Uniform-area quadrature over each actual luminous disc, including its orientation.
    count=max(int(emitter_samples),1);index=np.arange(count);r=radius*np.sqrt((index+.5)/count);angle=index*2.399963229728653
    offsets=np.column_stack([r*np.cos(angle),r*np.sin(angle),np.zeros(count)])@basis
    bounds=(-project.sensor_width/2,project.sensor_width/2,-project.sensor_height/2,project.sensor_height/2)
    image=np.zeros((height,width,3),np.float32);waves=spectral_weights(project.wavelengths);total=0;valid=0;blocked=0
    prepared=PreparedOptics(project)
    try:
        for center,color in zip(centers,colors):
            for source in center+offsets:
                if cancel and cancel.is_set():raise InterruptedError('Bokeh scene cancelled')
                distance=-source[2]
                if distance<=max(20.,2*max(s.aperture for s in project.surfaces)):
                    blocked+=1;continue
                field=np.rad2deg(np.arctan(-source[:2]/distance))
                try:bands=point_bundle(project,field,distance=distance,n=n,cancel=cancel,prepared=prepared)
                except ValueError as exc:
                    from .errors import AimingError,BlockedError
                    if isinstance(exc,(AimingError,BlockedError)) or 'aim' in str(exc).lower():blocked+=1;continue
                    raise
                for i,band in enumerate(bands):
                    total+=band['total_rays'];valid+=band['valid_rays']
                    if not band['valid_rays']:continue
                    projected=project_band(band,project.image_plane());rays=projected[projected[:,8]>0]
                    points=rays[:,:2]
                    weights=rays[:,7,None]*waves[i]*color/max(band['total_rays']*count,1)
                    # Fixed-source radiance: source solid angle scales with apparent disc area.
                    weights*=math.pi*radius*radius/(distance*distance)*width*height/(project.sensor_width*project.sensor_height)
                    image+=splat(points,weights,width,height,bounds)
    finally:prepared.close()
    return image,{'method':'traced finite luminous discs','rays':total,'valid':valid,'blocked_sources':blocked,
                  'sampling_qualified':None,'estimate':True,'calibration_rays':total,'cache_hit':False,
                  'intensity_units':'relative_irradiance'}
