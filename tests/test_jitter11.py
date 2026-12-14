import numpy as np
from studio.model import example

def test_condition_batch_descriptors_preserve_resolved_zoom_focus_alignment():
    from studio.jitter_descriptor import descriptor,descriptor_many
    p=example('Counterrotating anamorphic study');p.surfaces[0].decenter=[.1,.03,0.]
    conditions=[dict(zoom=z,distance=d,field=[x,y],wavelength=w,controls={}) for z,d,x,y,w in [(0,1000,2,1,.55),(.7,2000,-3,1,.65),(.7,2000,2,-4,.48),(0,np.inf,0,0,.55)]]
    np.testing.assert_array_equal(descriptor_many(p,conditions),np.asarray([descriptor(p,c) for c in conditions]))

def test_fidelity_floor_and_guidance_credit():
    from studio.jitter_fidelity import FidelityPolicy,GuidanceBudget
    from studio.jitter_contract import JitterRequest
    settings=JitterRequest.create(example()).settings;policy=FidelityPolicy(settings)
    assert [f.grid for f in [policy.coarse,policy.promotion,policy.validation,policy.convergence]]==[11,21,31,47]
    budget=GuidanceBudget();assert not budget.permit(.01) and budget.permit(.2)
    budget.record(.02);assert not budget.permit(.2) and budget.permit(.4)

def test_private_catalog_shares_clones_but_preserves_user_snapshot():
    from studio.jitter_snapshot import capture_catalog
    from studio.jitter_contract import JitterRequest
    live=example();before=live.to_dict();p=capture_catalog(JitterRequest.create(live).project());q=p.clone()
    assert q.materials is p.materials and q.materials is not live.materials
    q.surfaces[0].radius+=1
    assert p.surfaces[0].radius==live.surfaces[0].radius and live.to_dict()==before
    restored=live.from_dict(q.to_dict());assert restored.materials is not q.materials

def test_catalog_index_and_dispersion_edits_do_not_change_other_candidates():
    from studio.jitter_snapshot import capture_catalog
    from studio.jitter_registry import put_value
    p=capture_catalog(example());first=p.clone();second=p.clone();name=p.surfaces[0].material
    put_value(first,{'material':name,'property':'index'},.01)
    put_value(second,{'material':name,'property':'dispersion'},.002)
    assert p.materials[name].index_offset==p.materials[name].dispersion_offset==0.
    assert first.materials[name].index_offset==.01 and first.materials[name].dispersion_offset==0.
    assert second.materials[name].index_offset==0. and second.materials[name].dispersion_offset==.002
    descendant=first.clone();put_value(descendant,{'material':name,'property':'index'},.02)
    assert first.materials[name].index_offset==.01 and descendant.materials[name].index_offset==.02

def test_derived_glass_offsets_preserve_captured_baseline_across_conditions():
    from studio.jitter_snapshot import capture_catalog
    p=example();name=p.surfaces[0].material
    p.links=[{'target':{'material':name,'property':'index'},'expression':'r/(50*mm)*.01','inputs':{'r':{'surface_uid':p.surfaces[0].uid,'property':'radius'}}}]
    p.validate();p=capture_catalog(p);before=p.to_dict();q=p.clone()
    q.surfaces[0].radius=75.;q.validate()
    assert q.materials[name].index_offset==.015 and p.to_dict()==before

def test_cheap_evaluations_bypass_costly_guidance_and_count_every_tier(monkeypatch):
    from studio.jitter_contract import JitterRequest
    import studio.jitter_search as search
    class Measured:
        def __init__(self,*args):pass
        def __call__(self,p,grid,**kwargs):
            value=abs(p.surfaces[0].radius-50)/100
            return {'merit':value**2,'residual':[value],'objectives':[{'value':value,'normalized_error':value}],
                    'qualification':{'numerical':True,'complete_conditions':True}}
    monkeypatch.setattr(search,'Evaluator',Measured)
    request=JitterRequest.create(example(),{'evaluations':40,'seconds':60,'guidance':False,'local_models':True,'local_learning':False,'goals':[{'type':'rms_spot'}],'verification_interval':0})
    r=search.run(request).report
    assert r['evaluations']<=40 and r['guidance_budget']['skipped_rankings']>0
    assert len(r['history'])==r['evaluations']
    assert {row['grid'] for row in r['history'] if row.get('independent')}=={31,47}
    assert all(row.get('fidelity') and 'verified' in row for row in r['history'] if row['qualified'])
    assert any(row['verified'] for row in r['history'] if row.get('independent'))

def test_paired_fidelity_learns_metric_offsets_and_abstains_outside_local_region():
    from studio.jitter_fidelity import FidelityLearning
    settings={'goals':[{'type':'rms_spot','target':0.,'tolerance':.1}]}
    records=[{'point':[x],'data':{'merit':.01,'objectives':[{'value':.01}]},'promotion':{'data':{'objectives':[{'value':.01+delta}]}}} for x,delta in [(0.,.02),(.1,.025),(.2,.03)]]
    learner=FidelityLearning(records,settings)
    assert learner.ready and learner.describe()['paired_candidates']==3
    assert learner.labels(records)[1]>.01 and records[1]['data']['merit']==.01
    assert learner.predict([[.12]])[0][0,0]>0 and learner.predict([[1.]]) is None
