import numpy as np
import pytest
from studio.model import example,Project
from studio.focal_surface import best_planes,enclosing_circle,calculate
from studio.bokeh import light_grid,point_bundle,plane_points,simulated_bokeh
from studio.display import desqueeze_image,cleanup_image


def test_flat_and_astigmatic_focus_and_no_finite_focus():
    angle=np.linspace(0,2*np.pi,32,endpoint=False);slopes=np.column_stack([np.cos(angle),np.sin(angle)])*.1
    result=best_planes(-3*slopes,slopes)
    assert result['circle_shift_mm']==pytest.approx(3,abs=1e-5)
    assert result['minimum_circle_diameter_mm']<2e-6
    astig=best_planes(-slopes*[2,4],slopes)
    assert sorted(astig['principal_focus_shift_mm'])==pytest.approx([2,4])
    assert astig['circle_shift_mm']==pytest.approx(3,abs=1e-5)
    assert best_planes(slopes,np.zeros_like(slopes))['status']=='no_finite_focus'
    assert best_planes(slopes[:2],slopes[:2])['status']=='blocked'


def test_actual_minimum_agrees_with_independent_through_focus():
    from studio.optics import PreparedOptics,launch_bundle
    p=example();p.analysis['backend']='cpu';p.wavelengths=[.5875618]
    bands=point_bundle(p,(3,2),n=25);r=bands[0]['rays'];points=plane_points(bands[0],p.image_plane())
    result=best_planes(points,r[:,3:5]/r[:,5,None],r[:,7]);shift=result['circle_shift_mm'];prepared=PreparedOptics(p)
    try:
        _,o,d,_=launch_bundle(p,(3,2),p.preview['distance'],25,.5875618,prepared)
        values=[]
        for delta in np.linspace(shift-.02,shift+.02,21):
            q=p.clone();q.sensor_distance+=delta;independent=PreparedOptics(q)
            try:trace=independent.trace(o,d,.5875618);valid=trace[:,8]>0;values.append(enclosing_circle(trace[valid,:2])[1])
            finally:independent.close()
        assert np.argmin(values)==10
    finally:prepared.close()


def test_polychromatic_rms_keeps_chromatic_displacement():
    slopes=np.array([[.1,0],[-.1,0],[0,.1],[0,-.1]])
    points=np.concatenate([-slopes+[1,0],-slopes+[-1,0]])
    result=best_planes(points,np.tile(slopes,(2,1)))
    assert result['minimum_rms_mm']==pytest.approx(1)


def test_focal_surface_samples_both_axes_and_custom_reference():
    p=example('Anamorphic study');p.analysis.update(backend='cpu',reference_wavelength=.55)
    for s in p.surfaces[:2]:s.angle=35
    p.surfaces[0].decenter[0]=.1
    result=calculate(p,grid=3,pupil_grid=13,limits=[3,2])
    assert len(result['rows'])==9
    assert result['rows'][4]['wavelength_um']==.55
    assert result['rows'][0]['field_deg']==[-3,-2]
    shifts=[row.get('circle_shift_mm') for row in result['rows']]
    assert len(set(shifts))>3


def test_grid_rotation_changes_depth_and_camera_moves_without_optical_refocus():
    p=example();before=p.positions().copy();sensor=p.image_plane();points,_,basis,_=light_grid(p)
    p.preview['bokeh_scene']={'grid_rotation_deg':[0,30,0],'camera_translation_mm':[20,0,100]}
    moved,_,rotated,_=light_grid(p)
    assert np.ptp(moved[:,2])>100 and not np.array_equal(points,moved)
    np.testing.assert_allclose(rotated@rotated.T,np.eye(3),atol=1e-14)
    np.testing.assert_array_equal(p.positions(),before);assert p.image_plane()==sensor
    assert Project.from_dict(p.to_dict()).preview['bokeh_scene']==p.preview['bokeh_scene']


def test_desqueeze_and_cleanup_preserve_raw_linear_pixels():
    raw=np.zeros((9,12,3),np.float32);raw[4,5]=100;original=raw.copy()
    expanded=desqueeze_image(raw,2);assert expanded.shape==(9,24,3)
    filtered=cleanup_image(raw,fireflies=True);assert filtered.max()==0
    np.testing.assert_array_equal(raw,original)
    np.testing.assert_array_equal(desqueeze_image(raw,1),raw)


def test_bokeh_is_traced_and_reports_physical_coordinates():
    p=example();p.analysis['backend']='cpu'
    image,report=simulated_bokeh(p,(2,1),n=17)
    assert image.sum()>0 and np.isfinite(image).all()
    assert report['rays']>0 and report['bounds_mm'][1]>report['bounds_mm'][0]
    assert report['field_deg']==[2,1]
