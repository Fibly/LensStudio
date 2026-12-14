import numpy as np
from studio.model import example
from studio.construction import restructure


def test_rear_insertion_keeps_partial_reference_image_and_diagnostics():
    from studio.render import cpu_preview
    p=example();p,_=restructure(p,'insert',[1],kind='element')
    cpu_preview(p,80,53)
    image,diagnostics=cpu_preview(p,80,53,diagnostics=True)
    assert image.shape==(53,80,3) and np.isfinite(image).all()
    assert diagnostics['rays']==80*53
    assert 'numerical' in diagnostics and 'clipped' in diagnostics
    assert image.max()>0


def test_fast_calibration_is_reused_and_optical_change_invalidates():
    from studio.fast_preview import FastPreview
    p=example();cache=FastPreview()
    image,report=cache.render(p,120,80)
    assert np.isfinite(image).all() and image.max()>0
    assert not report['cache_hit']
    _,report=cache.render(p,120,80)
    assert report['cache_hit']
    p.surfaces[0].radius+=1
    _,report=cache.render(p,120,80)
    assert not report['cache_hit']


def test_fast_mode_never_invokes_per_pixel_tracer(monkeypatch):
    from studio.fast_preview import FastPreview
    p=example();cache=FastPreview();cache.render(p,80,53)
    from studio import optics
    monkeypatch.setattr(optics._core,'aim_reverse',lambda *a: (_ for _ in ()).throw(AssertionError('Unexpected rays')))
    image,report=cache.render(p,160,107)
    assert report['cache_hit'] and image.shape==(107,160,3)


def test_depth_blur_matches_analytic_gaussian_rectangle():
    from math import erf,sqrt
    from studio.optics import _core
    for sigma in (1.,20.,100.):
        for x,y in ((0.,0.),(21.31,90.7),(-30.29,111.2)):
            models=np.empty((1,117,6));models[:]=[x-130,y,sigma*sigma,0.,sigma*sigma,1.]
            alpha=.25*(erf((22-x)/(sqrt(2)*sigma))-erf((-22-x)/(sqrt(2)*sigma)))*(erf((100-y)/(sqrt(2)*sigma))-erf((-100-y)/(sqrt(2)*sigma)))
            expected=np.array([.02,.03,.05])*(1-alpha)+np.array([.2,.7,.5])*alpha
            np.testing.assert_allclose(_core.estimate_scene(models,0,1,1)[0,0],expected,atol=2e-6,rtol=0)
