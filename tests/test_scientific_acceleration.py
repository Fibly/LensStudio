"""Physical witnesses, independent finite differences and backend contracts."""
import numpy as np
import pytest
from studio.optics import _core
from test_release063_intersections import alternate_cap_witness


@pytest.mark.parametrize('slope',[.4,.45,.5,.6])
def test_aiming_recovers_actual_later_clear_cap_branch(slope):
    s,o,d=alternate_cap_witness();d[0,0]=slope
    known=_core.trace_detailed(s,o,d,float('nan'),True,True)
    assert known[0,8]
    target=np.ascontiguousarray(known[:,:2])
    aimed=_core.aim_reverse(s,o,target,0)
    assert aimed[0,3]==0, 'A demonstrated physical path must be recovered'
    actual=_core.trace_detailed(s,o,aimed[:,:3].copy(),float('nan'),True,True)
    assert actual[0,8]
    np.testing.assert_allclose(actual[:,:2],target,atol=1e-8,rtol=0)


def test_later_clear_cap_aiming_derivative_matches_physical_finite_difference():
    s,o,d=alternate_cap_witness()
    target=np.ascontiguousarray(_core.trace_detailed(s,o,d,float('nan'),True,True)[:,:2])
    result=_core.aim_reverse_jacobian(s,o,target,0)[0]
    assert result[3]==0
    h=1e-5
    for axis,columns in [(0,slice(4,7)),(1,slice(7,10))]:
        plus=target.copy();minus=target.copy();plus[0,axis]+=h;minus[0,axis]-=h
        a=_core.aim_reverse(s,o,plus,0)[0];b=_core.aim_reverse(s,o,minus,0)[0]
        assert a[3]==b[3]==0
        np.testing.assert_allclose(result[columns],(a[:3]-b[:3])/(2*h),atol=2e-7,rtol=2e-5)


def test_native_scene_bvh_matches_independent_triangle_fallback():
    from studio.scene import cpu_intersect
    rng=np.random.default_rng(731);vertices=rng.normal(size=(500,3,3))*10
    origins=rng.normal(size=(90,3))*30;directions=rng.normal(size=(90,3))
    expected=cpu_intersect(vertices,origins,directions)
    actual=_core.SceneBVH(vertices).intersect(origins,directions)
    np.testing.assert_array_equal(actual[:,0],expected[:,0])
    good=expected[:,0]>=0
    np.testing.assert_allclose(actual[good,1:],expected[good,1:],atol=1e-10,rtol=1e-10)


def test_native_bvh_preserves_small_triangles_and_shared_edges():
    vertices=np.array([[[0,0,0],[1,0,0],[0,1,0]],[[1,1,0],[0,1,0],[1,0,0]]],float)*1e-4
    bvh=_core.SceneBVH(vertices)
    origins=np.array([[2e-5,2e-5,1.],[5e-5,5e-5,1.],[2e-4,0,1.]])
    hits=bvh.intersect(origins,np.tile([0,0,-1.],(3,1)))
    assert hits[0,0]==0 and hits[1,0]==0 and hits[2,0]==-1
    np.testing.assert_allclose(hits[:2,1],1.,atol=1e-12)


def test_independent_decimal_verifies_later_cap_physical_path():
    from studio.scientific_reference import verify_path
    s,o,d=alternate_cap_witness()
    detail,events,counts=_core.trace_events(s,o,d,float('nan'),[],True,np.empty((0,4)),True)
    proof=verify_path(s,o[0],d[0],events[0,:counts[0],1],True)
    np.testing.assert_allclose(proof['point_mm'],detail[0,:3],atol=1e-10,rtol=0)
    assert max(e['sag_residual_mm'] for e in proof['events'])<1e-50
    assert proof['intersection_order_certified'] is True


def device():
    from studio.render import GPU
    try:return GPU()
    except (OSError,RuntimeError,AttributeError) as exc:pytest.skip(str(exc))


@pytest.mark.gpu
def test_gpu_diagnostics_match_cpu_mixed_outcomes():
    from studio.model import example
    from studio.optics import packed
    p=example();s=packed(p);o=np.array([[0,0,-1],[100,0,-1],[0,0,20]],float);d=np.tile([0.,0.,1.],(3,1));gpu=device()
    try:
        actual=gpu.trace_diagnostic(s,o,d,p=p)
        expected=_core.trace_detailed(s,o,d,float('nan'),False,True)
        np.testing.assert_array_equal(actual[:,9:],expected[:,9:])
        np.testing.assert_allclose(actual[:,:9],expected[:,:9],atol=1e-10)
    finally:gpu.close()


@pytest.mark.gpu
def test_device_sample_generation_matches_reference_images():
    from studio.model import example
    from studio.render import cpu_preview
    gpu=device()
    try:
        for name in ['Studio singlet','Double Gauss study','Zoom study']:
            p=example(name)
            for sample in [0,2,19]:
                expected,a=cpu_preview(p,64,43,sample,True);actual,b=gpu.render(p,64,43,sample,True)
                np.testing.assert_allclose(actual,expected,atol=2e-5,rtol=2e-4)
                assert a['numerical']==b['numerical'] and a['valid']==b['valid']
    finally:gpu.close()


@pytest.mark.gpu
def test_device_scene_shading_matches_host_shading_and_shadows():
    from studio.model import example
    from studio.scene import MeshScene,render_scene
    gpu=device();vertices=np.array([[[-200,-200,0],[200,-200,0],[-200,200,0]],[[200,200,0],[-200,200,0],[200,-200,0]]],float)
    texture=np.linspace(0,1,12*12*3).reshape(12,12,3)
    scene=MeshScene(vertices,np.tile([.7,.5,.3],(2,1)),np.array([[[0,0],[1,0],[0,1]],[[1,1],[0,1],[1,0]]],float),[texture,texture])
    try:
        assert scene.handle,'OptiX must actually execute this test'
        p=example();p.preview.update(subject_rotation_y=21.,subject_scale=1.7)
        expected=render_scene(p,scene,64,43,0,gpu,device=False)
        actual,report=render_scene(p,scene,64,43,0,gpu,diagnostics=True)
        assert report['backend']=='CUDA / OptiX device rendering'
        np.testing.assert_allclose(actual,expected,atol=2e-5,rtol=4e-4)
    finally:scene.close();gpu.close()


@pytest.mark.parametrize('reverse,path',[(False,[]),(True,[]),(False,[1,0])])
def test_compiled_physical_transport_matches_independent_python(reverse,path):
    from studio.model import example
    from studio.optics import packed
    from studio.physical_models import apply_events_reference,physical_data
    p=example();p.physics.update(coatings=True,polarization=True,absorption=True,source_stokes=[1.,.2,.3,-.1])
    p.materials['Glass'].absorption=[[.38,.03],[.78,.09]]
    p.coatings={'stack':{'layers':[{'n':1.7,'k':.01,'thickness_um':.13},{'n':1.3,'thickness_um':.07}]}}
    p.surfaces[0].coating='stack'
    x=np.linspace(-7,7,33);o=np.column_stack([x,x*.13,np.full(len(x),p.image_plane()+1 if reverse else -10.)])
    d=np.tile([.01,.005,-1. if reverse else 1.],(len(x),1))
    rays,events,counts=_core.trace_events(packed(p),o,d,float('nan'),path,reverse,np.empty((0,4)),True)
    expected=apply_events_reference(p,rays,events,counts,.5875618,reverse)
    meta,layers,flags,source=physical_data(p,.5875618)
    actual=_core.physical_events(rays,events,counts,meta,layers,flags,source,.5875618,reverse)
    for a,b in zip(actual,expected):np.testing.assert_allclose(a,b,atol=5e-12,rtol=5e-12)


@pytest.mark.parametrize('reverse,path',[(False,[]),(True,[]),(False,[1,0])])
@pytest.mark.gpu
def test_cuda_physical_transport_matches_independent_python(reverse,path):
    from studio.model import example
    from studio.optics import packed
    from studio.physical_models import apply_events_reference
    p=example();p.physics.update(coatings=True,polarization=True,absorption=True,source_stokes=[1.,.2,.3,-.1])
    p.materials['Glass'].absorption=[[.38,.03],[.78,.09]]
    p.coatings={'stack':{'layers':[{'n':1.7,'k':.01,'thickness_um':.13},{'n':1.3,'thickness_um':.07}]}};p.surfaces[0].coating='stack'
    x=np.linspace(-7,7,513);o=np.column_stack([x,x*.13,np.full(len(x),p.image_plane()+1 if reverse else -10.)]);d=np.tile([.01,.005,-1. if reverse else 1.],(len(x),1));s=packed(p)
    rays,events,counts=_core.trace_events(s,o,d,float('nan'),path,reverse,np.empty((0,4)),True)
    expected=apply_events_reference(p,rays,events,counts,.5875618,reverse);gpu=device()
    try:actual=gpu.trace_weighted(p,s,o,d,float('nan'),.5875618,reverse,path)
    finally:gpu.close()
    for a,b in zip(actual,expected):np.testing.assert_allclose(a,b,atol=5e-12,rtol=5e-12)


@pytest.mark.gpu
def test_cuda_complex_huygens_preserves_phase_against_direct_sum():
    from studio.optics import huygens_integrate
    rng=np.random.default_rng(713);positions=rng.normal(size=(57,3));directions=np.tile([0.,0.,1.],(57,1));opd=rng.normal(size=57)*.001
    amplitudes=rng.normal(size=57)+1j*rng.normal(size=57);coords=np.linspace(-.02,.02,23);center=np.array([0.,0.,20.]);gpu=device()
    try:
        expected=huygens_integrate(positions,directions,opd,center,coords,.55,amplitudes)
        actual=huygens_integrate(positions,directions,opd,center,coords,.55,amplitudes,gpu=gpu)
        assert not getattr(gpu,'last_wave_fallback',None)
        np.testing.assert_allclose(actual,expected,rtol=2e-10,atol=2e-10)
    finally:gpu.close()


def test_surface_path_recovery_accepts_known_path_and_honors_cancellation():
    import threading
    from studio.path_solver import recover_reverse
    from studio.model import example
    from studio.optics import packed
    s=packed(example());o=np.array([1.,.2,40.]);d=np.array([.01,.002,-1.])
    hit=_core.trace_detailed(s,o[None],d[None],float('nan'),True,True)[0]
    assert hit[8];direction,report=recover_reverse(s,o,hit[:2],0)
    assert direction is not None and report['physical_stop_residual_mm']<1e-8
    cancel=threading.Event();cancel.set()
    with pytest.raises(InterruptedError):recover_reverse(s,o,hit[:2],0,cancel)


def test_analysis_cache_identity_mutation_bounds_and_cancel():
    import threading
    from studio.analysis_cache import AnalysisCache
    from studio.model import example
    cache=AnalysisCache(max_bytes=2048,max_entries=2);p=example();key=cache.key(p,'spots',{'grid':9})
    value={'spots':np.ones((4,2))};cache.put(key,value);value['spots'][0]=7
    hit=cache.get(key);assert hit['spots'][0,0]==1;hit['spots'][0]=9;assert cache.get(key)['spots'][0,0]==1
    p.surfaces[0].radius+=.1;assert cache.get(cache.key(p,'spots',{'grid':9})) is None
    assert cache.get(cache.key(example(),'spots',{'grid':17})) is None
    cache.key(p,'spots',{'condition':{'distance_mm':np.inf}})
    cache.put(b'large',{'data':np.ones(4096)});assert cache.get(b'large') is None
    cache.put(b'uncertain',{'qualified':False});assert cache.get(b'uncertain') is None
    event=threading.Event();event.set()
    with pytest.raises(InterruptedError):cache.get(key,event)


@pytest.mark.gpu
def test_closed_native_handles_and_allocation_limit_recover():
    from studio.model import example
    from studio.optics import packed
    import ctypes
    gpu=device();p=example();s=packed(p);out=np.full(3,55,np.float32);proposal=np.empty(0)
    try:
        code=gpu.lib.render_sampled_tile_context_gpu(gpu.handle,s.ctypes.data,len(s),proposal.ctypes.data,0,1,1,10.,out.ctypes.data,20000,20000,p.image_plane(),36.,24.,1500.,0,0,1200.,0,128)
        assert code!=0 and np.all(out==55)
        assert np.isfinite(gpu.render(p,32,21)).all()
        telemetry=gpu.telemetry();assert 0<telemetry['device_bytes']<=512*1024*1024 and telemetry['pinned_bytes']<=64*1024*1024
        handle=gpu.handle;gpu.close();gpu.lib.gpu_context_destroy(handle)
        data=np.zeros(4);assert gpu.lib.gpu_context_telemetry(handle,data.ctypes.data)!=0
        gpu.lib.gpu_context_telemetry.argtypes=[ctypes.c_void_p,ctypes.c_void_p]
        assert gpu.lib.gpu_context_telemetry(0x12345,data.ctypes.data)!=0
    finally:gpu.close()


@pytest.mark.parametrize('source',[[0.,1e-9,0.,0.],[1e300,2e300,0.,0.],[1e-200,2e-200,0.,0.]])
def test_stokes_validity_is_independent_of_intensity_scale(source):
    from studio.physical_models import coherency,ModelDataError
    with pytest.raises(ModelDataError):coherency(source)


@pytest.mark.gpu
def test_cuda_indexed_aiming_matches_cpu_and_physical_stop():
    from studio.model import example
    from studio.optics import packed,stop_index
    from studio.aiming import ReachabilityAtlas,qualification
    p=example('Double Gauss study');s=packed(p);stop=stop_index(p);source=np.array([.05,.02,1.]);source/=np.linalg.norm(source);launch=-50.
    rng=np.random.default_rng(173);angle=rng.random(129)*2*np.pi;radius=np.sqrt(rng.random(129))*p.surfaces[stop].aperture*.8;xy=np.ascontiguousarray(np.column_stack([radius*np.cos(angle),radius*np.sin(angle)]))
    atlas=ReachabilityAtlas(s,stop,source,True,launch);seeds=atlas.candidates(xy);expected=_core.aim_candidates(s,xy,stop,source,True,launch,seeds);gpu=device()
    try:actual=gpu.aim_candidates(s,xy,stop,source,True,launch,seeds)
    finally:gpu.close()
    np.testing.assert_array_equal(actual[:,7],expected[:,7]);np.testing.assert_allclose(actual[:,:7],expected[:,:7],atol=1e-8,rtol=1e-9)
    proof=qualification(s,actual,xy,stop)
    assert proof['verified_stop_hit'].sum()>100 and np.all(proof['physical_stop_residual_mm'][proof['verified_stop_hit']]<1e-8)


@pytest.mark.parametrize('physical',[False,True])
@pytest.mark.gpu
def test_cuda_reachability_maps_match_independent_cpu(physical):
    from studio.model import example
    from studio.optics import packed,stop_index
    p=example('counterrotating-anamorphic-study');s=packed(p);stop=stop_index(p)
    rng=np.random.default_rng(731);origins=np.c_[rng.uniform(-12,12,(193,2)),np.full(193,-50.)]
    source=np.array([-100.,-30.,-2000.]);expected=_core.forward_seedmap(s,origins,stop,source,False,physical)
    gpu=device()
    try:actual=gpu.seedmap(s,origins,stop,source,False,physical)
    finally:gpu.close()
    np.testing.assert_array_equal(np.isfinite(actual),np.isfinite(expected))
    np.testing.assert_allclose(actual[np.isfinite(actual)],expected[np.isfinite(expected)],atol=1e-9,rtol=1e-9)


@pytest.mark.gpu
def test_fast_cuda_calibration_matches_cpu_estimate():
    from studio.model import example
    from studio.fast_preview import FastPreview
    from studio import pupil_sampling as sampler
    p=example('Double Gauss study');gpu=device()
    try:
        sampler._sparse.clear();sampler._importance.clear();expected,first=FastPreview().render(p,80,53)
        sampler._sparse.clear();sampler._importance.clear();actual,second=FastPreview().render(p,80,53,gpu=gpu)
        np.testing.assert_allclose(actual,expected,atol=2e-5,rtol=2e-4);assert first['calibration_rays']==second['calibration_rays']
    finally:gpu.close()


@pytest.mark.parametrize('diagnostic',[{'fallback_reason':'Transient CUDA failure'},{'qualified':False},{'sampling_sufficient':False}])
def test_analysis_cache_rejects_nested_unqualified_spectral_results(diagnostic):
    from studio.analysis_cache import AnalysisCache
    cache=AnalysisCache();cache.put(b'wave',{'spectral_results':[{'result':diagnostic}]})
    assert cache.get(b'wave') is None
    cache.put(b'wave',{'spectral_results':[{'qualified':True,'sampling_sufficient':True}]})
    assert cache.get(b'wave') is not None


def test_surface_recovery_total_budget_includes_numerical_derivative_calls():
    from studio.path_solver import recover_reverse
    from studio.model import example
    from studio.optics import packed
    s=packed(example());source=np.array([1.,.2,40.])
    direction,report=recover_reverse(s,source,np.array([.3,.1]),0,budget=1)
    assert direction is None and report['evaluations']==1
    assert 'evaluation budget' in report['reason'] and not report['coverage_complete']


def test_reverse_derivative_rejects_supplied_wrong_target_and_invalid_direction():
    from studio.model import example
    from studio.optics import packed
    s=packed(example())[:1].copy();s[0,1]=0.;s[0,2]=1.;s[0,8]=4.;s[0,10:12]=1.
    origins=np.array([[0.,0.,10.]]);targets=np.array([[0.,0.]])
    row=_core.aim_reverse_jacobian(s,origins,targets,0,np.array([[2.,0.,-10.,0.]]))[0]
    assert row[3]!=0
    for direction in ([0.,0.,0.,0.],[0.,0.,1.,0.],[float('nan'),0.,-1.,0.]):
        with pytest.raises(ValueError):_core.aim_reverse_jacobian(s,origins,targets,0,np.array([direction]))


@pytest.mark.gpu
def test_wave_batch_has_its_own_device_timing_event():
    gpu=device()
    try:
        rays=np.array([[0.,0.,0.,0.,0.,1.,0.,1.,0.]])
        result=gpu.huygens(rays,np.array([[0.,0.,10.]]),2.)
        assert np.isfinite(result).all() and gpu.telemetry()['last_device_batch_ms']>0
    finally:gpu.close()
