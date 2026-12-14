import numpy as np
from studio.model import example


def test_uniform_cone_integrates_cosine_against_analytic_irradiance():
    from studio.pupil_sampling import ConeDomain
    # A centred disk radius 3 at distance 4 subtends cos(theta)=4/5.
    o=np.zeros((65536,3));domain=ConeDomain(np.array([0.,0.,-4.]),3.)
    u=(np.arange(len(o))+.5)/len(o);v=np.mod(np.arange(len(o))*.6180339887498949,1)
    d,pdf=domain.sample(o,u,v)
    # Sphere bound radius3 has sin(theta)=3/4, independent analytic result.
    expected=np.pi*(3/4)**2
    np.testing.assert_allclose(np.mean(-d[:,2]/pdf),expected,rtol=1e-12)


def test_importance_mixture_keeps_full_support_and_unbiased_weights():
    from studio.pupil_sampling import ConeDomain,ImportanceDistribution
    domain=ConeDomain(np.array([0.,0.,-10.]),2.)
    importance=ImportanceDistribution(np.array([0.,1.,0.,0.]))
    n=200000;o=np.zeros((n,3));rng=np.random.default_rng(4063)
    d,pdf=domain.sample(o,rng.random(n),rng.random(n),importance)
    assert np.all(pdf>0)
    # All quadrants remain sampleable even if importance assigns zero to three.
    assert np.any(d[:,0]>0)&np.any(d[:,0]<0)&np.any(d[:,1]>0)&np.any(d[:,1]<0)
    np.testing.assert_allclose(np.mean(-d[:,2]/pdf),np.pi*.04,rtol=.025)


def test_preview_default_does_not_depend_on_stop_aiming(monkeypatch):
    from studio.render import cpu_preview
    from studio.optics import _core
    monkeypatch.setattr(_core,'reverse_trace',lambda *args:(_ for _ in ()).throw(AssertionError('Stop aiming invoked')))
    p=example();image,report=cpu_preview(p,32,24,diagnostics=True)
    assert image.max()>0 and np.isfinite(image).all()
    assert report['sampler']=='direct_solid_angle'
    assert report['intensity_units']=='relative_irradiance'


def test_legacy_sampler_is_an_explicit_saved_comparison_choice():
    from studio.render import cpu_preview
    p=example();p.preview['sampler']='legacy_stop'
    image,report=cpu_preview(p,16,12,diagnostics=True)
    assert report['sampler']=='legacy_stop' and image.max()>0
    assert type(p).from_dict(p.to_dict()).preview['sampler']=='legacy_stop'


def test_reused_mutable_ray_origins_do_not_keep_stale_cone_geometry():
    from studio.pupil_sampling import ConeDomain
    domain=ConeDomain(np.array([0.,0.,-10.]),2.)
    origins=np.zeros((8,3));u=np.full(8,.5);v=np.zeros(8)
    first,pdf_before=domain.sample(origins,u,v)
    origins[:,2]=10.
    second,pdf_after=domain.sample(origins,u,v)
    assert not np.array_equal(first,second)
    assert np.all(pdf_after>pdf_before)
