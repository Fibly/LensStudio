"""User-bounded sensitivity and seeded tolerance trials with complete accounting."""
import numpy as np
from scipy.optimize import minimize
from scipy.stats import norm,truncnorm
from .optimize import merit,get_parameter,put_parameter

def perturb(p,v,delta):
    kind=v['property']
    if kind in ('index','dispersion'):
        material=p.materials[v['material']]
        key='index_offset' if kind=='index' else 'dispersion_offset'
        setattr(material,key,getattr(material,key)+float(delta));return
    if v.get('assembly'):
        entity=next(a for a in p.assemblies if a['name']==v['assembly'])
        axis=int(v.get('axis',0));entity.setdefault(kind,[0.,0.,0.])[axis]+=float(delta);return
    if kind in ('decenter','tilt'):
        entity=next(s for s in p.surfaces if s.uid==v['surface_uid']);getattr(entity,kind)[int(v.get('axis',0))]+=float(delta);return
    put_parameter(p,v,get_parameter(p,v)+delta)

def definitions(p):
    variables=p.tolerancing.get('variables',[])
    if not variables:raise ValueError('Specify manufacturing tolerance bounds first; no tolerances are assumed')
    for v in variables:
        lo,hi=float(v['lower']),float(v['upper'])
        if not np.isfinite([lo,hi]).all() or lo>0 or hi<0 or lo==hi:raise ValueError('Tolerance bounds are signed deviations and must bracket zero')
        if v.get('distribution','uniform') not in ('uniform','normal'):raise ValueError('Distribution must be uniform or normal')
        # perturb() moves an assembly only by its pose; any other property would
        # be written to an unused field and change nothing.
        if v.get('assembly') and v['property'] not in ('decenter','tilt'):raise ValueError('Assembly tolerances support decenter and tilt only')
    return variables

def correlation_matrix(p,count):
    matrix=np.asarray(p.tolerancing.get('correlation',np.eye(count)),float)
    if matrix.shape!=(count,count) or not np.isfinite(matrix).all() or not np.allclose(matrix,matrix.T,atol=1e-12,rtol=0) or not np.allclose(np.diag(matrix),1.,atol=1e-12,rtol=0):raise ValueError('Correlation matrix must be finite, symmetric, unit-diagonal and match the variable count')
    if np.min(np.linalg.eigvalsh(matrix))<-1e-10:raise ValueError('Correlation matrix must be positive semidefinite')
    return matrix

def correlated_offsets(variables,matrix,seed,trial,root=None):
    if root is None:
        values,vectors=np.linalg.eigh(matrix);root=vectors@np.diag(np.sqrt(np.maximum(values,0)))
    latent=root@np.random.default_rng(np.random.SeedSequence([seed,trial])).standard_normal(len(variables));u=np.clip(norm.cdf(latent),np.finfo(float).eps,1-np.finfo(float).eps);offsets=[]
    for v,probability in zip(variables,u):
        lo,hi=v['lower'],v['upper']
        delta=truncnorm.ppf(probability,-3,3,loc=(lo+hi)/2,scale=(hi-lo)/6) if v.get('distribution','uniform')=='normal' else lo+(hi-lo)*probability
        offsets.append(float(delta))
    return offsets,latent

def performance(p,cancel=None):
    residual,targets=merit(p,cancel=cancel,n=p.tolerancing.get('sample_grid',13))
    return {'backend':', '.join(sorted({r['backend'] for r in targets})),'score':float(np.linalg.norm(residual)),'pass':all(r['met'] for r in targets),'targets':targets}

def check_compensators(p):
    """The nominal design must lie inside every compensator range."""
    variables=p.tolerancing.get('compensators',[])
    for v in variables:
        if v['property'] not in ('sensor_distance','group_position'):raise ValueError('Compensators must be sensor gap or group position')
        if not v['lower']<=get_parameter(p,v)<=v['upper'] or v['lower']>=v['upper']:raise ValueError('Compensator nominal value is outside bounds')
    return variables

def compensate(p,cancel=None):
    variables=p.tolerancing.get('compensators',[])
    if not variables:return p,[]
    for v in variables:
        if v['property'] not in ('sensor_distance','group_position'):raise ValueError('Compensators must be sensor gap or group position')
    bounds=[(v['lower'],v['upper']) for v in variables]
    if any(lo>=hi for lo,hi in bounds):raise ValueError('Compensator bounds must be ordered')
    # A perturbation can move a compensator outside its range (a sensor gap
    # tolerance, for example); the search starts from the nearest value inside.
    initial=np.array([min(max(get_parameter(p,v),lo),hi) for v,(lo,hi) in zip(variables,bounds)])
    start=p.clone()
    for v,value in zip(variables,initial):put_parameter(start,v,value)
    best=start;score=performance(best,cancel)['score'];best_x=initial.copy()
    def cost(x):
        nonlocal best,score,best_x
        if cancel and cancel.is_set():raise InterruptedError('Tolerance compensation cancelled')
        q=p.clone()
        for v,value in zip(variables,x):put_parameter(q,v,value)
        try:value=performance(q,cancel)['score']
        except ValueError:return 1e12
        if value<score:best=q;score=value;best_x=x.copy()
        return value
    result=minimize(cost,initial,method='Powell',bounds=bounds,options={'maxfev':int(p.tolerancing.get('compensation_budget',40)),'xtol':1e-6})
    return best,[{'property':v['property'],'value':float(x),'lower':v['lower'],'upper':v['upper'],'solver_terminated':bool(result.success),'message':str(result.message),'evaluations':int(result.nfev),'target_met':performance(best,cancel)['pass']} for v,x in zip(variables,best_x)]

def sensitivity(p,cancel=None,progress=None):
    variables=definitions(p);nominal=performance(p,cancel);rows=[]
    for i,v in enumerate(variables):
        h=float(v.get('step',min(abs(v['lower']),abs(v['upper']))*.1))
        if h<=0 or h>min(abs(v['lower']),abs(v['upper'])):raise ValueError('Sensitivity step must be positive and inside two-sided tolerance bounds')
        values=[]
        for sign in (-1,1):
            if cancel and cancel.is_set():raise InterruptedError('Sensitivity cancelled')
            q=p.clone();perturb(q,v,sign*h)
            try:values.append({'valid':True,**performance(q,cancel)})
            except ValueError as exc:values.append({'valid':False,'error':str(exc)})
        derivatives=[]
        if all(x['valid'] for x in values):
            derivatives=[{'operand':a['operand'],'type':a['type'],'derivative_per_parameter_unit':(b['value']-a['value'])/(2*h),'residual_derivative':(b.get('residual',0)-a.get('residual',0))/(2*h)} for a,b in zip(values[0]['targets'],values[1]['targets'])]
        rows.append({'variable':v,'step':h,'minus':values[0],'plus':values[1],'score_derivative':(values[1]['score']-values[0]['score'])/(2*h) if all(x['valid'] for x in values) else None,'metric_derivatives':derivatives})
        if progress:progress(i+1,nominal['score'])
    return {'backend':nominal['backend'],'nominal':nominal,'sensitivities':rows,'method':'central direct perturbations, score derivative per parameter unit'}

def resume_rows(state,count):
    """The trial rows of a checkpoint, checked against the shape the summary reads."""
    def measurement(value):
        return isinstance(value,dict) and isinstance(value.get('pass'),bool) and isinstance(value.get('score'),(int,float)) and np.isfinite(value['score'])
    rows=state.get('trials') if isinstance(state,dict) else None
    if not isinstance(rows,list):raise ValueError('The resume file is not a tolerance checkpoint')
    for row in rows:
        valid=isinstance(row,dict) and isinstance(row.get('trial'),int) and isinstance(row.get('valid'),bool)
        valid=valid and isinstance(row.get('offsets'),list) and len(row['offsets'])==count and all(isinstance(v,(int,float)) and np.isfinite(v) for v in row['offsets'])
        valid=valid and (all(measurement(row.get(stage)) for stage in ('uncompensated','compensated')) if row['valid'] else isinstance(row.get('error'),str))
        valid=valid and all(measurement(row[stage]) for stage in ('uncompensated','compensated') if stage in row)
        if not valid:raise ValueError('The resume file has a malformed trial record')
    return rows

def monte_carlo(p,cancel=None,progress=None,resume=None,checkpoint=None):
    from contextlib import nullcontext
    from .storage import destination_lease
    with destination_lease(checkpoint,cancel) if checkpoint else nullcontext():
        return _monte_carlo(p,cancel,progress,resume,checkpoint)


def _monte_carlo(p,cancel=None,progress=None,resume=None,checkpoint=None):
    import hashlib,json
    from pathlib import Path
    variables=definitions(p);settings=p.tolerancing;trials=int(settings.get('trials',100));seed=int(settings.get('seed',42))
    if not 1<=trials<=100000:raise ValueError('Trial count outside [1,100000]')
    if seed<0:raise ValueError('Tolerance seed must be nonnegative')
    matrix=correlation_matrix(p,len(variables));data=p.to_dict();data['tolerancing'].pop('trials',None);data['snapshots']={}
    fingerprint=hashlib.sha256(json.dumps(data,sort_keys=True,allow_nan=False).encode()).hexdigest()
    eigenvalues,eigenvectors=np.linalg.eigh(matrix);root=eigenvectors@np.diag(np.sqrt(np.maximum(eigenvalues,0)))
    nominal=performance(p,cancel);rows=[]
    # Compensated trials are compared with the compensated nominal design.
    nominal_compensated=performance(compensate(p,cancel)[0],cancel) if check_compensators(p) else nominal
    if resume is not None:
        state=json.loads(Path(resume).read_text(encoding='utf-8')) if isinstance(resume,(str,Path)) else resume
        if not isinstance(state,dict) or state.get('fingerprint')!=fingerprint:raise ValueError('Resume state does not match the prescription, settings or seed')
        rows=resume_rows(state,len(variables))
        if [r['trial'] for r in rows]!=list(range(1,len(rows)+1)) or len(rows)>trials:raise ValueError('Invalid resume trial sequence')
    def save_checkpoint():
        if checkpoint:
            from .analysis_runs import serial
            from .storage import atomic_json
            path=Path(checkpoint);path.parent.mkdir(parents=True,exist_ok=True);atomic_json(path,serial({'fingerprint':fingerprint,'seed':seed,'trials':rows}),cancel=cancel,indent=2)
    for i in range(len(rows),trials):
        if cancel and cancel.is_set():raise InterruptedError('Tolerancing cancelled')
        q=p.clone();offsets=[];row={'trial':i+1,'valid':False}
        offsets,latent=correlated_offsets(variables,matrix,seed,i,root)
        row['offsets']=offsets;row['latent_scores']=latent.tolist()
        try:
            for v,delta in zip(variables,offsets):perturb(q,v,delta)
            row['uncompensated']=performance(q,cancel);adjusted,values=compensate(q,cancel);row['compensated']=performance(adjusted,cancel);row['compensators']=values;row['valid']=True
        except ValueError as exc:row['error']=str(exc)
        rows.append(row)
        save_checkpoint()
        if progress:progress(i+1,row.get('compensated',{}).get('score',float('inf')))
    valid=[r for r in rows if r['valid']]
    summary={}
    for stage in ('uncompensated','compensated'):
        # Each stage counts its own measurements: a trial whose compensation
        # failed still has a valid uncompensated result. Every attempted trial
        # stays in the yield denominator.
        measured=[r for r in rows if stage in r]
        scores=[r[stage]['score'] for r in measured];successes=sum(r[stage]['pass'] for r in measured);fraction=successes/trials;z=1.95996398454;den=1+z*z/trials;center=(fraction+z*z/(2*trials))/den;half=z*np.sqrt(fraction*(1-fraction)/trials+z*z/(4*trials*trials))/den
        running=[sum(r.get(stage,{}).get('pass',False) for r in rows[:k])/k for k in sorted({min(10,trials),max(1,trials//2),trials})]
        summary[stage]={'measured_count':len(measured),'percentiles':dict(zip(['p5','p50','p95'],map(float,np.percentile(scores,[5,50,95])))) if scores else {},'pass_fraction':fraction,'yield_95pct_wilson_interval':[max(0.,center-half),min(1.,center+half)],'running_yield':running}
    achieved=np.corrcoef(np.asarray([r['offsets'] for r in rows]).T) if trials>1 and len(variables)>1 else np.eye(len(variables))
    return {'backend':nominal['backend'],'fingerprint':fingerprint,'seed':seed,'nominal':nominal,'nominal_compensated':nominal_compensated,'trials':rows,'trial_count':trials,'invalid_count':trials-len(valid),'invalid_reasons':{error:sum(r.get('error')==error for r in rows) for error in {r['error'] for r in rows if not r['valid']}},'summary':summary,'requested_latent_correlation':matrix.tolist(),'achieved_offset_correlation':achieved.tolist(),'accounting':'All attempted trials remain in the denominator; per-stage percentiles include the trials measured at that stage. Compensated scores compare with nominal_compensated. Gaussian-copula correlation refers to latent normal scores; transformed marginal Pearson correlations can differ. Uniform bounds or truncated normal mean midpoint and sigma span/6. Independently seeded trial indices permit exact resumption.'}
