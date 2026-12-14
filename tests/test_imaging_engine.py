import numpy as np
import pytest
from studio.model import example,Project,Surface,Material
from studio.optics import trace


def test_rigid_translation_preserves_rays_in_translated_coordinates():
    p=example();q=p.clone()
    for s in q.surfaces:s.decenter=[2.,-1.,0.]
    original=trace(p,[[1.,0.,-10]],[[0,0,1]])
    moved=trace(q,[[3.,-1.,-10]],[[0,0,1]])
    np.testing.assert_allclose(moved[0,:3],original[0,:3]+[2,-1,0],atol=1e-7)
    np.testing.assert_allclose(moved[0,3:9],original[0,3:9],atol=1e-8)


def test_image_optical_path_accounts_for_final_medium():
    p=example();p.surfaces=[Surface(0,0,5,'Glass','plane')];p.sensor_distance=10
    result=trace(p,[[0,0,-5]],[[0,0,1]])
    assert result[0,6]==pytest.approx(20.,abs=1e-9)


def test_detailed_trace_distinguishes_clipping_from_total_internal_reflection():
    from studio.optics import trace_detailed
    p=example();r=trace_detailed(p,[[30,0,-10]],[[0,0,1]])
    assert r['status'][0]=='clipped' and r['surface'][0]==0


def test_schema_migration_keeps_stable_ids_and_nominal_geometry():
    p=example();data=p.to_dict();data['schema']=2
    for s in data['surfaces']:s.pop('uid',None)
    q=Project.from_dict(data);r=Project.from_dict(q.to_dict())
    assert q.to_dict()['schema']==4
    assert [s.uid for s in q.surfaces]==[s.uid for s in r.surfaces]
    assert q.positions()==p.positions()

@pytest.mark.parametrize('distance',[float('inf'),2000.])
def test_stop_aiming_targets_refracting_surface_and_matches_cuda(distance):
    from studio.optics import PreparedOptics,_core
    p=example();p.stop_uid=p.surfaces[1].uid
    xy=np.array([[0.,0.],[1.,-1.],[-2.,2.]])
    results=[]
    for backend in ['cpu','cuda']:
        p.analysis['backend']=backend;a=PreparedOptics(p)
        r=a.aim(xy,(4.,3.),distance,.5875618)
        assert np.all(r[:,7]==0)
        hits=_core.trace(a.surfaces(),np.ascontiguousarray(r[:,:3]),np.ascontiguousarray(r[:,3:6]),float('nan'))
        np.testing.assert_allclose(hits[:,:2],xy,atol=1e-8)
        results.append(r);a.close()
    np.testing.assert_allclose(results[0],results[1],atol=1e-8)

def test_pinned_independent_rayoptics_triplet():
    import json
    from pathlib import Path
    from studio.optics import PreparedOptics
    data=json.loads(Path('validation/reference/sasian-triplet.json').read_text())
    p=example();p.surfaces=[]
    for name,c in data['glass_sellmeier_interleaved'].items():p.materials[name]=Material(name,'sellmeier',c)
    for r,t,g in data['prescription']:p.surfaces.append(Surface(r,t,10.1,g))
    p.sensor_distance=data['prescription'][-1][1];p.stop_uid=p.surfaces[2].uid
    for backend in ['cpu','cuda']:
        p.analysis['backend']=backend;a=PreparedOptics(p)
        for fixture in data['rays']:
            r=a.trace([fixture['origin']],[fixture['direction']],fixture['wavelength_um'])[0]
            assert r[8]==1
            np.testing.assert_allclose(r[:2],fixture['image_xy'],atol=1e-6,rtol=1e-8)
            np.testing.assert_allclose(r[3:6],fixture['image_direction'],atol=1e-8,rtol=0)
        a.close()

def test_independent_stop_aimed_triplet_spots():
    import json
    from pathlib import Path
    from studio.optics import analyze
    data=json.loads(Path('validation/reference/sasian-triplet.json').read_text());p=example();p.surfaces=[]
    for name,c in data['glass_sellmeier_interleaved'].items():p.materials[name]=Material(name,'sellmeier',c)
    for (r,t,g),ap in zip(data['prescription'],data['apertures']):p.surfaces.append(Surface(r,t,ap,g))
    p.sensor_distance=data['prescription'][-1][1];p.stop_uid=p.surfaces[2].uid;p.wavelengths=[.5875618]
    p.analysis.update(conjugate='infinity',fields=[{'x':0.,'y':f['field_y_deg'],'weight':1.} for f in data['spot_fixtures']])
    for backend in ['cpu','cuda']:
        p.analysis['backend']=backend;a=analyze(p,n=17)
        for row,points,fixture in zip(a['rows'],a['spots'],data['spot_fixtures']):
            # The reference traces the same 17-point lattice with equal weights: compare the drawn spot.
            center=points.mean(0);rms=float(np.sqrt(np.mean(np.sum((points-center)**2,axis=1))))
            assert len(points)==fixture['valid_count']
            assert abs(rms-fixture['rms_mm'])<=max(.0001,.01*fixture['rms_mm'])
            np.testing.assert_allclose(center,fixture['centroid_mm'],atol=1e-6)
        # The reported RMS integrates the whole pupil; on axis it matches an independent exact value.
        assert abs(a['rows'][0]['rms_mm']*1000-12.37387)<=.005*12.37387

def test_tilted_plane_matches_vector_snell_and_reverse_tir():
    from studio.optics import trace_detailed
    from studio.geometry import rotation
    p=example();p.surfaces=[Surface(0,0,10,'Glass','plane')];p.surfaces[0].tilt=[0.,12.,0.]
    n=rotation(p.surfaces[0].tilt)@np.array([0.,0.,1.]);incoming=np.array([0.,0.,1.]);normal=-n;ci=-incoming@normal;eta=1/1.5
    expected=eta*incoming+(eta*ci-np.sqrt(1-eta*eta*(1-ci*ci)))*normal
    actual=trace(p,[[0,0,-5]],[incoming],image=False)[0]
    np.testing.assert_allclose(actual[3:6],expected,atol=1e-12)
    p.surfaces[0].tilt=[0.,0.,0.]
    failure=trace_detailed(p,[[0,0,1]],[[np.sqrt(3)/2,0,-.5]],image=False,reverse=True)
    assert failure['status'][0]=='total_internal_reflection' and failure['surface'][0]==0

def test_rotated_assembly_ray_covariance():
    from studio.geometry import rotation
    p=example();q=p.clone();angle=[2.,-3.,4.];r=rotation(angle);offset=np.array([1.,2.,3.])
    q.assemblies=[dict(name='pair',surfaces=[s.uid for s in q.surfaces],tilt=angle,decenter=offset.tolist(),pivot=[0,0,0])]
    o=np.array([[.5,.2,-10.]]);d=np.array([[0.,0.,1.]])
    a=trace(p,o,d,image=False)[0];b=trace(q,o@r.T+offset,d@r.T,image=False)[0]
    np.testing.assert_allclose(b[:3],a[:3]@r.T+offset,atol=1e-7)
    np.testing.assert_allclose(b[3:6],a[3:6]@r.T,atol=1e-8)
    assert b[6]==pytest.approx(a[6],abs=1e-7)

def test_first_order_power_is_translation_invariant():
    from studio.optics import focal_lengths
    p=example();q=p.clone()
    for surface in q.surfaces:surface.decenter=[2.,-1.,0.]
    np.testing.assert_allclose(focal_lengths(p),focal_lengths(q),rtol=1e-5)

def test_polychromatic_spot_keeps_chromatic_displacement():
    from studio.optics import analyze
    p=example();p.materials['Glass']=Material.from_abbe('Glass',1.5,40.);p.fields=[5.];p.wavelengths=[.4861327,.6562725];p.analysis['wavelength_weights']=[1.,3.]
    result=analyze(p,n=13);poly=result['polychromatic_spots'][0]
    # Each wavelength contributes its transmitted pupil area times its spectral weight, in common image coordinates.
    rows=result['rows'];weights=np.array([1.,3.])*[r['throughput_fraction'] for r in rows]
    centers=np.array([[r['centroid_x_mm'],r['centroid_y_mm']] for r in rows])
    center=np.average(centers,axis=0,weights=weights)
    np.testing.assert_allclose(poly['centroid_mm'],center,atol=1e-12)
    spread=[r['rms_mm']**2+np.sum((c-center)**2) for r,c in zip(rows,centers)]
    assert poly['rms_mm']==pytest.approx(np.sqrt(np.average(spread,weights=weights)))
    assert np.linalg.norm(centers[0]-centers[1])>1e-4
