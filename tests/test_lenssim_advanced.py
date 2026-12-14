import pytest
from studio.model import example
from studio.exchange import write_lenssim,read_lenssim
from studio.optics import trace

def test_asphere_roundtrip_preserves_sag_terms_and_rays(tmp_path):
    p=example();p.surfaces[0].kind='asphere';p.surfaces[0].coefficients=[1e-6,2e-9,0,0];p.surfaces[0].conic=-.3
    f=tmp_path/'asphere.txt';write_lenssim(p,f);q=read_lenssim(f)
    assert q.surfaces[0].coefficients==p.surfaces[0].coefficients
    assert trace(q,[[1,2,-10]],[[0,0,1]])[:,:6]==pytest.approx(trace(p,[[1,2,-10]],[[0,0,1]])[:,:6],abs=1e-6)

def test_cylindrical_rotated_roundtrip(tmp_path):
    p=example('Anamorphic study');p.surfaces[0].angle=30;p.surfaces[1].angle=30
    f=tmp_path/'anamorphic.txt';write_lenssim(p,f);q=read_lenssim(f)
    assert q.surfaces[0].kind=='cylinder';assert q.surfaces[0].angle==pytest.approx(30)

def test_cemented_doublet_roundtrip_does_not_add_air_interfaces(tmp_path):
    p=example('Achromatic doublet');f=tmp_path/'doublet.txt';write_lenssim(p,f);q=read_lenssim(f)
    assert len(q.surfaces)==3
    assert trace(q,[[1,2,-10]],[[0,0,1]])[:,:6]==pytest.approx(trace(p,[[1,2,-10]],[[0,0,1]])[:,:6],abs=1e-6)

def test_scaled_lenssim_units_are_normalized_to_millimetres(tmp_path):
    f=tmp_path/'scaled.txt';write_lenssim(example(),f)
    f.write_text(f.read_text().replace('unit scale = 0.001','unit scale = 0.01'))
    q=read_lenssim(f)
    assert q.surfaces[0].radius==500 and q.surfaces[0].thickness==50

def test_zmx_selected_configuration_keeps_sensor_fixed(tmp_path):
    from studio.exchange import write_zmx,read_zmx
    p=example('Zoom study');p.zoom=1
    f=tmp_path/'tele.zmx';write_zmx(p,f);q=read_zmx(f)
    assert q.image_plane()==pytest.approx(p.image_plane())
    assert q.positions()==pytest.approx(p.positions())


def test_zmx_evenasph_uses_published_parameter_orders_and_rejects_higher_terms(tmp_path):
    from studio.exchange import read_zmx,write_zmx
    from studio.exchange import surface_sag
    import numpy as np
    # Ansys Even Asphere: parameter1 is r^2, parameter2 r^4, through parameter8 r^16.
    f=tmp_path/'asphere.zmx';f.write_text('MODE SEQ\nUNIT MM\nSURF 0\nDISZ INFINITY\nSURF 1\nTYPE EVENASPH\nCURV 0\nDISZ 20\nDIAM 5\nPARM 2 1e-5\nPARM 8 1e-18\nSURF 2\nDISZ 0\n')
    p=read_zmx(f);np.testing.assert_allclose(surface_sag(p.surfaces[0],np.array([2.]),np.array([0.])),[1e-5*2**4+1e-18*2**16],atol=1e-15)
    write_zmx(p,f);assert 'PARM 9 ' not in f.read_text()
    p.surfaces[0].coefficients[7]=1e-22
    with pytest.raises(ValueError,match='A16'):write_zmx(p,f)
    f.write_text(f.read_text().replace('PARM 8','PARM 9'))
    with pytest.raises(ValueError,match='coefficient'):read_zmx(f)


def test_zmx_roundtrip_keeps_xy_fields_and_wavelength_weights(tmp_path):
    from studio.exchange import read_zmx,write_zmx
    p=example();p.analysis['fields']=[{'x':1.,'y':2.,'weight':1.}];p.analysis['wavelength_weights']=[.2,.3,.5]
    f=tmp_path/'fields.zmx';write_zmx(p,f);q=read_zmx(f)
    assert q.analysis['fields']==p.analysis['fields'] and q.analysis['wavelength_weights']==p.analysis['wavelength_weights']
