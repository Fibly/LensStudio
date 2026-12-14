"""Aiming exclusion must cover rays, never infer loss from failed guesses."""
import numpy as np
import pytest
from studio.optics import _core


def planes(aperture=1.):
    s=np.zeros((3,33));s[:,2]=aperture;s[:,8]=1;s[0,8]=4
    s[:,0]=[0.,5.,10.];s[:,24]=s[:,0];s[:,13:22]=np.eye(3).ravel();s[:,10:12]=1.
    return s


def test_interval_proof_excludes_target_behind_a_known_intermediate_aperture():
    # Source (0,0,20) to stop (4,0,0) crosses the rear plane at x=2,
    # outside its radius 1. There is exactly one straight line, no refraction.
    s=planes();s[0,2]=5.
    proof=_core.certify_reverse(s,np.array([0.,0.,20.]),np.array([4.,0.]),0,100000,2.)
    assert proof['classification']=='certified_absent'
    assert proof['coverage_complete'] and proof['remaining_boxes']==0


def test_interval_proof_never_excludes_an_existing_straight_path():
    proof=_core.certify_reverse(planes(),np.array([0.,0.,20.]),np.array([.2,.1]),0,1000,.1)
    assert proof['classification']=='unresolved'


def test_full_chain_cover_excludes_stop_paths_blocked_after_the_stop():
    # The line from (0,0,20) through (.4,0,5) reaches (.5333,0,0),
    # outside the final cap. A successful stop prefix alone cannot prove this.
    s=planes();s[0,2]=.1;s[0,8]=1;s[1,8]=4
    source=np.array([0.,0.,20.]);target=np.array([.4,0.])
    prefix=_core.certify_reverse(s,source,target,1,1000,.1)
    assert prefix['classification']=='unresolved'
    proof=_core.certify_transmitted_reverse(s,source,target,1,100000,2.)
    assert proof['classification']=='certified_absent'
    assert proof['coverage_complete'] and proof['remaining_boxes']==0


def test_full_chain_cover_preserves_a_transmitted_straight_path():
    s=planes();s[0,2]=.1;s[0,8]=1;s[1,8]=4
    proof=_core.certify_transmitted_reverse(s,np.array([0.,0.,20.]),np.array([.05,0.]),1,1000,.1)
    assert proof['classification']=='unresolved'


def test_full_chain_budget_does_not_infer_clipping_from_a_failed_search():
    s=planes();s[0,2]=.1;s[0,8]=1;s[1,8]=4
    proof=_core.certify_transmitted_reverse(s,np.array([0.,0.,20.]),np.array([.4,0.]),1,1,1.)
    assert proof['classification']=='unresolved' and not proof['coverage_complete']


def test_interval_proof_keeps_a_demonstrated_later_cap_path():
    from test_release063_intersections import alternate_cap_witness
    s,o,d=alternate_cap_witness()
    target=_core.trace_detailed(s,o,d,float('nan'),True,True)[0,:2].copy()
    proof=_core.certify_reverse(s,o[0],target,0,10000,.2)
    assert proof['classification']!='certified_absent'


def test_unbounded_rear_aperture_does_not_erase_reachable_aiming_seeds():
    from test_release062_fixes import difficult_reciprocal
    from studio.optics import packed
    s=packed(difficult_reciprocal());s[-1,2]=1e9
    o=np.array([[-14.343421636613073,10.866548972492344,58.86762523581932]])
    target=np.array([[6.626044676133186,1.6588327303976065]])
    aimed=_core.aim_reverse(s,o,target,0)
    assert aimed[0,3]==0
    actual=_core.trace_detailed(s,o,aimed[:,:3].copy(),float('nan'),True,True)
    assert actual[0,8]
    np.testing.assert_allclose(actual[:,:2],target,atol=1e-8,rtol=0)


def test_interval_proof_budget_is_not_a_physical_verdict():
    proof=_core.certify_reverse(planes(),np.array([0.,0.,20.]),np.array([.2,.1]),0,1,1.)
    assert proof['classification']=='unresolved' and not proof['coverage_complete']


def test_independent_reference_certifies_first_plane_intersections():
    from studio.scientific_reference import verify_path
    proof=verify_path(planes(),[0.,0.,20.],[0.,0.,-1.],[10.,5.,5.],True)
    assert proof['intersection_order_certified'] is True


def test_independent_reference_rejects_a_later_admitted_sphere_intersection():
    from studio.scientific_reference import verify_path
    s=planes()[:1].copy();s[0,8]=0;s[0,1]=-2.;s[0,2]=2.
    # Horizontal line through the upper hemisphere meets the same physical
    # cap twice. A small sag residual at the later root cannot certify a path.
    with pytest.raises(ValueError,match='first'):
        verify_path(s,[-3.,0.,-.5],[1.,0.,0.],[3.+np.sqrt(1.75)])


def missed_sphere():
    s=planes(200.)[:2].copy();s[1,0]=s[1,24]=10.;s[1,8]=0;s[1,1]=-2.;s[1,2]=2.
    return s


def test_reverse_science_distinguishes_proven_absence_from_unsolved_aiming():
    from studio.path_solver import reverse_derivatives
    # With equal indices the only possible path is a straight line. From
    # x=100,z=20 to the axial stop it misses the radius-2 sphere near z=10.
    result,proof=reverse_derivatives(missed_sphere(),np.array([[100.,0.,20.]]),np.zeros((1,2)),0)
    assert result[0,3]==13 and proof['certified_absent']==1 and proof['unresolved']==0
    np.testing.assert_array_equal(result[0,4:],0.)


def test_absence_cache_never_reuses_a_different_source_condition():
    from studio.path_solver import certify_absence
    s=missed_sphere();target=np.zeros(2)
    blocked=certify_absence(s,np.array([100.,0.,20.]),target,0)
    hit=certify_absence(s,np.array([0.,0.,20.]),target,0,budget=100,time_budget=.01)
    assert blocked['classification']=='certified_absent'
    assert hit['classification']=='unresolved'


def test_inconsistent_packed_media_cannot_enable_a_false_conservation_proof():
    s=planes(100.);s[0,10:12]=.01
    # The tracer skips a stop's refraction, so this hand-packed discontinuity
    # must disable momentum assumptions. The demonstrated straight ray exists.
    o=np.array([[1.,0.,20.]]);d=np.array([[-1.,1.,-20.]])
    actual=_core.trace_detailed(s,o,d,float('nan'),True,True)
    assert actual[0,8]
    proof=_core.certify_reverse(s,o[0],np.array([0.,1.]),0,10000,.1)
    assert proof['classification']!='certified_absent'


def test_grazing_normal_orientation_keeps_the_demonstrated_native_path():
    s=planes(100.)[:2].copy();s[0,0]=s[0,24]=-10.;s[0,10:12]=1.5
    s[1,0]=s[1,24]=0.;s[1,8]=0;s[1,1]=-2.;s[1,2]=2.;s[1,10:12]=[1.5,1.]
    o=np.array([[-5.,0.,0.]]);d=np.array([[1.,0.,0.]])
    traced=_core.trace_detailed(s,o,d,float('nan'),True,True)
    assert traced[0,8]
    proof=_core.certify_reverse(s,o[0],traced[0,:2].copy(),0,20000,.1)
    assert proof['classification']!='certified_absent'


def test_absence_proofs_cover_the_bundle_beyond_the_heuristic_recovery_limit():
    from studio.path_solver import reverse_derivatives
    origins=np.tile([100.,0.,20.],(12,1))
    result,proof=reverse_derivatives(missed_sphere(),origins,np.zeros((12,2)),0,max_recoveries=0)
    assert np.all(result[:,3]==13) and proof['unresolved']==0


def test_ledger_requires_complete_proof_before_promoting_absence(tmp_path):
    import json
    from studio.scientific_status import historical_ledger
    path=tmp_path/'cases.json'
    path.write_text(json.dumps({'rows':[
        {'id':'complete','classification':'certified_absent','proof':{'coverage_complete':True,'remaining_boxes':0}},
        {'id':'exhausted','classification':'certified_absent','proof':{'coverage_complete':False,'remaining_boxes':1}}
    ]}))
    counts=historical_ledger(path)['counts']
    assert counts['physically blocked']==1 and counts['unresolved']==1


@pytest.mark.parametrize('budget,seconds',[(0,1.),(10,0.),(10,float('nan'))])
def test_interval_proof_rejects_invalid_budgets(budget,seconds):
    with pytest.raises(ValueError):
        _core.certify_reverse(planes(),np.array([0.,0.,20.]),np.array([0.,0.]),0,budget,seconds)


def test_reusable_reverse_map_matches_direct_aiming_and_owns_its_inputs():
    s=planes();source=np.array([0.,0.,20.]);targets=np.array([[0.,0.],[.1,.2],[4.,0.]])
    direct=_core.aim_reverse(s,np.tile(source,(len(targets),1)),targets,0)
    chart=_core.ReverseAimMap(s,source,0)
    s[:,2]=100.;source[0]=20.
    np.testing.assert_array_equal(chart.aim(targets[:2]),direct[:2])
    np.testing.assert_array_equal(chart.aim(targets[2:]),direct[2:])
    with pytest.raises(ValueError):chart.aim(np.array([[float('nan'),0.]]))


def test_reverse_context_reuse_retains_jacobians_and_invalidates_changed_geometry():
    from studio.path_solver import ReverseAimContext,reverse_derivatives
    s=planes();origins=np.tile([0.,0.,20.],(17,1));targets=np.tile([.1,.2],(17,1))
    expected=_core.aim_reverse_jacobian(s,origins,targets,0)
    context=ReverseAimContext()
    actual,_=reverse_derivatives(s,origins,targets,0,aim_context=context)
    np.testing.assert_array_equal(actual,expected)
    # An index edit changes refraction and must rebuild the retained chart.
    s[:,10:12]=1.5;s[-1,11]=1.
    changed=_core.aim_reverse_jacobian(s,origins,targets,0)
    result,_=reverse_derivatives(s,origins,targets,0,aim_context=context)
    np.testing.assert_array_equal(result,changed)
    assert not np.array_equal(result,expected)


def test_independent_polynomial_verifier_certifies_the_first_root_and_rejects_a_later_one():
    from test_release063_intersections import surface
    from studio.scientific_reference import verify_path
    s=surface()  # z=x^4, horizontal ray at z=1 has admitted roots at x=-1,+1.
    assert verify_path(s,[-2.,0.,1.],[1.,0.,0.],[1.])['intersection_order_certified']
    with pytest.raises(ValueError,match='first'):
        verify_path(s,[-2.,0.,1.],[1.,0.,0.],[3.])


def test_independent_polynomial_order_skips_a_root_outside_the_circular_cap():
    from test_release063_intersections import surface
    from studio.scientific_reference import verify_path
    s=surface(aperture=1.7)
    # The negative-x root lies outside radius 1.7; the positive-x root is first admitted.
    roots=np.roots([1.,0.,2.,2.,-6.]);x=next(r.real for r in roots if abs(r.imag)<1e-12 and r.real>0)
    proof=verify_path(s,[-3.,1.,13.],[1.,0.,-2.],[(3+x)*np.sqrt(5)])
    assert proof['intersection_order_certified']


def test_independent_polynomial_order_budget_retains_uncertainty():
    from test_release063_intersections import alternate_cap_witness
    from studio.scientific_reference import verify_path
    s,o,d=alternate_cap_witness()
    _,events,counts=_core.trace_events(s,o,d,float('nan'),[],True,np.empty((0,4)),True)
    proof=verify_path(s,o[0],d[0],events[0,:counts[0],1],True,ordering_budget=1)
    assert not proof['intersection_order_certified']


def test_source_outside_a_rear_sphere_can_enter_through_the_side_of_its_cap():
    # A source above the centre plane but outside the R=+10 rear sphere reaches the
    # cap from the side; the certifier must keep the entry branch for that path.
    s=np.zeros((2,33));s[:,13:22]=np.eye(3).ravel()
    s[0,8]=1;s[0,2]=1000.;s[0,10:12]=1.5;s[0,12]=-1
    s[1,1]=10.;s[1,2]=9.9;s[1,24]=5.;s[1,10]=1.5;s[1,11]=1.;s[1,12]=-1
    source=np.array([25.,.3,17.]);z=15.-np.sqrt(100.-9.3**2);point=np.array([9.3,0.,z])
    direction=(point-source)/np.linalg.norm(point-source)
    row=_core.trace_detailed(s,source[None,:],direction[None,:],float('nan'),True,True)[0]
    assert row[8]
    proof=_core.certify_reverse(s,source,row[:2].copy(),0,100000,1.)
    assert proof['classification']!='certified_absent'
