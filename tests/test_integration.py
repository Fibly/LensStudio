import numpy as np
import pytest
from studio.model import example
from studio import exchange
from studio.optics import trace
from studio.render import GPU,flare

def test_zmx_roundtrip_preserves_trace(tmp_path):
    p=example();f=tmp_path/'lens.zmx';exchange.write_zmx(p,f);q=exchange.read_zmx(f)
    assert trace(q,[[1,2,-10]],[[0,0,1]])==pytest.approx(trace(p,[[1,2,-10]],[[0,0,1]]),abs=1e-8)

def test_lenssim_surface_spacings_round_trip(tmp_path):
    p=example('Zoom study');f=tmp_path/'lens.txt';exchange.write_lenssim(p,f);q=exchange.read_lenssim(f)
    assert [s.thickness for s in q.surfaces]==[4,15,3,0]
    text=f.read_text();assert 'd2 = 15' in text

@pytest.mark.gpu
def test_gpu_matches_cpu_for_forward_backward_and_ghosts():
    p=example();gpu=GPU();o=np.array([[0.,0.,-10.],[2.,1.,-10.],[30.,0.,-10.]])
    d=np.tile([0.,0.,1.],(3,1))
    for ghost in [(-1,-1),(0,1)]:assert gpu.trace(p,o,d,ghost=ghost)==pytest.approx(trace(p,o,d,ghost=ghost),abs=1e-7)
    o[:,2]=60;d[:,2]=-1
    assert gpu.trace(p,o,d,image=False,reverse=True)==pytest.approx(trace(p,o,d,image=False,reverse=True),abs=1e-7)

def test_uncoated_ghost_disappears_at_zero_reflectance():
    p=example();_,before=flare(p,n=15)
    assert before[0]['energy']>0
    for s in p.surfaces:s.reflectance=[[.38,0],[.78,0]]
    _,after=flare(p,n=15);assert after[0]['energy']==0

@pytest.mark.gpu
def test_optix_triangle_hit_distance_and_miss():
    from studio.scene import MeshScene
    s=MeshScene(np.array([[[-1,-1,-5],[1,-1,-5],[0,1,-5]]],float),np.ones((1,3)),np.zeros((1,3,2)),[None])
    try:
        assert s.backend=='OptiX',s.backend_reason
        r=s.intersect([[0,0,0],[5,0,0]],[[0,0,-1],[0,0,-1]])
        assert r[0]==pytest.approx([0,5,.25,.5]);assert r[1,0]==-1
    finally:s.close()

def test_unknown_zmx_records_fail_visibly(tmp_path):
    f=tmp_path/'bad.zmx';exchange.write_zmx(example(),f);f.write_text(f.read_text()+'\nUNSUPPORTED 123')
    with pytest.raises(ValueError,match='Unsupported'):exchange.read_zmx(f)

def test_native_rejects_nan_sensor():
    p=example();p.sensor_distance=float('nan')
    with pytest.raises(ValueError):p.validate()
