"""Offline physical-unit ensemble ranking with explicit coverage/abstention."""
import hashlib,json,time
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile
import numpy as np
from .jitter_descriptor import descriptor_many,HEADS,physical,family_name,SCALES
from .jitter_contract import condition_rows
from .optimize import operand_error


def tree_predict(x,w,member,needed=None):
    heads=w[f'tree_head_{member}'];chosen=np.ones(len(heads),bool) if needed is None else np.isin(heads,needed);heads=heads[chosen]
    feature_table=w[f'tree_feature_{member}'][chosen];threshold=w[f'tree_threshold_{member}'][chosen]
    left_table=w[f'tree_left_{member}'][chosen];right_table=w[f'tree_right_{member}'][chosen];value_table=w[f'tree_value_{member}'][chosen]
    columns=np.arange(len(heads))[None,:];nodes=np.zeros((len(x),len(heads)),np.int32)
    for _ in range(int(w[f'tree_depth_{member}'])):
        feature=feature_table[columns,nodes];leaf=feature<0
        left=x[np.arange(len(x))[:,None],np.maximum(feature,0)]<=threshold[columns,nodes]
        nodes=np.where(leaf,nodes,np.where(left,left_table[columns,nodes],right_table[columns,nodes]))
    values=value_table[columns,nodes];result=np.tile(w[f'tree_base_{member}'],(len(x),1))
    for h in range(len(HEADS)):result[:,h]+=values[:,heads==h].sum(1)
    return result


class BroadGuidance:
    def __init__(self,path):
        self.path=Path(path);self.metadata=json.loads((self.path/'metadata.json').read_text(encoding='utf-8'));raw=(self.path/'weights.npz').read_bytes()
        if hashlib.sha256(raw).hexdigest()!=self.metadata['weights_sha256']:raise ValueError('Bundled optimizer model checksum mismatch')
        if self.metadata['descriptor_version']!=2 or self.metadata['heads']!=list(HEADS):raise ValueError('Unsupported broad model contract')
        # NPZ indexing decompresses a member on each lookup. Materialize once;
        # tree traversal and repeated local corrections use resident NumPy arrays.
        try:
            with np.load(BytesIO(raw),allow_pickle=False) as archive:self.weights={name:archive[name] for name in archive.files}
        except (BadZipFile,EOFError,TypeError) as error:raise ValueError('Incomplete or invalid optimizer archive') from error
        self.validate_weights()
        self.last_ranking={};self.ranking_cache={};self.vector_cache={}
    def validate_weights(self):
        from .jitter_descriptor import MAX_SURFACES,SURFACE_FEATURES
        w=self.weights;features=MAX_SURFACES*SURFACE_FEATURES+11;heads=len(HEADS)
        if self.metadata.get('analytic_prior') not in (None,'paraxial_v1') or self.metadata.get('analytic_prior') and self.metadata.get('target','').startswith('signed'):
            raise ValueError('Unsupported optimizer residual prior')
        try:
            for array in w.values():
                if array.dtype.kind not in 'fiu' or not np.isfinite(array).all():raise ValueError('Nonfinite or unsupported optimizer weights')
            for name,size in [('x_mean',features),('x_scale',features),('coverage_low',features),('coverage_high',features),
                              ('y_mean',heads),('y_scale',heads),('uncertainty_floor',heads),('uncertainty_multiplier',heads)]:
                if w[name].shape!=(size,):raise ValueError('Optimizer weight dimensions do not match the descriptor')
            if np.any(w['x_scale']<=0) or np.any(w['y_scale']<=0) or np.any(w['uncertainty_floor']<0) or np.any(w['uncertainty_multiplier']<1) or np.any(w['coverage_low']>w['coverage_high']):raise ValueError('Invalid optimizer scaling, coverage or uncertainty')
            members=self.metadata['ensemble_members'];architecture=self.metadata['architecture']
            if not isinstance(members,int) or isinstance(members,bool) or not 1<=members<=8 or architecture not in ('residual_mlp','boosted_trees'):raise ValueError('Unsupported optimizer architecture')
            for member in range(members):
                if architecture=='residual_mlp':
                    width=w[f'b1_{member}'].size
                    for name,shape in [('w1',(features,width)),('b1',(width,)),('w2',(width,heads)),('b2',(heads,)),('skip',(features,heads))]:
                        if w[f'{name}_{member}'].shape!=shape:raise ValueError('Invalid optimizer network dimensions')
                else:
                    table=w[f'tree_feature_{member}'];shape=table.shape
                    if table.ndim!=2 or not shape[0] or not shape[1]:raise ValueError('Invalid optimizer tree dimensions')
                    for name in ('threshold','left','right','value'):
                        if w[f'tree_{name}_{member}'].shape!=shape:raise ValueError('Inconsistent optimizer tree tables')
                    if table.dtype.kind not in 'iu' or np.any(table < -1) or np.any(table>=features):raise ValueError('Invalid optimizer tree features')
                    for name in ('left','right'):
                        nodes=w[f'tree_{name}_{member}']
                        if nodes.dtype.kind not in 'iu' or np.any(nodes<0) or np.any(nodes>=shape[1]):raise ValueError('Invalid optimizer tree branches')
                    columns=w[f'tree_head_{member}'];depth=w[f'tree_depth_{member}']
                    if columns.shape!=(shape[0],) or columns.dtype.kind not in 'iu' or np.any(columns<0) or np.any(columns>=heads) or w[f'tree_base_{member}'].shape!=(heads,) or depth.shape!=() or depth.dtype.kind not in 'iu' or not 1<=int(depth)<=64:raise ValueError('Invalid optimizer tree heads or depth')
        except (KeyError,TypeError,IndexError) as error:raise ValueError('Incomplete or invalid optimizer weights') from error
    def vectors(self,p,conditions):
        from .fingerprints import optical_fingerprint
        key=(optical_fingerprint(p),tuple((c['zoom'],c['distance'],tuple(c['field']),c['wavelength'],tuple(sorted(c.get('controls',{}).items()))) for c in conditions))
        if key not in self.vector_cache:
            if len(self.vector_cache)>=256:self.vector_cache.clear()
            a=descriptor_many(p,conditions);a.setflags(write=False);self.vector_cache[key]=a
        return self.vector_cache[key]
    def coverage(self,p,settings):
        bounds=self.metadata['coverage']
        # Version-2 descriptors contain three material bands but no independent
        # analysis reference. The bundled corpus's focal/feasibility labels use
        # the fixed reference below; a changed reference needs its own model.
        reference=self.metadata.get('analysis_reference_wavelength_um',.5875618)
        if p.analysis.get('reference_wavelength',.5875618)!=reference:return False,'The analysis reference wavelength is outside this model training contract.'
        if not bounds['surfaces'][0]<=len(p.surfaces)<=bounds['surfaces'][1]:return False,'Surface count is outside trained coverage.'
        if any(p.physics.get(k) for k in ('coatings','polarization','absorption','thermal','radiometry')) or p.barrel.get('enabled'):return False,'Physical weighting or barrel models have no qualified pretrained heads.'
        supported=set(HEADS)|{'squeeze','chromatic_displacement','polychromatic_rms','field_curvature'}
        measured=set(self.metadata.get('measured_heads',HEADS))
        dependencies={'squeeze':{'focal_length','focal_length_y'},'chromatic_displacement':{'centroid_x','centroid_y'},
                      'polychromatic_rms':{'rms_spot','centroid_x','centroid_y'},'field_curvature':{'rms_focus'}}
        for goal in settings['goals']:
            if goal.get('weight',1)<=0:continue
            if goal['type'] not in supported or goal['type']=='field_curvature' and goal.get('criterion','circle')!='rms':return False,'A selected goal has no qualified pretrained head; circle focus, wave/image/flare use measured local search.'
            if not (dependencies.get(goal['type'],{goal['type']})|{'feasibility'})<=measured:return False,'A selected goal has no measured pretrained head in this corpus.'
        if settings['structure']['enabled']:return False,'Structural changes use separate measured local models.'
        conditions=list(condition_rows(settings,p))
        if any(abs(v)>bounds['field_limit_deg'] for c in conditions for v in c['field']):return False,'Field angle exceeds trained coverage.'
        if any(not bounds['wavelength_um'][0]<=c['wavelength']<=bounds['wavelength_um'][1] for c in conditions):return False,'Wavelength exceeds trained coverage.'
        if any(not bounds['distance_mm'][0]<=c['distance']<=bounds['distance_mm'][1] and not (np.isinf(c['distance']) and bounds['infinity']) for c in conditions):return False,'Subject distance exceeds trained coverage.'
        try:vectors=self.vectors(p,conditions)
        except (ValueError,OverflowError):return False,'The physical descriptor is unavailable.'
        lo=self.weights['coverage_low'];hi=self.weights['coverage_high'];span=hi-lo;active=span>1e-6
        if np.any(abs(vectors[:,~active]-lo[~active])>1e-5) or np.any(vectors[:,active]<lo[active]-.2*span[active]) or np.any(vectors[:,active]>hi[active]+.2*span[active]):return False,'The resolved prescription or alignment is unfamiliar to the ensemble.'
        return True,''
    def admission(self,p,settings):
        covered,reason=self.coverage(p,settings);family=family_name(p);qualified=family in self.metadata.get('admitted_families',[])
        return {'enabled':covered and (qualified or settings.get('experimental_guidance',False)),'covered':covered,'experimental':not qualified,'family':family,
                'reason':reason or ('This family passed independent search admission.' if qualified else 'Broad model is experimental; this family has not passed both verified search targets.'),
                **{k:self.metadata[k] for k in ('model_id','weights_sha256','training_records','held_out_families','qualification')}}
    def predict_members(self,vectors,needed=None):
        w=self.weights;x=(np.asarray(vectors,np.float32)-w['x_mean'])/w['x_scale'];predictions=[]
        prior=0.
        if self.metadata.get('analytic_prior')=='paraxial_v1':
            from .jitter_paraxial_prior import transformed_prior
            prior=transformed_prior(vectors)
        for member in range(self.metadata['ensemble_members']):
            if self.metadata['architecture']=='residual_mlp':
                y=np.tanh(x@w[f'w1_{member}']+w[f'b1_{member}'])@w[f'w2_{member}']+w[f'b2_{member}']+x@w[f'skip_{member}']
            else:y=tree_predict(x,w,member,needed)
            raw=y*w['y_scale']+w['y_mean']+prior
            predictions.append(np.sinh(np.clip(raw,-18,18))*SCALES if self.metadata.get('target','').startswith('signed') else physical(raw))
        return np.asarray(predictions)
    def predict(self,vectors):
        members=self.predict_members(vectors);w=self.weights
        return members.mean(0),(members.std(0)+w['uncertainty_floor'])*w['uncertainty_multiplier']
    def fidelity_error(self,p,settings):
        """Qualified heads schedule a counted promotion, never change a score."""
        from .jitter_metrics import matches
        folder=self.path/'fidelity';path=folder/'metadata.json'
        if not path.is_file():return {'enabled':False,'reason':'No paired-fidelity ensemble.'}
        metadata=json.loads(path.read_text(encoding='utf-8'));heads=metadata.get('qualified_heads',[])
        goals=[g for g in settings['goals'] if g.get('weight',1)>0 and g['type'] in heads]
        if not goals:return {'enabled':False,'reason':'Selected goals have no qualified error head.','qualified_heads':heads}
        if not hasattr(self,'error_model'):self.error_model=BroadGuidance(folder)
        covered,reason=self.error_model.coverage(p,settings)
        if not covered:return {'enabled':False,'reason':reason,'qualified_heads':heads}
        conditions=list(condition_rows(settings,p));needed=[HEADS.index(g['type']) for g in goals]
        members=self.error_model.predict_members(self.error_model.vectors(p,conditions),needed)
        mean=members.mean(0);error=(members.std(0)+self.error_model.weights['uncertainty_floor'])*self.error_model.weights['uncertainty_multiplier'];rows=[]
        for goal in goals:
            index=HEADS.index(goal['type']);mask=[matches(c,goal) for c in conditions]
            if not any(mask):continue
            # Worst-case goals may change their active field between tiers.
            risk=float(np.max(abs(mean[mask,index])+error[mask,index])) if goal.get('reduction')=='worst' else float(np.mean(abs(mean[mask,index])+error[mask,index]))
            rows.append({'type':goal['type'],'mean_delta':float(mean[mask,index].mean()),'uncertainty':float(error[mask,index].mean()),'normalized_risk':risk/goal.get('tolerance',1)})
        return {'enabled':bool(rows),'model_id':metadata['model_id'],'weights_sha256':metadata['weights_sha256'],'metrics':rows,'promotion_recommended':any(r['normalized_risk']>1 for r in rows),'qualification':'held-out improvement over zero correction and calibrated interval coverage; search admission remains separate'}
    def rank_many(self,projects,settings):
        from .fingerprints import optical_fingerprint
        begin=time.perf_counter()
        # Goal editors and API callers can reuse a mutable settings dictionary.
        # Its current content, including selectors, defines the ranking request.
        digest=hashlib.sha256(json.dumps(settings,sort_keys=True).encode()).hexdigest()
        keys=[(digest,optical_fingerprint(p)) for p in projects]
        missing=[i for i,key in enumerate(keys) if key not in self.ranking_cache]
        stats={'ranked':0,'abstentions':{}}
        if missing:
            values=self._rank_many([projects[i] for i in missing],settings);stats=self.last_ranking.copy()
            for i,value in zip(missing,values):self.ranking_cache[keys[i]]=value
        result=[self.ranking_cache[key] for key in keys]
        self.last_ranking={**stats,'ranked':sum(v is not None for v in result),'cache_hits':len(keys)-len(missing),'seconds':time.perf_counter()-begin}
        if len(self.ranking_cache)>4096:self.ranking_cache.clear()
        return result
    def _rank_many(self,projects,settings):
        from .jitter_metrics import matches
        begin=time.perf_counter();vectors=[];sections=[];rows=[];requested_counts=[];abstentions={}
        for p in projects:
            covered,reason=self.coverage(p,settings)
            if not covered:sections.append(None);rows.append([]);requested_counts.append(0);abstentions[reason]=abstentions.get(reason,0)+1;continue
            conditions=list(condition_rows(settings,p));extra=[]
            for c in conditions:
                for g in settings['goals']:
                    if g['type']=='field_curvature':
                        center={**c,'field':g.get('reference_field',[0,0])}
                        if center not in conditions and center not in extra:extra.append(center)
            start=len(vectors);vectors.extend(self.vectors(p,conditions+extra));sections.append(slice(start,len(vectors)));rows.append(conditions+extra);requested_counts.append(len(conditions))
        if not vectors:
            self.last_ranking={'seconds':time.perf_counter()-begin,'ranked':0,'abstentions':abstentions};return [None]*len(projects)
        needed={len(HEADS)-1}
        for g in settings['goals']:
            if g.get('weight',1)<=0:continue
            kind=g['type']
            if kind in HEADS:needed.add(HEADS.index(kind))
            elif kind=='squeeze':needed.update([1,2])
            elif kind=='chromatic_displacement':needed.update([6,7])
            elif kind=='polychromatic_rms':needed.update([0,6,7])
            elif kind=='field_curvature':needed.add(10)
        members=self.predict_members(vectors,sorted(needed));scores=[];spreads=[]
        for section,conditions,requested in zip(sections,rows,requested_counts):
            if section is None:scores.append(None);spreads.append(None);continue
            part=members[:,section,:];average=part.mean(0)
            interval=(part.std(0)+self.weights['uncertainty_floor'])*self.weights['uncertainty_multiplier']
            part=np.concatenate([part,(average+interval)[None],(average-interval)[None]])
            part[:,:,[3,4,-1]]=np.clip(part[:,:,[3,4,-1]],0,1)
            merits=np.zeros(len(part));blocked=False
            for g in settings['goals']:
                if g.get('weight',1)<=0:continue
                kind=g['type'];mask=np.array([i<requested and matches(c,g) for i,c in enumerate(conditions)]);value=None
                if kind in HEADS:value=part[:,:,HEADS.index(kind)]
                elif kind=='squeeze':value=part[:,:,2]/np.maximum(abs(part[:,:,1]),1e-9)
                elif kind in ('chromatic_displacement','polychromatic_rms'):
                    # Only selected conditions contribute spectral groups.
                    # Group once instead of rescanning every condition for each
                    # wavelength, which also created empty excluded groups.
                    groups={};value=np.zeros(part.shape[:2])
                    for i in np.flatnonzero(mask):
                        c=conditions[i];key=(c['zoom'],c['distance'],tuple(c['field']),tuple(sorted(c['controls'].items())))
                        groups.setdefault(key,[]).append(i)
                    for selected in groups.values():
                        pts=part[:,selected,6:8]
                        if kind=='chromatic_displacement':v=np.linalg.norm(pts[:,:,None,:]-pts[:,None,:,:],axis=3).max((1,2))
                        else:v=np.sqrt(np.mean(part[:,selected,0]**2+np.sum((pts-pts.mean(1)[:,None,:])**2,axis=2),axis=1))
                        value[:,selected]=v[:,None]
                elif kind=='field_curvature':
                    center=[]
                    for c in conditions:
                        target={**c,'field':g.get('reference_field',[0,0])};center.append(conditions.index(target))
                    value=part[:,:,10]-part[:,center,10]
                selected=value[:,mask]
                if not selected.shape[1]:blocked=True;break
                errors=np.array([[operand_error(v,g)/g.get('tolerance',1) for v in line] for line in selected])
                if g.get('reduction')=='worst':err=np.max(abs(errors),axis=1)
                else:err=np.array([operand_error(v,g)/g.get('tolerance',1) for v in selected.mean(1)])
                merits+=g.get('weight',1)*err**2
            if blocked:scores.append(None);spreads.append(None);continue
            # Prediction variance never edits irradiance or optical measurements.
            penalty=1e3*(1-part[:,:,-1].min(1));mean=float(np.mean(merits+penalty));spread=float(np.std(merits))
            scores.append(mean+.15*spread);spreads.append(spread)
        self.last_ranking={'seconds':time.perf_counter()-begin,'ranked':sum(v is not None for v in scores),'abstentions':abstentions,'merit_spread':spreads}
        return scores
    def rank(self,p,settings):return self.rank_many([p],settings)[0]
