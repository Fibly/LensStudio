"""Analytic witnesses for first-root, sag-domain and grazing-ray regressions."""
import pytest
import numpy as np
from studio.optics import _core


def surface(kind=2, radius=0., aperture=4., conic=0., a4=1.):
    s=np.zeros((1,33));s[0,1:4]=radius,aperture,conic;s[0,4]=a4
    s[0,8]=kind;s[0,10:12]=1.;s[0,12]=0
    s[0,13:22]=np.eye(3).ravel()
    return s


def ray(s,o,d):
    return _core.trace_detailed(s,np.array([o],float),np.array([d],float),float('nan'),False,True)[0]


def test_backward_spherical_cap_is_not_reported_as_a_physical_miss():
    # On the vertex plane, an off-axis positive-R cap lies behind a -Z ray.
    r=ray(surface(kind=0,radius=100.,aperture=10.,a4=0),[1.,0.,0.],[0.,0.,-1.])
    assert r[9]==4 and r[8]==0


def test_horizontal_ray_intersects_polynomial_asphere():
    # z=x^4: at z=1, the first intersection from x=-2 is x=-1.
    r=ray(surface(),[-2,0,1],[1,0,0])
    assert r[9]==0
    np.testing.assert_allclose(r[:3],[-1,0,1],atol=1e-9,rtol=0)


def test_invalid_vertex_plane_guess_does_not_hide_a_valid_conic_root():
    # Sphere radius 2, upper ray crosses the actual lower cap at x=sqrt(3).
    # The vertex-plane guess is x=3, outside the sag domain.
    r=ray(surface(kind=2,radius=2,aperture=2,a4=0),[3,0,0],[-1,0,1])
    assert r[9]==0
    # x+z=3; (x)^2+(z-2)^2=4 => x=(1+sqrt(7))/2.
    x=(1+np.sqrt(7))/2
    np.testing.assert_allclose(r[:3],[x,0,3-x],atol=1e-9,rtol=0)


def test_asphere_search_returns_first_of_multiple_positive_intersections():
    # z=1 while x moves -2 to +2: roots at -1,+1. Plane-seeded Newton
    # is undefined for this horizontal ray and must not choose the later root.
    r=ray(surface(),[-2,0,1],[1,0,1e-16])
    assert r[9]==0 and abs(r[0]+1)<1e-9


def test_first_root_outside_circular_clear_aperture_does_not_hide_admissible_root():
    # y=1, z=7-2*x meets z=(x^2+1)^2 twice. The negative-x root
    # is inside the rectangular search box but outside the circular aperture.
    s=surface(aperture=1.7)
    roots=np.roots([1.,0.,2.,2.,-6.]);x=float(next(r.real for r in roots if abs(r.imag)<1e-12 and r.real>0))
    r=ray(s,[-3,1,13],[1,0,-2])
    assert r[9]==0
    np.testing.assert_allclose(r[:3],[x,1,7-2*x],atol=1e-8,rtol=0)


def test_nonmonotone_asphere_skips_extrapolated_roots_outside_finite_cap():
    # z=q^2*(q-4)^2; at z=4 the first two roots lie outside the cap.
    s=surface(aperture=1.8,a4=16);s[0,5]=-8;s[0,6]=1
    r=ray(s,[-3,.5,4],[1,0,0])
    x=-np.sqrt(2-np.sqrt(2)-.25)
    assert r[9]==0
    np.testing.assert_allclose(r[:3],[x,.5,4],atol=1e-8,rtol=0)


def test_conic_cylinder_uses_cylindrical_sag_branch():
    s=surface(kind=3,radius=2,aperture=4,conic=-1,a4=0)
    # Parabolic cylinder z=x^2/4, independent of y.
    r=ray(s,[1,2,-2],[0,0,1])
    assert r[9]==0
    np.testing.assert_allclose(r[:3],[1,2,.25],atol=1e-10,rtol=0)


def test_bounded_asphere_miss_is_physical_not_a_newton_failure():
    # z=x^4 cannot reach z=-1 inside or outside its aperture.
    r=ray(surface(),[-2,0,-1],[1,0,0])
    assert r[9] in (1,2)


def test_tangent_polynomial_ray_is_not_silently_reported_as_a_miss():
    r=ray(surface(),[-2,0,0],[1,0,0])
    assert r[9] in (0,5,6)
    if r[9]==0:assert abs(r[0])<1e-7


def test_invalid_aperture_domain_is_not_qualified_as_physical_blockage():
    r=ray(surface(radius=-.5,aperture=4,a4=0),[2,0,-2],[0,0,1])
    assert r[9]==3


def test_reverse_differential_matches_closed_form_plane_direction():
    s=surface(kind=4,a4=0);o=np.array([[0.,0.,10.]])
    r=_core.aim_reverse_jacobian(s,o,np.array([[1.,2.]]),0)[0]
    assert r[3]==0
    v=np.array([1.,2.,-10.]);length=np.sqrt(105.)
    np.testing.assert_allclose(r[:3],v/length,atol=1e-12,rtol=0)
    np.testing.assert_allclose(r[4:7],np.array([1.,0.,0.])/length-v/(105.*length),atol=1e-12,rtol=0)
    np.testing.assert_allclose(r[7:10],np.array([0.,1.,0.])/length-v*2/(105.*length),atol=1e-12,rtol=0)


def test_twelfth_asphere_term_participates_in_first_root_isolation():
    s=surface(a4=0);s[0,32]=1.
    r=ray(s,[-2,0,1],[1,0,0])
    assert r[9]==0
    np.testing.assert_allclose(r[:3],[-1,0,1],atol=1e-9,rtol=0)


def test_tilted_cylinder_intersection_matches_local_analytic_sag():
    from scipy.spatial.transform import Rotation
    s=surface(kind=3,radius=2,conic=-1,a4=0)
    R=Rotation.from_euler('xyz',[13,27,41],degrees=True).as_matrix();s[0,13:22]=R.ravel();s[0,22:25]=[3,4,5]
    s[0,9]=.3;u=.5*np.cos(.3)+np.sin(.3);hit=np.array([.5,1,u*u/4])
    o=R@(hit-[0,0,2])+s[0,22:25];r=ray(s,o,R@np.array([0,0,1]))
    assert r[9]==0
    np.testing.assert_allclose(r[:3],R@hit+s[0,22:25],atol=1e-9,rtol=0)


def test_forward_reachability_recovers_reciprocal_witness_and_rejects_clipped_branch():
    from test_release062_fixes import difficult_reciprocal
    from studio.optics import packed
    s=packed(difficult_reciprocal())[::-1].copy();Q=np.diag([1.,-1.,-1.]);offset=np.array([0.,0.,34.658916285421244])
    s[:,22:25]=s[:,22:25]@Q.T+offset
    for a in s:
        a[13:22]=(Q@a[13:22].reshape(3,3)).ravel();a[10],a[11]=a[11],a[10]
    source=Q@np.array([-14.343421636613073,10.866548972492344,58.86762523581932])+offset
    known=Q@np.array([.47164995030647416,-.19506562103225566,-.8599393745300892])
    launch=source[2]+1.;o=source+known/known[2]
    assert _core.trace_detailed(s,o[None],known[None],float('nan'))[0,9]==0
    first=s[0];r=first[2];x,y=np.meshgrid(np.linspace(-r,r,65),np.linspace(-r,r,65));xy=np.column_stack([x.ravel(),y.ravel()]);xy=xy[np.sum(xy*xy,axis=1)<=r*r]
    sag=first[1]*(1-np.sqrt(1-np.sum(xy*xy,axis=1)/first[1]**2))
    world=np.column_stack([xy,sag])@first[13:22].reshape(3,3).T+first[22:25]
    delta=world-source;origins=np.ascontiguousarray(world+delta*((launch-world[:,2])/delta[:,2])[:,None])
    mapped=_core.forward_seedmap(s,origins,len(s)-1,source,False);mapped=np.ascontiguousarray(mapped[np.isfinite(mapped).all(1)])
    target=np.array([[6.626044676133186,1.6588327303976065]])
    result=_core.aim_seeded(s,target,len(s)-1,source,False,launch,mapped)
    assert result[0,7]==0 and result[0,8]<1e-8
    np.testing.assert_allclose(result[0,3:6],known,atol=1e-8,rtol=0)
    assert _core.trace_detailed(s,result[:,:3],result[:,3:6],float('nan'))[0,9]==0


def test_two_transmitted_branches_are_reported_as_ambiguous():
    from test_release062_fixes import difficult_reciprocal
    from studio.optics import packed
    s=packed(difficult_reciprocal());s[2,2]=12.
    o=np.array([[-14.343421636613073,10.866548972492344,58.86762523581932]])
    target=np.array([[6.626044676133186,1.6588327303976065]])
    for direction in [[.47164995030647416,-.19506562103225566,-.8599393745300892],
                      [.48233711981893346,-.1849621122885538,-.8562359019934472]]:
        r=_core.trace_detailed(s,o,np.array([direction]),float('nan'),True,True)
        assert r[0,9]==0
        np.testing.assert_allclose(r[0,:2],target[0],atol=1e-8,rtol=0)
    assert _core.aim_reverse(s,o,target,0)[0,3]==12


def alternate_cap_witness():
    # The extrapolated first intersection is outside the clear cap. Clipping
    # selects a later intersection with a different normal and stop intercept.
    s=np.concatenate([surface(kind=4,aperture=100,a4=0),surface(aperture=1.7)])
    s[1,10]=1.1
    source=np.array([[-3.,1.,13.]])
    direction=np.array([[.45,-.1,-1.]])
    return s,source,direction


def test_reverse_success_independently_hits_the_physical_stop_target():
    s,source,direction=alternate_cap_witness()
    target=np.ascontiguousarray(_core.trace_detailed(s,source,direction,float('nan'),True,False)[:,:2])
    result=_core.aim_reverse(s,source,target,0)
    physical=_core.trace_detailed(s,source,result[:,:3].copy(),float('nan'),True,True)
    assert result[0,3]!=0 or not physical[0,8] or np.linalg.norm(physical[0,:2]-target[0])<1e-8


def test_forward_success_independently_hits_the_physical_stop_target():
    s,origin,direction=alternate_cap_witness();s=s[::-1].copy();s[0,10:12]=[1.,1.1]
    direction[0,0]=.55
    target=np.ascontiguousarray(_core.trace_detailed(s,origin,direction,float('nan'),False,False)[:,:2])
    mapped=_core.forward_seedmap(s,origin,1,direction[0],True)
    result=_core.aim_seeded(s,target,1,direction[0],True,13.,mapped)
    physical=_core.trace_detailed(s,result[:,:3].copy(),result[:,3:6].copy(),float('nan'),False,True)
    assert result[0,7]!=0 or not physical[0,8] or np.linalg.norm(physical[0,:2]-target[0])<1e-8


def test_initial_aim_does_not_qualify_a_different_physical_front_cap():
    s,origin,direction=alternate_cap_witness();s=s[1:].copy();s[0,10:12]=[1.,1.1]
    target=np.ascontiguousarray(_core.trace_detailed(s,origin,direction,float('nan'),False,False)[:,:2])
    result=_core.aim(s,target,0,direction[0],True,13.)
    physical=_core.trace_detailed(s,result[:,:3].copy(),result[:,3:6].copy(),float('nan'),False,True)
    assert result[0,7]!=0 or not physical[0,8] or np.linalg.norm(physical[0,:2]-target[0])<1e-8


@pytest.mark.gpu
def test_cuda_initial_aim_does_not_qualify_a_different_physical_front_cap():
    import pytest
    from studio.render import GPU
    try:gpu=GPU()
    except (OSError,RuntimeError):pytest.skip('CUDA unavailable')
    try:
        s,origin,direction=alternate_cap_witness();s=s[1:].copy();s[0,10:12]=[1.,1.1]
        target=np.ascontiguousarray(_core.trace_detailed(s,origin,direction,float('nan'),False,False)[:,:2])
        result=gpu.aim(s,target,0,direction[0],True,13.)
        physical=_core.trace_detailed(s,result[:,:3].copy(),result[:,3:6].copy(),float('nan'),False,True)
        assert result[0,7]!=0 or not physical[0,8] or np.linalg.norm(physical[0,:2]-target[0])<1e-8
    finally:gpu.close()
