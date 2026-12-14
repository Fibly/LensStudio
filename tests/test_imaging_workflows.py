import numpy as np
import pytest
from studio.model import example
from studio.optics import autofocus,wave_analysis
from studio.optimize import solve
from studio.tolerancing import monte_carlo,sensitivity

def fixture():
    p=example();p.fields=[0.];p.wavelengths=[.5875618];p.configurations=p.configurations[:1]
    p.analysis['backend']='cpu';p.optimization['sample_grid']=5
    p.optimization['operands']=[dict(type='sensor_distance',target=p.sensor_distance,weight=1.,tolerance=.1)]
    p.tolerancing.update(trials=3,seed=19,sample_grid=5,variables=[dict(property='sensor_distance',surface=-1,lower=-.2,upper=.2)])
    return p

def test_tolerances_reproducible_accounted_and_compensated():
    p=fixture();p.tolerancing['compensators']=[dict(property='sensor_distance',surface=-1,lower=48.,upper=50.)]
    a=monte_carlo(p);b=monte_carlo(p)
    assert a==b and len(a['trials'])==3 and a['invalid_count']==0
    for r in a['trials']:
        assert r['compensated']['score']<=r['uncompensated']['score']
        assert 48<=r['compensators'][0]['value']<=50
    assert a['summary']['compensated']['pass_fraction']==1.

def test_sensitivity_matches_direct_sensor_perturbation():
    p=fixture();p.optimization['operands'][0]['target']-=1
    r=sensitivity(p)['sensitivities'][0]
    assert r['score_derivative']==pytest.approx(10.,abs=1e-8)

def test_solver_budget_and_target_report():
    p=fixture();p.optimization.update(evaluation_budget=4,multistart=2)
    p.optimization['operands'][0]['target']=49.
    q,report=solve(p,[dict(surface=-1,property='sensor_distance',lower=48.,upper=50.)],50.)
    assert report['evaluations']<=4 and report['candidate_review_required']
    assert len(report['targets'])==1 and len(report['history'])==report['evaluations']
    assert p.sensor_distance!=q.sensor_distance

@pytest.mark.gpu
def test_finite_psf_cpu_cuda_equivalence():
    p=autofocus(example(),500);p.fields=[0];p.wavelengths=[.5875618]
    for s in p.surfaces:s.aperture=2.
    p.analysis['backend']='cpu';cpu=wave_analysis(p,n=25,pixels=65,distance=500)
    p.analysis['backend']='cuda';gpu=wave_analysis(p,n=25,pixels=65,distance=500)
    assert gpu['backend']=='CUDA'
    assert cpu['conjugate']=='finite'
    np.testing.assert_allclose(cpu['psf'],gpu['psf'],atol=1e-9)

def test_transformed_export_is_rejected(tmp_path):
    from studio.exchange import write_step,write_dxf,write_zmx
    p=example();p.surfaces[0].tilt=[0,1,0]
    for writer in (write_step,write_dxf,write_zmx):
        with pytest.raises(ValueError,match='transforms'):writer(p,tmp_path/'out')

def test_invalid_trials_remain_in_denominator():
    p=fixture();p.tolerancing['variables']=[dict(property='thickness',surface_uid=p.surfaces[0].uid,lower=-100.,upper=.001)]
    p.tolerancing['seed']=0  # Three invalid negative spacings under indexed copula sampling.
    r=monte_carlo(p)
    assert r['invalid_count']==3 and len(r['trials'])==3
    assert r['summary']['compensated']['pass_fraction']==0

@pytest.mark.gpu
def test_cpu_fallback_preserves_analysis_settings(monkeypatch):
    from studio.render import GPU
    from studio.optics import analyze
    p=fixture();p.analysis['backend']='cuda'
    def fail(*args,**kwargs):raise RuntimeError('injected device failure')
    monkeypatch.setattr(GPU,'_trace',fail)
    result=analyze(p,n=9)
    assert result['backend']=='CPU fallback' and 'injected' in result['fallback_reason']
    p.analysis['backend']='cpu';reference=analyze(p,n=9)
    assert result['rows']==reference['rows']

@pytest.mark.gpu
def test_wave_device_failure_reports_cpu_fallback(monkeypatch):
    from studio.render import GPU
    def fail(*args,**kwargs):raise RuntimeError('injected wave device failure')
    monkeypatch.setattr(GPU,'huygens',fail)
    p=example();p.analysis['backend']='cuda'
    for s in p.surfaces:s.aperture=2.
    result=wave_analysis(p,n=17,pixels=33)
    assert result['backend']=='Mixed CPU/CUDA'
    assert result['ray_transport_backend']=='CUDA' and result['wave_backend']=='CPU'
    assert result['fallback_reason']=='injected wave device failure'
