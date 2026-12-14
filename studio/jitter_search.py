"""Budgeted differential evolution, atomic structure changes and local trust regions."""
import hashlib,json,math,time,uuid
from pathlib import Path
import numpy as np
from scipy.optimize import least_squares
from .jitter_contract import JitterResult,condition_rows
from .jitter_registry import get_value,put_value,independent,canonical,GOALS
from .jitter_metrics import Evaluator
from .jitter_fidelity import FidelityPolicy,GuidanceBudget,FidelityLearning


class BudgetReached(Exception):pass


def engine_identity(model_path=None,*,cost=None):
    """A checkpoint cannot reuse measured labels after transport/search changes."""
    root=Path(__file__).parent;digest=hashlib.sha256()
    for path in [*sorted(root.glob('*.pyd')),root/'lens_gpu.dll',root/'lens_scene.dll',root/'query.ptx',*sorted(root.glob('*.py')),*sorted(p for folder in (root/'assets').glob('jitter-model-*') for p in folder.rglob('*') if p.is_file())]:
        if path.is_file():digest.update(path.name.encode());digest.update(path.read_bytes())
    if model_path is not None:
        model_started=time.perf_counter()
        folder=Path(model_path).resolve()
        for path in sorted(p for p in folder.rglob('*') if p.is_file()):
            digest.update(path.relative_to(folder).as_posix().encode());digest.update(path.read_bytes())
        if cost is not None:cost['model_seconds']=time.perf_counter()-model_started
    import sys
    if getattr(sys,'frozen',False):digest.update(Path(sys.executable).read_bytes())
    return digest.hexdigest()


def tuple_key(value):
    return tuple(tuple_key(item) if isinstance(item,list) else item for item in value)


def active_variables(p,settings,original_uids):
    result=[];seen=set()
    for variable in settings['variables']:
        ref=variable['reference']
        if not independent(p,ref)[0]:continue
        try:get_value(p,ref)
        except (ValueError,KeyError,IndexError,StopIteration):continue
        result.append(variable);seen.add(json.dumps(canonical(ref),sort_keys=True))
    if settings['structure']['enabled']:
        for s in p.surfaces:
            for template in settings['structure'].get('new_surface_variables',[]):
                # Templates also expose newly applicable asphere/cylinder inputs
                # after an explicitly permitted type change.
                prop=template['property']
                if s.uid in original_uids and prop not in ('conic','angle',*[f'A{i}' for i in range(12)]):continue
                if prop=='material' and s.material=='Air':continue
                ref={'surface_uid':s.uid,'property':prop,**({'axis':template['axis']} if 'axis' in template else {})};key=json.dumps(canonical(ref),sort_keys=True)
                if key in seen or not independent(p,ref)[0]:continue
                result.append({'reference':ref,**{k:v for k,v in template.items() if k in ('lower','upper','choices')}});seen.add(key)
    return result


def topology(p):
    return tuple((s.uid,s.kind,s.material) for s in p.surfaces)


def encode(p,variables):
    point=[]
    for v in variables:
        try:value=get_value(p,v['reference'])
        except (ValueError,StopIteration,KeyError,IndexError):point.append(.5);continue
        if v.get('choices'):point.append(v['choices'].index(value)/max(1,len(v['choices'])-1) if value in v['choices'] else .5)
        else:point.append(np.clip((value-v['lower'])/(v['upper']-v['lower']),0,1))
    return np.asarray(point,float)


def decode(p,point,variables,focus_policy='fixed_sensor'):
    q=p.clone()
    for v,x in zip(variables,point):
        try:get_value(q,v['reference'])
        except (ValueError,StopIteration,KeyError,IndexError):continue # A permitted removal has no remaining input.
        value=v['choices'][int(round(x*(len(v['choices'])-1)))] if v.get('choices') else v['lower']+float(x)*(v['upper']-v['lower'])
        put_value(q,v['reference'],value)
    if focus_policy=='fixed_sensor':q.sensor_distance=p.image_plane()-sum(s.thickness for s in q.surfaces[:-1])-q.sensor_offset
    q.validate();return q


def atomic_groups(p):
    from .transforms import complete_selection
    groups=[];seen=set()
    for i in range(len(p.surfaces)):
        ids=complete_selection(p,[i])
        for group in p.focusing.get('groups',[]):
            if set(ids)&set(group['surfaces']):ids=sorted(set(ids)|set(group['surfaces']))
        key=tuple(ids)
        if key not in seen:groups.append(ids);seen.add(key)
    return groups


def mutate_structure(p,permissions,rng,identity,evaluation):
    if not permissions.get('enabled'):return p.clone(),'Structure locked'
    from .construction import restructure
    protected=set(permissions.get('protected_uids',[]))
    for a in p.assemblies:
        if a['name'] in permissions.get('protected_assemblies',[]):protected.update(a['surfaces'])
    # A deletion never silently removes dependencies, motion anchors or locked inputs.
    referenced={ref.get('surface_uid') for link in p.links for ref in [link['target'],*link.get('inputs',{}).values()]}
    referenced.update(rule.get('surface_uid') for rule in p.parameter_rules)
    referenced.update(law.get('after_uid') for law in p.motion.get('laws',[]))
    if p.stop_uid:referenced.add(p.stop_uid)
    allowed=[ids for ids in atomic_groups(p) if not {p.surfaces[i].uid for i in ids}&protected]
    operations=[name for name in ('insert','remove','reorder') if permissions.get(name)]
    if permissions.get('surface_types'):operations.append('type')
    if not allowed or not operations:raise ValueError('No unprotected structural changes are available')
    action=str(rng.choice(operations));ids=allowed[int(rng.integers(len(allowed)))]
    if action=='insert':q,note=restructure(p,'insert',ids,kind='element')
    elif action=='remove':
        if {p.surfaces[i].uid for i in ids}&referenced:raise ValueError('Removal would invalidate a dependency, stop or mechanism anchor')
        q,note=restructure(p,'delete',ids)
    elif action=='reorder':
        slots=[0,len(p.surfaces),*[group[0] for group in atomic_groups(p)]]
        q,note=restructure(p,'reorder',ids,slot=int(rng.choice(slots)))
    else:
        q=p.clone();index=int(rng.choice([i for i in ids if p.surfaces[i].kind!='stop']))
        kind=str(rng.choice(permissions['surface_types']));s=q.surfaces[index];s.kind=kind
        if kind=='plane':s.radius=0.;s.conic=0.;s.coefficients=[0.]*12
        elif not s.radius:s.radius=50.
        if kind!='asphere':s.conic=0.;s.coefficients=[0.]*12
        q.validate();note=f'Surface {index+1}: {kind}'
    old={s.uid for s in p.surfaces};remap={s.uid:uuid.uuid5(uuid.NAMESPACE_URL,f'{identity}:{evaluation}:{i}').hex for i,s in enumerate(q.surfaces) if s.uid not in old}
    for s in q.surfaces:s.uid=remap.get(s.uid,s.uid)
    for a in q.assemblies:a['surfaces']=[remap.get(u,u) for u in a['surfaces']]
    elements=sum(any(q.surfaces[i].material!='Air' and q.surfaces[i].kind!='stop' for i in ids) for ids in atomic_groups(q))
    if elements>permissions.get('max_elements',16) or sum(s.kind=='asphere' for s in q.surfaces)>permissions.get('max_aspheres',8):raise ValueError('Structural complexity limit exceeded')
    q.validate();return q,note


def pareto(records):
    result=[]
    for record in sorted(records,key=lambda r:r['data']['merit']):
        errors=np.array([o['normalized_error'] for o in record['data']['objectives']])
        if any(np.all(np.array([o['normalized_error'] for o in other['data']['objectives']])<=errors) for other in result):continue
        result=[other for other in result if not np.all(errors<=np.array([o['normalized_error'] for o in other['data']['objectives']]))]
        result.append(record)
    return result[:12]


def rank_pool(pool,neighbors,center,radius,model,settings):
    """A prior and the GP correction rank the same pool, never a lone finalist."""
    from .surrogate import Surrogate
    priors=model.rank_many([p for p,point in pool],settings) if model else [None]*len(pool)
    training_priors=model.rank_many([r['optical_project'] for r in neighbors],settings) if model else [None]*len(neighbors)
    hybrid=bool(model and all(v is not None and np.isfinite(v) for v in priors+training_priors))
    from .jitter_fidelity import FidelityLearning
    fidelity=FidelityLearning(neighbors,settings);labels=fidelity.labels(neighbors)
    gp=Surrogate()
    for record,prior,label in zip(neighbors,training_priors,labels):gp.add((np.asarray(record['point'])-center)/radius,label-(prior if hybrid else 0.))
    if settings['local_models'] and gp.fit():
        from scipy.special import ndtr
        points=np.asarray([point for p,point in pool]);mean,spread=gp.predict((points-center)/radius)
        if hybrid:mean+=np.asarray(priors)
        improvement=min(labels)-mean;sigma=np.maximum(spread,1e-9);z=improvement/sigma
        gain=improvement*ndtr(z)+sigma*np.exp(-.5*z*z)/np.sqrt(2*np.pi)
        # The same measured tier predicts candidate evaluation cost. Counted
        # final validation is reserved by the outer budget, not hidden here.
        distance=np.linalg.norm(points[:,None]-np.asarray([r['point'] for r in neighbors])[None],axis=2)
        weights=np.exp(-distance**2/(2*max(radius,.02)**2));weights/=np.maximum(weights.sum(1)[:,None],1e-30)
        cost=weights@np.array([max(r.get('seconds',.001),.001) for r in neighbors])
        scores=gain/np.maximum(cost,.001)
        method='Pretrained + local residual GP' if hybrid else 'Local GP trust region'
        if fidelity.ready:method+=' + paired fidelity'
        chosen=int(np.argmax(scores)) if np.any(scores>0) else int(np.argmin(mean-.4*spread))
        return chosen,method,len(pool) if hybrid else 0,len(pool)
    available=[i for i,v in enumerate(priors) if v is not None and np.isfinite(v)]
    if available:return min(available,key=lambda i:priors[i]),'Pretrained ensemble ranking',len(available),0
    return 0,'Differential evolution',0,0


def run(request,cancel=None,progress=None,*,checkpoint=None,checkpoint_path=None,model_path=None):
    from .analysis_runs import serial
    from .optical_layout import ABI_VERSION
    from .storage import atomic_json
    start=time.monotonic();settings=request.settings;base=request.project();variables=settings['variables'];original_uids={s.uid for s in base.surfaces};rng=np.random.default_rng(settings['seed'])
    from .jitter_snapshot import capture_catalog
    capture_catalog(base)
    if isinstance(checkpoint,(str,Path)):checkpoint=json.loads(Path(checkpoint).read_text(encoding='utf-8'))
    identity_cost={};engine=engine_identity() if model_path is None else engine_identity(model_path,cost=identity_cost)
    if checkpoint and (checkpoint.get('request_id')!=request.request_id or checkpoint.get('native_abi')!=ABI_VERSION or checkpoint.get('engine_id')!=engine):raise ValueError('Checkpoint belongs to a different request or native engine')
    count=0;validation_count=0;history=[];records=[];failures=[];elapsed_before=0.;initial=None;best=None;status='completed';final={};model_info={};model=None;ranked=0;local_ranked=0;acquisition_seconds=0.;abstentions={};verified_progress=[];project_cache={}
    policy=FidelityPolicy(settings);guidance_budget=GuidanceBudget();promotions=[]
    if checkpoint:
        count=checkpoint['evaluations'];history=checkpoint['history'];records=checkpoint['records'];failures=checkpoint.get('failures',[]);elapsed_before=checkpoint['elapsed_seconds'];initial=checkpoint['initial'];rng.bit_generator.state=checkpoint['rng_state']
        acquisition_seconds=checkpoint.get('acquisition_seconds',0.);abstentions=checkpoint.get('guidance_abstentions',{});verified_progress=checkpoint.get('verified_progress',[])
        guidance_budget.costs=checkpoint.get('guidance_costs',[])
        promotions=checkpoint.get('promotions',[]);guidance_budget.spent=acquisition_seconds
        if records:best=min(records,key=lambda r:r['data']['merit'])
    regions={tuple_key(entry['key']):entry['state'] for entry in checkpoint.get('regions',[])} if checkpoint else {}
    for state in regions.values():
        if state.get('best') is None:state['best']=math.inf
    local_done=checkpoint.get('local_done',False) if checkpoint else False
    ranked=checkpoint.get('pretrained_ranked_proposals',0) if checkpoint else 0;local_ranked=checkpoint.get('local_ranked_proposals',0) if checkpoint else 0
    def remaining():return settings['seconds']-elapsed_before-(time.monotonic()-start)
    def poll():
        if cancel is not None and cancel.is_set():raise InterruptedError('Jitter cancelled')
        if count>=settings['evaluations'] or remaining()<=0:raise BudgetReached()
    last_save=[time.monotonic()]
    def save(final=True):
        # Intermediate checkpoints are compact and at most every two seconds;
        # their time counts against the run budget.
        if not final and time.monotonic()-last_save[0]<2.:return None
        last_save[0]=time.monotonic()
        data={'contract':2,'request_id':request.request_id,'request':request.to_dict(),'native_abi':ABI_VERSION,'engine_id':engine,'evaluations':count,'elapsed_seconds':elapsed_before+time.monotonic()-start,
              'history':history,'records':records,'failures':failures[-32:],'initial':initial,'rng_state':rng.bit_generator.state,
              'regions':[{'key':key,'state':state} for key,state in regions.items()],'local_done':local_done,'pretrained_ranked_proposals':ranked,'local_ranked_proposals':local_ranked,
              'acquisition_seconds':acquisition_seconds,'guidance_costs':guidance_budget.costs,'guidance_abstentions':abstentions,'learned_records':learned,'verified_progress':verified_progress,'promotions':promotions,'fidelity_policy':policy.describe()}
        if best and best not in data['records']:data['records'].insert(0,best)
        if checkpoint_path:
            Path(checkpoint_path).parent.mkdir(parents=True,exist_ok=True);atomic_json(checkpoint_path,serial(data),indent=2 if final else None,separators=None if final else (',',':'))
        return data
    class Cancellation:
        def is_set(self):return (cancel is not None and cancel.is_set()) or remaining()<=0
    evaluator=Evaluator(settings,Cancellation())
    # Independent CPU proofs are deterministic: each (design, grid) is measured
    # once per run, on worker threads with their own evaluators, and the proofs
    # of one verification run together. measure() consumes them in the original
    # order and counting. They start only where verification would run, since
    # they share the CPU aiming workers with the search.
    import threading,copy
    from concurrent.futures import ThreadPoolExecutor
    from .fingerprints import optical_fingerprint,scene_fingerprint
    proofs={};proof_stop=threading.Event();proof_local=threading.local();proof_lock=threading.Lock();proof_measurements=[0]
    class ProofCancellation:
        def is_set(self):return proof_stop.is_set() or (cancel is not None and cancel.is_set()) or remaining()<=0
    proof_pool=ThreadPoolExecutor(max_workers=2,thread_name_prefix='jitter-proof')
    def proof_job(p,grid):
        worker=getattr(proof_local,'evaluator',None)
        if worker is None:worker=proof_local.evaluator=Evaluator(settings,ProofCancellation())
        before=getattr(worker,'measurements',0)
        try:return worker(p,grid,independent=True)
        finally:
            with proof_lock:proof_measurements[0]+=getattr(worker,'measurements',0)-before
    def proof(p,grid):
        key=(optical_fingerprint(p),scene_fingerprint(p),grid)
        if key not in proofs:proofs[key]=proof_pool.submit(proof_job,p.clone(),grid)
        return proofs[key]
    def start_proofs(designs):
        # Only proofs the remaining evaluations can consume, in consumption order.
        for p,grid in designs[:max(0,settings['evaluations']-count)]:proof(p,grid)
    def assets_unchanged():
        # A reused proof skips the evaluator, which checks the request's frozen
        # external files; check them on every use, with the evaluator's errors.
        for path,digest in settings.get('scene_assets',{}).items():
            if not Path(path).is_file() or hashlib.sha256(Path(path).read_bytes()).hexdigest()!=digest:raise ValueError('The imported scene changed after the immutable request was created')
        for goal in settings['goals']:
            if goal.get('weight',1)>0 and 'reference_image' in goal:
                path=Path(goal.get('reference_image',''))
                if not path.is_file() or path.suffix.lower()!='.npy':raise ValueError('Image matching requires a raw linear .npy reference with fixed physical coordinates')
                if goal.get('reference_sha256') and hashlib.sha256(path.read_bytes()).hexdigest()!=goal['reference_sha256']:raise ValueError('The image reference changed after the immutable request was created')
    from .jitter_learning import LocalLearning
    learning=LocalLearning(settings,engine,project=base)
    learned=checkpoint.get('learned_records',[]) if checkpoint else (learning.load() if settings['local_models'] and settings.get('local_learning',True) else [])
    # Warm local models only; the incumbent/candidate must be measured this run.
    learned=[r for r in learned if r['variables']==variables]
    def record_state(record):
        key=id(record)
        if key not in project_cache:
            q=capture_catalog(base.from_dict(record['project']));project_cache[key]=(record,q,(topology(q),json.dumps(record['variables'],sort_keys=True)))
        return project_cache[key][1:]
    # Bundled inference has no optional ML dependency and performs no network I/O.
    if settings['guidance']:
        initialization=time.perf_counter()
        try:
            from .jitter_model import Guidance,guidance_folder
            # Unadmitted families need no weight decompression in a normal run.
            from .jitter_descriptor import family_name
            metadata=json.loads((guidance_folder(model_path)/'metadata.json').read_text(encoding='utf-8'))
            if not settings.get('experimental_guidance') and family_name(base) not in metadata.get('admitted_families',[]):
                model_info={'enabled':False,'experimental':True,'family':family_name(base),'reason':'This family has not passed both verified search targets.',**{k:metadata[k] for k in ('model_id','weights_sha256','training_records','held_out_families','qualification')}}
            else:model=Guidance(model_path);model_info=model.admission(base,settings)
            if not model_info['enabled']:model=None
        except (OSError,ValueError,ImportError) as error:model_info={'enabled':False,'reason':str(error),'experimental':True}
        # Common engine verification is elapsed work for every method. Only the
        # additional staged-model fingerprint belongs to guidance overhead.
        acquisition_seconds+=time.perf_counter()-initialization+identity_cost.get('model_seconds',0.);guidance_budget.spent=acquisition_seconds
    def measure(p,method,*,validation=False,grid=None,independent=False):
        nonlocal count,validation_count,best,initial
        poll();count+=1
        if validation:validation_count+=1
        begin=time.monotonic()
        measured_grid=grid or policy.coarse.grid
        fidelity='independent_convergence' if independent and measured_grid>policy.validation.grid else 'independent_validation' if independent else 'promotion' if validation else 'search'
        try:
            if p is None:raise ValueError('No feasible changed proposal was available within the selected bounds')
            if independent:
                result=proof(p,measured_grid).result();assets_unchanged();data=copy.deepcopy(result)
            else:data=evaluator(p,measured_grid,independent=independent)
            inputs=active_variables(p,settings,original_uids)
            record={'project':p.to_dict(),'point':encode(p,inputs).tolist(),'variables':inputs,'data':data,'evaluation':count,'method':method,'verified':False,'fidelity':fidelity,'grid':measured_grid,'seconds':time.monotonic()-begin,'uncertainty':None}
            if not validation:
                # Search owns these immutable candidate objects. Reuse them
                # instead of reparsing every previous prescription per proposal.
                project_cache[id(record)]=(record,p,(topology(p),json.dumps(inputs,sort_keys=True)))
                records.append(record)
                if len(records)>192:
                    keep=min(records,key=lambda r:r['data']['merit']);records[:]=[keep,*[r for r in records[-191:] if r is not keep]]
                if initial is None:initial=record
                if best is None or data['merit']<best['data']['merit']:best=record
            history.append({'evaluation':count,'merit':data['merit'],'best_merit':best['data']['merit'] if best else data['merit'],'method':method,'seconds':time.monotonic()-begin,'elapsed_seconds':elapsed_before+time.monotonic()-start,'independent':independent,'grid':measured_grid,'fidelity':fidelity,'uncertainty':None,'verified':False,'qualified':True})
            if progress:progress(count,best['data']['merit'] if best else data['merit'])
            return record
        except ValueError as error:
            failures.append({'evaluation':count,'reason':str(error),'diagnostics':serial(getattr(error,'diagnostics',None))})
            history.append({'evaluation':count,'method':method,'seconds':time.monotonic()-begin,'elapsed_seconds':elapsed_before+time.monotonic()-start,'qualified':False,'reason':str(error),'best_merit':best['data']['merit'] if best else None,'grid':measured_grid,'fidelity':fidelity,'independent':independent,'uncertainty':None,'verified':False})
            return None
    # Reserve four matched dense measurements plus two independent refinement
    # measurements. Search stops early enough for their observed execution cost.
    reserved=min(6,max(4,settings['evaluations']//4))
    dense_grid=policy.validation.grid;larger_grid=policy.convergence.grid
    def convergence_checks(one,two,design='candidate'):
        if not one or not two:return []
        goals=[g for g in settings['goals'] if g.get('weight',1)>0]
        coarse=one['data']['objectives'];fine=two['data']['objectives']
        if len(coarse)!=len(goals) or len(fine)!=len(goals):return []
        checks=[]
        for x,y,goal in zip(coarse,fine,goals):
            delta=abs(x['value']-y['value']);limit=settings['convergence_relative']*max(abs(y['value']),goal.get('tolerance',1))
            checks.append({'design':design,'goal':goal['type'],'label':GOALS[goal['type']]['label'],'units':GOALS[goal['type']]['units'],'coarse_value':x['value'],'fine_value':y['value'],
                           'delta':delta,'limit':limit,'converged':bool(one['grid']!=two['grid'] and math.isfinite(delta) and delta<=limit)})
        return checks
    def convergence(one,two):
        checks=convergence_checks(one,two)
        return bool(checks) and all(item['converged'] for item in checks)
    proof_times=[]
    def verify_progress(record):
        p=request.project().from_dict(record['project'])
        started=time.monotonic()
        previous=len(proofs)
        start_proofs([(p,dense_grid),(p,larger_grid)])
        one=measure(p,'Progress CPU validation',validation=True,grid=dense_grid,independent=True)
        two=measure(p,'Progress CPU convergence',validation=True,grid=larger_grid,independent=True)
        if one and two and len(proofs)==previous+2:
            proof_times.append(time.monotonic()-started)
        stable=convergence(one,two)
        if stable:
            record['promotion']={'grid':dense_grid,'data':one['data'],'seconds':one['seconds'],'independent':True,'sampling_converged':True}
            for row in history:
                if row['evaluation'] in (one['evaluation'],two['evaluation']):row['verified']=True
        entry={'evaluation':count,'candidate_evaluation':record['evaluation'],'elapsed_seconds':elapsed_before+time.monotonic()-start,
               'backend':'CPU','grids':[dense_grid,larger_grid],'sampling_converged':stable,'verified_merit':two['data']['merit'] if stable else None,
               'matched_merit':one['data']['merit'] if stable else None}
        verified_progress.append(entry)
        if progress and hasattr(progress,'verified'):progress.verified(count,entry['verified_merit'])
        return entry
    def time_for_search():
        # A coarse trace includes fixed setup and may use a different
        # device. Prefer actual elapsed time for a pair of CPU proofs.
        recent=[r for r in history[-16:] if r['qualified'] and not r.get('independent')]
        step=max((r['seconds'] for r in recent if r.get('grid')==policy.coarse.grid),default=0.)
        if proof_times:
            reserve=2*max(proof_times)
        else:
            per_cell=max((r['seconds']/r['grid']**2 for r in recent),default=.02/policy.coarse.grid**2)
            reserve=per_cell*2*(dense_grid**2+larger_grid**2)
        return remaining()>1.1*reserve+step

    def proposal():
        nonlocal ranked,local_ranked,acquisition_seconds
        root=best if best else initial;root_p=base if root is None else record_state(root)[0]
        if settings['structure']['enabled'] and len(records)>1 and rng.random()<settings['exploration_fraction']:
            roots=sorted(records,key=lambda r:r['data']['merit'])[:24];root=roots[int(rng.integers(len(roots)))];root_p=record_state(root)[0]
        variables=active_variables(root_p,settings,original_uids)
        key=(topology(root_p),json.dumps(variables,sort_keys=True));same=[]
        for r in records+learned:
            q,record_key=record_state(r)
            if record_key==key:same.append({**r,'optical_project':q})
        if len(project_cache)>384:
            active={id(r) for r in records+learned}
            for cached in list(project_cache):
                if cached not in active:project_cache.pop(cached)
        x=encode(root_p,variables);dimension=len(x)
        if settings['structure']['enabled'] and count%8==0:
            try:
                q,note=mutate_structure(root_p,settings['structure'],rng,request.request_id,count)
                if settings['focus_policy']=='fixed_sensor':q.sensor_distance=root_p.image_plane()-sum(s.thickness for s in q.surfaces[:-1])-q.sensor_offset
                q.validate()
                return (q,note) if optical_fingerprint(q)!=optical_fingerprint(root_p) else (None,'Unchanged structural mutation')
            except ValueError:return None,'Rejected structural mutation'
        physical_seconds=sum(row['seconds'] for row in history)
        eligible=(model is not None or settings['local_models']) and len(same)>=12
        permitted=eligible and guidance_budget.permit(physical_seconds)
        conventional=not permitted or rng.random()<settings['exploration_fraction']
        proposal_started=time.perf_counter()
        lazy=not conventional and model is None
        choices=[(i,len(v['choices'])) for i,v in enumerate(variables) if len(v.get('choices',[]))>1]
        def varied(point):
            # Glass names are categories: a small continuous step usually rounds
            # back to the same glass. Give each category a full-range mutation
            # chance, and escape a collapsed DE population without shrinking its
            # step further. Ordinary continuous proposals keep their trajectory.
            for i,size in choices:
                point[i]=(int(rng.integers(size)) if rng.random()<1/max(dimension,1)
                          else round(point[i]*(size-1)))/(size-1)
            if dimension and np.array_equal(point,x):
                if choices:
                    i,size=choices[int(rng.integers(len(choices)))];current=int(round(x[i]*(size-1)))
                    point[i]=((current+int(rng.integers(1,size)))%size)/(size-1)
                else:point=x+rng.normal(0,.1,dimension)
            point=np.where(point<0,-point,point);point=np.where(point>1,2-point,point)
            return np.clip(point,0,1)
        def materialize(point):
            q=decode(root_p,point,variables,settings['focus_policy'])
            if np.array_equal(encode(q,variables),x):raise ValueError('The selected inputs did not change')
            return q
        def candidate(point):return root_p if lazy else materialize(point)
        def selected(pool,chosen,method):
            if not lazy:return pool[chosen][0],method
            # A bad prediction must not spend an optical evaluation on the
            # unchanged incumbent. Try the selected point, then the conventional
            # members of this same pool before the other local alternatives.
            for index in [chosen,*[i for i in range(len(pool)) if i!=chosen]]:
                poll()
                try:return materialize(pool[index][1]),method if index==chosen else 'Conventional fallback'
                except ValueError:continue
            return None,'Infeasible proposal'
        pool=[]
        for _ in range(1 if conventional else 24):
            if len(same)>=4 and rng.random()<.65:
                a,b,c=rng.choice(len(same),3,replace=False);xa,xb,xc=[np.asarray(same[i]['point']) for i in (a,b,c)];mutant=xa+rng.uniform(.4,.9)*(xb-xc);mask=rng.random(dimension)<.7
                if dimension:mask[int(rng.integers(dimension))]=True
                point=np.where(mask,mutant,x)
            else:point=x+rng.normal(0,.1 if len(same)<12 else .035,dimension)
            point=np.where(point<0,-point,point);point=np.where(point>1,2-point,point);point=np.clip(point,0,1)
            point=varied(point)
            try:pool.append((candidate(point),point))
            except ValueError:continue
        if not pool:return None,'Infeasible proposal'
        method='Differential evolution'
        if not conventional and settings['local_models'] and len(same)>=20:
            # Three neighborhoods keep widely separated minima from sharing a
            # single stationary GP; changed topologies never share training data.
            centers=[]
            for record in sorted(same,key=lambda r:r['data']['merit']):
                point=np.asarray(record['point'])
                if not centers or all(np.linalg.norm(point-c)>max(.1,math.sqrt(max(dimension,1))*.08) for c in centers):centers.append(point)
                if len(centers)==3:break
            region_id=count%len(centers);center=centers[region_id];state=regions.setdefault((key,region_id),{'radius':.3,'success':0,'failure':0,'best':math.inf})
            radius=state['radius']
            neighbors=sorted(same,key=lambda r:np.linalg.norm(np.asarray(r['point'])-center))[:96]
            local=[]
            for _ in range(24):
                point=varied(np.clip(center+rng.uniform(-radius,radius,dimension),0,1))
                try:local.append((candidate(point),point))
                except ValueError:pass
            if local:pool=pool[:8]+local
            chosen,method,prior_count,local_count=rank_pool(pool,neighbors,center,radius,model,settings)
            q,method=selected(pool,chosen,method)
            cost=time.perf_counter()-proposal_started;acquisition_seconds+=cost;guidance_budget.record(cost);ranked+=prior_count;local_ranked+=local_count
            if model:
                for reason,number in getattr(model,'last_ranking',{}).get('abstentions',{}).items():abstentions[reason]=abstentions.get(reason,0)+number
            merit=best['data']['merit'];improved=merit<state['best'];state['success']=state['success']+1 if improved else 0;state['failure']=0 if improved else state['failure']+1;state['best']=merit
            if state['success']>=3:state['radius']=min(.8,radius*2);state['success']=0
            if state['failure']>=4:state['radius']=max(.01,radius/2);state['failure']=0
            return q,method
        if not conventional and model and len(pool)>1:
            chosen,method,prior_count,_=rank_pool(pool,[],x,1.,model,settings)
            cost=time.perf_counter()-proposal_started;acquisition_seconds+=cost;guidance_budget.record(cost);ranked+=prior_count
            for reason,number in getattr(model,'last_ranking',{}).get('abstentions',{}).items():abstentions[reason]=abstentions.get(reason,0)+number
            return pool[chosen][0],method
        q,method=selected(pool,0,method)
        if not conventional:
            cost=time.perf_counter()-proposal_started;acquisition_seconds+=cost;guidance_budget.record(cost)
        return q,method
    try:
        # Every candidate is compared with the starting design, so a start that
        # cannot be measured ends the run instead of spending its budget.
        if initial is None and measure(base,'Incumbent') is None:
            raise ValueError('The starting design does not meet the search settings. '+failures[-1]['reason']+'. Adjust the limit under Constraints or edit the design.')
        if settings['evaluations']>=16 and not verified_progress and initial and settings.get('verification_interval',16):verify_progress(initial)
        while count<settings['evaluations']-reserved and remaining()>0:
            poll()
            if not time_for_search():break
            p,method=proposal();measure(p,method)
            # Pair selected coarse improvements with finer measurements. All
            # conditions/models stay selected and every tier spends an evaluation.
            promote=count%16==0
            if model and best and count%8==0 and best.get('promotion') is None and hasattr(model,'fidelity_error') and guidance_budget.permit(sum(r['seconds'] for r in history)):
                begin=time.perf_counter();best['fidelity_prediction']=model.fidelity_error(record_state(best)[0],settings)
                cost=time.perf_counter()-begin;acquisition_seconds+=cost;guidance_budget.record(cost)
                promote|=best['fidelity_prediction'].get('promotion_recommended',False)
            if policy.cheap_supported and best and promote and count+2<settings['evaluations']-reserved and best.get('promotion') is None and time_for_search():
                fine=measure(record_state(best)[0],'Fidelity promotion',validation=True,grid=policy.promotion.grid)
                if fine:
                    delta=[b['value']-a['value'] for a,b in zip(best['data']['objectives'],fine['data']['objectives'])]
                    best['promotion']={'grid':policy.promotion.grid,'data':fine['data'],'seconds':fine['seconds'],'metric_delta':delta}
                    best['uncertainty']=list(map(abs,delta));promotions.append({'candidate_evaluation':best['evaluation'],'fine_evaluation':fine['evaluation'],'metric_delta':delta,'coarse_grid':best['grid'],'fine_grid':fine['grid']})
            interval=settings.get('verification_interval',16)
            if interval and best and verified_progress and count-verified_progress[-1]['evaluation']>=interval and best['evaluation']!=verified_progress[-1]['candidate_evaluation'] and count+2<settings['evaluations']-reserved and time_for_search():
                verify_progress(best)
            if count%8==0:save(final=False)
            # A bounded least-squares stage uses the same counted evaluator,
            # bounds and conditions; non-smooth/discrete/structural runs skip it.
            if not local_done and best and count>=max(8,settings['evaluations']//2) and len(variables)<=8 and not settings['structure']['enabled'] and not any(v.get('choices') for v in variables):
                local_done=True;root=request.project().from_dict(best['project']);x=encode(root,variables)
                def residual(point):
                    if count>=settings['evaluations']-reserved or not time_for_search():raise BudgetReached()
                    try:q=decode(root,point,variables,settings['focus_policy'])
                    except ValueError:q=None
                    record=measure(q,'Local least squares')
                    return record['data']['residual'] if record else np.full(sum(g.get('weight',1)>0 for g in settings['goals']),1e6)
                try:least_squares(residual,x,bounds=(np.zeros(len(x)),np.ones(len(x))),diff_step=1e-3,max_nfev=4)
                except BudgetReached:pass
        if initial and best:
            candidate=request.project().from_dict(best['project']);incumbent=request.project().from_dict(initial['project'])
            final_start=count
            final={'independent_backend':'CPU','matched_grid':dense_grid,'convergence_grid':larger_grid,
                   'sampling_converged':False,'improvement_verified':False,'checks':[],'attempts':[],
                   'reason':'Independent CPU validation has not completed.'}
            start_proofs([(incumbent,dense_grid),(candidate,dense_grid),(incumbent,larger_grid),(candidate,larger_grid)])
            # Reevaluate both at identical fidelity using an independent CPU
            # transport, then compare against a second pupil density.
            a=measure(incumbent,'Validate incumbent',validation=True,grid=dense_grid,independent=True)
            b=measure(candidate,'Validate candidate',validation=True,grid=dense_grid,independent=True)
            if not a or not b:
                status='validation_incomplete'
                rejected=[row for row in history if row['evaluation']>final_start and row.get('reason')]
                final['reason']='Independent CPU validation rejected a design: '+(' | '.join(row['reason'] for row in rejected) or 'A required measurement is unavailable.')
            else:
                matched=dense_grid;larger=larger_grid
                aa=measure(incumbent,'Convergence incumbent',validation=True,grid=larger,independent=True)
                bb=measure(candidate,'Convergence candidate',validation=True,grid=larger,independent=True)
                while True:
                    checks=convergence_checks(a,aa,'incumbent')+convergence_checks(b,bb,'candidate')
                    stable=convergence(a,aa) and convergence(b,bb)
                    final.update(matched_grid=matched,convergence_grid=larger,sampling_converged=stable,checks=checks,
                                 incumbent=aa['data'] if aa else a['data'],candidate=bb['data'] if bb else b['data'])
                    final['attempts'].append({'matched_grid':matched,'convergence_grid':larger,'sampling_converged':stable,'checks':checks})
                    if stable:
                        final['reason']='Independent CPU measurements converged at pupil grids '+str(matched)+' and '+str(larger)+'.'
                        break
                    rejected=[row for row in history if row['evaluation']>final_start and row.get('reason')]
                    if not aa or not bb:
                        final['reason']='Independent CPU validation rejected a design: '+(' | '.join(row['reason'] for row in rejected) or 'A required measurement is unavailable.')
                        break
                    failed=[item for item in checks if not item['converged']]
                    final['reason']='Pupil sampling did not converge at grids '+str(matched)+' and '+str(larger)+': '+', '.join(
                        item['design']+' '+item['label']+' changed by '+format(item['delta'],'.6g')+' '+item['units']+' (limit '+format(item['limit'],'.6g')+' '+item['units']+')' for item in failed)
                    next_grid=min(129,max(larger+4,int(larger*1.5)|1))
                    if next_grid<=larger or count+2>settings['evaluations'] or remaining()<=0:break
                    # Retain the finer measurements and add only the next pair.
                    # The tolerance, conditions, assets and acceptance rules stay unchanged.
                    a,b=aa,bb;matched=larger;larger=next_grid
                    if progress:progress(count,best['data']['merit'])
                    start_proofs([(incumbent,larger),(candidate,larger)])
                    aa=measure(incumbent,'Refinement incumbent',validation=True,grid=larger,independent=True)
                    bb=measure(candidate,'Refinement candidate',validation=True,grid=larger,independent=True)
                # A verified incumbent is useful, but returning it unchanged (or
                # an equal-merit alternative) is not a measured improvement.
                improved=bool(aa and bb and bb['data']['merit']<aa['data']['merit'] and b['data']['merit']<=a['data']['merit']+1e-12
                              and optical_fingerprint(candidate)!=optical_fingerprint(incumbent))
                final['improvement_verified']=improved and stable
                if not stable:status='validation_incomplete'
                elif improved:best['verified']=True
                else:best=initial;best['verified']=True;final['improvement_verified']=False;final['candidate']=final['incumbent']
                if stable:verified_progress.append({'evaluation':count,'candidate_evaluation':best['evaluation'],'elapsed_seconds':elapsed_before+time.monotonic()-start,'backend':'CPU','grids':[matched,larger],'sampling_converged':True,'verified_merit':final['candidate']['merit'],'matched_merit':b['data']['merit'] if improved else a['data']['merit'],'final':True})
                if stable:
                    for row in history:
                        if row['evaluation'] in [r['evaluation'] for r in (a,b,aa,bb)]:row['verified']=True
        else:status='no_feasible_candidate'
    except BudgetReached:
        status='validation_incomplete' if not best or not best.get('verified') else 'budget_reached'
        final['stop_reason']='time_budget' if remaining()<=0 else 'evaluation_budget'
        final.setdefault('reason','Independent CPU validation did not complete within the run budget.')
    except InterruptedError:
        status='validation_incomplete' if remaining()<=0 else 'cancelled'
        final['stop_reason']='time_budget' if remaining()<=0 else 'cancelled'
        final.setdefault('reason','Independent CPU validation was interrupted.')
    finally:
        proof_stop.set();proof_pool.shutdown(wait=True,cancel_futures=True)
    stored=learning.save(learned+records) if settings.get('local_learning',True) else 0
    checkpoint_data=save();candidate=request.project().from_dict(best['project']) if best else base
    front=pareto(records) if records else []
    report={'contract':1,'request_id':request.request_id,'native_abi':ABI_VERSION,'status':status,'apply_allowed':bool(best and best.get('verified') and final.get('sampling_converged') and status not in ('cancelled','validation_incomplete')),
            'physical_evaluations_this_run':getattr(evaluator,'measurements',count)+proof_measurements[0],'evaluation_cache_hits_this_run':getattr(evaluator,'cache_hits',0),
            'evaluations':count,'validation_evaluations':validation_count,'elapsed_seconds':elapsed_before+time.monotonic()-start,'budget':{'evaluations':settings['evaluations'],'seconds':settings['seconds']},'seed':settings['seed'],
            'condition_count':len(list(condition_rows(settings,base))),'initial_merit':initial['data']['merit'] if initial else None,'best_merit':best['data']['merit'] if best else None,
            'verified_merit':final.get('candidate',{}).get('merit') if best and best.get('verified') else None,'initial_verified_merit':final.get('incumbent',{}).get('merit') if best and best.get('verified') else None,
            'objectives':final.get('candidate',best['data'] if best else {}).get('objectives',[]),'constraint_findings':final.get('candidate',best['data'] if best else {}).get('constraint_findings',[]),'final_validation':final,'history':history,'rejections':failures,
            'model_provenance':model_info,'pretrained_ranked_proposals':ranked,'local_ranked_proposals':local_ranked,'acquisition_seconds':acquisition_seconds,'guidance_abstentions':abstentions,'verified_progress':verified_progress,
            'fidelity_policy':policy.describe(),'promotions':promotions,'fidelity_learning':FidelityLearning([r for r in records if best and r['variables']==best['variables']],settings).describe(),'guidance_budget':{'target_fraction':.1,'measured_fraction':acquisition_seconds/max(elapsed_before+time.monotonic()-start,1e-20),'skipped_rankings':guidance_budget.skipped,'target_passed':acquisition_seconds<=.1*(elapsed_before+time.monotonic()-start),'acquisition':'local expected fine merit gain per measured evaluation second; predictions only rank'},
            'local_learning':{'loaded_records':len(learned),'stored_records':stored,'contract_key':learning.key,'snapshot_sha256':hashlib.sha256(json.dumps(learned,sort_keys=True).encode()).hexdigest(),'error':learning.error,'labels':'measured physical transport only'},'checkpoint':checkpoint_data,
            'pareto_candidates':[{'project':r['project'],'objectives':r['data']['objectives'],'merit':r['data']['merit'],'verified':r.get('verified',False)} for r in front],
            'note':'All accepted improvements use measured transport at matching fidelity and independent CPU pupil refinement. Predictions only rank proposals. Geometry and sampling checks are finite estimates.'}
    return JitterResult(json.dumps(candidate.to_dict()),json.dumps(serial(report)))
