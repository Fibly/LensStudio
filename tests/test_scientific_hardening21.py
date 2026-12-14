"""Physical invariants and admission checks from the whole-program review."""
import numpy as np
import pytest

from studio import optics
from studio.exchange import read_zmx, write_zmx
from studio.model import Surface, example


def stopped_project():
    p = example()
    p.analysis['backend'] = 'cpu'
    p.surfaces[-1].thickness = 10.
    p.surfaces.append(Surface(0., 0., 2., 'Air', 'stop'))
    return p


@pytest.mark.parametrize('assembly', [False, True])
def test_rigid_lateral_translation_preserves_pupil_magnification_and_f_number(assembly):
    p = stopped_project()
    expected = optics.pupil_info(p)
    if assembly:
        p.assemblies = [{'name': 'Whole lens', 'surfaces': [s.uid for s in p.surfaces],
                         'decenter': [3., -2., 0.], 'tilt': [0., 0., 0.]}]
    else:
        for surface in p.surfaces:
            surface.decenter = [3., -2., 0.]
    actual = optics.pupil_info(p)
    assert actual['f_number_xy'] == pytest.approx(expected['f_number_xy'], rel=1e-7)
    for name in ('entrance', 'exit'):
        for a, b in zip(actual[name], expected[name]):
            assert a['valid'] and b['valid']
            assert a['radius_mm'] == pytest.approx(b['radius_mm'], rel=1e-7)
            assert a['z_mm'] == pytest.approx(b['z_mm'], abs=1e-7)


def test_noncoaxial_pupil_does_not_report_a_plausible_scalar_f_number():
    p = stopped_project()
    p.surfaces[0].decenter[0] = 1.
    report = optics.pupil_info(p)
    assert report['f_number_xy'] == [None, None]
    assert not report['qualified']
    assert 'coaxial' in report['note'].lower()


def test_zmx_planar_refracting_stop_preserves_index_transition_and_rays(tmp_path):
    p = example()
    p.analysis['backend'] = 'cpu'
    p.surfaces[-1].kind = 'plane'
    p.surfaces[-1].radius = 0.
    p.stop_uid = p.surfaces[-1].uid
    path = tmp_path / 'planar-stop.zmx'
    write_zmx(p, path)
    q = read_zmx(path)
    q.analysis['backend'] = 'cpu'
    assert q.stop_uid == q.surfaces[-1].uid
    assert q.surfaces[-1].kind != 'stop'
    a = optics.PreparedOptics(p, device=False)
    b = optics.PreparedOptics(q, device=False)
    try:
        np.testing.assert_allclose(a.surfaces()[:, 10:12], b.surfaces()[:, 10:12], atol=1e-12)
        origins = np.array([[1., 0., -1.], [0., 1., -1.]])
        directions = np.tile([0., 0., 1.], (2, 1))
        np.testing.assert_allclose(a.trace(origins, directions), b.trace(origins, directions), atol=1e-10)
    finally:
        a.close()
        b.close()


def test_zmx_stop_inside_glass_preserves_the_surrounding_medium(tmp_path):
    p = example()
    p.analysis['backend'] = 'cpu'
    p.surfaces[0].thickness = 2.
    p.surfaces.insert(1, Surface(0., 3., 4., 'Air', 'stop'))
    path = tmp_path / 'stop-in-glass.zmx'
    write_zmx(p, path)
    q = read_zmx(path)
    q.analysis['backend'] = 'cpu'
    a, b = (optics.PreparedOptics(project, device=False) for project in (p, q))
    try:
        np.testing.assert_allclose(a.surfaces()[:, 10:12], b.surfaces()[:, 10:12], atol=1e-12)
        origins = np.array([[1., 0., -1.]])
        directions = np.array([[0., 0., 1.]])
        np.testing.assert_allclose(a.trace(origins, directions), b.trace(origins, directions), atol=1e-10)
    finally:
        a.close()
        b.close()


def test_finite_zmx_angle_fields_require_an_explicit_object_height_conversion(tmp_path):
    path = tmp_path / 'finite-angle.zmx'
    path.write_text('MODE SEQ\nUNIT MM\nFTYP 0\nXFLN 5\nSURF 0\nDISZ 100\n'
                    'SURF 1\nCURV 0\nDISZ 20\nSURF 2\nDISZ 0\n', encoding='utf8')
    with pytest.raises(ValueError, match='entrance-pupil reference'):
        read_zmx(path)


@pytest.mark.parametrize('conjugate', ['finite', 'infinity'])
def test_zmx_preserves_analysis_conjugate_and_physical_fields(tmp_path, conjugate):
    p = example()
    p.analysis.update(backend='cpu', conjugate=conjugate,
                      fields=[{'x': 3., 'y': -2., 'weight': 1.}])
    p.preview['distance'] = 450.
    path = tmp_path / 'conjugate.zmx'
    write_zmx(p, path)
    q = read_zmx(path)
    assert q.analysis['conjugate'] == conjugate
    if conjugate == 'finite':
        assert q.preview['distance'] == pytest.approx(450.)
        assert 'FTYP 1 ' in path.read_text(encoding='utf8')
    np.testing.assert_allclose(optics.field_xy(optics.field_specs(q)[0]), [3., -2.], atol=1e-10)


def test_finite_zmx_static_configuration_keeps_the_same_object_position(tmp_path):
    p = example()
    p.preview['distance'] = 450.
    p.analysis.update(backend='cpu', conjugate='finite', fields=[{'x': 3., 'y': -2.}])
    for surface in p.surfaces:
        surface.group = 'whole'
    p.configurations = [{'name': 'Shifted', 'position': 0., 'groups': {'whole': 3.}}]
    path = tmp_path / 'shifted.zmx'
    write_zmx(p, path)
    q = read_zmx(path)
    angle = np.deg2rad(optics.field_xy(optics.field_specs(q)[0]))
    imported_object = np.r_[-q.preview['distance'] * np.tan(angle), -q.preview['distance']]
    expected = np.r_[-450. * np.tan(np.deg2rad([3., -2.])), -453.]
    np.testing.assert_allclose(imported_object, expected, atol=1e-10)


def unresolved_constraints():
    p = example()
    p.analysis['backend'] = 'cpu'
    p.surfaces = [Surface(10., 0., 9.9999, 'Air', 'cylinder', angle=35.)]
    p.sensor_distance = 30.
    p.constraints = {'enabled': True, 'max_surface_slope': 100000., 'refinement_tolerance_mm': 0.}
    return p


@pytest.mark.parametrize('consumer', ['focus', 'optimizer'])
def test_enabled_constraints_cannot_accept_an_unqualified_geometry(consumer):
    from studio.design import focus_geometry_check
    from studio.engineering import constraint_report
    from studio.optimize import merit
    p = unresolved_constraints()
    report = constraint_report(p)
    assert report['met'] and not report['qualified']
    with pytest.raises(ValueError, match='[Uu]nqualified|[Qq]ualif'):
        if consumer == 'focus':
            focus_geometry_check(p)
        else:
            merit(p, [{'type': 'focal_length', 'target': 50., 'weight': 1., 'tolerance': 1.}], n=7)


def test_optimizer_rejects_an_undersampled_wavefront_operand():
    from studio.optimize import merit
    p = example()
    p.analysis.update(backend='cpu', conjugate='infinity', fields=[{'x': 0., 'y': 0.}])
    p.fields = [0.]
    p.wavelengths = [.5875618]
    p.configurations = [p.configurations[0]]
    with pytest.raises(ValueError, match='[Ww]avefront.*sampling'):
        merit(p, [{'type': 'wavefront', 'target': 0., 'weight': 1., 'tolerance': 10000.}], n=7)


@pytest.mark.parametrize('kind', ['fan', 'fan_set', 'illumination'])
def test_infinite_analysis_uses_the_infinite_focusing_configuration(kind):
    from studio.imaging import ray_fans, relative_illumination
    p = example()
    p.analysis.update(backend='cpu', conjugate='infinity', fields=[{'x': 10., 'y': 0.}])
    p.wavelengths = [.5875618]
    p.preview['distance'] = 100.
    p.focusing = {'enabled': True, 'groups': [{'name': 'Lens', 'surfaces': [0, 1], 'travel': [-1., 6.]}],
                  'samples': [{'distance_mm': 100., 'offsets': {'Lens': 5.}},
                              {'distance_mm': 1e9, 'offsets': {'Lens': 0.}}]}
    q = p.clone()
    q.focusing['enabled'] = False
    if kind == 'illumination':
        a, b = (relative_illumination(project, n=9) for project in (p, q))
        assert a['rows'][0]['relative_illumination'] == pytest.approx(b['rows'][0]['relative_illumination'], rel=1e-10)
    else:
        a, b = (ray_fans(project, field=10., count=9, all_conditions=kind == 'fan_set') for project in (p, q))
        if kind == 'fan':
            np.testing.assert_allclose(a['x_fan']['intercept_error_mm'], b['x_fan']['intercept_error_mm'], atol=1e-10)
        else:
            np.testing.assert_allclose(a['fans'][0]['tangential']['error_mm'], b['fans'][0]['tangential']['error_mm'], atol=1e-10)


def test_illumination_integrates_the_entire_circular_stop_with_area_weights():
    from studio.imaging import relative_illumination
    p = example()
    p.surfaces = [Surface(0., 0., 2., 'Air', 'stop')]
    p.sensor_distance = 30.
    p.analysis.update(backend='cpu', conjugate='infinity', fields=[{'x': 0., 'y': 0.}])
    result = relative_illumination(p, n=9)
    # Analytic integral of cos(theta) dOmega for a circular stop viewed on axis.
    expected = np.pi * 2.**2 / (30.**2 + 2.**2)
    assert result['rows'][0]['projected_solid_angle_sr'] == pytest.approx(expected, rel=1e-9)
    assert result['sampling_sufficient']
    assert len(result['refinements']) >= 3


@pytest.mark.parametrize('field,value', [('pupil_grid', 10**9), ('wave_pixels', 10**9),
                                         ('pupil_grid', True), ('wave_pixels', 2)])
def test_document_sampling_settings_are_rejected_before_large_allocations(field, value):
    from studio.model import Project
    data = example().to_dict()
    data['analysis'][field] = value
    with pytest.raises(ValueError, match='analysis'):
        Project.from_dict(data)


@pytest.mark.parametrize('kind', ['spots', 'wave', 'illumination', 'settings'])
def test_public_analysis_sampling_rejects_unbounded_requests(kind):
    from studio.imaging import relative_illumination
    from studio.validation import validate_analysis_settings
    p = example()
    p.analysis['backend'] = 'cpu'
    with pytest.raises(ValueError, match='grid|sampling'):
        if kind == 'spots':
            optics.analyze(p, n=10**9)
        elif kind == 'wave':
            optics.wave_analysis(p, n=10**9)
        elif kind == 'illumination':
            relative_illumination(p, n=10**9)
        else:
            validate_analysis_settings({'grid': 10**9})
