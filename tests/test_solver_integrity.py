import numpy as np
import pytest
from studio.model import example
from studio.design import jitter_optimize,manufacturing_check
from studio.optics import trace

def test_jitter_respects_separate_bounds_and_asphere_cost():
    p=example();p.fields=[0];p.wavelengths=[.5875618]
    for s in p.surfaces:s.aperture=5
    q,r=jitter_optimize(p,{'iterations':35,'sample_grid':7,'radius_fraction':.04,'glass_thickness_fraction':.02,'air_gap_fraction':.1,'asphere_penalty':100,'surrogate':True})
    for a,b in zip(p.surfaces,q.surfaces):
        assert abs(b.radius/a.radius-1)<=.0400001
        if a.thickness:assert abs(b.thickness/a.thickness-1)<=.0200001
        assert b.aperture==a.aperture
    assert sum(s.kind=='asphere' for s in q.surfaces)==0
    assert r['best_score']<=r['initial_score']
    manufacturing_check(q,q.jitter)

def test_cylindrical_axis_rotation_exchanges_meridians():
    p=example();p.surfaces[0].kind='cylinder';p.surfaces[1].kind='cylinder'
    o=np.array([[1.,0.,-10],[0.,1.,-10]]);d=np.array([[0,0,1]]*2)
    a=trace(p,o,d,image=False)
    for s in p.surfaces:s.angle=90
    b=trace(p,o,d,image=False)
    assert a[0,3]==pytest.approx(b[1,4],abs=1e-8)
    assert a[1,4]==pytest.approx(0,abs=1e-9)

def test_reversing_a_transmitted_ray_recovers_input():
    p=example();o=np.array([[2.,1.,-10]]);d=np.array([[.01,.005,1.]])
    forward=trace(p,o,d,image=False);start=forward[:,:3]+forward[:,3:6]*2
    backward=trace(p,start,-forward[:,3:6],image=-10,reverse=True)
    assert backward[0,8]==1
    assert backward[0,:3]==pytest.approx(o[0],abs=1e-7)

def test_asphere_zero_coefficients_matches_sphere():
    p=example();q=p.clone();q.surfaces[0].kind='asphere'
    assert trace(q,[[2,3,-10]],[[0,0,1]])==pytest.approx(trace(p,[[2,3,-10]],[[0,0,1]]),abs=1e-10)

def test_double_gauss_template_has_real_image():
    from studio.optics import autofocus
    p=autofocus(example('Double Gauss study'),2000)
    assert p.sensor_distance>0
    manufacturing_check(p,p.jitter)
