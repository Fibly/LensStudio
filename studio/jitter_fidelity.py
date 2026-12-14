"""Counted tiers preserve every selected condition and each metric's grid floor."""
from dataclasses import dataclass
import numpy as np

@dataclass(frozen=True)
class Fidelity:
    name:str
    grid:int
    independent:bool=False

class FidelityPolicy:
    def __init__(self,settings):
        from .jitter_registry import GOALS
        floor=max(GOALS[g['type']]['minimum_grid'] for g in settings['goals'] if g.get('weight',1)>0)
        self.coarse=Fidelity('search',max(settings['sample_grid'],floor))
        self.promotion=Fidelity('promotion',max(21,self.coarse.grid))
        dense=max(settings['validation_grid'],self.coarse.grid)
        self.validation=Fidelity('independent_validation',dense,True)
        self.convergence=Fidelity('independent_convergence',min(129,max(dense+4,int(dense*1.5)|1)),True)
        self.cheap_supported=floor<=21 and self.coarse.grid<self.promotion.grid
        self.reason='' if self.cheap_supported else 'Selected metrics or requested sampling bypass the cheap tier.'
    def describe(self):
        return {'tiers':[vars(f) for f in [self.coarse,self.promotion,self.validation,self.convergence]],'cheap_supported':self.cheap_supported,'reason':self.reason,'condition_policy':'all selected conditions at every tier','physical_evaluations_counted':True}

class GuidanceBudget:
    def __init__(self,fraction=.1):self.fraction=fraction;self.costs=[];self.spent=0.;self.skipped=0
    def permit(self,physical_seconds):
        estimate=max(self.costs[-8:] or [.015])
        allowed=physical_seconds*self.fraction/(1-self.fraction)
        if self.spent+estimate>allowed:self.skipped+=1;return False
        return True
    def record(self,seconds):self.costs.append(seconds);self.spent+=seconds


class FidelityLearning:
    """Measured per-objective corrections inside one unchanged search contract.

    Never rewrites measurements or accepts a candidate. Sparse, inaccurate or
    distant pairs abstain; independent final transport remains mandatory.
    """
    def __init__(self,records,settings):
        self.goals=[g for g in settings.get('goals',[]) if g.get('weight',1)>0]
        pairs=[r for r in records if r.get('promotion') and len(r['data']['objectives'])==len(self.goals)]
        self.ready=False;self.error=None;self.pairs=len(pairs)
        if len(pairs)<3:return
        self.x=np.asarray([r['point'] for r in pairs],float)
        self.delta=np.asarray([[b['value']-a['value'] for a,b in zip(r['data']['objectives'],r['promotion']['data']['objectives'])] for r in pairs])
        if self.delta.shape!=(len(pairs),len(self.goals)) or not np.isfinite(self.delta).all():return
        self.scale=max(.1,np.sqrt(max(1,self.x.shape[1]))*.15)
        distance=np.linalg.norm(self.x[:,None]-self.x[None,:],axis=2)
        weights=np.exp(-distance**2/(2*self.scale**2));np.fill_diagonal(weights,0)
        sums=weights.sum(1)
        if np.any(sums<1e-8):return
        predicted=weights@self.delta/sums[:,None]
        self.floor=np.sqrt(np.mean((predicted-self.delta)**2,axis=0))
        tolerances=np.array([g.get('tolerance',1) for g in self.goals])
        self.error=float(np.max(self.floor/tolerances));self.ready=self.error<=1.
    def predict(self,points):
        if not self.ready:return None
        x=np.asarray(points,float);distance=np.linalg.norm(x[:,None]-self.x[None,:],axis=2)
        if np.any(distance.min(1)>self.scale*3):return None
        w=np.exp(-distance**2/(2*self.scale**2));w/=w.sum(1)[:,None]
        mean=w@self.delta;spread=np.sqrt(np.sum(w[:,:,None]*(self.delta[None]-mean[:,None])**2,axis=1))
        return mean,spread+self.floor
    def labels(self,records):
        if not self.ready:return [r['data']['merit'] for r in records]
        estimate=self.predict([r['point'] for r in records])
        if estimate is None:return [r['data']['merit'] for r in records]
        from .optimize import operand_error
        result=[]
        for r,delta in zip(records,estimate[0]):
            values=[o['value'] for o in r['promotion']['data']['objectives']] if r.get('promotion') else np.array([o['value'] for o in r['data']['objectives']])+delta
            result.append(sum(g.get('weight',1)*(operand_error(v,g)/g.get('tolerance',1))**2 for v,g in zip(values,self.goals)))
        return result
    def describe(self):return {'paired_candidates':self.pairs,'enabled':self.ready,'leave_one_out_max_normalized_error':self.error,'labels':'measured per-objective fine-minus-coarse offsets; local interpolation only','acceptance':'independent CPU transport'}
