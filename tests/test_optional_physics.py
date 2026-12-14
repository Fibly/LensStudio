import numpy as np
import pytest
from studio.model import example,Material
from studio.physical_models import coating_amplitudes,thermal_index,thermal_project,basis,coherency,stokes,ModelDataError


def test_coating_energy_reciprocity_and_quarter_wave_ar():
    wavelength=.55;n=np.sqrt(1.5);layers=[(n,0.,wavelength/(4*n))]
    for pol in ('s','p'):
        ar=coating_amplitudes(1,1.5,layers,wavelength,1,pol);assert ar['R']<1e-25 and ar['T']==pytest.approx(1.)
        for angle in (0,.3,.6):
            ci=np.cos(angle);ct=np.sqrt(1-(np.sin(angle)/1.5)**2)
            a=coating_amplitudes(1,1.5,[(1.7,0,.13),(1.3,0,.08)],wavelength,ci,pol)
            b=coating_amplitudes(1.5,1,[(1.3,0,.08),(1.7,0,.13)],wavelength,ct,pol)
            assert a['R']+a['T']+a['A']==pytest.approx(1)
            assert a['T']==pytest.approx(b['T'],abs=1e-12)
        absorbing=coating_amplitudes(1,1.5,[(2.,.2,.1)],wavelength,.9,pol);assert absorbing['A']>0
        tir=coating_amplitudes(1.5,1,[],wavelength,.5,pol);assert tir['R']==pytest.approx(1) and tir['T']==0


def test_glass_absorption_and_polarization_are_applied_to_reference_rays():
    from studio.optics import trace,PreparedOptics
    p=example();o=np.array([[0.,0.,-1.]]);d=np.array([[0.,0.,1.]])
    base=trace(p,o,d);p.materials['Glass'].absorption=[[.38,.2],[.78,.2]];p.physics['absorption']=True
    absorbed=trace(p,o,d);assert absorbed[0,7]==pytest.approx(base[0,7]*np.exp(-1))
    p.physics.update(absorption=False,polarization=True,source_stokes=[1,1,0,0]);prepared=PreparedOptics(p)
    try:
        rays=prepared.trace(o,d);assert prepared.backend=='CPU physical models'
        assert rays[0,7]==pytest.approx(base[0,7])
        np.testing.assert_allclose(prepared.last_stokes[0],[base[0,7],base[0,7],0,0],atol=1e-12)
    finally:prepared.close()


def test_polarization_basis_and_coherency_remain_physical():
    for d in ([0,0,1],[1,0,0],[.2,.3,.9],[0,0,-1]):
        b=basis(d);np.testing.assert_allclose(b.T@b,np.eye(2),atol=1e-12);np.testing.assert_allclose(b.T@np.array(d),[0,0],atol=1e-12)
    np.testing.assert_allclose(stokes(coherency([1,.2,.3,.4])),[1,.2,.3,.4])
    with pytest.raises(ModelDataError):coherency([1,2,0,0])


def test_schott_temperature_formula_matches_published_bk7_e_line():
    # SCHOTT N-BK7 datasheet: +20/+40 C relative coefficient at e line, 3.0e-6/K.
    material=Material('N-BK7','sellmeier',[1.03961212,.00600069867,.231792344,.0200179144,1.010469450,103.560653],thermooptic={'D0':1.86e-6,'D1':1.31e-8,'D2':-1.37e-11,'E0':4.34e-7,'E1':6.27e-10,'lambda_TK_um':.17,'cte_per_K':7.1e-6,'cte_temperature_range_C':[-30,70]})
    wave=.546074;settings={'thermal':True,'temperature_C':40.}
    average=(thermal_index(material,wave,settings)-material.index(wave))/20
    assert average==pytest.approx(3.0e-6,abs=.1e-6)
    p=example();p.materials['Glass']=material;p.materials['Glass'].name='Glass';p.physics.update(settings,mount_cte_per_K=0.)
    q=thermal_project(p);assert q.surfaces[0].thickness==pytest.approx(5*(1+20*7.1e-6));assert p.surfaces[0].thickness==5
    with pytest.raises(ModelDataError):thermal_index(material,wave,{**settings,'temperature_C':150.})


def test_missing_advanced_data_stops_renders_and_science():
    # An enabled model with invalid data is never replaced by the ordinary model.
    from studio.render import cpu_preview
    from studio.optics import trace
    p=example();p.physics['absorption']=True
    with pytest.raises(ModelDataError,match='turn off Absorption'):cpu_preview(p,24,16,diagnostics=True)
    with pytest.raises(ModelDataError):trace(p,np.array([[0.,0.,-1.]]),np.array([[0.,0.,1.]]))


def test_mueller_and_jones_propagate_same_stokes():
    from studio.physical_models import jones_to_mueller
    J=np.array([[.6,.2j],[.1j,.8*np.exp(.4j)]])
    S=np.array([1,.2,.3,.4]);np.testing.assert_allclose(jones_to_mueller(J)@S,stokes(J@coherency(S)@J.conj().T),atol=1e-12)
    np.testing.assert_allclose(jones_to_mueller(np.eye(2)),np.eye(4))


def test_physical_wave_retains_complex_film_channels():
    from studio.optics import wave_analysis
    p=example();p.analysis['backend']='cpu';p.surfaces[0].aperture=p.surfaces[1].aperture=3
    ordinary=wave_analysis(p,n=13,pixels=33)
    p.physics['polarization']=True
    unpolarized=wave_analysis(p,n=13,pixels=33)
    np.testing.assert_allclose(unpolarized['psf'],ordinary['psf'],atol=5e-4)
    p.coatings={'AR':{'layers':[{'n':1.38,'thickness_um':.1}]}};p.surfaces[0].coating='AR';p.physics['coatings']=True
    coated=wave_analysis(p,n=13,pixels=33)
    assert coated['mean_transmitted_power']>ordinary['mean_transmitted_power']
    assert np.isfinite(coated['psf']).all() and 'Jones channels' in coated['method']


def test_immersed_wave_sampling_and_measured_na_use_medium_index():
    from studio.optics import wave_analysis,autofocus,launch_bundle,PreparedOptics
    from studio.engineering import system_report
    p=example();p.surfaces[-1].material='Glass';p.surfaces[0].aperture=p.surfaces[1].aperture=2.;p.analysis.update(backend='cpu',conjugate='infinity');p=autofocus(p)
    wave=wave_analysis(p,n=13,pixels=33)
    # Intensity can contain twice the maximum field spatial frequency, n sin(theta)/lambda.
    expected=p.analysis['reference_wavelength']*.001/(4*1.5*(wave['max_ray_slope']/np.sqrt(1+wave['max_ray_slope']**2)))
    assert wave['intensity_nyquist_pitch_mm']==pytest.approx(expected)
    prepared=PreparedOptics(p,distance=np.inf)
    try:
        _,o,d,_=launch_bundle(p,0,np.inf,13,prepared=prepared);r=prepared.trace(o,d)
        expected_na=1.5*np.max(np.linalg.norm(r[r[:,8]>0,3:5],axis=1))
    finally:prepared.close()
    assert system_report(p,n=13)['measured_rays']['axial_image_na']==pytest.approx(expected_na)


def test_calibrated_radiometry_matches_clear_aperture_and_scaling():
    from studio.model import Surface
    from studio.radiometry import report,electron_count
    p=example();p.surfaces=[Surface(0,0,5,'Air','plane')];p.sensor_distance=20.;p.analysis['backend']='cpu'
    p.physics.update(radiometry=True,radiometric_source={'type':'uniform_radiance','spectrum':[[.5,2.],[.6,2.]]})
    p.sensor_response={'pixel_width_um':5.,'pixel_height_um':5.,'exposure_s':.01,'quantum_efficiency':[[.5,.7],[.6,.7]],'shot_noise':True,'read_noise_electrons':3.}
    r=report(p,n=17)['rows'][0];expected=2*.1*np.pi*25/(400+25)
    assert r['irradiance_W_m2']==pytest.approx(expected,rel=.001)
    assert r['expected_electrons']==pytest.approx(electron_count([.5,.6],[expected/.1]*2,p.sensor_response),rel=.001)
    p.sensor_response['exposure_s']*=2;p.sensor_response['pixel_width_um']*=2
    assert report(p,n=17)['rows'][0]['expected_electrons']==pytest.approx(4*r['expected_electrons'])
    p.sensor_response={};assert 'expected_electrons' not in report(p,n=17)['rows'][0]


def test_calibrated_radiometry_preserves_radiance_over_index_squared():
    from studio.model import Surface
    from studio.radiometry import report
    from scipy.integrate import quad
    p=example();p.surfaces=[Surface(0,0,5,'Glass','plane')];p.sensor_distance=20.;p.analysis['backend']='cpu'
    p.physics.update(radiometry=True,radiometric_source={'type':'uniform_radiance','spectrum':[[.5,2.],[.6,2.]]})
    # Independent Fresnel/etendue integral, sensor immersed in n=1.5.
    def transmitted(theta):
        c=np.cos(theta);ct=np.sqrt(1-(1.5*np.sin(theta))**2)
        rs=((1.5*c-ct)/(1.5*c+ct))**2;rp=((c-1.5*ct)/(c+1.5*ct))**2
        return (1-(rs+rp)/2)*c*np.sin(theta)
    expected=2*.1*1.5**2*2*np.pi*quad(transmitted,0,np.arctan(5/20))[0]
    assert report(p,n=17)['rows'][0]['irradiance_W_m2']==pytest.approx(expected,rel=.002)
