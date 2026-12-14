import json
import pytest
from studio.model import example
from test_preview8_ui import editor as editor


def test_request_is_immutable_and_defaults_lock_sensor_and_structure():
    from studio.jitter_contract import JitterRequest,PRESETS
    p=example('Zoom study');r=JitterRequest.create(p)
    assert r.settings['evaluations']==256 and r.settings['seconds']==60
    assert not r.settings['structure']['enabled'] and r.settings['focus_policy']=='fixed_sensor'
    assert all(v['reference']['property'] not in ('sensor_distance','sensor_offset') for v in r.settings['variables'])
    settings=r.settings;settings['seed']=91
    assert r.settings['seed']==42
    p.surfaces[0].radius+=4
    assert r.project().surfaces[0].radius!=p.surfaces[0].radius
    assert PRESETS['Quick']==(64,15)


def test_registry_locks_derived_inputs_and_covers_optical_families():
    from studio.jitter_registry import variables,GOALS,get_value,put_value
    p=example('Anamorphic study');s=p.surfaces[0]
    p.parameter_rules=[{'surface_uid':s.uid,'property':'radius','fixed':True,'value':s.radius}]
    entries=variables(p)
    radius=next(e for e in entries if e['reference']=={'surface_uid':s.uid,'property':'radius'})
    assert not radius['independent'] and radius['reason']
    assert {'spot_circle','coma_proxy','field_curvature','chromatic_displacement','mtf','bokeh_axis_ratio','flare_energy','tolerance_robustness'}<=GOALS.keys()
    p.coatings={'AR':{'layers':[{'n':1.4,'k':0.,'thickness_um':.1}]}}
    ref={'property':'coating_thickness','coating':'AR','layer':0};put_value(p,ref,.12)
    assert get_value(p,ref)==.12


def test_bounds_and_sensor_permissions_are_validated():
    from studio.jitter_contract import JitterRequest
    p=example();v={'reference':{'property':'sensor_distance'},'lower':20,'upper':80}
    with pytest.raises(ValueError,match='sensor'):JitterRequest.create(p,{'variables':[v]})
    assert JitterRequest.create(p,{'variables':[v],'focus_policy':'sensor_compensation'}).settings['variables']==[v]
    with pytest.raises(ValueError,match='bounds'):JitterRequest.create(p,{'variables':[{'reference':{'surface_uid':p.surfaces[0].uid,'property':'radius'},'lower':9,'upper':2}]})


def test_conventional_search_budget_reproducibility_and_validation():
    from studio.jitter_contract import JitterRequest
    from studio.jitter_search import run
    p=example('Zoom study');p.analysis['backend']='cpu';p.wavelengths=[.5875618]
    settings={'evaluations':16,'seconds':60,'sample_grid':7,'validation_grid':11,'guidance':False,'local_models':False,
              'conditions':{'fields':[[0,0],[2,1]],'wavelengths':p.wavelengths,'distances':[2000.],'zooms':[0.]},
              'goals':[{'type':'rms_spot','target':0.,'relation':'max','tolerance':.1,'weight':1.,'reduction':'mean'}]}
    request=JitterRequest.create(p,settings);a=run(request);b=run(request)
    assert a.report['evaluations']<=16 and a.report['validation_evaluations']>=2
    assert a.report['best_merit']==b.report['best_merit']
    assert a.candidate().to_dict()==b.candidate().to_dict()
    assert a.report['condition_count']==2 and a.report['initial_merit']>=a.report['best_merit']
    assert a.report['final_validation']['independent_backend']=='CPU'


def test_expired_budget_never_claims_a_verified_improvement():
    from studio.jitter_contract import JitterRequest
    from studio.jitter_search import run
    p=example('Zoom study');p.analysis['backend']='cpu'
    r=run(JitterRequest.create(p,{'evaluations':4,'seconds':.001,'sample_grid':7,'guidance':False}))
    assert r.report['status']=='validation_incomplete' and not r.report['apply_allowed']


def test_checkpoint_rejects_other_request():
    from studio.jitter_contract import JitterRequest
    from studio.jitter_search import run
    p=example('Zoom study');a=JitterRequest.create(p,{'evaluations':4,'seconds':1,'guidance':False})
    with pytest.raises(ValueError,match='request'):run(a,checkpoint={'request_id':'wrong'})


def test_fixed_sensor_decode_preserves_absolute_plane():
    import numpy as np
    from studio.jitter_registry import default_variables
    from studio.jitter_search import decode
    p=example('Zoom study');variables=default_variables(p)
    moved=decode(p,np.ones(len(variables))*.9,variables)
    assert moved.image_plane()==pytest.approx(p.image_plane())
    free=decode(p,np.ones(len(variables))*.9,variables,'sensor_compensation')
    assert free.image_plane()!=pytest.approx(p.image_plane())


def test_structural_mutation_keeps_cemented_members_atomic_and_uids_stable():
    import numpy as np
    from studio.jitter_search import mutate_structure,atomic_groups
    p=example('Double Gauss study');protected={p.surfaces[i].uid for i in atomic_groups(p)[0]}
    permission={'enabled':True,'remove':True,'protected_uids':list(protected),'max_elements':16,'max_aspheres':8}
    q,note=mutate_structure(p,permission,np.random.default_rng(2),'test',3)
    assert protected<={s.uid for s in q.surfaces}
    old_ids={s.uid for s in p.surfaces};new_ids={s.uid for s in q.surfaces}
    assert new_ids<=old_ids
    removed=old_ids-new_ids
    assert any(removed=={p.surfaces[i].uid for i in group} for group in atomic_groups(p))
    q.validate()


def test_cancel_checkpoint_resumes_same_seeded_evaluation_sequence(tmp_path):
    import threading
    from studio.jitter_contract import JitterRequest
    from studio.jitter_search import run
    p=example('Zoom study');p.analysis['backend']='cpu';p.wavelengths=[.5875618]
    settings={'evaluations':20,'seconds':60,'sample_grid':7,'validation_grid':11,'guidance':False,'local_models':False,
              'conditions':{'fields':[[0,0]],'wavelengths':p.wavelengths},'goals':[{'type':'rms_spot','target':0,'tolerance':.1}]}
    request=JitterRequest.create(p,settings);cancel=threading.Event()
    result=run(request,cancel,lambda evaluation,merit:cancel.set() if evaluation==6 else None,checkpoint_path=tmp_path/'run.json')
    assert result.report['status']=='cancelled' and not result.report['apply_allowed']
    resumed=run(request,checkpoint=tmp_path/'run.json');full=run(request)
    assert resumed.report['best_merit']==full.report['best_merit']
    assert resumed.candidate().to_dict()==full.candidate().to_dict()


def test_workbench_applies_verified_candidate_as_one_undo(editor):
    from studio.ui.jitter import JitterWorkbench
    from studio.jitter_search import run
    w=JitterWorkbench(editor);settings=w.settings();settings.update(evaluations=8,seconds=20,guidance=False,sample_grid=7,validation_grid=25,
                  goals=[{'type':'rms_spot','target':0,'tolerance':.1}],conditions={'fields':[[0,0]],'wavelengths':[.5875618]})
    w.load_settings(settings);before=editor.p.to_dict();w.snapshot=editor.session.snapshot();w.request=__import__('studio.jitter_contract',fromlist=['JitterRequest']).JitterRequest.create(editor.p,settings)
    result=run(w.request);w.job_done(editor.revision,'jitter9',result)
    assert result.report['apply_allowed'] and w.apply_button.isEnabled()
    w.apply_candidate();assert len(editor.undo_stack)==1
    editor.undo();assert editor.p.to_dict()==before
    w.close()


def test_workbench_reports_a_verified_starting_design_without_improvement(editor):
    from studio.ui.jitter import JitterWorkbench
    from studio.jitter_contract import JitterRequest
    from studio.jitter_search import run
    w=JitterWorkbench(editor)
    s=next(s for s in editor.p.surfaces if s.material!='Air')
    settings=w.settings();settings.update(evaluations=16,seconds=30,guidance=False,local_models=False,local_learning=False,
        sample_grid=7,validation_grid=11,verification_interval=0,
        variables=[{'reference':{'surface_uid':s.uid,'property':'material'},'choices':[s.material]}],
        goals=[{'type':'focal_length','target':40.,'tolerance':1.}],conditions={'fields':[[0,0]],'wavelengths':[.5875618]})
    w.load_settings(settings);w.snapshot=editor.session.snapshot();w.request=JitterRequest.create(editor.p,settings)
    result=run(w.request);w.job_done(editor.revision,'jitter9',result)
    assert result.report['apply_allowed'] and not result.report['final_validation']['improvement_verified']
    assert 'no verified improvement' in w.status.text().lower()
    assert 'starting design' in w.candidates.itemText(0).lower()
    w.close()


def test_focus_group_request_round_trip_does_not_duplicate_inputs():
    from studio.jitter_contract import JitterRequest
    from studio.design import suggest_focus_groups
    p=example('Zoom study');p.focusing['groups']=suggest_focus_groups(p)
    group=p.focusing['groups'][0]['name']
    request=JitterRequest.create(p,{'focus_policy':'focus_groups','focus_groups':[group],'conditions':{'fields':[[0,0]],'distances':[1500,3000],'zooms':[0,.5]}})
    inputs=[v for v in request.settings['variables'] if v['reference']['property']=='focus_sample']
    assert len(inputs)==4
    restored=JitterRequest.from_dict(request.to_dict())
    assert restored.request_id==request.request_id and restored.settings==request.settings
    assert json.loads(restored.source_project_json)==p.to_dict()


def test_inserted_surface_and_converted_asphere_have_bounded_inputs():
    import numpy as np
    from studio.jitter_search import mutate_structure,active_variables,decode
    from studio.jitter_contract import JitterRequest
    p=example('Double Gauss study');settings=JitterRequest.create(p).settings
    settings['structure'].update(enabled=True,insert=True,new_surface_variables=[{'property':'radius','lower':-200,'upper':200},{'property':'thickness','lower':1,'upper':8},{'property':'A11','lower':-1e-35,'upper':1e-35}])
    q,note=mutate_structure(p,settings['structure'],np.random.default_rng(3),'insertion',4)
    old={s.uid for s in p.surfaces};new={s.uid for s in q.surfaces}-old
    inputs=active_variables(q,settings,old)
    assert {v['reference']['surface_uid'] for v in inputs if v['reference'].get('surface_uid') in new}==new
    q.surfaces[0].kind='asphere';inputs=active_variables(q,settings,old)
    assert any(v['reference']=={'surface_uid':q.surfaces[0].uid,'property':'A11'} for v in inputs)
    changed=decode(q,np.full(len(inputs),.6),inputs,'sensor_compensation');changed.validate()


def test_invalid_goal_range_and_all_zero_weights_are_rejected():
    from studio.jitter_contract import JitterRequest
    with pytest.raises(ValueError,match='ranges'):JitterRequest.create(example(),{'goals':[{'type':'rms_spot','relation':'range','target':[2,1]}]})
    with pytest.raises(ValueError,match='positive weight'):JitterRequest.create(example(),{'goals':[{'type':'rms_spot','weight':0}]})
    assert JitterRequest.create(example(),{'goals':[{'type':'rms_spot','relation':'range','target':[0,.1]}]}).settings['goals'][0]['limits']==[0,.1]
