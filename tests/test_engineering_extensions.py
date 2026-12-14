import numpy as np
import pytest
from studio.model import example


def test_system_power_tensor_and_rotated_axis_focus():
    from studio.engineering import system_report
    p=example();p.analysis['backend']='cpu';r=system_report(p,7)
    np.testing.assert_allclose(r['paraxial']['power_tensor_per_mm'],np.eye(2)*(2*.5/50-5*.5*.5/(1.5*50*50)),atol=1e-8)
    assert r['measured_rays']['axial_image_na']>0
    p=example('Counterrotating anamorphic study');p.motion['controls']['front_corrector']['value']=.6
    r=system_report(p,7);assert np.isfinite(r['paraxial']['ray_transfer_matrix']).all()


def test_optional_constraints_adapt_and_report_failure():
    from studio.engineering import constraint_report
    p=example();assert constraint_report(p)['met']
    p.constraints={'enabled':True,'min_edge_thickness_mm':10.}
    r=constraint_report(p);assert not r['met'] and r['conditions'][0]['sample_rings']>=17
    assert 'refinement_change_mm' in r['conditions'][0]


def test_copula_statistics_and_invalid_matrix():
    from studio.tolerancing import correlated_offsets,correlation_matrix
    p=example();variables=[{'lower':-1.,'upper':1.},{'lower':-2.,'upper':2.,'distribution':'normal'}]
    p.tolerancing['correlation']=[[1,.7],[.7,1]];matrix=correlation_matrix(p,2)
    data=[correlated_offsets(variables,matrix,12,i) for i in range(4000)]
    offsets=np.array([r[0] for r in data]);latent=np.array([r[1] for r in data])
    assert abs(np.corrcoef(latent.T)[0,1]-.7)<.03
    assert np.all(abs(offsets[:,0])<=1) and np.all(abs(offsets[:,1])<=2)
    assert abs(offsets[:,0].std()-1/np.sqrt(3))<.02
    p.tolerancing['correlation']=[[1,1.1],[1.1,1]]
    with pytest.raises(ValueError,match='semidefinite'):correlation_matrix(p,2)


def test_tolerance_resume_is_exact_and_yield_has_uncertainty(tmp_path):
    from studio.tolerancing import monte_carlo
    p=example();p.analysis['backend']='cpu';p.optimization['operands']=[{'type':'sensor_distance','target':p.sensor_distance,'weight':1.,'tolerance':.1}]
    p.tolerancing={'variables':[{'property':'sensor_distance','surface':-1,'lower':-.1,'upper':.1}],'trials':3,'seed':123,'sample_grid':5}
    checkpoint=tmp_path/'trials.json';monte_carlo(p,checkpoint=checkpoint)
    p.tolerancing['trials']=8;resumed=monte_carlo(p,resume=checkpoint);whole=monte_carlo(p)
    assert resumed['trials']==whole['trials']
    low,high=whole['summary']['compensated']['yield_95pct_wilson_interval'];assert 0<=low<high<=1
    p.surfaces[0].radius+=1
    with pytest.raises(ValueError,match='does not match'):monte_carlo(p,resume=checkpoint)


def test_merit_selectors_limits_and_worst_reduction():
    from studio.optimize import merit
    p=example();p.analysis['backend']='cpu'
    ops=[{'type':'transmission','target':1,'weight':1,'tolerance':1,'relation':'min','reduction':'worst','selector':{'fields':[[0,0]],'wavelengths':[p.wavelengths[1]],'zooms':[0]},'limits':[0,1]}]
    residual,reports=merit(p,ops,n=5)
    assert len(reports)==1 and reports[0]['met'] and reports[0]['condition_results'][0]['zoom']==0
    assert reports[0]['condition_results'][0]['conditions']==[{'field_xy_deg':[0.,0.],'wavelength_um':p.wavelengths[1]}]


def test_independent_control_merit_sweep_and_motion_limit():
    from studio.optimize import merit,worst_value
    from studio.engineering import constraint_report
    p=example('Counterrotating anamorphic study');p.analysis['backend']='cpu';p.fields=[0.];p.wavelengths=[.5875618]
    op={'type':'rms_spot','target':0.,'relation':'max','weight':1.,'tolerance':10.,'reduction':'worst','selector':{'zooms':[0.],'controls':{'front_corrector':[0.,.5,1.]}}}
    _,rows=merit(p,[op],n=5);assert len(rows[0]['condition_results'])==3
    assert {r['controls']['front_corrector'] for r in rows[0]['condition_results']}=={0.,.5,1.}
    assert worst_value([.2,1.4],{'target':1.})==.2
    p.constraints={'enabled':True,'motion_limits':[{'control':'front_corrector','type':'rotation','lower':-30,'upper':30}]}
    result=constraint_report(p);assert not result['met'] and not all(r['met'] for r in result['motion_checks'])
