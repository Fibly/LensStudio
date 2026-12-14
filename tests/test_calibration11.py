import numpy as np
import pytest
from studio.model import example
from studio.render import GPU
from studio.optics import packed,system_trace

@pytest.mark.parametrize('weighted',[False,True])
@pytest.mark.gpu
def test_resident_calibration_matches_cpu_fields_edges_and_power(weighted):
    from studio.pupil_sampling import sparse_calibration,traced_quadrature,_sparse,_importance
    p=example('Counterrotating anamorphic study');p.surfaces[0].decenter=[.02,.01,0]
    if weighted:
        p.physics.update(polarization=True,absorption=True,source_stokes=[1,.2,.1,.1])
        for m in p.materials.values():
            if m.name!='Air':m.absorption=[[.4,.003],[.7,.001]]
    g=GPU()
    try:
        w=p.wavelengths[0];s=packed(p,w);_sparse.clear();_importance.clear()
        cpu=sparse_calibration(p,s,w);_sparse.clear();_importance.clear()
        device=sparse_calibration(p,s,w,gpu=g)
        np.testing.assert_array_equal(device[2],cpu[2])
        np.testing.assert_allclose(device[4]['pupil_edge_u'],cpu[4]['pupil_edge_u'],atol=1e-13)
        np.testing.assert_allclose(device[3],cpu[3],atol=1e-10,rtol=2e-8)
        for name in ['traced_rays','numerical','barrel_clipped']:assert device[4][name]==cpu[4][name]
        a=traced_quadrature(p,s,w,cpu[4]);b=traced_quadrature(p,s,w,device[4],gpu=g)
        np.testing.assert_array_equal(a[1],b[1]);np.testing.assert_allclose(a[2],b[2],atol=1e-10,rtol=2e-8)
        assert g.telemetry()['device_bytes']<8*1024*1024
    finally:g.close();_sparse.clear();_importance.clear()

@pytest.mark.gpu
def test_incremental_reverse_transport_keeps_coating_order_absorption_and_barrel_tail():
    from studio.pupil_sampling import domain
    p=example('Double Gauss study');p.physics.update(coatings=True,polarization=True,absorption=True,source_stokes=[1,.2,.1,.1])
    p.coatings['test']={'layers':[{'n':1.38,'k':0.,'thickness_um':.1},{'n':2.,'k':.002,'thickness_um':.08}]}
    p.surfaces[0].coating='test'
    for m in p.materials.values():
        if m.name!='Air':m.absorption=[[.4,.003],[.7,.001]]
    p.barrel={'enabled':True,'sections':[{'z_min':-30.,'z_max':-20.,'inner_radius':1.,'outer_radius':12.}]}
    g=GPU()
    try:
        s=packed(p,.55);o=np.tile([0.,0.,p.image_plane()],(301,1));d,_=domain(s).sample(o,np.linspace(0,.3,301),np.linspace(0,1,301))
        expected=system_trace(p,s,o,d,float('nan'),reverse=True,wavelength=.55)[0]
        actual=g.trace_irradiance(p,s,o,d,float('nan'),.55,reverse=True)
        np.testing.assert_array_equal(actual[:,8:],expected[:,8:])
        np.testing.assert_allclose(actual[actual[:,8]>0,:8],expected[expected[:,8]>0,:8],atol=1e-10,rtol=2e-8)
    finally:g.close()

@pytest.mark.gpu
def test_refined_field_grid_cpu_gpu_presentation_uses_every_field():
    from studio.optics import _core
    from studio.chart import pixels
    g=GPU()
    try:
        models=np.zeros((1,1,825,72,3));models[...,2]=1/72
        models[0,0,:,:,0]=np.linspace(-300,300,825)[:,None]
        colors=np.array([[1.,1.,1.],[4.,80.,0.]])
        data=np.concatenate([models.ravel(),colors.ravel()])
        expected=_core.fast_traced(models,colors,pixels(),0,48,32,1200.)
        actual=g.fast_traced(models,data,0,48,32,1200.)
        np.testing.assert_allclose(actual,expected,atol=2e-7,rtol=3e-6)
    finally:g.close()

def test_fast_interaction_uses_compact_quadrature_then_refines_without_mutating_settings(monkeypatch):
    from studio.fast_preview import FastPreview
    import studio.pupil_sampling as sampling
    p=example();before=p.to_dict();calls=[]
    def sparse(*args,**kwargs):
        rays=np.zeros((117*13,11));rays[:,8]=1.;rays[:,5]=-1.
        info={'pupil_edge_u':np.tile([.1,1.],(117,8)), 'numerical':0,'barrel_clipped':0,'traced_rays':1}
        return None,rays,None,None,info
    def quadrature(*args,rings,field_grid,**kwargs):
        calls.append((rings,field_grid));fields=np.prod(field_grid);rays=rings*12
        detail=np.zeros((fields*rays,11));detail[:,5]=-1.;detail[:,8]=1.
        return detail,np.ones(fields*rays,bool),np.full((fields,rays),1/rays),{'numerical':0,'barrel_clipped':0,'traced_rays':fields*rays}
    monkeypatch.setattr(sampling,'sparse_calibration',sparse);monkeypatch.setattr(sampling,'traced_quadrature',quadrature)
    fast=FastPreview();(_,draft),hit=fast.calibrate(p,interactive=True)
    (_,idle),hit_idle=fast.calibrate(p)
    assert draft['pupil_samples']==48 and idle['pupil_samples']==72
    assert draft['calibration_key']!=idle['calibration_key'] and not hit and not hit_idle
    assert fast.calibrate(p,interactive=True)[1] and fast.calibrate(p)[1]
    assert p.to_dict()==before


def with_band_models(p):
    # A two-layer coating on every surface, polarization, and absorption that
    # varies with wavelength, so every band has its own physical models.
    p.physics.update(coatings=True,polarization=True,absorption=True)
    p.coatings['test']={'layers':[{'n':1.38,'k':0.,'thickness_um':.1},{'n':2.,'k':.002,'thickness_um':.08}]}
    for surface in p.surfaces:
        if surface.kind!='stop':surface.coating='test'
    for material in p.materials.values():
        if material.name!='Air':material.absorption=[[.4,.003],[.7,.001]]
    return p


@pytest.mark.gpu
def test_one_band_batched_calibration_with_coatings_matches_its_own_call():
    from studio.optics import packed
    from studio.pupil_sampling import _calibration_origins,domain
    p=with_band_models(example('Double Gauss study'));g=GPU()
    try:
        if not g.multiband_physics:pytest.skip('library without banded physical models')
        w=p.wavelengths[1];s=packed(p,w);origins=_calibration_origins(p)
        axis,ex,ey,cmin,omega=domain(s).geometry(origins);geometry=np.column_stack([origins,axis,ex,ey,cmin,omega])
        banded=g.calibrate_pupil_bands(p,[s],[w],[geometry])[0];alone=g.calibrate_pupil(p,s,w,geometry)
        for x,y in zip(banded,alone):np.testing.assert_array_equal(x,y)
    finally:g.close()


@pytest.mark.parametrize('physical',[False,True])
@pytest.mark.parametrize('lens',['Double Gauss study','Counterrotating anamorphic study'])
@pytest.mark.gpu
def test_bands_calibrated_together_match_each_band_alone(lens,physical):
    # One launch sequence for every band must give each band's own result,
    # statistics included, with each band's own physical models.
    from studio.optics import packed_bands
    from studio.pupil_sampling import sparse_calibration,sparse_calibrations,_sparse,_importance
    p=example(lens);g=GPU()
    if physical:with_band_models(p)
    try:
        if not getattr(g,'multiband_calibration',False):pytest.skip('library without batched calibration')
        if physical and not g.multiband_physics:pytest.skip('library without banded physical models')
        batched=[];original=g.calibrate_pupil_bands
        g.calibrate_pupil_bands=lambda *a,**k:(lambda r:(batched.append(r is not None),r)[1])(original(*a,**k))
        surfaces=packed_bands(p,p.wavelengths);_sparse.clear();_importance.clear()
        together=sparse_calibrations(p,surfaces,p.wavelengths,gpu=g);_sparse.clear();_importance.clear()
        alone=[sparse_calibration(p,s,w,gpu=g) for s,w in zip(surfaces,p.wavelengths)]
        for a,b in zip(together,alone):
            for x,y in zip(a[:4],b[:4]):np.testing.assert_array_equal(x,y)
            np.testing.assert_array_equal(a[4]['pupil_edge_u'],b[4]['pupil_edge_u'])
            assert {k:v for k,v in a[4].items() if k!='pupil_edge_u'}=={k:v for k,v in b[4].items() if k!='pupil_edge_u'}
        assert batched==[True]
    finally:
        g.close();_sparse.clear();_importance.clear()


@pytest.mark.parametrize('physical',[False,True])
@pytest.mark.gpu
def test_band_quadratures_traced_together_match_each_band_alone(physical):
    from studio.optics import packed_bands
    from studio.pupil_sampling import sparse_calibrations,traced_quadrature,traced_quadratures,_sparse,_importance
    p=example('Double Gauss study');g=GPU()
    if physical:with_band_models(p)
    try:
        if not getattr(g,'multiband_irradiance',False):pytest.skip('library without batched irradiance traces')
        if physical and not g.multiband_physics:pytest.skip('library without banded physical models')
        surfaces=packed_bands(p,p.wavelengths);_sparse.clear();_importance.clear()
        calibrations=[c[4] for c in sparse_calibrations(p,surfaces,p.wavelengths,gpu=g)]
        for rings,grid in ((4,(25,17)),(6,(33,25))):
            together=traced_quadratures(p,surfaces,p.wavelengths,calibrations,gpu=g,rings=rings,field_grid=grid)
            alone=[traced_quadrature(p,s,w,c,gpu=g,rings=rings,field_grid=grid) for s,w,c in zip(surfaces,p.wavelengths,calibrations)]
            for a,b in zip(together,alone):
                for x,y in zip(a[:3],b[:3]):np.testing.assert_array_equal(x,y)
                assert a[3]==b[3]
    finally:
        g.close();_sparse.clear();_importance.clear()


@pytest.mark.gpu
def test_spectra_beyond_64_bands_keep_gpu_calibration():
    # The batched calls take up to 64 bands; larger spectra are split or traced
    # per band, never failed over to the CPU.
    from studio.fast_preview import FastPreview
    from studio.pupil_sampling import _sparse,_importance
    p=example('Double Gauss study');p.wavelengths=list(np.linspace(.45,.65,65));g=GPU()
    try:
        _sparse.clear();_importance.clear()
        (_,report),_=FastPreview().calibrate(p,None,g,interactive=True)
        assert report['calibration_rays']>0
    finally:
        g.close();_sparse.clear();_importance.clear()


@pytest.mark.gpu
def test_physical_model_frames_prepare_quadrature_rays_once(monkeypatch):
    # Bands with physical models that a library cannot hold for every band are
    # traced one by one; their rays must not be prepared for a batch first.
    import studio.pupil_sampling as sampling
    from studio.optics import packed_bands
    p=example('Double Gauss study');p.physics['polarization']=True;g=GPU();g.multiband_physics=False
    try:
        surfaces=packed_bands(p,p.wavelengths);sampling._sparse.clear();sampling._importance.clear()
        calibrations=[c[4] for c in sampling.sparse_calibrations(p,surfaces,p.wavelengths,gpu=g)]
        prepared=[];original=sampling._quadrature_rays
        monkeypatch.setattr(sampling,'_quadrature_rays',lambda *a,**k:(prepared.append(1),original(*a,**k))[1])
        sampling.traced_quadratures(p,surfaces,p.wavelengths,calibrations,gpu=g)
        assert len(prepared)==len(p.wavelengths)
    finally:
        g.close();sampling._sparse.clear();sampling._importance.clear()


@pytest.mark.gpu
def test_batched_trace_steps_aside_when_its_buffers_do_not_fit():
    # A 4096x4743 Reference frame leaves little of the session's 512 MiB. A
    # batch whose buffers do not fit returns None for the per-band path rather
    # than failing, and gives back what it allocated.
    from studio.optics import packed_bands
    p=example('Double Gauss study');reference=p.clone();reference.preview['mode']='Physical reference';g=GPU()
    try:
        if not getattr(g,'multiband_irradiance',False):pytest.skip('library without batched irradiance traces')
        g.render_samples(reference,4096,4743,0,1);before=g.telemetry()['device_bytes']
        surfaces=packed_bands(p,p.wavelengths);rays=200000
        origins=np.tile([[0.,0.,p.image_plane()]],(rays,1));directions=np.tile([[0.,0.,-1.]],(rays*len(surfaces),1))
        assert g.trace_irradiance_bands(p,surfaces,p.wavelengths,origins,directions,float('nan'),reverse=True) is None
        assert g.telemetry()['device_bytes']<=before+len(surfaces)*len(surfaces[0])*33*8
    finally:g.close()
