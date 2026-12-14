import numpy as np
import pytest
from studio.model import example,Surface

def test_reprojection_reuses_topology_and_clips_only_to_observation_plane(monkeypatch):
    from studio.bokeh import PointBundleCache,bundle_image,project_band
    import scipy.spatial
    p=example();p.analysis['backend']='cpu';p.wavelengths=[.5875618]
    p.surfaces=[Surface(0,1,4,'Air','plane'),Surface(0,0,10,'Air','plane')];p.sensor_distance=1
    # A downstream annular obstacle must not block a preceding sensor plane.
    p.barrel={'enabled':True,'sections':[{'z_min':50,'z_max':60,'inner_radius':.001,'outer_radius':100}]}
    cache=PointBundleCache();bands,_=cache.trace(p,n=25)
    assert bands[0]['valid_rays']==bands[0]['total_rays']
    monkeypatch.setattr(scipy.spatial,'Delaunay',lambda *args,**kwargs:pytest.fail('Cached reconstruction retriangulated'))
    image,report=bundle_image(p,bands,z=2,pixels=65)
    assert image.sum()>0
    near=project_band(bands[0],2);far=project_band(bands[0],70)
    assert np.all(near[:,8]==1) and far[:,8].sum()<=1
    np.testing.assert_allclose(near[:,6],bands[0]['all_rays'][:,6]+(2-bands[0]['all_rays'][:,2])/bands[0]['all_rays'][:,5])
    with pytest.raises(ValueError):bands[0]['triangles'][0,0]=1

def test_cached_plane_absorption_matches_independent_finite_transport():
    from studio.bokeh import PointBundleCache,project_band
    from studio.optics import PreparedOptics
    p=example();p.analysis['backend']='cpu';p.wavelengths=[.5875618]
    p.surfaces=[Surface(0,1,4,'Air','plane'),Surface(0,0,10,'Air','plane')]
    p.materials['Air'].absorption=[[.4,.01],[.8,.01]];p.physics['absorption']=True
    bands,_=PointBundleCache().trace(p,n=17);band=bands[0];projected=project_band(band,20)
    prepared=PreparedOptics(p)
    try:independent=prepared.trace(band['all_launch_origins'],band['all_launch_directions'],.5875618,image=20)
    finally:prepared.close()
    # Entrance projected-area weights are separate from optical attenuation.
    expected=independent.copy();expected[:,7]*=band['incident_weights']
    np.testing.assert_allclose(projected[:,:9],expected,rtol=1e-8,atol=1e-9)

@pytest.mark.gpu
def test_gpu_bokeh_reconstruction_matches_cpu_and_keeps_resident_transport():
    from studio.bokeh import PointBundleCache,bundle_image
    from studio.render import GPU
    p=example('Anamorphic study');p.surfaces[0].angle=31;p.analysis['backend']='cpu'
    bands,_=PointBundleCache().trace(p,(2,1),n=33)
    cpu,report=bundle_image(p,bands,pixels=97)
    try:gpu=GPU()
    except (OSError,RuntimeError) as exc:pytest.skip(str(exc))
    try:
        actual,_=bundle_image(p,bands,pixels=97,bounds=report['bounds_mm'],gpu=gpu)
        assert abs(cpu-actual).sum()/cpu.sum()<2e-5
        allocations=gpu.stats()['allocations']
        bundle_image(p,bands,z=p.image_plane()+.5,pixels=97,bounds=report['bounds_mm'],gpu=gpu)
        assert gpu.stats()['allocations']==allocations
    finally:gpu.close()
