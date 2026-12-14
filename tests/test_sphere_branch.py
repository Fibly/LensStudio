"""Sphere roots: the fast hemisphere test must not accept a rounded root that misses."""
import numpy as np
import pytest
from studio import _core
from studio.model import example
from studio.optics import packed


def single_sphere(radius=10.,aperture=5.):
    p=example('Studio singlet');row=packed(p,p.wavelengths[0])[:1].copy()
    row[0,1]=radius;row[0,2]=aperture;row[0,3]=0.;row[0,8]=0.
    row[0,13:22]=np.eye(3).ravel();row[0,22:25]=0.
    return np.ascontiguousarray(row)


def test_distant_grazing_ray_below_the_cap_misses():
    # The discriminant rounds from -0.2001 to zero for this ray, which passes
    # 0.01 mm below a positive-radius cap whose vertex is at z=0.
    s=single_sphere()
    result=_core.trace(s,np.array([[-1e8,0.,-.01]]),np.array([[1.,0.,0.]]),float('nan'))
    assert result[0,8]==0


@pytest.mark.parametrize('height',[0.,1.,2.5,4.9])
def test_sphere_hits_on_the_vertex_branch_still_succeed(height):
    s=single_sphere()
    result=_core.trace(s,np.array([[height,0.,-5.]]),np.array([[0.,0.,1.]]),float('nan'))
    assert result[0,8]==1
    expected=10-np.sqrt(100-height*height)
    assert result[0,2]==pytest.approx(expected,abs=1e-12)


def test_nearly_flat_sphere_keeps_its_hits():
    # R - sqrt(R^2-q) cancels for a 2e9 mm radius; the residual must use a
    # stable sag so this vertex-branch hit at t=0 is accepted.
    s=single_sphere(2e9,60.)
    result=_core.trace(s,np.array([[58.,0.,8.410000000000002e-7]]),np.array([[0.,0.,1.]]),float('nan'))
    assert result[0,8]==1


def test_near_rim_hit_with_an_ill_conditioned_radicand_is_kept():
    # R*R-q rounds badly 1.07e-5 mm from the centre plane; the sag decides.
    s=single_sphere(200.,200.)
    result=_core.trace(s,np.array([[199.99999999999972,0.,199.99998933759701]]),np.array([[0.,0.,1.]]),float('nan'))
    assert result[0,8]==1
