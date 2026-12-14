"""Broad descriptors, calibrated units and measured residual learning."""
import numpy as np
import pytest
from studio.model import example
from studio.jitter_descriptor import descriptor,HEADS,physical,transformed
from studio.jitter_search import rank_pool

C={'zoom':0.,'distance':2000.,'field':[2.,1.],'wavelength':.5875618,'controls':{}}


def test_descriptor_resolves_angles_high_aspheres_poses_and_zoom():
    p=example('Zoom study');a=descriptor(p,C);assert a.shape==(1323,)
    assert not np.array_equal(a,descriptor(p,{**C,'zoom':1.}))
    p.surfaces[0].kind='asphere';p.surfaces[0].coefficients[11]=1e-30
    assert not np.array_equal(a,descriptor(p,C))
    p.surfaces[0].decenter=[.2,.1,0.];p.surfaces[0].tilt=[0.,.5,0.]
    b=descriptor(p,C);assert not np.array_equal(b,descriptor(p,{**C,'field':[-2,1]}))
    p.surfaces[0].kind='cylinder';p.surfaces[0].angle=37.;assert not np.array_equal(b,descriptor(p,C))


def test_signed_metric_transforms_and_member_uncertainty_have_physical_units():
    values=np.zeros((3,4,len(HEADS)));values[:,:,8]=[-20,-1,1,20];values[:,:,-1]=.8;values[:,:,0]=.002
    np.testing.assert_allclose(physical(transformed(values)),values,atol=1e-12)
    from studio.jitter_model import Guidance
    model=Guidance();assert model.metadata['descriptor_version']==2
    members=model.predict_members(np.array([descriptor(example(),C)]));mean,spread=model.predict(np.array([descriptor(example(),C)]))
    np.testing.assert_allclose(mean,members.mean(0));assert np.all(spread>=members.std(0))


def test_prior_and_local_residual_rank_a_shared_pool():
    neighbors=[{'optical_project':i,'point':[i/25],'data':{'merit':float(i/25)}} for i in range(25)]
    class Prior:
        def rank_many(self,projects,settings):return [float(v/25) if isinstance(v,int) else float(v) for v in projects]
    pool=[(1.,np.array([1.])),(.2,np.array([.2])),(.8,np.array([.8]))]
    chosen,method,pretrained,local=rank_pool(pool,neighbors,np.array([.5]),1.,Prior(),{'local_models':True})
    assert chosen==1 and method=='Pretrained + local residual GP' and pretrained==local==3


def test_local_learning_isolates_bounds_conditions_engine_and_corruption(tmp_path):
    from studio.jitter_learning import LocalLearning
    settings={'variables':[{'lower':0,'upper':1}],'goals':[{'type':'rms_spot'}],'conditions':{'fields':[[0,0]]},'sample_grid':11}
    one=LocalLearning(settings,'engine-a',tmp_path);two=LocalLearning({**settings,'sample_grid':21},'engine-a',tmp_path)
    assert one.key!=two.key and one.key!=LocalLearning(settings,'engine-b',tmp_path).key
    row={'project':example().to_dict(),'point':[.5],'variables':settings['variables'],'data':{'merit':.2,'qualification':{'numerical':True,'complete_conditions':True}}}
    one.save([row]);assert one.load()==[row] and two.load()==[]
    one.path.write_text('{bad');assert one.load()==[] and one.error


def test_local_learning_isolates_fixed_optics_and_survives_unwritable_store(tmp_path):
    from studio.jitter_learning import LocalLearning
    settings={'variables':[],'goals':[{'type':'rms_spot'}],'conditions':{},'sample_grid':11}
    p=example();one=LocalLearning(settings,'engine',tmp_path,project=p)
    q=p.clone();q.sensor_distance+=1
    assert one.key!=LocalLearning(settings,'engine',tmp_path,project=q).key
    q=p.clone();q.preview['exposure']=2
    assert one.key==LocalLearning(settings,'engine',tmp_path,project=q).key
    blocked=tmp_path/'a-file';blocked.write_text('preserve')
    store=LocalLearning(settings,'engine',blocked,project=p)
    assert store.save([])==0 and store.error and blocked.read_text()=='preserve'


def test_each_surface_count_and_type_has_independent_train_validation_test_families():
    import sys
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'scripts'))
    from train_jitter10 import split_family
    for count in range(16):
        for kind in range(3):
            assert {split_family(count*3+kind+48*j) for j in range(4)}=={'train','validation','test'}


def test_geometry_constraints_checked_at_every_configuration(monkeypatch):
    from studio.jitter_contract import JitterRequest
    from studio.jitter_metrics import Evaluator
    import studio.design
    p=example('Zoom study');p.analysis['backend']='cpu';seen=[]
    original=studio.design.manufacturing_check
    def check(q,limits):
        seen.append(q.zoom)
        if q.zoom==1.:raise ValueError('Condition geometry rejected')
        return original(q,limits)
    monkeypatch.setattr(studio.design,'manufacturing_check',check)
    settings=JitterRequest.create(p,{'goals':[{'type':'rms_spot'}],'conditions':{'fields':[[0,0]],'wavelengths':[.5875618],'zooms':[0,1]}}).settings
    with pytest.raises(ValueError,match='Condition geometry rejected'):Evaluator(settings)(p,11)
    assert seen==[0.,1.]


def test_dense_progress_does_not_consume_the_entire_quick_search_budget(monkeypatch):
    """Dense measurements already include their pupil cost; don't scale twice."""
    from studio.jitter_contract import JitterRequest
    import studio.jitter_search as search
    clock=[0.]
    monkeypatch.setattr(search.time,'monotonic',lambda:clock[0])
    monkeypatch.setattr(search.time,'perf_counter',lambda:clock[0])
    monkeypatch.setattr(search,'engine_identity',lambda:'test-engine')
    class Measured:
        def __init__(self,*args):pass
        def __call__(self,p,grid,**kwargs):
            clock[0]+=.06*(grid/11)**2
            return {'merit':1.,'residual':[1.],'objectives':[{'value':.02,'normalized_error':1.}],
                    'qualification':{'numerical':True,'complete_conditions':True}}
    monkeypatch.setattr(search,'Evaluator',Measured)
    p=example();variable={'reference':{'surface_uid':p.surfaces[0].uid,'property':'radius'},'lower':30.,'upper':80.}
    request=JitterRequest.create(p,{'preset':'Quick','variables':[variable],
                                  'goals':[{'type':'rms_spot','tolerance':.1}],
                                  'sample_grid':11,'validation_grid':31,
                                  'guidance':False,'local_models':False,'local_learning':False})
    report=search.run(request).report
    assert report['evaluations']>=60 and report['elapsed_seconds']<15
    assert report['apply_allowed'] and report['final_validation']['sampling_converged']


def test_cuda_aiming_keeps_a_warp_of_targets_despite_slow_previous_batch(monkeypatch):
    """A GPU launch of one expensive target wastes almost all GPU lanes."""
    import studio.render as render
    from studio.optics import packed,stop_index
    p=example('Zoom study');s=packed(p);calls=[];clock=[0.]
    monkeypatch.setattr(render.time,'perf_counter',lambda:clock[0])
    class Library:
        def aim_candidates_context_gpu(self,*args):calls.append(args[-1]);clock[0]+=.1;return 0
    gpu=object.__new__(render.GPU);gpu.handle=1;gpu.lib=Library();gpu.lock=__import__('threading').RLock()
    try:
        gpu.aim_candidates(s,np.zeros((192,2)),stop_index(p),np.array([0.,0.,1.]),True,-20.,np.zeros((192,16,4)))
        assert min(calls)>=64 and len(calls)<=3
    finally:gpu.handle=None


def test_local_only_search_materializes_the_selected_proposal(monkeypatch):
    from studio.jitter_contract import JitterRequest
    from studio.model import Project
    import studio.jitter_search as search
    calls=[0];clone=Project.clone
    def counted(p):calls[0]+=1;return clone(p)
    class Measured:
        def __init__(self,*args):pass
        def __call__(self,p,grid,**kwargs):
            error=(p.surfaces[0].radius-45.)/10
            return {'merit':error**2,'residual':[error],
                    'objectives':[{'value':error,'normalized_error':error}],
                    'qualification':{'numerical':True,'complete_conditions':True}}
    monkeypatch.setattr(Project,'clone',counted);monkeypatch.setattr(search,'Evaluator',Measured)
    # This regression exercises lazy GP candidate materialization. Overhead
    # throttling of an effectively free evaluator is covered separately.
    monkeypatch.setattr(search.GuidanceBudget,'permit',lambda self,seconds:True)
    p=example();variable={'reference':{'surface_uid':p.surfaces[0].uid,'property':'radius'},'lower':30.,'upper':80.}
    request=JitterRequest.create(p,{'variables':[variable],'evaluations':64,'seconds':60,
                                  'goals':[{'type':'rms_spot','tolerance':1.}],
                                  'guidance':False,'local_models':True,'local_learning':False,'verification_interval':0})
    one=search.run(request);first_calls=calls[0];two=search.run(request)
    assert first_calls<128 # avoid cloning 24-32 lenses for every GP-ranked proposal
    assert one.report['local_ranked_proposals']>0 and one.report['best_merit']==two.report['best_merit']
    assert one.candidate().to_dict()==two.candidate().to_dict()
