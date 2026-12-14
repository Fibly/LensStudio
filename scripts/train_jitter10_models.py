"""Training-only comparison of residual neural and boosted-tree ensembles."""
import hashlib,json,time
from pathlib import Path
import numpy as np
from studio.jitter_descriptor import HEADS,transformed,physical


def head_statistics(y,mask,selected):
    """Missing labels cannot contaminate other heads or create NaN weights."""
    values=[y[selected&mask[:,h],h] for h in range(len(HEADS))]
    return (np.array([v.mean() if len(v) else 0. for v in values]),
            np.array([max(.1,v.std()) if len(v) else 1. for v in values]))


def predict_trees(x,w,member):
    nodes=np.zeros((len(x),len(w[f'tree_head_{member}'])),np.int32);columns=np.arange(nodes.shape[1])[None,:]
    for _ in range(int(w[f'tree_depth_{member}'])):
        feat=w[f'tree_feature_{member}'][columns,nodes];threshold=w[f'tree_threshold_{member}'][columns,nodes]
        leaf=feat<0;chosen=x[np.arange(len(x))[:,None],np.maximum(feat,0)]<=threshold
        nodes=np.where(leaf,nodes,np.where(chosen,w[f'tree_left_{member}'][columns,nodes],w[f'tree_right_{member}'][columns,nodes]))
    value=w[f'tree_value_{member}'][columns,nodes];heads=w[f'tree_head_{member}'];output=np.tile(w[f'tree_base_{member}'],(len(x),1))
    for head in range(len(HEADS)):output[:,head]+=value[:,heads==head].sum(1)
    return output


def train(path,output,epochs,*,delta=False,verbose=True,export_candidates=False,analytic_prior=False):
    from scripts.model_staging import output_directory,reference_wavelength
    output=output_directory(output)
    if delta and analytic_prior:raise ValueError('A paraxial metric prior cannot be used for fidelity deltas')
    from threadpoolctl import threadpool_limits
    count=sum(1 for _ in path.open())
    if not count:raise ValueError('The training corpus is empty')
    first=json.loads(next(path.open()))
    x=np.empty((count,len(first['descriptor'])),np.float32);raw=np.empty((count,len(HEADS)),np.float32);mask=np.empty(raw.shape,bool)
    split=np.empty(count,dtype='U10');families=np.empty(count,np.int32);analysis_reference=None
    for i,line in enumerate(path.open()):
        row=json.loads(line);x[i]=row['descriptor'];raw[i]=(row.get('metric_delta') or [0.]*len(HEADS)) if delta else row['metrics'];mask[i]=np.asarray(row.get('delta_mask',row['mask']))&(row.get('metric_delta') is not None) if delta else row['mask'];families[i]=row['family']
        analysis_reference=reference_wavelength(row,analysis_reference)
        from train_jitter10 import split_family
        split[i]=split_family(row['family'])
        if row.get('split',split[i])!=split[i]:raise ValueError('A prescription family crossed its frozen split')
    if not np.isfinite(x).all():raise ValueError('The corpus has nonfinite descriptors')
    mask&=np.isfinite(raw);raw=np.where(mask,raw,0.)
    from studio.jitter_descriptor import SCALES
    full_y=(np.arcsinh(raw/SCALES) if delta else transformed(raw)).astype(np.float32)
    prior=0.
    if analytic_prior:
        from studio.jitter_paraxial_prior import transformed_prior
        prior=transformed_prior(x)
    y=(full_y-prior).astype(np.float32)
    train_ids=np.flatnonzero(split=='train');val=split=='validation';test=split=='test';valid=mask[:,0]
    if not len(train_ids) or not val.any() or not test.any():raise ValueError('Training, calibration and held-out families are all required')
    supported=[h for h in range(len(HEADS)) if mask[train_ids,h].any() and mask[val,h].any()]
    mean=x[train_ids].mean(0);scale=np.maximum(x[train_ids].std(0),.002);ym,ys=head_statistics(y,mask,split=='train')
    xn=(x-mean)/scale;yn=(y-ym)/ys
    base={'x_mean':mean,'x_scale':scale,'y_mean':ym,'y_scale':ys,'coverage_low':x[train_ids].min(0),'coverage_high':x[train_ids].max(0)}
    artifacts={};predictions={};comparisons={};members=3
    with threadpool_limits(limits=1):
        for architecture in ('residual_mlp','boosted_trees'):
            weights=dict(base);preds=[];begin=time.perf_counter()
            for member in range(members):
                rng=np.random.default_rng(3842+member)
                ids=rng.choice(train_ids,len(train_ids),replace=True)
                if architecture=='residual_mlp':
                    width=96;w1=rng.normal(0,1/np.sqrt(x.shape[1]),(x.shape[1],width)).astype(np.float32);b1=np.zeros(width,np.float32)
                    w2=rng.normal(0,.02,(width,len(HEADS))).astype(np.float32);b2=np.zeros(len(HEADS),np.float32)
                    # A linear residual path stabilizes signed focus and centroid heads.
                    ws=np.zeros((x.shape[1],len(HEADS)),np.float32);params=[w1,b1,w2,b2,ws];m=[np.zeros_like(v) for v in params];v=[np.zeros_like(v) for v in params];step=0
                    for epoch in range(epochs):
                        for batch in np.array_split(rng.permutation(ids),max(1,len(ids)//256)):
                            z=xn[batch];h=np.tanh(z@w1+b1);out=(h@w2+b2+z@ws-yn[batch])*mask[batch]
                            out=np.clip(out,-4,4)*2/len(batch);hidden=(out@w2.T)*(1-h*h)
                            grads=[z.T@hidden,hidden.sum(0),h.T@out,out.sum(0),z.T@out];step+=1
                            for i,(p,g) in enumerate(zip(params,grads)):
                                g=np.clip(g,-5,5);m[i]=.9*m[i]+.1*g;v[i]=.999*v[i]+.001*g*g;p-=.001*(m[i]/(1-.9**step))/(np.sqrt(v[i]/(1-.999**step))+1e-8)
                    for key,value in zip(('w1','b1','w2','b2','skip'),params):weights[f'{key}_{member}']=value
                    pred=(np.tanh(xn@w1+b1)@w2+b2+xn@ws)*ys+ym
                else:
                    from sklearn.ensemble import HistGradientBoostingRegressor
                    trees=[];heads=[];baselines=[];sk_predictions=[]
                    for head in range(len(HEADS)):
                        selected=ids[mask[ids,head]]
                        if not len(selected):
                            # Export a constant leaf for an unsupported head;
                            # runtime coverage explicitly abstains from using it.
                            leaf=np.zeros(1,dtype=[('is_leaf','u1'),('feature_idx','i4'),('num_threshold','f8'),('left','i4'),('right','i4'),('value','f8')]);leaf['is_leaf']=1
                            trees.append(leaf);heads.append(head);baselines.append(0.);sk_predictions.append(np.zeros(min(128,len(xn))))
                            continue
                        model=HistGradientBoostingRegressor(max_iter=60,max_leaf_nodes=15,max_depth=5,learning_rate=.09,l2_regularization=2.,min_samples_leaf=20,early_stopping=False,random_state=3842+member)
                        model.fit(xn[selected],yn[selected,head]);baselines.append(float(model._baseline_prediction[0,0]))
                        sk_predictions.append(model.predict(xn[:128]))
                        for step in model._predictors:
                            node=step[0].nodes;trees.append(node);heads.append(head)
                    size=max(len(n) for n in trees);shape=(len(trees),size)
                    for key in ('feature','threshold','left','right','value'):weights[f'tree_{key}_{member}']=np.zeros(shape,np.float64 if key in ('threshold','value') else np.int32)
                    for i,node in enumerate(trees):
                        n=len(node);weights[f'tree_feature_{member}'][i,:n]=np.where(node['is_leaf'],-1,node['feature_idx'])
                        for key,field in [('threshold','num_threshold'),('left','left'),('right','right'),('value','value')]:weights[f'tree_{key}_{member}'][i,:n]=node[field]
                    weights[f'tree_head_{member}']=np.array(heads,np.int32);weights[f'tree_base_{member}']=np.array(baselines);weights[f'tree_depth_{member}']=np.array(6)
                    np.testing.assert_allclose(predict_trees(xn[:128],weights,member),np.array(sk_predictions).T,atol=1e-7,rtol=1e-7)
                    # Keep peak memory bounded for final 100k predictions.
                    pred=np.concatenate([predict_trees(batch,weights,member) for batch in np.array_split(xn,max(1,len(xn)//256))])*ys+ym
                preds.append(pred+prior)
                print(f'{architecture} member {member+1}/{members}',flush=True)
            predictions[architecture]=np.asarray(preds);artifacts[architecture]=weights
            average=np.mean(preds,axis=0);per_head=[]
            for head in range(len(HEADS)):
                selected=val&mask[:,head];per_head.append(float(np.mean(((average[selected,head]-full_y[selected,head])/ys[head])**2)) if selected.any() else None)
            from scipy.stats import spearmanr
            ranks=[]
            for head in range(len(HEADS)):
                selected=val&mask[:,head]
                ranks.append(float(spearmanr(average[selected,head],full_y[selected,head]).statistic) if selected.sum()>2 and np.ptp(average[selected,head])>0 and np.ptp(full_y[selected,head])>0 else None)
            comparisons[architecture]={'validation_normalized_mse':per_head,'calibration_head_ranking':ranks,'mean_validation_mse':float(np.mean([per_head[h] for h in supported])) if supported else 1e30,'training_seconds':time.perf_counter()-begin}
            print(json.dumps({architecture:comparisons[architecture]}),flush=True)
    def emit(selected,output):
        weights=artifacts[selected].copy();pred=predictions[selected]
        # Calibration families are never fit. Convert each member BEFORE measuring
        # uncertainty so signed/nonlinear heads use the same physical units.
        members_physical=np.sinh(np.clip(pred,-18,18))*SCALES if delta else physical(pred);avg=members_physical.mean(0);spread=members_physical.std(0);calibration=[]
        for h in range(len(HEADS)):
            ids=val&mask[:,h];floor=max(1e-5,float(np.quantile(abs(raw[ids,h]-avg[ids,h]),.5))) if ids.any() else float(SCALES[h])
            weights.setdefault('uncertainty_floor',np.zeros(len(HEADS)))[h]=floor
            calibration.append(float(max(1.,np.quantile(abs(raw[ids,h]-avg[ids,h])/(spread[ids,h]+floor),.9))) if ids.any() else 1.)
        weights['uncertainty_multiplier']=np.array(calibration)
        output.mkdir(parents=True,exist_ok=True);np.savez_compressed(output/'weights.npz',**weights)
        sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
        metadata={'model_id':f'lens-studio-broad-v2-{count}','descriptor_version':2,'analysis_reference_wavelength_um':analysis_reference,'architecture':selected,'heads':list(HEADS),'ensemble_members':members,
                  'training_records':len(train_ids),'corpus_records':count,'qualified_objective_records':int(valid.sum()),'head_record_counts':{head:int(mask[:,h].sum()) for h,head in enumerate(HEADS)},'measured_heads':[HEADS[h] for h in supported],'feasible_records':int((raw[:,-1]>0).sum()),
                  'training_families':sorted(set(families[split=='train'].tolist())),'calibration_families':sorted(set(families[val].tolist())),'held_out_families':sorted(set(families[test].tolist())),
                  'weights_sha256':sha(output/'weights.npz'),'corpus_sha256':sha(path),'generator_source_sha256':sha(Path(__file__).with_name('train_jitter10.py')),
                  'trainer_source_sha256':sha(Path(__file__)),'solver':'FP64 physical CPU transport; measured sampling tiers and per-head masks in the corpus; geometry and numerical evidence retained',
                  'training':'Three bootstrap members; residual NumPy tanh MLP versus histogram boosted trees; NumPy export independently checked against training inference',
                  'split':'192 independent generated prescription families; all perturbations/conditions in one fixed train/calibration/test split; bundled studies acceptance-only',
                  'coverage':{'surfaces':[2,32],'field_limit_deg':12.,'wavelength_um':[.4861327,.6562725],'distance_mm':[700.,10000.],'infinity':True,'families':['ordinary','aspheric','anamorphic']},
                  'performance_admitted':False,'admitted_families':[],'qualification':{'comparison':comparisons,'selection':'Calibration-family measured-head normalized error; test families excluded from selection',
                      'test_normalized_mse':[float(np.mean(((pred.mean(0)[test&mask[:,h],h]-full_y[test&mask[:,h],h])/ys[h])**2)) if (test&mask[:,h]).any() else None for h in range(len(HEADS))]},
                  'limits':'Prediction qualification does not establish search acceleration. Wave/image/flare, circle best focus, physical weighting and barrel heads abstain. Unfamiliar descriptors abstain. Independent CPU finalists remain mandatory.'}
        if analytic_prior:
            metadata.update(analytic_prior='paraxial_v1')
            metadata['training']+='; transformed residuals around a first-order unvignetted optical prior'
        if delta:
            error=[float(np.mean((avg[val&mask[:,h],h]-raw[val&mask[:,h],h])**2)) if (val&mask[:,h]).any() else 1e30 for h in range(len(HEADS))]
            zero=[float(np.mean(raw[val&mask[:,h],h]**2)) if (val&mask[:,h]).any() else 0. for h in range(len(HEADS))]
            covered=[float(np.mean(abs(avg[val&mask[:,h],h]-raw[val&mask[:,h],h])<=(spread[val&mask[:,h],h]+weights['uncertainty_floor'][h])*weights['uncertainty_multiplier'][h])) if (val&mask[:,h]).any() else 0. for h in range(len(HEADS))]
            metadata.update(model_id=f'lens-studio-fidelity-error-v3-{count}',target='signed fine31-minus-coarse11 physical metrics',
                            qualified_heads=[head for head,a,b,c in zip(HEADS,error,zero,covered) if b>1e-12 and a<=b*.95 and c>=.8])
            metadata['qualification'].update(calibration_physical_mse=error,zero_correction_mse=zero,interval_coverage=covered)
        manifest=path.parent/'generation.json'
        if manifest.is_file():
            metadata.update(model_id=f'lens-studio-{"fidelity" if delta else "broad"}-v4-{count}-{selected}',generation=json.loads(manifest.read_text()),generation_manifest_sha256=sha(manifest))
        if analytic_prior:metadata['model_id']+='-paraxial-v1'
        coverage=[float(np.mean(abs(avg[test&mask[:,h],h]-raw[test&mask[:,h],h])<=(spread[test&mask[:,h],h]+weights['uncertainty_floor'][h])*weights['uncertainty_multiplier'][h])) if (test&mask[:,h]).any() else None for h in range(len(HEADS))]
        metadata['qualification']['held_out_physical_interval_coverage']=coverage
        (output/'metadata.json').write_text(json.dumps(metadata,indent=2))
        from studio.jitter_guidance2 import BroadGuidance
        runtime=BroadGuidance(output).predict_members(x[:128])
        np.testing.assert_allclose(runtime,members_physical[:,:128],rtol=1e-5,atol=1e-7)
        metadata['qualification']['export_runtime_inference_parity']={'passed':True,'vectors':min(128,len(x)),'members':members,'rtol':1e-5,'atol':1e-7}
        (output/'metadata.json').write_text(json.dumps(metadata,indent=2))
        (output/'PROVENANCE.md').write_text(f'# Broad Jitter model v2\n\n{count:,} physically measured records; {int(valid.sum()):,} converged objective records.\n\nSelected: {selected}. Corpus SHA256: {metadata["corpus_sha256"]}.\n\nComplete-family split and model comparison are in metadata.json. This artifact is experimental until each lens family passes the held-out time-to-verified-merit and merit gates. No predicted labels or acceptance study prescriptions were used in training.\n')
        if verbose:print(json.dumps({'model':str(output),'architecture':selected,'qualified_records':metadata['qualified_objective_records']},indent=2),flush=True)
        return metadata
    selected=min(comparisons,key=lambda name:comparisons[name]['mean_validation_mse'])
    metadata=emit(selected,output)
    if export_candidates:
        for architecture in comparisons:
            emit(architecture,output/'candidates'/architecture)
    return metadata
