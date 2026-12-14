"""Geometrical optics in mm; wavelengths in micrometres; fields in degrees."""
from .errors import AimingError
import numpy as np
from numpy.typing import ArrayLike,NDArray
from .model import Project
from . import _core
from .optical_layout import ABI_VERSION
if getattr(_core,"ABI_VERSION",0)!=ABI_VERSION:raise RuntimeError("Native optics ABI mismatch: rebuild Lens Studio native libraries")

def ray_arrays(origins:ArrayLike,directions:ArrayLike)->tuple[NDArray[np.float64],NDArray[np.float64]]:
    o=np.ascontiguousarray(origins,dtype=np.float64); d=np.ascontiguousarray(directions,dtype=np.float64)
    if o.ndim!=2 or o.shape[1]!=3 or d.shape!=o.shape:
        raise ValueError('Origins and directions must have matching (N, 3) shapes')
    if len(o)>np.iinfo(np.int32).max//9:raise ValueError('Ray count exceeds native integer limit')
    if not np.isfinite(o).all() or not np.isfinite(d).all():raise ValueError('Rays must be finite')
    if len(d):
        norms=np.einsum('ij,ij->i',d,d)
        if not np.isfinite(norms).all() or np.any(norms==0):raise ValueError('Ray directions must be finite and nonzero')
    return o,d

def image_coordinate(p:Project,image:bool|float)->float:
    if image is True:return p.image_plane()
    if image is False:return float('nan')
    value=float(image)
    if not np.isfinite(value):raise ValueError('Image plane must be finite, or image=False')
    return value

def ghost_indices(p,ghost):
    if len(ghost)!=2:raise ValueError('A reflection path needs two surface indices')
    if tuple(ghost)==(-1,-1):return (-1,-1)
    i,j=ghost
    if not all(isinstance(x,(int,np.integer)) for x in ghost) or not 0<=i<j<len(p.surfaces):raise ValueError('Invalid reflection pair')
    if p.surfaces[i].kind=='stop' or p.surfaces[j].kind=='stop':raise ValueError('A stop cannot reflect')
    return int(i),int(j)

def _pack(p,wavelength,positions,poses=None):
    from .physical_models import thermal_index,air_index
    air=air_index(wavelength,p.physics.get('temperature_C',20.),p.physics.get('pressure_Pa',101325.) if p.physics.get('air_pressure') else 101325.) if p.physics.get('thermal') else 1.
    out=[];before=air
    from .geometry import frames
    for z,s,(rotation,origin) in zip(positions,p.surfaces,poses if poses is not None else frames(p,positions)):
        after=before if s.kind=='stop' else thermal_index(p.materials[s.material],wavelength,p.physics)*air
        reflect=-1. if not s.reflectance else float(np.interp(wavelength,*np.array(sorted(s.reflectance)).T))
        coeff=list(s.coefficients)+[0.]*(12-len(s.coefficients))
        out.append([z,s.radius,1e9 if s.aperture_unbounded else s.aperture,s.conic,*coeff[:4],{'sphere':0,'plane':1,'asphere':2,'cylinder':3,'stop':4}[s.kind],np.deg2rad(s.angle),before,after,reflect,*rotation.ravel(),*origin,*coeff[4:]]);before=after
    return np.array(out,dtype=np.float64)

def packed(p:Project,wavelength:float=.5875618)->NDArray[np.float64]:
    from .physical_models import thermal_project
    p.validate();q=thermal_project(p);return _pack(q,wavelength,q.positions())

def packed_bands(p:Project,wavelengths)->list:
    """packed() for several wavelengths. Validation, thermal state, positions and
    surface frames do not depend on wavelength, so they are computed once."""
    from .physical_models import thermal_project
    from .geometry import frames
    p.validate();q=thermal_project(p);positions=q.positions();poses=frames(q,positions)
    return [_pack(q,wavelength,positions,poses) for wavelength in wavelengths]

_analysis_device={'gpu':None}
_analysis_lock=__import__('threading').Lock()


def analysis_gpu():
    """One long-lived, low-priority CUDA context shared by analyses. Creating
    and destroying a context per call reallocates every device buffer and the
    synchronizing frees stall the interactive preview."""
    with _analysis_lock:
        if _analysis_device['gpu'] is None:
            from .render import GPU
            _analysis_device['gpu']=GPU(interactive=False)
        return _analysis_device['gpu']


def retire_analysis_gpu(gpu):
    """A device failure retires the shared context; it closes once idle."""
    with _analysis_lock:
        if _analysis_device['gpu'] is not gpu:return
        _analysis_device['gpu']=None
    from .services.resources import adopt_orphan
    adopt_orphan(gpu.close)


# Below this many rays the compiled CPU transport (OpenMP above 1,024 rays)
# returns sooner than a synchronized CUDA call: 0.2 ms against 1.2 ms at 1,024
# rays on an RTX 3090. An explicit 'cuda' analysis backend still uses the GPU.
CPU_TRACE_LIMIT=8192


def _same(a,b):
    """Identical arrays: same dtype, shape and bytes."""
    a=np.ascontiguousarray(a);b=np.ascontiguousarray(b)
    return a.dtype==b.dtype and a.shape==b.shape and a.tobytes()==b.tobytes()


# Prefetched aiming inputs and results held at once (see prefetch_aims).
_PREFETCH_BYTES=256*1024*1024


_AIM_WORKERS=None
def _aim_workers():
    global _AIM_WORKERS
    if _AIM_WORKERS is None:
        import os
        from concurrent.futures import ThreadPoolExecutor
        # As many as the native preview threads (four), leaving the rest of the CPU free.
        _AIM_WORKERS=ThreadPoolExecutor(max_workers=max(1,min(4,(os.cpu_count() or 2)//2)),thread_name_prefix='aim-workers')
    return _AIM_WORKERS


def _aim_tiles(function,count,cancel,size=16):
    """CPU aiming over fixed tiles of targets on the aiming workers, joined in
    order. Every target is solved on its own, so the rows equal one call over
    all targets; cancellation is checked before each tile is collected."""
    if not count:return np.empty((0,9))
    def solve(tile):
        # Checked again on the worker, so a cancelled solve starts no native work.
        if cancel is not None and cancel.is_set():raise InterruptedError('Optical work cancelled')
        return function(tile)
    tiles=[slice(start,min(count,start+size)) for start in range(0,count,size)]
    if len(tiles)==1:return solve(tiles[0])
    if cancel is not None and cancel.is_set():raise InterruptedError('Optical work cancelled')
    futures=[_aim_workers().submit(solve,tile) for tile in tiles];parts=[]
    try:
        for future in futures:
            # Other work may be queued ahead on the shared workers: wait in
            # short slices so a cancellation is seen within one of them.
            while True:
                if cancel is not None and cancel.is_set():raise InterruptedError('Optical work cancelled')
                try:parts.append(future.result(timeout=.01));break
                except TimeoutError:
                    # Future.result uses TimeoutError for both an unfinished
                    # wait and a completed worker's failure. Read completed
                    # futures without a timeout so their actual outcome wins.
                    if future.done():parts.append(future.result());break
    finally:
        for future in futures:future.cancel()
    return np.concatenate(parts)


def _prefetched_cpu_aim(cancel,*arguments):
    if cancel is not None and cancel.is_set():raise InterruptedError('Optical work cancelled')
    return _core.aim_candidates(*arguments)


class _AimMemo:
    """Seed-map and aiming calls answered from prefetched results computed
    from identical inputs (the same surface array, equal source and launch,
    byte-identical origins, targets and seeds); anything else is computed."""
    def __init__(self,gpu,memo):self.gpu=gpu;self.memo=memo
    def seedmap(self,s,origins,stop,source,infinite,physical=False,cancel=None):
        hit=self.memo.get(('seedmap',id(s),int(stop),bool(infinite),bool(physical),np.asarray(source,float).tobytes(),len(origins)))
        if hit is not None and hit[0] is s and _same(hit[1],np.asarray(origins,float)):return hit[2].copy()
        return self.gpu.seedmap(s,origins,stop,source,infinite,physical,cancel)
    def aim_candidates(self,s,xy,stop,source,infinite,launch,seeds,cancel=None):
        hit=self.memo.get(('aim',id(s),int(stop),bool(infinite),float(launch),np.asarray(source,float).tobytes(),len(xy)))
        if hit is not None and hit[0] is s and _same(hit[1],np.asarray(xy,float)) and _same(hit[2],seeds):return hit[3].copy()
        return self.gpu.aim_candidates(s,xy,stop,source,infinite,launch,seeds,cancel)


class PreparedOptics:
    """Immutable project capture and per-wavelength packing for one operation.

    device=False skips the CUDA context for paraxial and packing-only work."""
    def __init__(self,p,distance=None,*,gpu=None,device=True):
        self.gpu=None;self.owns_gpu=False;self.backend='CPU';self.fallback_reason=None;self.aim_cache={};self.cancel=None;self.aim_memo={};self.aim_pending={};self.aim_groups=[];self.poses=None
        self._trace_backends=set()
        from .physical_models import thermal_project,weighting_enabled,validate_models
        self.p=p.clone();self.p.validate();validate_models(self.p,self.p.wavelengths);self.p=thermal_project(self.p);self.positions=self.p.positions(distance=distance);self.cache={}
        import os
        if weighting_enabled(self.p):self.backend='CPU physical models'
        if device and self.p.analysis.get('backend','auto')!='cpu' and os.environ.get('LENSSTUDIO_BACKEND')!='cpu':
            try:
                self.gpu=gpu if gpu is not None else analysis_gpu()
            except Exception as exc:self.fallback_reason=str(exc)
    def close(self):
        if self.gpu:
            if self.owns_gpu:self.gpu.close()
            self.gpu=None
    def record_trace_backend(self,backend):
        """Report transport that completed, independently of device availability."""
        self._trace_backends.add('CUDA' if backend.startswith('CUDA') else 'CPU')
        self.backend='Mixed CPU/CUDA' if len(self._trace_backends)>1 else backend
    def device_failed(self,exc):
        """Fall back to the CPU for this operation; a device failure also
        retires the shared analysis context."""
        from .render import DeviceError
        self.fallback_reason=str(exc)
        if isinstance(exc,DeviceError) and self.gpu is not None and self.gpu is _analysis_device['gpu']:retire_analysis_gpu(self.gpu)
        self.close()
    def __del__(self):self.close()
    def aim(self,xy,field,distance,wavelength):
        if self.cancel is not None and self.cancel.is_set():raise InterruptedError('Optical work cancelled')
        stop=stop_index(self.p);surfaces,source,infinite,launch=self.aim_source(field,distance,wavelength)
        if not infinite and source[2]>=launch:raise ValueError('Object must be ahead of the launch plane')
        xy=np.ascontiguousarray(xy,dtype=float)
        from .aiming import ReachabilityAtlas,qualification
        if stop==0:
            result=_aim_tiles(lambda tile:_core.aim(surfaces,xy[tile],stop,source,infinite,launch),len(xy),self.cancel)
        else:
            key=(wavelength,*np.asarray(field_xy(field)).ravel(),distance)
            if key not in self.aim_cache:
                group=getattr(self,'aim_pending',{}).get(key)
                if group is not None:self._prefetch_group(group)
                if len(self.aim_cache)>=8:self.aim_cache.pop(next(iter(self.aim_cache)))
                atlas=self.aim_memo.pop(('atlas',key),None)
                # A prefetched atlas was built from these same inputs and only queried.
                fresh=atlas is not None and atlas.surfaces is surfaces and atlas.stop==stop and _same(atlas.source,source) and atlas.infinite==infinite and atlas.launch==launch and not atlas.refinements
                self.aim_cache[key]=atlas if fresh else ReachabilityAtlas(surfaces,stop,source,infinite,launch,self.cancel,self._aim_device())
            atlas=self.aim_cache[key]
            def solve(points):
                seeds=atlas.candidates(points)
                if self.gpu and len(points)>=32:
                    try:return self._aim_device().aim_candidates(surfaces,points,stop,source,infinite,launch,seeds,self.cancel)
                    except RuntimeError as exc:self.device_failed(exc);self.backend='CPU fallback'
                hit=self.aim_memo.get(('cpu',id(surfaces),int(stop),bool(infinite),float(launch),np.asarray(source,float).tobytes(),len(points)))
                if hit is not None and hit[0] is surfaces and _same(hit[1],np.asarray(points,float)) and _same(hit[2],seeds):return hit[3].copy()
                return _aim_tiles(lambda tile:_core.aim_candidates(surfaces,points[tile],stop,source,infinite,launch,seeds[tile]),len(points),self.cancel)
            result=solve(xy)
            for _ in range(2):
                failed=result[:,7]==10
                if not failed.any():break
                atlas.refine(xy[failed]);result[failed]=solve(xy[failed])
        self.last_aim_report=qualification(surfaces,result,xy,stop)
        mismatched=(result[:,7]==0)&(self.last_aim_report['physical_status']==0)&~self.last_aim_report['verified_stop_hit']
        result[mismatched,7]=10
        self.last_aim_report['status']=result[:,7].astype(int)
        return result
    def _aim_device(self):
        return _AimMemo(self.gpu,self.aim_memo) if self.gpu else None
    def aim_source(self,field,distance,wavelength):
        """The surfaces, source and launch plane aim() uses for a condition."""
        angles=np.deg2rad(field_xy(field));infinite=np.isinf(distance)
        source=np.array([np.tan(angles[0]),np.tan(angles[1]),1.]) if infinite else np.array([-distance*np.tan(angles[0]),-distance*np.tan(angles[1]),-distance])
        if infinite:source/=np.linalg.norm(source)
        surfaces=self.surfaces(wavelength);launch=float(np.min(surfaces[:,24])-max(5.,2*max(s.aperture for s in self.p.surfaces)))
        return surfaces,source,bool(infinite),launch
    def prefetch_aims(self,requests):
        """Plan the first reachability maps and candidate solves of several
        aim() requests (xy, field, distance, wavelength) for multi-condition
        GPU launches, in groups of bounded memory: the first group now, each
        later one when aim() reaches it. aim() finds the results by their exact
        inputs, so each is the one it would compute itself; requests it would
        answer from an existing atlas, refinements and anything not prefetched
        are left to it."""
        self.aim_memo.clear();self.aim_pending={};self.aim_groups=[]
        if not self.gpu or not getattr(self.gpu,'multi_aiming',False):return
        stop=stop_index(self.p)
        if stop==0:return
        plans={}
        for xy,field,distance,wavelength in requests:
            key=(wavelength,*np.asarray(field_xy(field)).ravel(),distance)
            if key in self.aim_cache:continue
            surfaces,source,infinite,launch=self.aim_source(field,distance,wavelength)
            if not infinite and source[2]>=launch:continue
            plan=plans.setdefault(key,{'key':key,'surfaces':surfaces,'source':source,'infinite':infinite,'launch':launch,'targets':[]})
            plan['targets'].append(np.ascontiguousarray(xy,dtype=float))
        if not plans:return
        infinite=next(iter(plans.values()))['infinite'];group=[];size=0
        for plan in plans.values():
            if plan['infinite']!=infinite:continue
            # Two modes of about 3,300 mapped origins, and per target 16 seeds
            # plus the solve, each also held once more while concatenated.
            cost=2*(2*3300*5*8+sum(len(xy) for xy in plan['targets'])*(16*4+9)*8)
            if group and size+cost>_PREFETCH_BYTES:self.aim_groups.append(group);group=[];size=0
            group.append(plan);size+=cost
        self.aim_groups.append(group)
        for index,group in enumerate(self.aim_groups):
            for plan in group:self.aim_pending[plan['key']]=index
        self._prefetch_group(0,stop,infinite)
    def _prefetch_group(self,index,stop=None,infinite=None):
        plans=self.aim_groups[index];self.aim_groups[index]=[]
        for plan in plans:self.aim_pending.pop(plan['key'],None)
        # Earlier groups' unused results are dropped; aim() computes those itself.
        self.aim_memo.clear()
        if not plans or not self.gpu:return
        from .aiming import launch_origins,ReachabilityAtlas
        stop=stop_index(self.p) if stop is None else stop;infinite=plans[0]['infinite'] if infinite is None else infinite;sets={}
        for plan in plans:
            plan['set']=sets.setdefault(id(plan['surfaces']),len(sets))
            plan['launched']=launch_origins(plan['surfaces'],stop,plan['source'],infinite,plan['launch']);plan['origins']=plan['launched'][0]
        stacked=np.stack([next(plan['surfaces'] for plan in plans if plan['set']==index) for index in range(len(sets))])
        try:
            # Atlases map their origins on the GPU from 128 origins up, in both modes.
            mapped=[plan for plan in plans if len(plan['origins'])>=128]
            if mapped:
                conditions=[(plan,mode) for mode in (False,True) for plan in mapped]
                origins=np.concatenate([plan['origins'] for plan,_ in conditions])
                index=np.repeat(np.arange(len(conditions)),[len(plan['origins']) for plan,_ in conditions])
                result=self.gpu.seedmap_multi(stacked,origins,index,[plan['set'] for plan,_ in conditions],np.array([plan['source'] for plan,_ in conditions]),[int(mode) for _,mode in conditions],stop,infinite,self.cancel)
                begin=0
                for plan,mode in conditions:
                    end=begin+len(plan['origins'])
                    self.aim_memo[('seedmap',id(plan['surfaces']),int(stop),bool(infinite),bool(mode),plan['source'].tobytes(),end-begin)]=(plan['surfaces'],plan['origins'],result[begin:end])
                    begin=end
            # Each plan's atlas, which aim() adopts, and its candidate solves:
            # GPU solves for 32 targets up, the smaller ones on CPU workers
            # running beside the GPU batch, exactly as aim() would run them.
            solves=[];work=[]
            for plan in plans:
                atlas=ReachabilityAtlas(plan['surfaces'],stop,plan['source'],infinite,plan['launch'],self.cancel,self._aim_device(),plan['launched'])
                self.aim_memo[('atlas',plan['key'])]=atlas
                for xy in plan['targets']:
                    seeds=atlas.candidates(xy)
                    if len(xy)>=32:solves.append((plan,xy,seeds))
                    elif len(xy):work.append((plan,xy,seeds,_aim_workers().submit(_prefetched_cpu_aim,self.cancel,plan['surfaces'],xy,stop,plan['source'],infinite,plan['launch'],seeds)))
            if solves:
                index=np.repeat(np.arange(len(solves)),[len(xy) for _,xy,_ in solves])
                result=self.gpu.aim_candidates_multi(stacked,np.concatenate([xy for _,xy,_ in solves]),index,[plan['set'] for plan,_,_ in solves],np.array([plan['source'] for plan,_,_ in solves]),
                                                     np.array([plan['launch'] for plan,_,_ in solves]),stop,infinite,np.concatenate([seeds for _,_,seeds in solves]),self.cancel)
                begin=0
                for plan,xy,seeds in solves:
                    end=begin+len(xy)
                    self.aim_memo[('aim',id(plan['surfaces']),int(stop),bool(infinite),float(plan['launch']),plan['source'].tobytes(),len(xy))]=(plan['surfaces'],xy,seeds,result[begin:end])
                    begin=end
            for plan,xy,seeds,future in work:
                self.aim_memo[('cpu',id(plan['surfaces']),int(stop),bool(infinite),float(plan['launch']),plan['source'].tobytes(),len(xy))]=(plan['surfaces'],xy,seeds,future.result())
        except Exception:
            # aim() repeats any missing work itself and meets any failure,
            # device recovery or cancellation where it would have anyway.
            return
    def surfaces(self,wavelength=.5875618):
        if wavelength not in self.cache:
            # Surface frames do not depend on the wavelength: compute them once.
            if self.poses is None:
                from .geometry import frames
                self.poses=frames(self.p,self.positions)
            self.cache[wavelength]=_pack(self.p,wavelength,self.positions,self.poses)
        return self.cache[wavelength]
    def trace(self,origins,directions,wavelength=.5875618,image=True,ghost=(-1,-1),reverse=False,*,exit_only=False,endpoint=False):
        if self.cancel is not None and self.cancel.is_set():raise InterruptedError('Optical work cancelled')
        o,d=ray_arrays(origins,directions);pair=ghost_indices(self.p,ghost);plane=image_coordinate(self.p,image)
        if exit_only:
            if image is not False:raise ValueError('Exit transport requires image=False')
            # ABI 11 internal sentinel: cross internal barrel segments but do
            # not extend the ray beyond its final optical interface.
            plane=float('-inf')
        if not len(o):return np.empty((0,9))
        from .physical_models import weighting_enabled
        weighted=weighting_enabled(self.p)
        # The compiled CPU transport beats CUDA for the measured small/medium
        # bundles. CUDA transport is available explicitly; wave quadrature can
        # still use CUDA independently of the ray-weighting backend.
        if self.gpu and weighted and self.p.analysis.get('backend')=='cuda':
            try:
                r,self.last_jones,self.last_stokes=self.gpu.trace_weighted(self.p,self.surfaces(wavelength),o,d,plane,wavelength,reverse,[pair[1],pair[0]] if pair!=(-1,-1) else [],self.cancel,endpoint=endpoint)
                self.record_trace_backend('CUDA physical models');return r[:,:9]
            except RuntimeError as exc:self.device_failed(exc);self.backend='CPU physical fallback'
        elif self.gpu and not weighted and (len(o)>=CPU_TRACE_LIMIT or self.p.analysis.get('backend')=='cuda'):
            try:
                r=self.gpu._trace(self.surfaces(wavelength),o,d,plane,pair,reverse,np.empty(0,dtype=np.int32),self.p,self.cancel)
                self.record_trace_backend('CUDA');return r
            except RuntimeError as exc:self.device_failed(exc);self.backend='CPU fallback'
        from .physical_models import weighting_enabled,apply_events
        from .pupil_sampling import batch_slices
        from .barrel import packed_barrel
        weighted=weighting_enabled(self.p);rows=[];jones=[];stokes=[];surfaces=self.surfaces(wavelength)
        nodes=[pair[1],pair[0]] if pair!=(-1,-1) else []
        for tile in batch_slices(len(o),self.cancel,64):
            if weighted:
                r,events,counts=_core.trace_events(surfaces,o[tile],d[tile],plane,nodes,reverse,packed_barrel(self.p),True)
                r,j,s=apply_events(self.p,r,events,counts,wavelength,reverse,endpoint);jones.append(j);stokes.append(s);rows.append(r[:,:9])
            elif self.p.barrel.get('enabled'):rows.append(system_trace(self.p,surfaces,o[tile],d[tile],plane,pair,reverse)[0][:,:9])
            else:rows.append(_core.trace(surfaces,o[tile],d[tile],plane,*pair,reverse))
        if weighted:self.last_jones=np.concatenate(jones);self.last_stokes=np.concatenate(stokes)
        self.record_trace_backend(('CPU physical fallback' if weighted else 'CPU fallback') if self.fallback_reason else 'CPU physical models' if weighted else 'CPU')
        return np.concatenate(rows)

def system_trace(p:Project,s:NDArray[np.float64],o:ArrayLike,d:ArrayLike,plane:float,ghost:tuple[int,int]=(-1,-1),reverse:bool=False,path:list[int]|None=None,events:bool=False,wavelength:float=.5875618,endpoint:bool=False)->tuple[NDArray[np.float64],NDArray[np.float64],NDArray[np.int32]]:
    from .barrel import packed_barrel
    from .physical_models import weighting_enabled,apply_events
    nodes=path if path is not None else ([ghost[1],ghost[0]] if ghost!=(-1,-1) else [])
    result,event_data,counts=_core.trace_events(s,np.ascontiguousarray(o),np.ascontiguousarray(d),plane,nodes,reverse,packed_barrel(p),events or weighting_enabled(p))
    if weighting_enabled(p):result,_,_=apply_events(p,result,event_data,counts,wavelength,reverse,endpoint)
    return result,event_data,counts

def trace(p:Project,origins:ArrayLike,directions:ArrayLike,wavelength:float=.5875618,image:bool|float=True,ghost:tuple[int,int]=(-1,-1),reverse:bool=False)->NDArray[np.float64]:
    from .physical_models import thermal_project
    p=thermal_project(p)
    o,d=ray_arrays(origins,directions);pair=ghost_indices(p,ghost);plane=image_coordinate(p,image);s=packed(p,wavelength)
    if not len(o):return np.empty((0,9))
    from .physical_models import weighting_enabled
    if p.barrel.get('enabled') or weighting_enabled(p):return system_trace(p,s,o,d,plane,pair,reverse,wavelength=wavelength)[0][:,:9]
    return _core.trace(s,o,d,plane,*pair,reverse)

def trace_segments(p,origins,directions):
    from .physical_models import thermal_project
    p=thermal_project(p)
    o,d=ray_arrays(origins,directions)
    return _core.trace_segments(packed(p),o,d,p.image_plane())

def pupil(n=25,radius=1.):
    x,y=np.meshgrid(np.linspace(-radius,radius,n),np.linspace(-radius,radius,n));m=x*x+y*y<=radius*radius
    return np.column_stack([x[m],y[m]])

def pupil_quadrature(n=25,radius=1.):
    """Area-weighted samples of the pupil disk for spot statistics.

    Gauss-Legendre nodes in r^2 with evenly spaced azimuths integrate polynomial
    aberrations over the whole disk, edge included; the square lattice used for
    drawing leaves the rim under-weighted and reads RMS a few percent low.
    Returns stop coordinates and their area weights (summing to the disk area)."""
    rings=max(4,(int(n)+2)//3);spokes=4*rings
    nodes,weights=np.polynomial.legendre.leggauss(rings)
    u=(nodes+1)*.5*radius*radius;r=np.sqrt(u)
    # Alternate rings are offset by half a spoke, so samples do not line up radially.
    theta=2*np.pi*(np.arange(spokes)[None,:]+.5*(np.arange(rings)[:,None]%2))/spokes
    xy=np.column_stack([(r[:,None]*np.cos(theta)).ravel(),(r[:,None]*np.sin(theta)).ravel()])
    area=np.repeat(weights*.5*np.pi*radius*radius/spokes,spokes)
    return xy,area

# Gauss-Kronrod 7-15 nodes and weights on [-1,1] (QUADPACK qk15); the 7-point Gauss weights sit on alternate nodes.
_GK_X=np.array([-0.991455371120812639,-0.949107912342758525,-0.864864423359769073,-0.741531185599394440,-0.586087235467691130,-0.405845151377397167,-0.207784955007898468,0.,
                0.207784955007898468,0.405845151377397167,0.586087235467691130,0.741531185599394440,0.864864423359769073,0.949107912342758525,0.991455371120812639])
_GK_K=np.array([0.022935322010529225,0.063092092629978553,0.104790010322250184,0.140653259715525919,0.169004726639267903,0.190350578064785410,0.204432940075298892,0.209482141084727828,
                0.204432940075298892,0.190350578064785410,0.169004726639267903,0.140653259715525919,0.104790010322250184,0.063092092629978553,0.022935322010529225])
_GK_G=np.array([0.,0.129484966168869693,0.,0.279705391489276668,0.,0.381830050505118945,0.,0.417959183673469388,
                0.,0.381830050505118945,0.,0.279705391489276668,0.,0.129484966168869693,0.])

def _spot_rms(rays,area):
    valid=rays[:,8]>0;w=area[valid]
    if not valid.any() or w.sum()<=0:return float('inf')
    xy=rays[valid,:2];center=np.average(xy,axis=0,weights=w)
    return float(np.sqrt(np.average(np.sum((xy-center)**2,axis=1),weights=w)))

def _transmitted_quadrature(trace,n,radius,samples=None,tolerance=1e-3):
    """Quadrature over the transmitted part of a vignetted pupil, with error control.

    Spokes radiate from an origin inside the transmitted region: the pupil centre when it
    transmits, otherwise the centroid of the already traced transmitted samples, so a small
    opening away from the centre is covered evenly. Along each spoke, out to the pupil rim, every
    change between transmitted and blocked is located by bisection, so a clipped rim, a blocked
    centre, rings and several openings are all represented as intervals. Each interval is
    integrated in t^2 (t the distance from the origin) with the Gauss-Kronrod 7-15 pair, and the
    spokes with the trapezoid rule; the Gauss and every-other-spoke estimates bound the radial and
    angular errors, and refinement continues until both agree within the tolerance.
    trace(xy) returns traced rays for stop coordinates. samples are already traced stop coordinates
    and their transmission. Returns the rays and area weights of the final nodes; the weights
    cover the transmitted area."""
    def passes(points):
        points=np.asarray(points,float).reshape(-1,2)
        # Only the sampled pupil disk counts, even where the stop itself is slightly larger.
        return (trace(points)[:,8]>0)&(np.hypot(points[:,0],points[:,1])<=radius*(1+1e-12))

    origin=np.zeros(2)
    if not passes(origin)[0]:
        # With the pupil centre blocked, openings may be small, off centre or split in several parts:
        # a dense grid over the disk is traced first, so every opening wider than about 0.03 of the
        # diameter is known and the mapping below must account for it.
        side=np.linspace(-radius,radius,64);gx,gy=np.meshgrid(side,side);inside=gx*gx+gy*gy<=radius*radius
        grid=np.column_stack([gx[inside],gy[inside]]);seen=passes(grid)
        samples=(grid,seen) if samples is None else (np.vstack([samples[0],grid]),np.concatenate([samples[1],seen]))
    if not passes(origin)[0] and samples is not None and np.any(samples[1]):
        known=samples[0][samples[1]];origin=known.mean(0)
        if not passes(origin)[0]:origin=known[np.argmin(np.hypot(*(known-origin).T))]
    origin_open=bool(passes(origin)[0])
    spokes=max(32,4*((int(n)+2)//3));scan=16;cache={}
    # A blocked pupil centre means openings away from the middle, often thin or split: start with
    # four times the spokes so their tips are crossed.
    if np.any(origin):spokes*=4
    base=spokes

    def reach(direction):
        # Distance from the origin to the pupil rim along each direction.
        b=direction@origin;c=origin@origin-radius*radius
        return -b+np.sqrt(np.maximum(b*b-c,0.))

    def refine_edges(direction,lo,hi,low_state):
        # Bisection in place, each edge to one part in 5,000 of its distance and at least 1e-5 of the
        # pupil radius, so tiny openings keep their relative accuracy; finished edges drop out.
        while True:
            active=np.flatnonzero(hi-lo>np.maximum(1e-5*radius,2e-4*hi))
            if not len(active):return
            mid=.5*(lo[active]+hi[active]);state=passes(origin+direction[active]*mid[:,None])
            same=state==low_state[active];lo[active]=np.where(same,mid,lo[active]);hi[active]=np.where(same,hi[active],mid)

    def directions(indices,count):
        theta=2*np.pi*np.asarray(indices)/count;return np.column_stack([np.cos(theta),np.sin(theta)])

    def intervals(indices,count,steps):
        direction=directions(indices,count);limit=reach(direction)
        grid=limit[:,None]*np.arange(steps+1)[None,:]/steps
        states=passes((origin+direction[:,None,:]*grid[:,1:,None]).reshape(-1,2)).reshape(len(indices),steps)
        states=np.column_stack([np.full(len(indices),origin_open),states])
        spoke,k=np.nonzero(states[:,1:]!=states[:,:-1])
        lo=grid[spoke,k].copy();hi=grid[spoke,k+1].copy();low_state=states[spoke,k]
        refine_edges(direction[spoke],lo,hi,low_state)
        edge=.5*(lo+hi);result={}
        for row,index in enumerate(indices):
            cuts=edge[spoke==row];open_=states[row,0];start=0.;spans=[]
            for cut in np.sort(cuts):
                if open_:spans.append((start,cut))
                else:start=cut
                open_=not open_
            if open_:spans.append((start,limit[row]))
            result[(index,count)]=(spans,limit[row])
        return result

    def lookup(j,count):
        # A spoke of a doubled count is an earlier spoke when its index is even.
        while (j,count) not in cache and j%2==0 and count>base:j//=2;count//=2
        return cache.get((j,count))

    def predicted(need,count):
        # A new spoke lies between two known ones; where both have the same openings its edges lie
        # between theirs, so a verified bracket around them replaces the full scan.
        found={};guesses=[]
        for j in need:
            left,right=lookup(j-1,count),lookup((j+1)%count,count)
            # Empty neighbours say nothing about a narrow opening between them: those spokes are scanned.
            if left is None or right is None or len(left[0])!=len(right[0]) or not left[0]:continue
            guesses.append((j,left,right))
        if not guesses:return found
        direction=directions([g[0] for g in guesses],count);limit=reach(direction)
        rows=[];lo=[];hi=[];low_state=[];plan=[]
        for row,(j,(left,left_limit),(right,right_limit)) in enumerate(guesses):
            steps=[]
            for (a0,b0),(a1,b1) in zip(left,right):
                starts=not(a0<=0. and a1<=0.);ends=not(b0>=left_limit and b1>=right_limit);steps.append((starts,ends))
                for flag,e0,e1,inside_high in ((starts,a0,a1,True),(ends,b0,b1,False)):
                    if not flag:continue
                    pad=abs(e1-e0)+.02*radius
                    rows.append(row);lo.append(max(0.,min(e0,e1)-pad));hi.append(min(limit[row],max(e0,e1)+pad));low_state.append(not inside_high)
            plan.append(steps)
        rows=np.array(rows,int);lo=np.array(lo);hi=np.array(hi);low_state=np.array(low_state,bool)
        good=np.ones(len(guesses),bool)
        if len(rows):
            ends=passes(np.vstack([origin+direction[rows]*lo[:,None],origin+direction[rows]*hi[:,None]]))
            # Each bracket must start on the expected side and end on the other.
            bad=(ends[:len(rows)]!=low_state)|(ends[len(rows):]==low_state)|(hi<=lo)
            good[np.unique(rows[bad])]=False
            keep=good[rows];rows,lo,hi,low_state=rows[keep],lo[keep],hi[keep],low_state[keep]
            refine_edges(direction[rows],lo,hi,low_state)
        edges=.5*(lo+hi)
        for row,(j,left,right) in enumerate(guesses):
            if not good[row]:continue
            cuts=np.sort(edges[rows==row]);spans=[];index=0
            for starts,ends in plan[row]:
                if starts:a=cuts[index];index+=1
                else:a=0.
                if ends:b=cuts[index];index+=1
                else:b=limit[row]
                spans.append((a,b))
            found[(j,count)]=(spans,limit[row])
        return found

    def spans_for(count):
        need=[j for j in range(count) if lookup(j,count) is None]
        if need and count>base:
            cache.update(predicted(need,count));need=[j for j in need if lookup(j,count) is None]
        if need:cache.update(intervals(need,count,scan))
        return [lookup(j,count)[0] for j in range(count)]

    def nodes(spans,count,split):
        dtheta=2*np.pi/count;xy=[];area_k=[];area_g=[];spoke=[]
        for j,ranges in enumerate(spans):
            c,s=np.cos(dtheta*j),np.sin(dtheta*j)
            for a,b in ranges:
                bounds=np.linspace(a*a,b*b,split+1)
                for u0,u1 in zip(bounds[:-1],bounds[1:]):
                    u=u0+(_GK_X+1)*.5*(u1-u0);t=np.sqrt(u)
                    xy.append(np.column_stack([origin[0]+t*c,origin[1]+t*s]));area_k.append(.25*_GK_K*(u1-u0)*dtheta);area_g.append(.25*_GK_G*(u1-u0)*dtheta);spoke.append(np.full(15,j))
        if not xy:return np.zeros((0,2)),np.zeros(0),np.zeros(0),np.zeros(0,int)
        return np.vstack(xy),np.concatenate(area_k),np.concatenate(area_g),np.concatenate(spoke)

    def disagreement(spans,count):
        # Already traced samples must agree with the spans. A sample is compared with the openings
        # interpolated between the spokes on either side of it; the margin covers only how far those
        # edges move between the two spokes, so a narrow gap near an edge still counts. Where the two
        # spokes cross different numbers of openings (the tips of a split opening, for instance), a
        # passing sample must at least lie near an opening of one of them. Returns None when all
        # agree, 'missing' for transmitted light outside the spans (spokes are too far apart) or
        # 'extra' for blocked rays inside them (a radial feature between scan points).
        if samples is None:return None
        xy,state=samples;offset=xy-origin;t=np.hypot(offset[:,0],offset[:,1])
        position=np.mod(np.arctan2(offset[:,1],offset[:,0]),2*np.pi)/(2*np.pi/count)
        floor=2e-3*radius;loose=.005*radius;limits=[lookup(k,count)[1] for k in range(count)]
        for index in range(len(xy)):
            j0=int(np.floor(position[index]))%count;j1=(j0+1)%count;f=position[index]-np.floor(position[index])
            left,right=spans[j0],spans[j1];value=t[index]
            if len(left)!=len(right):
                near=any(a-loose<value<b+loose for a,b in (*left,*right))
                # Light between spokes of different structure: the spokes are too far apart.
                inside=any(a+loose<value<(b if b>=limits[j0] else b-loose) for a,b in left) and any(a+loose<value<(b if b>=limits[j1] else b-loose) for a,b in right)
                if state[index] and not near:return 'missing'
                if inside and not state[index]:return 'extra'
                continue
            covered=False;clear=True
            for (a0,b0),(a1,b1) in zip(left,right):
                a=a0+(a1-a0)*f;b=b0+(b1-b0)*f;margin_a=floor+abs(a1-a0);margin_b=floor+abs(b1-b0)
                # The rim is a true boundary, not an estimated edge: no margin on that side.
                upper=b if (b0>=limits[j0] and b1>=limits[j1]) else b-margin_b
                if a+margin_a<value<upper:covered=True
                if not (value<a-margin_a or value>b+margin_b):clear=False
            if covered and not state[index]:return 'extra'
            # Light outside openings both neighbours agree on lies between radial scan points.
            if clear and state[index]:return 'missing-radial'
        return None

    def discover(spans):
        nonlocal scan,spokes
        for _ in range(8):
            # An opening or obstruction narrower than the scan: scan finer, then add spokes, until the
            # rays already traced agree with the region found. An empty result is searched the same way,
            # up to a bounded effort, before the pupil is taken as fully blocked.
            empty=not any(spans);problem=disagreement(spans,spokes)
            if problem is None and not empty:break
            if empty and problem is None:
                # Nothing found and nothing contradicts it: a bounded search for a small opening.
                if scan<128:scan=128;cache.clear()
                elif spokes<4*base:spokes*=2
                else:break
            elif problem=='missing' and spokes<1024:spokes*=2
            elif problem=='missing-radial' and scan<64:scan*=4;cache.clear()
            elif scan<512:scan*=4;cache.clear()
            elif spokes<1024:spokes*=2
            else:break
            spans=spans_for(spokes)
        # A finer radial check on a few spokes catches features, such as thin rings, that fall between
        # scan points on every spoke alike; a contradiction rescans everything four times finer.
        for _ in range(2):
            if not any(spans) or scan>=256:break
            check=list(range(0,spokes,max(1,spokes//6)))[:6];direction=directions(check,spokes);limit=reach(direction)
            fraction=(np.arange(6*scan)+.5)/(6*scan);radii=limit[:,None]*fraction[None,:]
            state=passes((origin+direction[:,None,:]*radii[:,:,None]).reshape(-1,2)).reshape(len(check),-1)
            floor=2e-3*radius;mismatch=False
            for row,j in enumerate(check):
                for t_,ok in zip(radii[row],state[row]):
                    covered=any(a+floor<t_<(b if b>=limit[row] else b-floor) for a,b in spans[j]);clear=all(t_<a-floor or t_>b+floor for a,b in spans[j])
                    if covered and not ok or clear and ok:mismatch=True;break
                if mismatch:break
            if not mismatch:break
            scan*=4;cache.clear();spans=spans_for(spokes)
        # Where neighbouring spokes cross a different number of openings, a narrow opening or
        # obstruction may lie between scan points: those spokes and their neighbours are scanned finer.
        for _ in range(2):
            counts=np.array([len(ranges) for ranges in spans])
            odd=np.flatnonzero((counts!=np.roll(counts,1))|(counts!=np.roll(counts,-1)))
            if not len(odd):break
            redo=sorted({int(k)%spokes for j in odd for k in (j-1,j,j+1)})
            fine=intervals(redo,spokes,4*scan)
            if all(fine[(j,spokes)][0]==lookup(j,spokes)[0] for j in redo):break
            cache.update(fine);spans=[lookup(j,spokes)[0] for j in range(spokes)]
        return spans

    spans=discover(spans_for(spokes))
    if not origin_open and any(spans):
        # Seen from a blocked origin, a small opening may show only a sliver: map it again from inside,
        # from the area-weighted centre of what was found.
        dtheta=2*np.pi/spokes;points=[];weights=[]
        for j,ranges in enumerate(spans):
            direction=np.array([np.cos(dtheta*j),np.sin(dtheta*j)])
            for a_,b_ in ranges:points.append(origin+direction*.5*(a_+b_));weights.append(b_*b_-a_*a_)
        candidate=np.average(points,axis=0,weights=weights)
        if not passes(candidate)[0]:candidate=points[int(np.argmax(weights))]
        if passes(candidate)[0]:
            origin=np.asarray(candidate,float);origin_open=True;cache.clear()
            spans=discover(spans_for(spokes))
    split=1
    for _ in range(16):
        xy,area_k,area_g,spoke=nodes(spans,spokes,split)
        if not len(xy):return np.zeros((0,9)),np.zeros(0)
        rays=trace(xy);rms_k=_spot_rms(rays,area_k)
        if not np.isfinite(rms_k):return rays,area_k
        rms_g=_spot_rms(rays,area_g)
        half=spoke%2==0;rms_h=_spot_rms(rays[half],2*area_k[half])
        transmitted=rays[:,8]>0;area_full=area_k[transmitted].sum();area_half=2*area_k[transmitted&half].sum()
        covered=len(np.unique(spoke[transmitted]))
        # The Gauss and half-spoke estimates are much coarser than the result: their differences
        # overstate its error radially by over ten times; in angle the check stays strict, and the
        # region must be crossed by enough spokes for the comparison to mean anything.
        area_gauss=area_g[transmitted].sum()
        radial=abs(rms_k-rms_g)<=10*tolerance*rms_k and abs(area_full-area_gauss)<=10*tolerance*area_full
        # Nodes lie inside the spans; a blocked node away from a span's ends contradicts them.
        position=np.arange(len(xy))%15;interior=(position>0)&(position<14)
        if np.any(interior&~transmitted) and scan<512:
            scan*=4;cache.clear();spans=spans_for(spokes);continue
        angular=abs(rms_k-rms_h)<=tolerance*rms_k and abs(area_full-area_half)<=tolerance*area_full and covered>=16
        if radial and angular:break
        if not angular and spokes<2048:spokes*=2;spans=spans_for(spokes)
        if not radial and split<8:split*=2
        if (angular or spokes>=2048) and (radial or split>=8):break
    return rays,area_k

def _weighted_spot(rays,area,field,total=None):
    """Centroid, RMS radius, best-focus shifts and transmitted area fraction of a weighted ray set.
    total is the full pupil area when the samples cover only its transmitted part."""
    valid=rays[:,8]>0;good=rays[valid];w=area[valid];total=float(area.sum()) if total is None else float(total)
    throughput=float(w.sum()/total) if total>0 else 0.
    if not len(good) or w.sum()<=0:return [float('nan')]*2,float('inf'),float('nan'),[float('nan')]*2,throughput
    center=np.average(good[:,:2],axis=0,weights=w);a=good[:,:2]-center
    rms=float(np.sqrt(np.average(np.sum(a*a,axis=1),weights=w)))
    v=good[:,3:5]/good[:,5,None];b=v-np.average(v,axis=0,weights=w);den=float(np.sum(w[:,None]*b*b))
    focus_shift=float(-np.sum(w[:,None]*a*b)/den) if den>0 else 0.
    fx,fy=field_xy(field)
    radial=meridional_axis((fx,fy)) if fx or fy else np.array([1.,0.]);axes=np.column_stack([radial,[-radial[1],radial[0]]]);aa=a@axes;bb=b@axes
    directional=[float(-np.sum(w*aa[:,i]*bb[:,i])/np.sum(w*bb[:,i]**2)) if np.sum(w*bb[:,i]**2)>1e-20 else float('nan') for i in (0,1)]
    return center,rms,focus_shift,directional,throughput

def meridional_axis(field):
    """Unit vector of the field's meridional plane in the image. The launch
    direction is (tan fx, tan fy, 1), so oblique fields use the tangents,
    not the angle pair; the axial field uses Y."""
    t=np.tan(np.deg2rad(np.asarray(field_xy(field),float)));norm=np.linalg.norm(t)
    return t/norm if norm>0 else np.array([0.,1.])

def field_xy(field):
    if isinstance(field,dict):return float(field.get('x',0)),float(field.get('y',0))
    if np.isscalar(field):return float(field),0.
    return tuple(map(float,field))

def field_specs(p):
    return p.analysis.get('fields') or [{'x':f,'y':0.,'weight':1.} for f in p.fields]

def stop_index(p):
    if p.stop_uid:return next(i for i,s in enumerate(p.surfaces) if s.uid==p.stop_uid)
    return next((i for i,s in enumerate(p.surfaces) if s.kind=='stop'),0)

def launch_bundle(p,field,distance,n=25,wavelength=.5875618,prepared=None,xy=None):
    if distance<=0 or np.isnan(distance):raise ValueError('Subject distance must be positive or infinity')
    prepared=prepared or PreparedOptics(p,distance=distance);physical=prepared.p
    if xy is None:xy=pupil(n,physical.surfaces[stop_index(physical)].aperture*.995)
    aimed=prepared.aim(xy,field,distance,wavelength)
    failed=aimed[:,7]!=0
    if failed.any():
        raise _launch_failure(p,field,distance,wavelength,prepared,xy,failed)
    return xy,aimed[:,:3].copy(),aimed[:,3:6].copy(),aimed[:,6].copy()


def _launch_failure(p,field,distance,wavelength,prepared,xy,failed):
    from .scientific_status import ScientificConditionError
    report=prepared.last_aim_report
    diagnostics={'field_deg':list(field_xy(field)),'wavelength_um':wavelength,'distance_mm':distance,'zoom':p.zoom,'stop_surface':stop_index(p)+1,'stop_uid':p.surfaces[stop_index(p)].uid,'stop_targets_mm':xy[failed],
        'branch_status':report['status'][failed],'physical_status':report['physical_status'][failed],'physical_stop_residual_mm':report['physical_stop_residual_mm'][failed],
        'required_stop_residual_mm':1e-8,'precision':'FP64','qualified':False,'coverage_complete':report['coverage_complete'],'uniqueness_certified':report['uniqueness_certified'],
        'recovery_refinements':max((atlas.refinements for atlas in prepared.aim_cache.values()),default=0),'maximum_refinements':2,'maximum_refinement_seeds':8192}
    return ScientificConditionError(f'Stop aiming failed for {failed.sum()} of {len(xy)} rays (not vignetting); field {field_xy(field)}, wavelength {wavelength:g} µm, stop {stop_index(p)+1}. Branch and residual evidence is available in the failed-condition diagnostics.',diagnostics)

def bundle(p,field=0.,wavelength=.5875618,n=25,*,distance=np.inf):
    xy,o,d,phase=launch_bundle(p,field,distance,n,wavelength)
    return xy,trace(p,o,d,wavelength),phase

def reference_wavelength(p):
    return float(p.analysis.get('reference_wavelength',.5875618))

def focal_lengths(p,prepared=None):
    # Paraxial quantities belong to the analysis reference wavelength.
    wave=reference_wavelength(p)
    prepared=prepared or PreparedOptics(p,device=False);surface=prepared.surfaces(wave);step=1e-4
    origin=surface[0,22:25].copy();origin[2]=float(np.min(surface[:,24])-max(5.,2*max(s.aperture for s in p.surfaces)))
    origins=np.tile(origin,(4,1));origins[0,0]+=step;origins[1,0]-=step;origins[2,1]+=step;origins[3,1]-=step
    rays=prepared.trace(origins,np.tile([0.,0.,1.],(4,1)),wave,image=False)
    values=[]
    for axis,(plus,minus) in enumerate(((0,1),(2,3))):
        slope=(rays[plus,3+axis]/rays[plus,5]-rays[minus,3+axis]/rays[minus,5])/(2*step)
        values.append(float(-1/slope) if rays[plus,8] and rays[minus,8] and abs(slope)>1e-14 else float('inf'))
    return tuple(values)

def image_scale(efl,distance):
    return efl if np.isinf(distance) or abs(distance-efl)<=1e-9 else efl*distance/(distance-efl)


def _mapping_fields(h=1e-4):
    return ([0,0],[np.rad2deg(h),0],[-np.rad2deg(h),0],[0,np.rad2deg(h)],[0,-np.rad2deg(h)])

def image_mapping(prepared,distance,wavelength):
    """Measured local chief-ray map, including decenter and cross-axis coupling."""
    h=1e-4;aims=[]
    for field in _mapping_fields(h):
        aimed=prepared.aim(np.zeros((1,2)),field,distance,wavelength)
        if aimed[0,7]:return None
        aims.append(aimed[0])
    # Rays are independent, so one trace of the five chief rays matches five traces.
    aims=np.array(aims);rays=prepared.trace(aims[:,:3],aims[:,3:6],wavelength)
    if not rays[:,8].all():return None
    points=list(rays[:,:2])
    return {'center_mm':points[0],'angular_mapping_mm_per_tan_angle':np.column_stack([(points[1]-points[2])/(2*np.tan(h)),(points[3]-points[4])/(2*np.tan(h))])}

def autofocus(p,distance=None):
    q=p.clone(); z0=q.positions()[0]-1
    o=np.array([[.001,0,z0],[0,.001,z0]])
    d=np.tile([0.,0.,1.],(2,1)) if distance is None else o-np.array([0,0,-distance])
    r=trace(q,o,d,reference_wavelength(q),image=False); estimates=[]
    for axis in (0,1):
        if r[axis,8] and abs(r[axis,3+axis])>1e-12:
            estimates.append(-r[axis,axis]/r[axis,3+axis]*r[axis,5])
    if not estimates or np.mean(estimates)<=0: raise ValueError('No real paraxial image behind this lens')
    # The image plane is the sensor gap plus the focus offset; the gap is solved
    # so the effective plane lands on the focus.
    gap=float(np.mean(estimates))+q.positions()[-1]-sum(s.thickness for s in q.surfaces[:-1])
    if gap-q.sensor_offset>0:q.sensor_distance=gap-q.sensor_offset
    else:q.sensor_distance=gap;q.sensor_offset=0.  # an offset larger than the gap is folded into it
    return q

def _chief_probe(radius,field):
    """The stop center and four neighbours along the field direction
    (tangential; Y on axis) and across it (sagittal)."""
    radial=meridional_axis(field);sagittal=np.array([radial[1],-radial[0]])
    h=radius*1e-3
    return np.array([[0.,0.],radial*h,-radial*h,sagittal*h,-sagittal*h])

def _chief_quantities(prepared,field,distance,wavelength,radius):
    """Chief-ray image point, and the parabasal tangential and sagittal
    focus shifts along z from the observation plane (NaN when unresolved)."""
    probe=_chief_probe(radius,field);aimed=prepared.aim(probe,field,distance,wavelength)
    if aimed[0,7]:return None,None
    rays=prepared.trace(aimed[:,:3],aimed[:,3:6],wavelength)
    if not rays[0,8]:return None,None
    chief=rays[0,:2].copy();focus=[]
    radial=meridional_axis(field);axes=(radial,np.array([radial[1],-radial[0]]))
    for (plus,minus),axis in zip(((1,2),(3,4)),axes):
        if aimed[plus,7] or aimed[minus,7] or not (rays[plus,8] and rays[minus,8]):focus.append(float('nan'));continue
        height=(rays[plus,:2]-rays[minus,:2])@axis;slope=(rays[plus,3:5]/rays[plus,5]-rays[minus,3:5]/rays[minus,5])@axis
        focus.append(float(-height/slope) if abs(slope)>1e-15 else float('nan'))
    return chief,focus

def analyze(p,n=25,cancel=None,*,distance=None,context=None,mappings=True,refine=True):
    """mappings=False skips the chief-ray image mappings and chief-ray
    probes; distortion and parabasal focus are then NaN. refine=False keeps
    vignetted conditions at the base quadrature density, as optimizer searches
    do so every evaluation path measures alike."""
    from .validation import validate_analysis_settings
    from .pupil_launch import scientific_launch
    validate_analysis_settings({'grid':n})
    distance=(np.inf if p.analysis.get('conjugate')=='infinity' else p.preview['distance']) if distance is None else float(distance)
    source=p;refiner=[]
    prepared=PreparedOptics(p,distance=distance) if context is None else context.prepared(p,distance)
    prepared.cancel=cancel
    analysis,wavelengths=p.analysis,p.wavelengths
    p=prepared.p.clone() if context is not None else prepared.p
    if context is not None:p.analysis=dict(analysis);p.wavelengths=list(wavelengths)
    if prepared.gpu is not None:
        # Every condition's first aiming in shared launches; aim() then finds
        # those results by their exact inputs and repeats only what is missing.
        radius=prepared.p.surfaces[stop_index(prepared.p)].aperture*.995;requests=[]
        if mappings:
            for w in p.wavelengths:requests+=[(np.zeros((1,2)),f,distance,w) for f in _mapping_fields()]
            for f in field_specs(p):
                for w in p.wavelengths:requests.append((_chief_probe(radius,f),f,distance,w))
        for f in field_specs(p):
            for w in p.wavelengths:
                if context is None or (context.identities[id(prepared)],tuple(field_xy(f)),int(n),float(w)) not in context.pupil_launches:requests.append((pupil(n,radius),f,distance,w))
                requests.append((pupil_quadrature(n,radius)[0],f,distance,w))
        prepared.prefetch_aims(requests)
    efl=focal_lengths(p,prepared);rows=[];plots=[];pupils=[]
    skipped=not mappings;mappings={w:None if skipped else image_mapping(prepared,distance,w) for w in p.wavelengths}
    probe_radius=prepared.p.surfaces[stop_index(prepared.p)].aperture*.995
    statistics_xy,statistics_area=pupil_quadrature(n,probe_radius);statistics=[]
    angles=np.linspace(0,2*np.pi,64,endpoint=False);rim_xy=probe_radius*np.column_stack([np.cos(angles),np.sin(angles)])
    if context is not None and context.batch_conditions:
        conditions=[(f,w) for f in field_specs(p) for w in p.wavelengths]
        launches=[context.pupil_launch(p,f,distance,n,w,prepared) for f,w in conditions]
        bundles=[(launch.traced_origins,launch.traced_directions,w) for launch,(_,w) in zip(launches,conditions)]
        context.trace_many(prepared,bundles)
    for f in field_specs(p):
        fx,fy=field_xy(f)
        for wi,w in enumerate(p.wavelengths):
            launch=scientific_launch(p,f,distance,n,w,prepared) if context is None else context.pupil_launch(p,f,distance,n,w,prepared)
            xy,o,d=launch.targets,launch.origins,launch.directions
            if cancel and cancel.is_set(): raise InterruptedError('Analysis cancelled')
            r=launch.trace(prepared,w,context=context);valid=r[:,8]>0
            failed=~valid&launch.active
            if failed.any():
                diagnostic=system_trace(p,prepared.surfaces(w),o[failed],d[failed],p.image_plane(),wavelength=w)[0]
                if np.any(np.isin(diagnostic[:,9],[3,4,5,6,8,9,10])):raise ValueError('Numerical tracing failure; inspect detailed ray diagnostics (not vignetting)')
            # Statistics come from area-weighted quadrature samples; the lattice above is what spot diagrams draw.
            stat_launch=scientific_launch(p,f,distance,n,w,prepared,xy=statistics_xy)
            so,sd=stat_launch.origins,stat_launch.directions;sr=stat_launch.trace(prepared,w)
            failed=~(sr[:,8]>0)&stat_launch.active
            if failed.any():
                diagnostic=system_trace(p,prepared.surfaces(w),so[failed],sd[failed],p.image_plane(),wavelength=w)[0]
                if np.any(np.isin(diagnostic[:,9],[3,4,5,6,8,9,10])):raise ValueError('Numerical tracing failure; inspect detailed ray diagnostics (not vignetting)')
            area=statistics_area
            clipped=not (sr[:,8]>0).all() or not valid.all()
            if refine and not clipped:
                # The outermost quadrature ring lies just inside the rim, so a thin clipped band at the
                # edge would go unseen: a ring of rays at the rim itself decides.
                rim_launch=scientific_launch(p,f,distance,n,w,prepared,xy=rim_xy)
                clipped=not (rim_launch.trace(prepared,w)[:,8]>0).all()
            if clipped and refine:
                # Vignetting cuts sharp edges across the pupil: the transmitted region is integrated
                # interval by interval along each azimuth, with its own error control.
                # Many small batches: on the CPU each costs about a millisecond, on a GPU a launch each.
                if not refiner:refiner.append(prepared if prepared.gpu is None else PreparedOptics(source,distance=distance,device=False))
                local=refiner[0];local.cancel=cancel
                def trace_points(points):
                    if cancel and cancel.is_set():raise InterruptedError('Analysis cancelled')
                    point_launch=scientific_launch(p,f,distance,n,w,local,xy=np.ascontiguousarray(points))
                    to,td=point_launch.origins,point_launch.directions;rays=point_launch.trace(local,w)
                    # A ray that fails numerically must not be read as clipped while the region is mapped.
                    failed=~(rays[:,8]>0)&point_launch.active
                    if failed.any():
                        diagnostic=system_trace(p,local.surfaces(w),to[failed],td[failed],p.image_plane(),wavelength=w)[0]
                        if np.any(np.isin(diagnostic[:,9],[3,4,5,6,8,9,10])):raise ValueError('Numerical tracing failure; inspect detailed ray diagnostics (not vignetting)')
                    return rays
                known=(np.vstack([xy,statistics_xy]),np.concatenate([valid,sr[:,8]>0]))
                sr,area=_transmitted_quadrature(trace_points,n,probe_radius,known)
                if local is not prepared:prepared.record_trace_backend('CPU')
            center,rms,focus_shift,directional,throughput=_weighted_spot(sr,area,(fx,fy),np.pi*probe_radius**2)
            statistics.append((sr[sr[:,8]>0,:2],area[sr[:,8]>0]))
            # Distortion and parabasal focus come from the stop-center chief ray
            # and four near neighbours, against this wavelength's linear image
            # mapping at the observation plane.
            mapping=mappings[w];chief=parabasal=None
            if mapping is not None:chief,parabasal=_chief_quantities(prepared,f,distance,w,probe_radius)
            linear=mapping['center_mm']+mapping['angular_mapping_mm_per_tan_angle']@np.tan(np.deg2rad([fx,fy])) if mapping is not None else np.full(2,np.nan)
            ideal=linear-mapping['center_mm'] if mapping is not None else np.full(2,np.nan);error=(chief if chief is not None else np.full(2,np.nan))-linear
            axial=bool(np.linalg.norm(ideal)<=1e-9)
            distortion=0. if axial and chief is not None else float(((chief-mapping['center_mm'])@ideal/(ideal@ideal)-1)*100) if chief is not None else float('nan')
            vector=0. if axial and chief is not None else float(np.linalg.norm(error)/np.linalg.norm(ideal)*100) if chief is not None else float('nan')
            rows.append({'field_deg':fx,'field_y_deg':fy,'field_weight':float(f.get('weight',1.)),'wavelength_weight':float((p.analysis.get('wavelength_weights') or [1.]*len(p.wavelengths))[wi]),'wavelength_um':w,'rms_mm':rms,'centroid_x_mm':float(center[0]),'centroid_y_mm':float(center[1]),'distortion_percent':distortion,'throughput_fraction':throughput,'best_focus_shift_mm':focus_shift,'tangential_focus_shift_mm':directional[0],'sagittal_focus_shift_mm':directional[1],
                         'certified_absent_lattice_rays':int((~launch.active).sum()),'certified_absent_statistics_rays':int((~stat_launch.active).sum()),'absence_certificates':{'lattice':launch.certificates,'statistics':stat_launch.certificates}})
            plots.append(r[valid,:2])
            rows[-1].update(distortion_x_mm=float(error[0]),distortion_y_mm=float(error[1]),distortion_vector_percent=vector,
                            chief_x_mm=float(chief[0]) if chief is not None else float('nan'),chief_y_mm=float(chief[1]) if chief is not None else float('nan'),
                            parabasal_tangential_focus_mm=parabasal[0] if parabasal is not None else float('nan'),parabasal_sagittal_focus_mm=parabasal[1] if parabasal is not None else float('nan'))
            pupils.append({'xy':xy,'valid':valid})
    polychromatic=[]
    for start in range(0,len(plots),len(p.wavelengths)):
        pieces=plots[start:start+len(p.wavelengths)];samples=[np.full(len(points),rows[start+i]['wavelength_weight']) for i,points in enumerate(pieces)]
        points=np.concatenate(pieces);weights=np.concatenate(samples)
        # Centroid and RMS use the area-weighted samples, each wavelength scaled by its spectral weight.
        stat_points=np.concatenate([statistics[start+i][0] for i in range(len(pieces))])
        stat_weights=np.concatenate([statistics[start+i][1]*rows[start+i]['wavelength_weight'] for i in range(len(pieces))])
        if len(stat_points) and stat_weights.sum()>0:
            center=np.average(stat_points,axis=0,weights=stat_weights);rms=np.sqrt(np.average(np.sum((stat_points-center)**2,axis=1),weights=stat_weights))
            polychromatic.append({'field_x_deg':rows[start]['field_deg'],'field_y_deg':rows[start]['field_y_deg'],'points_mm':points,'weights':weights,'centroid_mm':center,'rms_mm':float(rms),'normalization':'points are the drawn lattice with spectral weights; centroid and RMS use area-weighted pupil quadrature with spectral weights; common absolute image coordinates'})
    return {'image_mapping_per_wavelength':mappings,'efl_x_mm':efl[0],'efl_y_mm':efl[1],'rows':rows,'spots':plots,'polychromatic_spots':polychromatic,'pupils':pupils,'pupil_info':pupil_info(p,prepared),'distance_mm':distance,'conjugate':'infinity' if np.isinf(distance) else 'finite','backend':prepared.backend,'fallback_reason':prepared.fallback_reason,'sampling':{'grid':n,'domain':'physical stop disk','radius_fraction':.995,'statistics':f'Gauss-Legendre pupil quadrature, {max(4,(int(n)+2)//3)} rings x {4*max(4,(int(n)+2)//3)} azimuths, area weighted; vignetted conditions use four times the density'},'pupil_note':'Stop-targeted equal-area disk samples. Throughput measures geometrical ray survival and is uncalibrated for relative illumination; aiming failure aborts analysis. Pupil positions/magnifications are paraxial.'}

def pupil_info(p,prepared=None):
    stops=[stop_index(p)] if p.stop_uid else [i for i,s in enumerate(p.surfaces) if s.kind=='stop']
    if not stops:return {'explicit_stop':False,'note':'No explicit aperture stop; individual clear apertures clip rays. F-number is not inferred from a clear aperture.'}
    if len(stops)>1:return {'explicit_stop':True,'note':'Multiple stops: effective pupil identification requires field-dependent analysis.'}
    distance=np.inf if p.analysis.get('conjugate')=='infinity' else p.preview['distance']
    prepared=prepared or PreparedOptics(p,distance=distance,device=False);p=prepared.p
    index=stops[0];packed=prepared.surfaces(reference_wavelength(p));center=packed[index,22:25]
    result={'explicit_stop':True,'stop_surface':index+1,'stop_radius_mm':p.surfaces[index].aperture}
    from .geometry import frames
    poses=frames(p,prepared.positions)
    if any(not np.allclose(r[:,2],[0.,0.,1.],rtol=0,atol=1e-10) or not np.allclose(o[:2],center[:2],rtol=0,atol=1e-10) for r,o in poses):
        note='Scalar paraxial pupil and f-number metrics require a coaxial system; use field-dependent analysis for tilted or relatively decentered surfaces.'
        return {**result,'qualified':False,'note':note,'entrance':[{'valid':False,'note':note} for _ in (0,1)],'exit':[{'valid':False,'note':note} for _ in (0,1)],'f_number_xy':[None,None]}
    for name,indices,reverse,direction in [('entrance',list(range(index+1)),True,-1),('exit',list(range(index,len(p.surfaces))),False,1)]:
        surfaces=prepared.surfaces(reference_wavelength(p))[indices];values=[]
        for axis in (0,1):
            origins=np.tile(center,(2,1));origins[1,axis]+=.001;directions=np.array([[0.,0.,direction],[0.,0.,direction]]);directions[0,axis]=.001
            r=_core.trace(surfaces,origins,directions,float('nan'),-1,-1,reverse)
            if not (r[:,8]>0).all():values.append({'valid':False});continue
            r[:,axis]-=center[axis]
            slope=r[0,3+axis]/r[0,5]
            if abs(slope)<1e-12:values.append({'valid':False,'note':'Pupil at infinity'});continue
            plane=r[0,2]-r[0,axis]/slope;mag=(r[1,axis]+(plane-r[1,2])*r[1,3+axis]/r[1,5])/.001
            values.append({'valid':True,'z_mm':float(plane),'magnification':float(mag),'radius_mm':abs(float(mag))*p.surfaces[index].aperture})
        result[name]=values
    f=focal_lengths(p,prepared);result['f_number_xy']=[abs(f[i])/(2*x['radius_mm']) if x.get('valid') and x['radius_mm']>0 else None for i,x in enumerate(result['entrance'])];result['qualified']=all(v is not None and np.isfinite(v) for v in result['f_number_xy']);return result

def set_f_number(p,value):
    if not np.isfinite(value) or value<=0:raise ValueError('F-number must be positive')
    q=p.clone();info=pupil_info(q)
    if 'f_number_xy' not in info or info['f_number_xy'][0] is None:raise ValueError('Define one explicit aperture stop with a finite entrance pupil first')
    q.surfaces[info['stop_surface']-1].aperture*=info['f_number_xy'][0]/value;q.validate();return q

def diffraction(xy,opd,x,y,wavelength_um,focal_mm,amplitude=None,cancel=None):
    """Direct scalar Fraunhofer pupil quadrature. Not a general high-NA propagator."""
    xy=np.asarray(xy);opd=np.asarray(opd);amp=np.ones(len(xy)) if amplitude is None else amplitude
    k=2*np.pi/(wavelength_um*.001);xx,yy=np.meshgrid(x,y); points=np.column_stack([xx.ravel(),yy.ravel()]);out=np.zeros(len(points))
    for start in range(0,len(points),128):
        if cancel and cancel.is_set(): raise InterruptedError('Diffraction cancelled')
        phase=k*(opd[None,:]-(points[start:start+128]@xy.T)/focal_mm)
        out[start:start+128]=abs(np.exp(1j*phase)@amp)**2
    return out.reshape(len(y),len(x))

def huygens_integrate(positions,directions,opd,center,coords,wavelength,amplitude,cancel=None,gpu=None,*,diagnostics=None):
    distance=np.linalg.norm(positions-center,axis=1);xx,yy=np.meshgrid(coords,coords);targets=np.column_stack([xx.ravel()+center[0],yy.ravel()+center[1],np.full(xx.size,center[2])]);intensity=np.zeros(len(targets));k=2*np.pi/(wavelength*.001)
    if diagnostics is not None:diagnostics.update(backend='CPU',fallback_reason=None)
    if gpu is not None:
        rays=np.column_stack([positions,directions,opd,amplitude.real,amplitude.imag,distance]) if np.iscomplexobj(amplitude) else np.column_stack([positions,directions,opd,amplitude,distance])
        try:
            result=gpu.huygens(rays,targets,k,cancel).reshape(len(coords),len(coords))
            gpu.last_wave_fallback=None
            if diagnostics is not None:diagnostics['backend']='CUDA'
            return result
        except RuntimeError as exc:
            gpu.last_wave_fallback=str(exc) # Retain the legacy device diagnostic.
            if diagnostics is not None:diagnostics['fallback_reason']=str(exc)
    for start in range(0,len(targets),128):
        if cancel and cancel.is_set():raise InterruptedError('Diffraction cancelled')
        displacement=targets[start:start+128,None,:]-positions[None,:,:];length=np.linalg.norm(displacement,axis=2)
        obliquity=.5*(directions[None,:,2]+displacement[:,:,2]/length);phase=k*(opd[None,:]+length-distance[None,:]);weight=amplitude[None,:]*obliquity/length
        intensity[start:start+128]=abs(np.sum(weight*np.exp(1j*phase),axis=1))**2
    return intensity.reshape(len(coords),len(coords))

def wave_analysis(p,field=0.,wavelength=.5875618,n=31,pixels=65,cancel=None,*,distance=np.inf,coordinates=None,reference_center=None,context=None):
    from .validation import validate_analysis_settings
    from .pupil_launch import scientific_launch
    validate_analysis_settings({'grid':n,'pixels':pixels})
    prepared=PreparedOptics(p,distance=distance) if context is None else context.prepared(p,distance);prepared.cancel=cancel
    p=prepared.p
    launch=scientific_launch(p,field,distance,n,wavelength,prepared) if context is None else context.pupil_launch(p,field,distance,n,wavelength,prepared)
    xy,origins,directions,phase=launch.targets,launch.origins,launch.directions,launch.phase
    r=launch.trace(prepared,wavelength,image=False,context=context);good=r[:,8]>0
    failed=~good&launch.active
    if failed.any():
        diagnostic=trace_detailed(p,origins[failed],directions[failed],wavelength,image=False)
        numerical=np.isin(diagnostic['status'],['invalid_domain','backward','singular','nonconverged','invalid_image','invalid_path','aim_path'])
        if numerical.any():raise ValueError(f'Wave analysis has {int(numerical.sum())} unresolved numerical ray failures')
    physical_jones=prepared.last_jones[good].copy() if hasattr(prepared,'last_jones') else None
    exit_stokes=prepared.last_stokes[good].copy() if hasattr(prepared,'last_stokes') else None
    if good.sum()<16:raise ValueError('Insufficient transmitted pupil samples')
    r=r[good];entrance_phase=phase[good]*prepared.surfaces(wavelength)[0,10]
    exit_index=prepared.surfaces(wavelength)[-1,11]
    exit_z=float(np.max(r[:,2])+.001);advance=(exit_z-r[:,2])/r[:,5]
    r[:,:3]+=r[:,3:6]*advance[:,None];r[:,6]+=advance*exit_index
    aimed=prepared.aim(np.zeros((1,2)),field,distance,wavelength)
    if aimed[0,7]!=0:raise AimingError('Chief ray aiming failed')
    chief=prepared.trace(aimed[:,:3],aimed[:,3:6],wavelength)
    if not chief[0,8]:raise ValueError('Chief ray blocked; wavefront reference unavailable')
    center=chief[0,:3] if reference_center is None else np.asarray(reference_center)
    sphere_distance=np.linalg.norm(r[:,:3]-center,axis=1)
    opd=r[:,6]+entrance_phase+sphere_distance*exit_index;opd-=np.mean(opd)
    exit_xy=r[:,:2].copy();exit_xy-=exit_xy.mean(0)
    from scipy.spatial import cKDTree
    source_xy=xy[good];neighbors=cKDTree(source_xy).query(source_xy,k=min(9,len(source_xy)))[1]
    offsets=source_xy[neighbors]-source_xy[:,None,:]
    mapped=np.column_stack([exit_xy,origins[good,:2]])
    changes=mapped[neighbors]-mapped[:,None,:]
    # One batched least-squares normal system replaces per-ray Python/SVD calls.
    normal=np.einsum('nki,nkj->nij',offsets,offsets)
    right=np.einsum('nki,nkj->nij',offsets,changes)
    try:derivatives=np.linalg.solve(normal,right)
    except np.linalg.LinAlgError:raise ValueError('Singular pupil neighborhood sampling')
    jac=np.linalg.det(derivatives[:,:,:2]);launch_jac=abs(np.linalg.det(derivatives[:,:,2:]))
    if not np.isfinite(jac).all() or np.min(jac)<=1e-6:raise ValueError('Folded or singular pupil mapping; scalar pupil integration rejected')
    max_slope=np.max(np.linalg.norm(r[:,3:5],axis=1)/abs(r[:,5]))
    back_distance=p.image_plane()-exit_z
    if back_distance<=0 or np.any(r[:,5]<=0):raise ValueError('Invalid forward exit-plane mapping')
    half=max(.02,6*wavelength*.001*back_distance/(2*p.surfaces[-1].aperture));coords=np.linspace(-half,half,pixels) if coordinates is None else np.asarray(coordinates);pixels=len(coords)
    geometric_amplitude=np.sqrt(jac*np.asarray(launch_jac)*directions[good,2]*(1. if np.isinf(distance) else distance**2/phase[good]**2))
    ray_backend=prepared.backend;wave_reports=[]
    def integrate(amplitude):
        report={}
        result=huygens_integrate(r[:,:3],r[:,3:6],opd/exit_index,center,coords,wavelength/exit_index,amplitude,cancel,prepared.gpu,diagnostics=report)
        wave_reports.append(report);return result
    if physical_jones is None:psf=integrate(np.sqrt(r[:,7])*geometric_amplitude)
    else:
        from .physical_models import coherency
        source=coherency(p.physics.get('source_stokes',[1,0,0,0]) if p.physics.get('polarization') else [1,0,0,0]);values,vectors=np.linalg.eigh(source);psf=np.zeros((pixels,pixels))
        for weight,incident in zip(values,vectors.T):
            if weight<=1e-15:continue
            amplitudes=np.einsum('nij,j->ni',physical_jones,incident)*np.sqrt(weight)*geometric_amplitude[:,None]
            for channel in range(2):psf+=integrate(amplitudes[:,channel])
    wave_devices={report['backend'] for report in wave_reports}
    wave_backend=next(iter(wave_devices)) if len(wave_devices)==1 else 'Mixed CPU/CUDA'
    devices=wave_devices|({'CPU','CUDA'} if ray_backend=='Mixed CPU/CUDA' else {'CUDA' if ray_backend.startswith('CUDA') else 'CPU'})
    reasons=list(dict.fromkeys(report['fallback_reason'] for report in wave_reports if report['fallback_reason']))
    backend='Mixed CPU/CUDA' if len(devices)>1 else 'CPU wave fallback' if reasons else ray_backend
    fallback='; '.join(reasons) if reasons else prepared.fallback_reason
    psf/=max(psf.sum(),1e-30);mtf=abs(np.fft.fftshift(np.fft.fft2(np.fft.ifftshift(psf))));mtf/=max(mtf.max(),1e-30)
    frequencies=np.fft.fftshift(np.fft.fftfreq(pixels,d=coords[1]-coords[0]));edge=float(psf[0].sum()+psf[-1].sum()+psf[1:-1,0].sum()+psf[1:-1,-1].sum())
    neighbor_phase=abs(opd[neighbors]-opd[:,None])*2*np.pi/(wavelength*.001)
    if physical_jones is not None:
        peer=physical_jones[neighbors];here=physical_jones[:,None,:,:];significant=(abs(peer)>1e-5*abs(physical_jones).max())&(abs(here)>1e-5*abs(physical_jones).max())
        neighbor_phase+=np.max(np.where(significant,abs(np.angle(peer*np.conj(here))),0),axis=(2,3))
    phase_jump=float(np.max(neighbor_phase));na=float(np.max(np.linalg.norm(r[:,3:5],axis=1)));pixel_limit=wavelength*.001/(4*max(exit_index*na,1e-9))
    # Energy outside the window: the PSF is normalized inside it, so a thin
    # edge row cannot show truncation. Each ray's power lands at its
    # geometric intercept, blurred by an Airy kernel at the beam NA (the exit
    # beam radius seen from the sensor, as a sine): for a focused bundle this
    # is the Airy tail of the aperture, for a defocused one rays near the
    # edge spill over, and collimated or diverging bundles need no special
    # case. Distance to the nearest window edge makes it conservative for
    # the square window.
    from scipy.special import j0,j1
    half_window=float(min(abs(coords[0]),abs(coords[-1])))
    image_xy=r[:,:2]+(p.image_plane()-exit_z)*r[:,3:5]/r[:,5,None]-center[:2]
    power=np.maximum(r[:,7],0);share=power/max(power.sum(),1e-300)
    margin=half_window-np.max(abs(image_xy),axis=1)
    geometric_outside=float(share[margin<=0].sum())
    beam_radius=float(np.max(np.linalg.norm(exit_xy,axis=1))) if len(exit_xy) else 0.
    ratio=beam_radius/max(p.image_plane()-exit_z,1e-12);beam_na=exit_index*ratio/np.sqrt(1+ratio*ratio)
    x=2*np.pi*beam_na*np.maximum(margin,0)/(wavelength*.001)
    kernel_tail=np.where((margin>0)&(x>0),j0(x)**2+j1(x)**2,1.)
    omitted=float(np.sum(share*kernel_tail));diffraction_outside=omitted
    sampling={'intensity_nyquist_pitch_mm':float(pixel_limit),'image_sample_pitch_mm':float(coords[1]-coords[0]),'exit_refractive_index':float(exit_index),
              'certified_absent_pupil_samples':int((~launch.active).sum()),'absence_certificates':launch.certificates,
              'omitted_energy_estimate':omitted,'geometric_energy_outside_window':geometric_outside,'diffraction_energy_outside_window':diffraction_outside}
    return {**sampling,'psf':psf,'mtf':mtf,'opd_um':opd*1000,'xy':exit_xy,'stop_xy_normalized':xy[good]/p.surfaces[stop_index(p)].aperture,'coordinates_mm':coords,'frequencies_cycles_mm':frequencies,'edge_energy_fraction':edge,'max_neighbor_phase_radians':phase_jump,'sampling_sufficient':bool(phase_jump<np.pi and coords[1]-coords[0]<=pixel_limit and edge<.01 and omitted<=.05),'max_ray_slope':float(max_slope),'rms_waves':float(np.std(opd)/(wavelength*.001)),'valid_fraction':float(good.mean()),'center_mm':np.asarray(center),'mean_transmitted_power':float(np.mean(r[:,7])),'mean_exit_stokes':exit_stokes.mean(0) if exit_stokes is not None else None,'backend':backend,'ray_transport_backend':ray_backend,'wave_backend':wave_backend,'fallback_reason':fallback,'conjugate':'infinity' if np.isinf(distance) else 'finite','method':'Stop-aimed direct scalar Huygens exit-plane quadrature with exact distance, obliquity and pupil-area Jacobians; folded mappings rejected. '+('Optional complex Jones channels retain coating phase and sum incoherent source polarization modes; Propagation uses a transverse scalar approximation; full vector electromagnetics is unsupported. ' if physical_jones is not None else '')+'Sampling and finite-window convergence require verification.'}


RAY_STATUSES=np.array(['ok','clipped','no_intersection','invalid_domain','backward','singular','nonconverged','total_internal_reflection','invalid_image','invalid_path','aim_path','barrel_clipped','aim_ambiguous'])
def trace_detailed(p,origins,directions,wavelength=.5875618,image=True,reverse=False,clip=True):
    from .physical_models import thermal_project,weighting_enabled
    p=thermal_project(p);o,d=ray_arrays(origins,directions)
    r=system_trace(p,packed(p,wavelength),o,d,image_coordinate(p,image),reverse=reverse,wavelength=wavelength)[0] if clip and (p.barrel.get('enabled') or weighting_enabled(p)) else _core.trace_detailed(packed(p,wavelength),o,d,image_coordinate(p,image),reverse,clip)
    return {'rays':r[:,:9],'status':RAY_STATUSES[r[:,9].astype(int)],'surface':r[:,10].astype(int)}
