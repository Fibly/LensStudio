"""Common image-side solid-angle sampling. RGB scenes remain uncalibrated.

Every importance proposal is mixed with 5% uniform over its enclosing domain.
The domain bounds the *first* rear surface, before any refraction can occur.
"""
from dataclasses import dataclass
from functools import lru_cache
from types import MappingProxyType
import hashlib
import threading
import numpy as np
from .optics import _core

UNIFORM_FRACTION=.05
_geometry={};_geometry_lock=threading.RLock();_GEOMETRY_BYTES=64*1024*1024


def _field_cdf_search(cdf,fields,values):
    """Per-field searchsorted(side='right') without shifting FP64 endpoints.

    Bound the binary-search workspace independently of the image dimensions.
    Adding a field number to each CDF loses near-boundary FP64 distinctions.
    """
    columns=cdf.shape[1];result=np.empty(len(values),dtype=np.intp)
    for start in range(0,len(values),16384):
        tile=slice(start,start+16384);field=fields[tile];value=values[tile]
        lo=np.zeros(len(value),dtype=np.intp);hi=np.full(len(value),columns,dtype=np.intp)
        for _ in range(columns.bit_length()):
            mid=(lo+hi)//2;active=lo<hi
            right=active&(value>=cdf[field,np.minimum(mid,columns-1)])
            hi=np.where(active&~right,mid,hi);lo=np.where(right,mid+1,lo)
        result[tile]=np.minimum(lo,columns-1)
    return result


def _cell_coordinate(index,count,fraction):
    """Keep normalized coordinates inside their selected half-open cell."""
    low=index/count;high=(index+1)/count
    coordinate=(index+np.clip(fraction,0.,1.))/count
    # Clamping the fraction alone is insufficient: adding a large bin index
    # can round the final coordinate onto the next cell's boundary.
    return np.maximum(low,np.minimum(coordinate,np.nextafter(high,low)))


@dataclass(frozen=True)
class ImportanceDistribution:
    probabilities: np.ndarray
    radial_bins: int=1
    sensor_size: tuple | None=None

    def __post_init__(self):
        p=np.array(self.probabilities,dtype=float,copy=True)
        if not p.size or not np.isfinite(p).all() or np.any(p<0) or not np.any(p>0):
            raise ValueError('Importance probabilities must be finite, nonnegative and nonempty')
        if p.ndim not in (1,2) or (p.ndim==2 and (p.shape[0]!=117 or self.sensor_size is None)):raise ValueError('Field proposal requires a 13 by 9 sensor grid')
        if self.radial_bins<1 or p.shape[-1]%self.radial_bins:raise ValueError('Importance grid shape mismatch')
        with np.errstate(over='ignore'):totals=p.sum(axis=-1,keepdims=True)
        if np.any(totals<=0):raise ValueError('Every importance field must contain positive probability')
        # Finite weights can have an overflowing sum. Rescale only those rows,
        # leaving ordinary proposal probabilities bit-identical.
        overflow=~np.isfinite(totals)
        if overflow.any():
            np.divide(p,p.max(axis=-1,keepdims=True),out=p,where=overflow)
            totals=p.sum(axis=-1,keepdims=True)
        p/=totals;p.setflags(write=False);object.__setattr__(self,'probabilities',p)


@dataclass(frozen=True)
class ConeDomain:
    center: np.ndarray
    radius: float

    def radius_for_plane(self,plane):
        # Keep one frame across a sensor plane that intersects the sphere.
        # Neighbouring field pilots cannot guide a circular per-pixel switch
        # between a fixed hemisphere and a tilted cone without rare large weights.
        plane=np.asarray(plane)
        padding=64*np.finfo(float).eps*(np.abs(plane)+np.linalg.norm(self.center)+self.radius)
        outside=plane-self.center[2]>np.nextafter(self.radius+padding,np.inf)
        return np.where(outside,self.radius,np.inf)

    def geometry(self,origins):
        # Frame origins are owned, immutable arrays. Calibration/scientific callers
        # may reuse a writable buffer; its identity cannot certify its contents.
        cacheable=isinstance(origins,np.ndarray) and not origins.flags.writeable and origins.flags.owndata
        key=(*np.asarray(self.center),self.radius,id(origins))
        if cacheable:
            with _geometry_lock:
                cached=_geometry.get(key)
                if cached is not None and cached[0] is origins:
                    _geometry.pop(key);_geometry[key]=cached
                    return cached[1]
        delta=np.asarray(self.center)-origins;length=np.linalg.norm(delta,axis=1)
        axis=np.divide(delta,length[:,None],out=np.tile([0.,0.,-1.],(len(origins),1)),where=length[:,None]>0)
        rounding=64*np.finfo(float).eps*(length+np.linalg.norm(self.center)+np.linalg.norm(origins,axis=1))
        enclosing=np.nextafter(self.radius_for_plane(origins[:,2])+rounding,np.inf)
        bounded=np.isfinite(enclosing)&(length>enclosing)&(enclosing>0)
        cmin=np.zeros(len(origins));cmin[bounded]=np.nextafter(np.sqrt(np.maximum(0,1-(enclosing[bounded]/length[bounded])**2)),0.)
        # Planes intersecting the bound use the full sensor-facing hemisphere.
        axis[~bounded]=[0,0,-1]
        # Bounded image cones point toward -Z, so Y gives a continuous frame
        # over the sensor; switching helpers at |axis.z|=.9 creates a ring seam.
        helper=np.tile([0.,1.,0.],(len(origins),1));helper[(axis[:,0]==0)&(axis[:,2]==0)]=[0,0,1]
        ex=np.cross(axis,helper);ex/=np.linalg.norm(ex,axis=1)[:,None];ey=np.cross(axis,ex)
        result=(axis,ex,ey,cmin,2*np.pi*(1-cmin))
        for a in result:a.setflags(write=False)
        if cacheable:
            with _geometry_lock:
                # The strong origin reference is part of the retained cost,
                # otherwise this cache can pin grids evicted by sensor_origins.
                size=origins.nbytes+sum(a.nbytes for a in result)
                if size<=_GEOMETRY_BYTES:
                    _geometry.pop(key,None)
                    amount=sum(o.nbytes+sum(a.nbytes for a in data) for o,data in _geometry.values())
                    while _geometry and (len(_geometry)>=12 or amount+size>_GEOMETRY_BYTES):
                        old_o,old_data=_geometry.pop(next(iter(_geometry)))
                        amount-=old_o.nbytes+sum(a.nbytes for a in old_data)
                    _geometry[key]=(origins,result)
        return result

    def sample(self,origins,u,v,importance=None):
        axis,ex,ey,cmin,omega=self.geometry(origins)
        u=np.asarray(u);v=np.asarray(v);density=np.ones(len(origins))
        if importance is not None:
            probabilities=importance.probabilities;n=probabilities.shape[-1]
            mass=(1-UNIFORM_FRACTION)*probabilities+UNIFORM_FRACTION/n
            cdf=np.cumsum(mass,axis=-1);cdf[...,-1]=1.
            angular_bins=n//importance.radial_bins
            if probabilities.ndim==1:
                bins=np.minimum(np.searchsorted(cdf,u,side='right'),n-1)
                low=np.where(bins>0,cdf[np.maximum(0,bins-1)],0)
                probability=mass[bins]
            else:
                sw,sh=importance.sensor_size
                x=np.clip(np.floor((.5-origins[:,0]/sw)*12+.5).astype(int),0,12)
                y=np.clip(np.floor((origins[:,1]/sh+.5)*8+.5).astype(int),0,8);fields=y*13+x
                bins=_field_cdf_search(cdf,fields,u)
                low=np.where(bins>0,cdf[fields,np.maximum(0,bins-1)],0);probability=mass[fields,bins]
            u=_cell_coordinate(bins//angular_bins,importance.radial_bins,(u-low)/probability)
            v=_cell_coordinate(bins%angular_bins,angular_bins,v);density=probability*n
        return cone_directions(axis,ex,ey,cmin,u,v),density/omega


def cone_directions(axis,ex,ey,cmin,u,v):
    """Directions of unit-square coordinates in per-origin cone frames
    (ConeDomain.geometry), uniform in solid angle. Pure and row-wise, so
    geometry computed once per origin can serve any number of samples."""
    cosine=1-u*(1-cmin);sine=np.sqrt(np.maximum(0,1-cosine*cosine));phi=2*np.pi*v
    directions=axis*cosine[:,None]+(ex*np.cos(phi)[:,None]+ey*np.sin(phi)[:,None])*sine[:,None]
    return np.ascontiguousarray(directions)


@lru_cache(maxsize=64)
def _domain(data,count):
    s=np.frombuffer(data,dtype=np.float64).reshape(count,33)
    center=s[-1,22:25].copy();center.setflags(write=False)
    return ConeDomain(center,float(_core.aperture_bound(s)))


def domain(s):
    return _domain(s.tobytes(),len(s))


def random_coordinates(count,sample=0,offset=0):
    # Identical CPU/CUDA samples. Nonzero half-cell offset avoids endpoint poles.
    h=np.arange(offset,offset+count,dtype=np.uint32)
    h^=h>>16;h*=np.uint32(0x7feb352d);h^=h>>15;h*=np.uint32(0x846ca68b);h^=h>>16
    return np.mod(((h&65535).astype(float)+.5)/65536.+sample*.7548776662466927,1.),np.mod(((h>>16).astype(float)+.5)/65536.+sample*.5698402909980532,1.)


def sensor_origins(p,width,height):
    return _sensor_origins(p.sensor_width,p.sensor_height,p.image_plane(),width,height)


_SENSOR_GRID_ENTRY_BYTES=32*1024*1024


def _sensor_origins(sw,sh,plane,width,height):
    # A full-resolution grid has three doubles per pixel. Twelve large frames
    # can retain gigabytes as the sensor plane changes; keep at most 64 MiB.
    build=_cached_sensor_origins if width*height*3*np.dtype(np.float64).itemsize<=_SENSOR_GRID_ENTRY_BYTES else _build_sensor_origins
    return build(sw,sh,plane,width,height)


@lru_cache(maxsize=2)
def _cached_sensor_origins(sw,sh,plane,width,height):
    return _build_sensor_origins(sw,sh,plane,width,height)


def _build_sensor_origins(sw,sh,plane,width,height):
    y,x=np.divmod(np.arange(width*height),width)
    result=np.column_stack([(.5-(x+.5)/width)*sw,((y+.5)/height-.5)*sh,np.full(width*height,plane)])
    result.setflags(write=False);return result


_sensor_origins.cache_clear=_cached_sensor_origins.cache_clear
_sensor_origins.cache_info=_cached_sensor_origins.cache_info


_importance={};_sparse={};_adaptive={};_proposals={};_lock=threading.RLock()
# Calibrations record the inputs of their Reference importance map; it is built
# when Reference sampling first asks for it, so Fast drafts do not pay for it.
_pending_importance={}
_NO_ADAPTATION=MappingProxyType({})


def adaptive_key(p,s):
    from .fingerprints import scene_fingerprint
    return calibration_key(p,s),scene_fingerprint(p)


def importance_for(p,s):
    adapted=_adaptive.get(adaptive_key(p,s)) if p.preview.get('adaptive_sampling',True) else None
    return adapted[0] if adapted else _importance.get(calibration_key(p,s)),adapted[1] if adapted else _NO_ADAPTATION


def refine_importance(p,s,wavelength,cancel=None,gpu=None):
    """Independent stratified pilots learn disconnected, scene-weighted lobes.

    Only subsequent samples use the updated complete mixture PDF. No image
    weights are clipped, and the 5% full-domain component remains unchanged.
    """
    import time
    key=adaptive_key(p,s)
    with _lock:
        if key in _adaptive:return _adaptive[key][1]
    from .optics import system_trace
    from .render import scene_radiance
    from scipy.ndimage import uniform_filter
    started=time.perf_counter();radial=16;angular=16;repeats=2;per_field=radial*angular*repeats
    sx,sy=np.meshgrid(np.linspace(.5,-.5,13)*p.sensor_width,np.linspace(-.5,.5,9)*p.sensor_height)
    origins=np.repeat(np.column_stack([sx.ravel(),sy.ravel(),np.full(117,p.image_plane())]),per_field,axis=0)
    bins=np.tile(np.repeat(np.arange(radial*angular),repeats),117);jitter_u,jitter_v=random_coordinates(len(origins),982451653)
    u=(bins//angular+jitter_u)/radial;v=(bins%angular+jitter_v)/angular
    directions,pdf=domain(s).sample(origins,u,v)
    if gpu is not None:rays=gpu.trace_irradiance(p,s,origins,directions,float('nan'),wavelength,reverse=True,endpoint=True,cancel=cancel)
    else:rays=np.concatenate([system_trace(p,s,origins[t],directions[t],float('nan'),reverse=True,endpoint=True,wavelength=wavelength)[0] for t in batch_slices(len(origins),cancel,64)])
    if cancel is not None and cancel.is_set():raise InterruptedError('Adaptive pupil calibration cancelled')
    colors,valid=scene_radiance(p,rays);factor=np.maximum(0,-directions[:,2])/pdf*(s[-1,11]/s[0,10])**2
    contribution=np.where(valid,np.mean(colors,axis=1)*rays[:,7]*factor,0)
    # RMS estimates prioritize cells with measured variance as well as energy.
    rms=np.sqrt(np.mean(contribution.reshape(117,radial,angular,repeats)**2,axis=-1))
    rms=np.maximum(0,uniform_filter(rms,size=(1,3,3),mode=('nearest','nearest','wrap'))).reshape(117,-1)
    with _lock:
        original=_importance.get(calibration_key(p,s))
    prior=np.ones_like(rms)
    if original is not None and original.probabilities.ndim==2:
        old=original.probabilities.reshape(117,original.radial_bins,-1)
        if old.shape[1]%radial==0 and old.shape[2]==angular:prior=old.reshape(117,radial,old.shape[1]//radial,angular).sum(2).reshape(117,-1)
    prior/=prior.sum(1,keepdims=True);energy=rms.sum(1,keepdims=True);guided=np.divide(rms,energy,out=prior.copy(),where=energy>0)
    mass=.2*prior+.8*guided;metadata={'adaptive_proposal':True,'pilot_rays':len(origins),'pilot_ms':(time.perf_counter()-started)*1000,'pilot_numerical':int(np.count_nonzero(~np.isin(rays[:,9],[0,1,2,7,11]))),'proposal_update':'independent uniform-stratified RMS contribution / scene throughput; 20% prior guidance and 5% full-domain uniform'}
    if not np.isfinite(mass).all() or metadata['pilot_numerical']:metadata['adaptive_proposal']=False;distribution=original
    else:distribution=ImportanceDistribution(mass,radial,(p.sensor_width,p.sensor_height))
    with _lock:
        if len(_adaptive)>=16:_adaptive.pop(next(iter(_adaptive)))
        if distribution is not None:_adaptive[key]=(distribution,metadata)
    return metadata


def calibration_key(p,s):
    from .barrel import packed_barrel
    import json
    models=json.dumps({'physics':p.physics,'coatings':p.coatings,'wavelengths':p.wavelengths,'materials':{k:m.absorption for k,m in p.materials.items()}},sort_keys=True).encode()
    return hashlib.sha256(s.tobytes()+packed_barrel(p).tobytes()+models+np.array([p.image_plane(),p.sensor_width,p.sensor_height]).tobytes()).hexdigest()


def remember_importance(p,s,weights,u,phi,fields=None):
    radial=128;angular=8
    index=np.minimum((np.asarray(u)*radial).astype(int),radial-1)*angular+np.minimum((np.asarray(phi)*angular).astype(int),angular-1)
    if fields is None:mass=np.bincount(index,weights=np.maximum(weights,0),minlength=radial*angular)
    else:
        mass=np.bincount(index+np.asarray(fields)*radial*angular,weights=np.maximum(weights,0),minlength=117*radial*angular).reshape(117,radial*angular)
        empty=mass.sum(1)<=0;mass[empty]=mass.sum(0) if mass.sum()>0 else 1.
    if mass.sum()>0:
        with _lock:
            if len(_importance)>=64:_importance.pop(next(iter(_importance)))
            _importance[calibration_key(p,s)]=ImportanceDistribution(mass,radial,(p.sensor_width,p.sensor_height) if fields is not None else None)


def remember_pupil_importance(p,s,edges,throughput):
    _build_pupil_importance(calibration_key(p,s),(p.sensor_width,p.sensor_height),edges,throughput)


def _build_pupil_importance(key,sensor,edges,throughput):
    # Quadrature nodes are point samples of a continuous pupil. Treating their
    # histogram as the proposal concentrated almost all samples into thin rings.
    # Integrate each radial/azimuthal cell's reachable area instead.
    radial=128;angular=16;phi=(np.arange(angular)+.5)/angular*12
    index=np.floor(phi).astype(int);fraction=phi-index
    edge=np.maximum(edges[:,index],edges[:,(index+1)%12])
    # A sensor cell covers positions between the pilot fields. Cover adjacent
    # pilot pupils and azimuths so small shifts do not produce large rare weights.
    from scipy.ndimage import maximum_filter
    edge=maximum_filter(edge.reshape(9,13,angular),size=(3,3,3),mode=('nearest','nearest','wrap')).reshape(117,angular)
    edge=np.minimum(1,edge+2/radial)
    density=throughput[:,index]*(1-fraction)+throughput[:,(index+1)%12]*fraction
    fallback=np.maximum(throughput.mean(1),1e-20)
    density=np.where(density>0,density,fallback[:,None])
    low=np.arange(radial)/radial
    coverage=np.clip((edge[:,None,:]-low[None,:,None])*radial,0,1)
    mass=(coverage*density[:,None,:]).reshape(117,-1)
    empty=mass.sum(1)<=0;mass[empty]=mass.sum(0) if mass.sum()>0 else 1.
    with _lock:
        if len(_importance)>=64:_importance.pop(next(iter(_importance)))
        _importance[key]=ImportanceDistribution(mass,radial,sensor)


def _calibration_origins(p):
    sx,sy=np.meshgrid(np.linspace(.5,-.5,13)*p.sensor_width,np.linspace(-.5,.5,9)*p.sensor_height)
    return np.column_stack([sx.ravel(),sy.ravel(),np.full(117,p.image_plane())])


def sparse_calibrations(p,surfaces,wavelengths,cancel=None,gpu=None):
    """sparse_calibration for every band. On the GPU, bands missing from the
    cache are calibrated in the same launches when the frame allows it; each
    band's result is the same as its own call."""
    pilots={}
    if gpu is not None and getattr(gpu,'multiband_calibration',False):
        with _lock:missing=[band for band,(s,wavelength) in enumerate(zip(surfaces,wavelengths)) if (calibration_key(p,s),float(wavelength)) not in _sparse]
        origins=_calibration_origins(p)
        # The native call takes up to 64 bands; larger spectra go in groups.
        for group in (missing[start:start+64] for start in range(0,len(missing),64)):
            if len(group)<2 or not gpu.batched_bands(p,[wavelengths[band] for band in group],'multiband_calibration'):break
            geometries=[]
            for band in group:
                axis,ex,ey,cmin,omega=domain(surfaces[band]).geometry(origins)
                geometries.append(np.column_stack([origins,axis,ex,ey,cmin,omega]))
            results=gpu.calibrate_pupil_bands(p,[surfaces[band] for band in group],[wavelengths[band] for band in group],geometries,cancel)
            if results is None:break
            pilots.update(zip(group,results))
    return [sparse_calibration(p,s,wavelength,cancel,gpu,pilot=pilots.get(band)) for band,(s,wavelength) in enumerate(zip(surfaces,wavelengths))]


def sparse_calibration(p,s,wavelength,cancel=None,gpu=None,*,pilot=None):
    key=(calibration_key(p,s),float(wavelength))
    with _lock:
        if key in _sparse:return _sparse[key]
    from .optics import system_trace
    from .physical_models import weighting_enabled
    weighted=weighting_enabled(p)
    origins=_calibration_origins(p)
    angular=np.arange(12)/12
    integration=domain(s);traced_rays=0;numerical=0;blocked=0
    def evaluate(o,u,v):
        nonlocal traced_rays,numerical,blocked
        directions,pdf=integration.sample(o,u,v)
        if gpu is not None and weighted:detail=gpu.trace_weighted(p,s,np.ascontiguousarray(o),directions,float('nan'),wavelength,reverse=True,endpoint=True,cancel=cancel)[0]
        elif gpu is not None:detail=gpu.trace_diagnostic(s,np.ascontiguousarray(o),directions,reverse=True,p=p,cancel=cancel)
        else:detail=np.concatenate([system_trace(p,s,o[tile],directions[tile],float('nan'),reverse=True,endpoint=True,wavelength=wavelength)[0] for tile in batch_slices(len(o),cancel,64)])
        traced_rays+=len(o);numerical+=int(np.count_nonzero(~np.isin(detail[:,9],[0,1,2,7,11])))
        blocked+=int(np.count_nonzero(detail[:,9]==11))
        return directions,pdf,detail,(detail[:,8]>0)&(directions[:,2]<0)
    # Reachability pilots are proposal heuristics, not a certified pupil bound.
    # Log-spaced inner nodes also find narrow apertures in a hemisphere domain.
    nodes=np.array([0.,.0001,.001,.01,.04,.10,.22,.40,.65,1.-1e-12])
    if gpu is not None and pilot is not None:
        directions,pdf,detailed,edge,counts=pilot
        valid=(detailed[:,8]>0)&(directions[:,2]<0)
        traced_rays=23985;numerical,blocked=map(int,counts)
    elif gpu is not None:
        axis,ex,ey,cmin,omega=integration.geometry(origins)
        geometry=np.column_stack([origins,axis,ex,ey,cmin,omega])
        directions,pdf,detailed,edge,counts=gpu.calibrate_pupil(p,s,wavelength,geometry,cancel)
        valid=(detailed[:,8]>0)&(directions[:,2]<0)
        traced_rays=23985;numerical,blocked=map(int,counts)
    else:
        o=np.repeat(origins,12*len(nodes),axis=0)
        u=np.tile(np.repeat(nodes,12),117);v=np.tile(angular,117*len(nodes))
        _,_,_,valid=evaluate(o,u,v)
        valid=valid.reshape(117,len(nodes),12)
        last=np.max(np.where(valid,np.arange(len(nodes))[None,:,None],-1),axis=1)
        reachable=last>=0;lo=nodes[np.maximum(last,0)];hi=nodes[np.minimum(last+1,len(nodes)-1)]
        ray_origins=np.repeat(origins,12,axis=0);phi=np.tile(angular,117)
        # Refine the last sampled reachable interval. Disconnected intervals and
        # missed tiny lobes remain limitations of Fast.
        for _ in range(6):
            mid=(lo+hi)*.5;_,_,_,ok=evaluate(ray_origins,mid.ravel(),phi)
            ok=ok.reshape(117,12)&reachable;lo=np.where(ok,mid,lo);hi=np.where(~ok,mid,hi)
        edge=np.where(reachable,(lo+hi)*.5,0)
        u=np.column_stack([np.zeros(117),edge*(2/3)]).ravel()
        v=np.tile(np.array([0.]+list(angular)),117)
        o=np.repeat(origins,13,axis=0);directions,pdf,detailed,valid=evaluate(o,u,v)
    # Each azimuthal wedge has its own area. The centre integrates their mean;
    # radial quadrature has weights 1/4 at centre and 3/4 on the 12-point ring.
    area=np.column_stack([edge.mean(1),edge])
    quadrature=np.array([.25]+[.75/12]*12)
    power=np.where(valid,detailed[:,7]*np.maximum(0,-directions[:,2])/pdf*(s[-1,11]/s[0,10])**2,0)
    powers=power.reshape(117,13)*area*quadrature
    # Centre samples have no unique azimuth: spread their proposal mass over all
    # azimuthal cells, rather than inventing a preferred direction at the pole.
    throughput=power.reshape(117,13)[:,1:].copy();importance_key=calibration_key(p,s);sensor=(p.sensor_width,p.sensor_height)
    with _lock:
        if len(_pending_importance)>=64:_pending_importance.pop(next(iter(_pending_importance)))
        _pending_importance[importance_key]=lambda:_build_pupil_importance(importance_key,sensor,edge,throughput)
    edge.setflags(write=False)
    metadata={'traced_rays':traced_rays,'numerical':numerical,'barrel_clipped':blocked,'pupil_intervals_sampled':True,'final_quadrature_rays':1521,'backend':'CUDA calibration' if gpu else 'CPU calibration','pupil_edge_u':edge}
    data=(directions,detailed,valid,powers,metadata)
    for a in data[:4]:a.setflags(write=False)
    with _lock:
        if len(_sparse)>=16:_sparse.pop(next(iter(_sparse)))
        _sparse[key]=data
    return data


@lru_cache(maxsize=12)
def _quadrature_fields(fw,fh,sw,sh,plane):
    sx,sy=np.meshgrid(np.linspace(.5,-.5,fw)*sw,np.linspace(-.5,.5,fh)*sh)
    result=np.column_stack([sx.ravel(),sy.ravel(),np.full(fw*fh,plane)]);result.setflags(write=False);return result


def quadrature_directions(domain,fields,u,angular,out=None):
    """ConeDomain.sample for field-major quadrature: u has shape (fields, rings,
    azimuths) and every field uses the same azimuths. The cone frames are built
    once per field and the trigonometry once per azimuth; each direction uses
    the same operations as sample(), so the result is identical. Each component
    is computed over whole fields, since a three-wide inner loop is slow."""
    axis,ex,ey,cmin,omega=domain.geometry(fields);count,rings,azimuths=u.shape
    cosine=1-u*(1-cmin)[:,None,None];sine=np.sqrt(np.maximum(0,1-cosine*cosine));phi=2*np.pi*angular
    cos,sin=np.cos(phi),np.sin(phi);cosine=cosine.reshape(count,-1);sine=sine.reshape(count,-1)
    directions=np.empty((count,rings*azimuths,3)) if out is None else out.reshape(count,rings*azimuths,3)
    for k in range(3):
        lateral=np.tile(ex[:,k,None]*cos+ey[:,k,None]*sin,(1,rings))
        np.add(axis[:,k,None]*cosine,lateral*sine,out=directions[:,:,k])
    pdf=np.repeat(np.ones(len(fields))/omega,rings*azimuths)
    return directions.reshape(-1,3),pdf


@lru_cache(maxsize=12)
def _quadrature_origins(fw,fh,rings,sw,sh,plane):
    # Immutable and shared by every wavelength, so the cone geometry is cached too.
    sx,sy=np.meshgrid(np.linspace(.5,-.5,fw)*sw,np.linspace(-.5,.5,fh)*sh)
    result=np.repeat(np.column_stack([sx.ravel(),sy.ravel(),np.full(fw*fh,plane)]),rings*12,axis=0)
    result.setflags(write=False);return result


def traced_quadratures(p,surfaces,wavelengths,calibrations,cancel=None,gpu=None,rings=4,field_grid=(25,17)):
    """traced_quadrature for every band. On the GPU, the bands' rays are traced
    in shared launches (up to 64 bands each) when the frame allows it; each
    band's result is the same as its own call."""
    bands=list(zip(surfaces,wavelengths,calibrations))
    if gpu is None or not getattr(gpu,'multiband_irradiance',False) or len(bands)<2:
        return [traced_quadrature(p,s,wavelength,calibration,cancel,gpu,rings=rings,field_grid=field_grid) for s,wavelength,calibration in bands]
    results=[]
    for start in range(0,len(bands),64):
        group=bands[start:start+64]
        if len(group)<2 or not gpu.batched_bands(p,[wavelength for _,wavelength,_ in group],'multiband_irradiance'):
            results+=[traced_quadrature(p,s,wavelength,calibration,cancel,gpu,rings=rings,field_grid=field_grid) for s,wavelength,calibration in group];continue
        # Directions are written straight into one band-major array; the
        # origins are the same cached grid for every band.
        size=field_grid[0]*field_grid[1]*rings*12;directions=np.empty((len(group)*size,3))
        rays=[_quadrature_rays(p,s,calibration,rings,field_grid,out=directions[index*size:(index+1)*size]) for index,(s,_,calibration) in enumerate(group)]
        detailed=None
        if all(ray[2] is rays[0][2] for ray in rays):
            detailed=gpu.trace_irradiance_bands(p,[s for s,_,_ in group],[wavelength for _,wavelength,_ in group],rays[0][2],directions,float('nan'),reverse=True,endpoint=True,cancel=cancel)
        if detailed is None:
            # The batch stepped aside (for example, its buffers did not fit):
            # trace the prepared rays band by band.
            results+=[_quadrature_result(s,gpu.trace_irradiance(p,s,ray[2],ray[3],float('nan'),wavelength,reverse=True,endpoint=True,cancel=cancel),ray,rings) for (s,wavelength,_),ray in zip(group,rays)];continue
        results+=[_quadrature_result(s,detailed[index*size:(index+1)*size],ray,rings) for index,((s,_,_),ray) in enumerate(zip(group,rays))]
    return results


def traced_quadrature(p,s,wavelength,calibration,cancel=None,gpu=None,rings=4,field_grid=(25,17)):
    """Integrate each sampled pupil wedge, retaining the actual optical rays."""
    from .optics import system_trace
    rays=_quadrature_rays(p,s,calibration,rings,field_grid);origins,directions=rays[2],rays[3]
    if gpu is not None:detailed=gpu.trace_irradiance(p,s,origins,directions,float('nan'),wavelength,reverse=True,endpoint=True,cancel=cancel)
    else:detailed=np.concatenate([system_trace(p,s,origins[t],directions[t],float('nan'),reverse=True,endpoint=True,wavelength=wavelength)[0] for t in batch_slices(len(origins),cancel,64)])
    return _quadrature_result(s,detailed,rays,rings)


def _quadrature_rays(p,s,calibration,rings,field_grid,out=None):
    from scipy.ndimage import map_coordinates
    fw,fh=field_grid;count=fw*fh
    yy,xx=np.meshgrid(np.linspace(0,8,fh),np.linspace(0,12,fw),indexing='ij')
    edge=np.column_stack([map_coordinates(calibration['pupil_edge_u'][:,axis].reshape(9,13),[yy.ravel(),xx.ravel()],order=1,mode='nearest') for axis in range(12)])
    nodes,weights=np.polynomial.legendre.leggauss(rings)
    nodes=(nodes+1)*.5;weights=weights*.5
    u=edge[:,None,:]*nodes[None,:,None]
    origins=_quadrature_origins(fw,fh,rings,p.sensor_width,p.sensor_height,p.image_plane())
    fields=_quadrature_fields(fw,fh,p.sensor_width,p.sensor_height,p.image_plane())
    directions,pdf=quadrature_directions(domain(s),fields,u,np.arange(12)/12,out=out)
    return edge,weights,origins,directions,pdf,count


def _quadrature_result(s,detailed,rays,rings):
    edge,weights,origins,directions,pdf,count=rays
    valid=(detailed[:,8]>0)&(directions[:,2]<0)
    power=np.where(valid,detailed[:,7]*np.maximum(0,-directions[:,2])/pdf*(s[-1,11]/s[0,10])**2,0)
    powers=power.reshape(count,rings,12)*edge[:,None,:]*weights[None,:,None]/12
    return detailed,valid,powers.reshape(count,rings*12),{'traced_rays':len(origins),'numerical':int(np.count_nonzero(~np.isin(detailed[:,9],[0,1,2,7,11]))),'barrel_clipped':int(np.count_nonzero(detailed[:,9]==11))}


def prepare_importance(p,s,wavelength,cancel=None,gpu=None):
    key=calibration_key(p,s)
    with _lock:
        if key in _importance:return
        pending=_pending_importance.pop(key,None)
    if pending is None:
        sparse_calibration(p,s,wavelength,cancel,gpu)
        with _lock:pending=_pending_importance.pop(key,None)
    if pending is not None:pending()


def sample_rays(p,s,origins,sample=0,offset=0):
    with _lock:importance,adaptive=importance_for(p,s)
    u,v=random_coordinates(len(origins),sample,offset)
    directions,pdf=domain(s).sample(origins,u,v,importance)
    factor=(s[-1,11]/s[0,10])**2*np.maximum(0,-directions[:,2])/pdf
    return directions,np.ascontiguousarray(factor),{**adaptive,'sampler':'direct_solid_angle','uniform_fraction':UNIFORM_FRACTION,'importance_cached':importance is not None,'field_conditioned':bool(importance is not None and importance.probabilities.ndim==2),'importance_probabilities':importance.probabilities.tolist() if importance is not None and importance.probabilities.ndim==1 else None,'importance_radial_bins':importance.radial_bins if importance else 1,
                             'intensity_units':'relative_irradiance','weighting':'sensor cosine / mixture solid-angle PDF * transmission * (n_sensor/n_object)^2',
                             'domain':'rear aperture enclosing sphere' if np.isfinite(domain(s).radius_for_plane(p.image_plane())) else 'sensor-facing hemisphere'}


def batch_slices(count,cancel=None,size=64,max_size=256,min_size=1,memory=None):
    """Slices sized to the cooperative target. With memory (a dict), the next
    call starts from the size this one converged to, instead of growing from
    size again; each synchronization is a wait when the GPU is shared."""
    import time
    start=0;size=max(1,int(size))
    if memory is not None and memory.get('size'):size=max(min_size,min(max_size,int(memory['size'])))
    while start<count:
        if cancel is not None and cancel.is_set():raise InterruptedError('Optical work cancelled')
        end=min(count,start+size);begin=time.perf_counter()
        yield slice(start,end)
        elapsed=max(time.perf_counter()-begin,1e-6)
        # Cooperative scheduling target, measured from actual work. Individual
        # bounded native rays may exceed the target; never claim preemption.
        # A full slice measures the rate. A short final one would overestimate
        # it, so it only lowers the remembered size, from its own length, when
        # it overran the target.
        actual=end-start;full=actual==size
        size=max(min_size,min(max_size,size*4,int(size*.008/elapsed*.8)));start=end
        if memory is not None and full:memory['size']=size
        elif memory is not None and elapsed>.008:memory['size']=max(min_size,min(memory.get('size',size),int(actual*.008/elapsed*.8)))


def device_proposal(p,s):
    """Same complete mixture and PDF as CPU; only sample generation moves."""
    with _lock:importance,adaptive=importance_for(p,s)
    bounds=domain(s)
    radius=float(bounds.radius_for_plane(p.image_plane()))
    # Progressive samples reuse the same mixture: build its arrays once per
    # importance object. Identity checks guard against reused ids.
    key=(id(importance),id(adaptive),id(bounds),radius)
    with _lock:cached=_proposals.get(key)
    if cached is not None and cached[0] is importance and cached[1] is adaptive and cached[2] is bounds:
        proposal,radial,radius,report=cached[3];return proposal,radial,radius,dict(report)
    probabilities=importance.probabilities if importance is not None else np.empty(0)
    radial=importance.radial_bins if importance is not None else 1
    if len(probabilities):
        mass=(1-UNIFORM_FRACTION)*probabilities+UNIFORM_FRACTION/probabilities.shape[-1]
        cdf=np.cumsum(mass,axis=-1);cdf[...,-1]=1.;proposal=np.ascontiguousarray(np.concatenate([cdf,mass],axis=-1).ravel())
    else:proposal=np.empty(0)
    report={**adaptive,'sampler':'direct_solid_angle','uniform_fraction':UNIFORM_FRACTION,'importance_cached':importance is not None,
            'importance_probabilities':probabilities.tolist() if importance is not None and probabilities.ndim==1 else None,'proposal_fields':117 if probabilities.ndim==2 else 1,'proposal_bins':probabilities.shape[-1] if len(probabilities) else 0,'field_conditioned':probabilities.ndim==2,'importance_radial_bins':radial,
            'intensity_units':'relative_irradiance','weighting':'sensor cosine / mixture solid-angle PDF * transmission * (n_sensor/n_object)^2',
            'domain':'rear aperture enclosing sphere' if np.isfinite(radius) else 'sensor-facing hemisphere'}
    proposal.setflags(write=False)
    with _lock:
        if len(_proposals)>=16:_proposals.pop(next(iter(_proposals)))
        _proposals[key]=(importance,adaptive,bounds,(proposal,radial,radius,report))
    return proposal,radial,radius,dict(report)
