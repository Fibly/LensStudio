"""Bounded surface-coordinate recovery; physical tracing is the acceptance gate."""
import numpy as np
import time
import threading
from collections import OrderedDict
from scipy.optimize import least_squares
from . import _core

# This is a boundary-value result, distinct from native ray-intersection codes.
CERTIFIED_ABSENT=13
_absence_cache=OrderedDict()
_absence_lock=threading.RLock()


class ReverseAimContext:
    """Operation-owned reachability charts; exact inputs, at most eight maps."""
    def __init__(self):
        self.maps=OrderedDict()

    def directions(self,surfaces,origins,targets,stop,cancel):
        geometry=(surfaces.shape,surfaces.tobytes(),stop)
        result=np.empty((len(origins),4))
        groups={}
        for index,source in enumerate(origins):groups.setdefault(source.tobytes(),[]).append(index)
        for source_key,selected in groups.items():
            if cancel is not None and cancel.is_set():raise InterruptedError('Aiming cancelled')
            source=origins[selected[0]];key=(*geometry,source_key)
            chart=self.maps.get(key)
            if chart is None:
                chart=_core.ReverseAimMap(surfaces,source,stop)
                self.maps[key]=chart
                while len(self.maps)>8:self.maps.popitem(last=False)
            self.maps.move_to_end(key)
            if cancel is not None and cancel.is_set():raise InterruptedError('Aiming cancelled')
            result[selected]=chart.aim(np.ascontiguousarray(targets[selected]))
        return result


def certify_absence(surfaces,source,target,stop,cancel=None,budget=100000,time_budget=.05):
    """Prove an empty physical launch cover, or retain explicit uncertainty."""
    if not isinstance(budget,int) or isinstance(budget,bool) or budget<1 or not np.isfinite(time_budget) or time_budget<=0:
        raise ValueError('Certification budgets must be positive')
    if cancel is not None and cancel.is_set():raise InterruptedError('Aiming certification cancelled')
    s=np.ascontiguousarray(surfaces,float);o=np.ascontiguousarray(source,float);t=np.ascontiguousarray(target,float)
    key=(s.shape,s.tobytes(),o.tobytes(),t.tobytes(),stop)
    with _absence_lock:
        cached=_absence_cache.get(key)
        if cached is not None:
            _absence_cache.move_to_end(key)
            if cancel is not None and cancel.is_set():raise InterruptedError('Aiming certification cancelled')
            return {**cached,'cache_hit':True}
    proof=dict(_core.certify_reverse(s,o,t,stop,budget,float(time_budget)))
    if cancel is not None and cancel.is_set():raise InterruptedError('Aiming certification cancelled')
    if proof['classification']=='certified_absent' and proof['coverage_complete'] and proof['remaining_boxes']==0:
        with _absence_lock:
            _absence_cache[key]=proof
            _absence_cache.move_to_end(key)
            while len(_absence_cache)>128:_absence_cache.popitem(last=False)
    return {**proof,'cache_hit':False}


def certify_forward_absence(surfaces,source,target,stop,cancel=None,budget=100000,time_budget=.05):
    """Complete finite-object launch cover, including caps after the stop.

    Reversing row order and reflecting world/local Z is an exact change of
    coordinates. No reciprocal-conjugate approximation or source file is used.
    """
    if not isinstance(budget,int) or isinstance(budget,bool) or budget<1 or not np.isfinite(time_budget) or time_budget<=0:
        raise ValueError('Certification budgets must be positive')
    if cancel is not None and cancel.is_set():raise InterruptedError('Aiming certification cancelled')
    s=np.ascontiguousarray(surfaces,float);o=np.ascontiguousarray(source,float);t=np.ascontiguousarray(target,float)
    if s.ndim!=2 or s.shape[1]!=33 or not len(s) or o.shape!=(3,) or t.shape!=(2,) or not np.isfinite(s).all() or not np.isfinite(o).all() or not np.isfinite(t).all():
        raise ValueError('Certification requires finite packed surfaces, a source and a stop target')
    if not isinstance(stop,(int,np.integer)) or isinstance(stop,(bool,np.bool_)) or not 0<=stop<len(s):
        raise ValueError('Certification requires a valid stop index')
    key=('forward-transmitted',s.shape,s.tobytes(),o.tobytes(),t.tobytes(),stop)
    with _absence_lock:
        cached=_absence_cache.get(key)
        if cached is not None:
            _absence_cache.move_to_end(key)
            if cancel is not None and cancel.is_set():raise InterruptedError('Aiming certification cancelled')
            return {**cached,'cache_hit':True}
    flip=np.array([1.,1.,-1.]);a=s[::-1].copy()
    a[:,0]*=-1;a[:,1]*=-1;a[:,[4,5,6,7,25,26,27,28,29,30,31,32]]*=-1
    a[:,13:22]=(a[:,13:22].reshape(-1,3,3)*flip[None,:,None]*flip[None,None,:]).reshape(-1,9)
    a[:,22:25]*=flip;a[:,10:12]=a[:,[11,10]]
    proof=dict(_core.certify_transmitted_reverse(a,o*flip,t,len(s)-1-stop,budget,float(time_budget)))
    if cancel is not None and cancel.is_set():raise InterruptedError('Aiming certification cancelled')
    if proof['classification']=='certified_absent' and proof['coverage_complete'] and proof['remaining_boxes']==0:
        with _absence_lock:
            _absence_cache[key]=proof;_absence_cache.move_to_end(key)
            while len(_absence_cache)>128:_absence_cache.popitem(last=False)
    return {**proof,'cache_hit':False}

def recover_reverse(surfaces,source,target,stop,cancel=None,budget=128,time_budget=.5):
    if cancel is not None and cancel.is_set():raise InterruptedError('Specular path recovery cancelled')
    if not isinstance(budget,int) or budget<1 or not np.isfinite(time_budget) or time_budget<=0:raise ValueError('Recovery budgets must be positive')
    deadline=time.monotonic()+time_budget
    s=np.asarray(surfaces[stop:][::-1],float);source=np.asarray(source,float);target=np.asarray(target,float)
    if len(s)<2:return None,{'reason':'No intermediate specular chain'}
    rotations=s[:,13:22].reshape(-1,3,3);vertices=s[:,22:25];radius=np.minimum(s[:-1,2],1e4)
    endpoint=vertices[-1]+rotations[-1]@np.array([*target,float(_core.surface_sags(s[-1:],target[None])[0])])
    if not np.isfinite(endpoint).all():return None,{'reason':'Target outside sag domain'}
    alpha=np.linspace(0,1,len(s)+1)[1:-1,None];guess=source+(endpoint-source)*alpha
    local=np.einsum('nji,nj->ni',rotations[:-1],guess-vertices[:-1])[:,:2]
    initial=np.clip(local/radius[:,None],-.8,.8);evaluations=0
    def points(x):
        xy=x.reshape(-1,2)*radius[:,None];a=s[:-1];ca=np.cos(a[:,9]);sa=np.sin(a[:,9]);u=xy[:,0]*ca+xy[:,1]*sa
        cylinder=a[:,8]==3;plane=np.isin(a[:,8],[1,4]);q=np.where(cylinder,u*u,np.sum(xy*xy,axis=1));c=np.divide(1.,a[:,1],out=np.zeros(len(a)),where=a[:,1]!=0)
        disc=1-(1+a[:,3])*c*c*q;root=np.sqrt(np.maximum(disc,1e-16));z=c*q/(1+root);derivative=c/(2*root)
        for k,slot in enumerate((4,5,6,7,25,26,27,28,29,30,31,32)):
            term=np.where(a[:,8]==2,a[:,slot],0.);z+=term*q**(k+2);derivative+=(k+2)*term*q**(k+1)
        z[plane]=0;derivative[plane]=0;gx=2*derivative*np.where(cylinder,u*ca,xy[:,0]);gy=2*derivative*np.where(cylinder,u*sa,xy[:,1])
        world=np.einsum('nij,nj->ni',rotations[:-1],np.column_stack([xy,z]))+vertices[:-1]
        tx=np.einsum('nij,nj->ni',rotations[:-1],np.column_stack([np.ones(len(a)),np.zeros(len(a)),gx]));ty=np.einsum('nij,nj->ni',rotations[:-1],np.column_stack([np.zeros(len(a)),np.ones(len(a)),gy]))
        return world,tx,ty,disc
    def residual(x):
        nonlocal evaluations
        if cancel is not None and cancel.is_set():raise InterruptedError('Specular path recovery cancelled')
        if time.monotonic()>deadline:raise TimeoutError('Surface path recovery time budget exhausted')
        if evaluations>=budget:raise TimeoutError('Surface path recovery evaluation budget exhausted')
        evaluations+=1;p,tx,ty,disc=points(x);chain=np.vstack([source,p,endpoint]);delta=np.diff(chain,axis=0);length=np.linalg.norm(delta,axis=1)
        direction=delta/np.maximum(length[:,None],1e-14);gradient=s[:-1,11,None]*direction[:-1]-s[:-1,10,None]*direction[1:]
        a=np.sum(gradient*tx,axis=1)/np.linalg.norm(tx,axis=1);b=np.sum(gradient*ty,axis=1)/np.linalg.norm(ty,axis=1)
        domain=np.maximum(np.sum(x.reshape(-1,2)**2,axis=1)-1,0)+np.maximum(-disc,0)
        return np.concatenate([a,b,100*domain])
    best=None
    for start in [initial,initial*.5]:
        try:result=least_squares(residual,start.ravel(),bounds=(-1.,1.),max_nfev=budget,ftol=1e-11,xtol=1e-11,gtol=1e-11)
        except TimeoutError as exc:return None,{'reason':str(exc),'evaluations':evaluations,'coverage_complete':False}
        world,*_=points(result.x);direction=world[0]-source;direction/=np.linalg.norm(direction)
        refined=np.array(_core.reverse_refine(surfaces,source,target,direction,stop))
        if refined[3]==0:
            detail=_core.trace_detailed(surfaces[stop:].copy(),source[None],refined[None,:3].copy(),float('nan'),True,True)[0]
            a=surfaces[stop];local=(detail[:3]-a[22:25])@a[13:22].reshape(3,3);error=np.linalg.norm(local[:2]-target)
            if detail[8] and error<1e-8:
                return refined[:3],{'method':'Bounded surface-coordinate Fermat/Snell chain plus physical implicit refinement','evaluations':evaluations,'physical_stop_residual_mm':float(error),'coverage_complete':False}
        best=float(np.linalg.norm(result.fun)) if best is None else min(best,float(np.linalg.norm(result.fun)))
    return None,{'method':'Bounded surface-coordinate search','evaluations':evaluations,'best_constraint_residual':best,'reason':'No independently validated physical stop path recovered','coverage_complete':False}


def reverse_derivatives(surfaces,origins,targets,stop,cancel=None,max_recoveries=8,*,certification_budget=100000,certification_seconds=.5,aim_context=None):
    """Bounded recovery for affected scientific requests; unknowns remain errors."""
    from .pupil_sampling import batch_slices
    if not isinstance(max_recoveries,int) or max_recoveries<0:raise ValueError('Recovery count must be a nonnegative integer')
    if not np.isfinite(certification_seconds) or certification_seconds<=0:raise ValueError('Certification time budget must be positive')
    surfaces=np.ascontiguousarray(surfaces,float);origins=np.ascontiguousarray(origins,float);targets=np.ascontiguousarray(targets,float)
    context=aim_context if aim_context is not None else ReverseAimContext()
    rows=[]
    for t in batch_slices(len(origins),cancel,8):
        directions=context.directions(surfaces,origins[t],targets[t],stop,cancel)
        rows.append(_core.aim_reverse_jacobian(surfaces,origins[t],targets[t],stop,directions))
    result=np.concatenate(rows) if rows else np.empty((0,10));reports=[];certificates=[]
    deadline=time.monotonic()+certification_seconds
    # Cheap proofs and exact-condition reuse cover the whole bundle. The
    # separate heuristic recovery limit must not truncate complete proofs.
    for i in np.flatnonzero(result[:,3]==10):
        remaining=deadline-time.monotonic()
        if remaining<=0:break
        certificate=certify_absence(surfaces,origins[i],targets[i],stop,cancel,certification_budget,min(.05,remaining))
        certificates.append({'ray':int(i),**certificate})
        if certificate['classification']=='certified_absent':
            result[i]=0.;result[i,2]=-1.;result[i,3]=CERTIFIED_ABSENT
    for i in np.flatnonzero(result[:,3]==10)[:max_recoveries]:
        direction,report=recover_reverse(surfaces,origins[i],targets[i],stop,cancel)
        reports.append({'ray':int(i),**report})
        if direction is not None:
            seed=np.array([[*direction,0.]])
            result[i]=_core.aim_reverse_jacobian(surfaces,origins[i:i+1],targets[i:i+1],stop,seed)[0]
    return result,{'recovery_attempts':reports,'certification_attempts':certificates,'unresolved':int(np.count_nonzero((result[:,3]!=0)&(result[:,3]!=CERTIFIED_ABSENT))),
                   'certified_absent':int(np.count_nonzero(result[:,3]==CERTIFIED_ABSENT)),
                   'coverage_complete':False,'uniqueness_certified':False}
