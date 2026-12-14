"""Point-source preview transport, independent of scientific stop inversion."""
import numpy as np
import pytest
from studio.model import example,Surface


def test_direct_bokeh_matches_analytic_finite_point_source_and_flux():
    from studio.bokeh import preview_point_bundle,plane_points
    p=example();p.analysis['backend']='cpu';p.wavelengths=[.5875618]
    p.surfaces=[Surface(0.,1.,4.,'Air','plane'),Surface(0.,0.,10.,'Air','plane')]
    p.sensor_distance=10.;p.preview['distance']=1000.
    band=preview_point_bundle(p,(0,0),n=25)[0];xy=band['all_targets_mm']
    assert band['valid_rays']==len(xy)
    np.testing.assert_allclose(plane_points(band,p.image_plane()),xy*(1+p.image_plane()/1000),atol=1e-11)
    np.testing.assert_allclose(band['rays'][:,7],1000**3/(1000**2+(xy*xy).sum(1))**1.5,rtol=1e-8)


def test_preview_does_not_invert_the_stop_and_retains_sensor_plane(monkeypatch):
    from studio.bokeh import simulated_bokeh
    from studio.optics import PreparedOptics
    def fail(*args,**kwargs):raise AssertionError('Preview must trace incident light directly')
    monkeypatch.setattr(PreparedOptics,'aim',fail)
    p=example('Double Gauss study');p.analysis['backend']='cpu';before=p.to_dict()
    image,report=simulated_bokeh(p,(2,1),n=25,pixels=65,sampler='entrance')
    assert image.max()>0 and np.isfinite(image).all() and p.to_dict()==before
    assert report['sampler']=='entrance_projection' and report['plane_z_mm']==p.image_plane()
    assert report['sampling_qualified'] is None


@pytest.mark.gpu
def test_direct_bokeh_cuda_matches_cpu_exit_bundle_and_irradiance():
    from studio.bokeh import preview_point_bundle,bundle_image
    from studio.render import GPU
    p=example('Anamorphic study');p.surfaces[0].angle=27.;p.surfaces[0].decenter=[.1,.05,0.]
    p.analysis['backend']='cpu';expected=preview_point_bundle(p,(3,1),n=33)
    try:gpu=GPU()
    except (OSError,RuntimeError) as exc:pytest.skip(str(exc))
    try:
        q=p.clone();q.analysis['backend']='cuda';actual=preview_point_bundle(q,(3,1),n=33,gpu=gpu)
    finally:gpu.close()
    for a,b in zip(actual,expected):
        np.testing.assert_array_equal(a['all_rays'][:,8],b['all_rays'][:,8])
        np.testing.assert_allclose(a['rays'],b['rays'],rtol=1e-8,atol=1e-9)
    image,report=bundle_image(p,expected,pixels=97)
    other,_=bundle_image(p,actual,pixels=97,bounds=report['bounds_mm'])
    assert abs(image-other).sum()/image.sum()<1e-5


def test_flare_source_marker_traces_irradiance_without_inverse_aiming(monkeypatch):
    from studio.flare_preview import source_projection
    from studio.optics import PreparedOptics
    monkeypatch.setattr(PreparedOptics,'aim',lambda *args:pytest.fail('Marker should use actual direct light'))
    p=example('Double Gauss study');p.analysis['backend']='cpu';p.preview.update(light_x=0.,light_y=0.)
    marker=source_projection(p)
    assert marker['status']=='on_sensor' and marker['valid_rays']>0
    assert np.linalg.norm(marker['sensor_xy_mm'])<1e-9 and 'centroid' in marker['method']


def test_cached_exit_rays_reproject_sensor_and_invalidate_changed_transport(monkeypatch):
    from studio.bokeh import PointBundleCache,bundle_image,preview_point_bundle
    import studio.bokeh as bokeh
    calls=[]
    def traced(*args,**kwargs):
        calls.append(1)
        return preview_point_bundle(*args,**kwargs)
    monkeypatch.setattr(bokeh,'preview_point_bundle',traced)
    p=example('Double Gauss study');p.analysis['backend']='cpu'
    cache=PointBundleCache()
    bands,hit=cache.trace(p,(2,1),n=25);assert not hit
    image,report=bundle_image(p,bands,pixels=65)
    q=p.clone();q.sensor_distance+=.5;q.preview['exposure']+=1
    reused,hit=cache.trace(q,(2,1),n=25)
    assert hit and reused is bands and len(calls)==1
    other,_=bundle_image(q,reused,pixels=65,bounds=report['bounds_mm'])
    assert not np.array_equal(image,other)
    with pytest.raises(ValueError):reused[0]['all_rays'][0,0]=123
    q.surfaces[0].radius+=.1
    assert not cache.trace(q,(2,1),n=25)[1]
    assert not cache.trace(q,(2.1,1),n=25)[1]
    q.physics['polarization']=True
    assert not cache.trace(q,(2.1,1),n=25)[1]
    assert len(calls)==4


def test_cached_exit_rays_keep_distance_wavelength_sampling_and_cancel_contract():
    import threading
    from studio.bokeh import PointBundleCache
    p=example();p.analysis['backend']='cpu'
    cache=PointBundleCache(max_entries=2)
    assert not cache.trace(p,n=17)[1]
    assert not cache.trace(p,n=19)[1]
    q=p.clone();q.wavelengths=[.55]
    assert not cache.trace(q,n=17)[1]
    assert len(cache.entries)==2
    assert not cache.trace(q,distance=2001,n=17)[1]
    cancel=threading.Event();cancel.set()
    with pytest.raises(InterruptedError):cache.trace(q,distance=2001,n=17,cancel=cancel)


def test_viewport_focus_estimate_uses_direct_preview_transport(monkeypatch):
    from studio.focus_visual import focus_visual
    from studio.optics import PreparedOptics
    monkeypatch.setattr(PreparedOptics,'aim',lambda *args:pytest.fail('Viewport overlay cannot run inverse aiming'))
    p=example('Double Gauss study');before=p.to_dict()
    result=focus_visual(p,preview=True)
    assert result['valid'] and np.isfinite(result['sensor_rms_mm']) and 0<len(result['segments'])<=13
    assert result['sampler']=='entrance_projection' and result['sampling_qualified'] is None
    assert p.to_dict()==before
