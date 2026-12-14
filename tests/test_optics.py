import numpy as np
import pytest
from studio.model import example, Project, Material
from studio.optics import trace, focal_lengths, pupil, diffraction

def test_singlet_paraxial_focal_length_matches_thick_lens_equation():
    p = example()
    # n=1.5, R1=50, R2=-50, t=5 -> power .0196666667 / mm
    assert focal_lengths(p)[0] == pytest.approx(50.84745763, rel=2e-5)

def test_axial_ray_remains_axial_and_accumulates_glass_path():
    p = example()
    r = trace(p, [[0,0,-1]], [[0,0,1]], image=False)
    assert r[0, :3] == pytest.approx([0,0,5], abs=1e-8)
    assert r[0,6] == pytest.approx(8.5, abs=1e-8)
    assert r[0,8] == 1

def test_aperture_blocks_marginal_ray():
    p=example(); p.surfaces[0].aperture=2
    assert trace(p, [[3,0,-1]], [[0,0,1]])[0,8] == 0

def test_sellmeier_bk7_index():
    m=Material('BK7','sellmeier',[1.03961212,.00600069867,.231792344,.0200179144,1.01046945,103.560653])
    assert m.index(.5875618) == pytest.approx(1.5168,abs=2e-5)

def test_native_round_trip_and_reject_future_schema(tmp_path):
    p=example(); f=tmp_path/'design.lens'; p.save(f)
    assert Project.load(f).to_dict()==p.to_dict()
    d=p.to_dict(); d['schema']=999
    with pytest.raises(ValueError): Project.from_dict(d)

def test_diffraction_circular_pupil_first_zero():
    xy=pupil(71,1)
    x=np.array([0,1.21967])
    out=diffraction(xy,np.zeros(len(xy)),x,np.array([0.]),wavelength_um=1.,focal_mm=2000.)
    assert out[0,1]/out[0,0] < .001
