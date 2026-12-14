"""Indexed physical reachability and explicit scientific aiming qualification."""
from dataclasses import dataclass
import numpy as np
from . import _core


def launch_origins(surfaces,stop,source,infinite,launch):
    """The atlas's launch-plane origins: a 65x65 disc over the first surface,
    projected from the source. Returns the origins and the disc radius."""
    first=surfaces[0];radius=first[2]
    if radius>=1e8:
        finite=surfaces[:stop+1,2];finite=finite[finite<1e8]
        radius=float(max(finite)) if len(finite) else 1000.
    xx,yy=np.meshgrid(np.linspace(-radius,radius,65),np.linspace(-radius,radius,65))
    xy=np.column_stack([xx.ravel(),yy.ravel()]);xy=xy[np.sum(xy*xy,axis=1)<=radius*radius]
    # Native sag values include all twelve coefficients, cylindrical angle,
    # conic domain and the same packed pose as the physical tracer.
    local_z=_core.surface_sags(surfaces[:1],xy)
    world=np.column_stack([xy,local_z])@first[13:22].reshape(3,3).T+first[22:25]
    delta=np.tile(source,(len(world),1)) if infinite else world-source
    with np.errstate(divide='ignore',invalid='ignore'):
        origins=world+delta*((launch-world[:,2])/delta[:,2])[:,None]
    return np.ascontiguousarray(origins[np.isfinite(origins).all(1)]),radius


@dataclass
class ReachabilityAtlas:
    surfaces: np.ndarray
    stop: int
    source: np.ndarray
    infinite: bool
    launch: float
    cancel: object = None
    gpu: object = None
    # launch_origins() of these inputs, when the caller already has them.
    launched: object = None

    def __post_init__(self):
        origins,radius=self.launched if self.launched is not None else launch_origins(self.surfaces,self.stop,self.source,self.infinite,self.launch)
        self.launched=None
        self.maps=[];self.trees=[];self.step=radius/32;self.refinements=0
        for mode in (False,True):
            mapped=self.map_origins(origins,mode)
            mapped=mapped[np.isfinite(mapped).all(1)]
            self.maps.append(mapped);self.trees.append(__import__('scipy.spatial',fromlist=['cKDTree']).cKDTree(mapped[:,3:5]) if len(mapped) else None)

    def map_origins(self,origins,mode):
        from .pupil_sampling import batch_slices
        if self.gpu and len(origins)>=128:
            try:return self.gpu.seedmap(self.surfaces,origins,self.stop,self.source,self.infinite,mode,self.cancel)
            except RuntimeError:self.gpu=None # identical CPU recovery, never discard a chart
        return np.concatenate([_core.forward_seedmap(self.surfaces,origins[t],self.stop,self.source,self.infinite,mode) for t in batch_slices(len(origins),self.cancel,64)]) if len(origins) else np.empty((0,5))

    def candidates(self,targets):
        output=np.full((len(targets),16,4),np.nan)
        for mode,(mapped,tree) in enumerate(zip(self.maps,self.trees)):
            if tree is None:continue
            k=min(8,len(mapped));indices=tree.query(targets,k=k)[1]
            if k==1:indices=indices[:,None]
            output[:,mode*8:mode*8+k,:3]=mapped[indices,:3]
            output[:,mode*8:mode*8+k,3]=mode
        return np.ascontiguousarray(output)

    def refine(self,targets):
        """Refine only neighborhoods of failed targets; no coverage certificate."""
        self.refinements+=1;h=self.step/2**self.refinements
        seeds=self.candidates(targets)[:,:,:3].reshape(-1,3);seeds=seeds[np.isfinite(seeds).all(1)]
        offsets=np.array([[x*h,y*h,0.] for x in (-1,0,1) for y in (-1,0,1)])
        origins=np.unique((seeds[:,None,:]+offsets).reshape(-1,3),axis=0)
        # Bound retries independently of the number of requested conditions.
        origins=origins[:8192]
        for mode in (False,True):
            mapped=self.map_origins(origins,mode)
            mapped=mapped[np.isfinite(mapped).all(1)]
            self.maps[mode]=np.unique(np.concatenate([self.maps[mode],mapped]),axis=0)
            self.trees[mode]=__import__('scipy.spatial',fromlist=['cKDTree']).cKDTree(self.maps[mode][:,3:5]) if len(self.maps[mode]) else None


def qualification(surfaces,result,targets,stop):
    """Validate physical stop hits without converting solver uncertainty to loss."""
    count=len(result);residual=np.full(count,np.nan);physical=np.full(count,-1,int)
    successful=result[:,7]==0
    if successful.any():
        detail=_core.trace_detailed(surfaces[:stop+1].copy(),np.ascontiguousarray(result[successful,:3]),np.ascontiguousarray(result[successful,3:6]),float('nan'),False,True)
        a=surfaces[stop];local=(detail[:,:3]-a[22:25])@a[13:22].reshape(3,3)
        physical[successful]=detail[:,9].astype(int)
        error=np.linalg.norm(local[:,:2]-targets[successful],axis=1)
        residual[successful]=np.where(detail[:,8]>0,error,np.nan)
    return {'status':result[:,7].astype(int),'physical_status':physical,'physical_stop_residual_mm':residual,
            'verified_stop_hit':successful&(physical==0)&(residual<1e-8),'precision':'FP64',
            'method':'Physical and extrapolated indexed charts, implicit branch derivatives, independent clear-cap stop residual',
            'coverage_complete':False,'uniqueness_certified':False}
