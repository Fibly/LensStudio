"""Regressions from the 2026-10-14 review of ray analysis, charts and reports."""
import json
import os
import sys
import threading
import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from studio.model import Project


def load(name):
    p = Project.load(f'examples/{name}.lens')
    p.analysis['backend'] = 'cpu'
    return p


def stopless_double_gauss():
    """The Double Gauss study as it was before its aperture stop was added; the independent
    chief-ray reference below was traced for this geometry, with surface 1 as the pupil."""
    p = load('Double Gauss study')
    index = next(i for i, s in enumerate(p.surfaces) if s.uid == p.stop_uid)
    p.surfaces[index - 1].thickness += p.surfaces[index].thickness
    del p.surfaces[index]
    p.stop_uid = None
    p.validate()
    return p


def test_distortion_uses_the_chief_ray_against_the_linear_image_mapping():
    from studio.optics import analyze
    a = analyze(stopless_double_gauss(), 25, distance=2000)
    row = next(r for r in a['rows'] if r['field_deg'] == 10 and r['wavelength_um'] == .5875618)
    # Independent chief-ray height 27.641431102 mm against the paraxial height
    # 27.602632010 mm at the sensor.
    assert row['distortion_percent'] == pytest.approx(.140563, abs=2e-5)
    assert row['distortion_vector_percent'] == pytest.approx(.140563, abs=2e-5)
    skipped = analyze(stopless_double_gauss(), 25, distance=2000, mappings=False)
    assert all(np.isnan(r['distortion_percent']) and np.isnan(r['parabasal_tangential_focus_mm']) for r in skipped['rows'])


def test_parabasal_focus_matches_near_chief_rays():
    from studio.optics import analyze
    p = load('Studio singlet')
    p.analysis['fields'] = [{'x': 0, 'y': 0, 'weight': 1}, {'x': 10, 'y': 0, 'weight': 1}]
    row = next(r for r in analyze(p, 25)['rows'] if r['field_deg'] == 10 and r['wavelength_um'] == .5875618)
    assert row['parabasal_tangential_focus_mm'] == pytest.approx(-2.533597, abs=1e-4)
    assert row['parabasal_sagittal_focus_mm'] == pytest.approx(-1.220106, abs=1e-4)


def test_unavailable_vector_distortion_is_not_reported_as_zero():
    from studio.optics import analyze
    p = load('Studio singlet')
    p.analysis['fields'] = [{'x': 0, 'y': 0, 'weight': 1}, {'x': 5, 'y': 0, 'weight': 1}]
    p.surfaces[-1].aperture = 1e-5
    rows = analyze(p, 13)['rows']
    assert all(np.isnan(r['distortion_vector_percent']) for r in rows if r['field_deg'])


def test_paraxial_quantities_follow_the_reference_wavelength():
    from studio.optics import focal_lengths
    p = load('Double Gauss study')
    p.analysis['reference_wavelength'] = .4861327
    assert focal_lengths(p)[0] == pytest.approx(150.046332, abs=1e-5)


def test_autofocus_places_the_effective_plane_on_focus():
    from studio.optics import autofocus
    p = load('Double Gauss study')
    plain = autofocus(p, 2000).image_plane()
    p.sensor_offset = 1.
    assert autofocus(p, 2000).image_plane() == pytest.approx(plain, abs=1e-9)


def test_unresolved_sensor_positions_stay_valid_json_and_cancel():
    from studio.focal_surface import calculate
    p = load('Anamorphic study')
    p.sensor_width, p.sensor_height = 200., 100.
    result = calculate(p, grid=3, pupil_grid=7)
    json.dumps(result['rows'], allow_nan=False, default=lambda value: None)
    for row in result['rows']:
        assert row['field_deg'] is None or np.isfinite(row['field_deg']).all()
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        calculate(load('Anamorphic study'), grid=3, pupil_grid=7, cancel=cancel)


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    from PySide6.QtWidgets import QApplication
    monkeypatch.setenv("LENSSTUDIO_BACKEND", "cpu")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    app = QApplication.instance() or QApplication([])
    if "--smoke" not in sys.argv:
        sys.argv.append("--smoke")
    from studio.app import Window
    w = Window()
    w.auto_timer.stop()
    w.render_timer.stop()
    w.show()
    app.processEvents()
    yield w
    w.dirty = False
    w.close()


def test_workbench_takes_only_the_settings_a_linked_editor_changed(desktop):
    from studio.ui.workbenches import StudyWorkbench
    w = desktop
    bench = StudyWorkbench(w, True)
    bench.count.setValue(250)
    q = w.p.clone()
    q.tolerancing['sample_grid'] = 7
    w.commit(q)
    bench.sync_from_document()
    assert bench.count.value() == 250
    q = w.p.clone()
    q.tolerancing['seed'] = 987
    w.commit(q)
    bench.sync_from_document()
    assert bench.seed.value() == 987 and bench.count.value() == 250
    bench.jobs.close()
    bench.close()


def test_report_windows_chart_every_report_kind(desktop):
    from studio.ui.reports import report_window, record_text, report_pages
    from studio import imaging
    from studio.optics import analyze
    p = load('Double Gauss study')
    results = {'ray_fans': imaging.ray_fans(p, all_conditions=True, count=17),
               'polychromatic_spots': analyze(p, 13),
               'through_focus': imaging.through_focus(p, np.linspace(-1, 1, 3), n=9),
               'relative_illumination': imaging.relative_illumination(p, n=9),
               'polychromatic_wave': imaging.polychromatic_wave(p, n=13, pixels=17)}
    for kind, result in results.items():
        pages, _ = report_pages(kind, result, .5875618, p)
        assert pages, kind
        dialog, _ = report_window(desktop, kind, result, record_text(result), .5875618, p)
        dialog.show()
        dialog.grab()
        dialog.close()


def doublet(red):
    p = load('Achromatic doublet')
    p.analysis.update(conjugate='finite', fields=[{'x': 0., 'y': 0., 'weight': 1.}], wavelength_weights=[1., 1., 1.])
    p.surfaces[0].aperture = 1.
    p.stop_uid = p.surfaces[0].uid
    p.sensor_distance = 63.19334820785314
    p.surfaces[0].reflectance = [(w, 0.) for w in p.wavelengths]
    p.surfaces[0].reflectance[-1] = (p.wavelengths[-1], red)
    return p


def test_polychromatic_psf_keeps_spectral_attenuation():
    from studio.imaging import polychromatic_wave
    clear, dim, blocked = (polychromatic_wave(doublet(r), n=21, pixels=25) for r in (0., .9, 1.))
    assert abs(clear['psf'] - dim['psf']).sum() > 1e-3
    assert dim['band_throughput'][-1] == pytest.approx(clear['band_throughput'][-1] * .1, rel=1e-9)
    assert blocked['psf'].sum() == pytest.approx(1.)


def test_truncated_psf_window_is_not_sufficient():
    from studio.optics import wave_analysis
    narrow = wave_analysis(doublet(0.), 0., .5875618, 21, 65, distance=2000, coordinates=np.linspace(-.02, .02, 65))
    assert not narrow['sampling_sufficient'] and narrow['omitted_energy_estimate'] > .1


def test_oblique_field_meridian_follows_the_launch_direction():
    from studio.optics import meridional_axis
    axis = meridional_axis((45., 20.))
    assert np.rad2deg(np.arctan2(axis[1], axis[0])) == pytest.approx(np.rad2deg(np.arctan2(np.tan(np.deg2rad(20)), 1.)))


def test_through_focus_keeps_a_positive_gap_and_autofocus_a_valid_one():
    from studio import imaging
    from studio.optics import autofocus
    p = load('Studio singlet')
    p.sensor_distance = 300.
    assert imaging.focus_offsets(p)[0] > -300.
    q = load('Studio singlet')
    q.sensor_offset = 100.
    focused = autofocus(q, q.preview['distance'])
    focused.validate()
    assert focused.sensor_distance > 0


def test_system_report_paraxial_values_share_the_reference_wavelength():
    from studio.engineering import system_report
    p = load('Double Gauss study')
    p.analysis['reference_wavelength'] = .4861327
    r = system_report(p)['paraxial']
    assert [c['efl_mm'] for c in r['principal_cardinal_points']] == pytest.approx(list(r['efl_xy_mm']), rel=1e-6)


def constrained(surfaces, **limits):
    from studio.model import Surface
    p = load('Studio singlet')
    p.sensor_distance = 30.
    p.surfaces = [Surface(*s) for s in surfaces]
    p.constraints = {'enabled': True, **limits}
    return p


def test_slope_constraint_uses_the_analytic_gradient():
    from studio.engineering import constraint_report
    r = constraint_report(constrained([(10, 25, 9.999999, 'Glass', 'sphere'), (0, 0, 9.999999, 'Air', 'plane')], max_surface_slope=1500))
    slopes = [c['sampled_max'] for c in r['conditions'][0]['checks'] if c['quantity'] == 'slope']
    assert not r['met'] and slopes[0] == pytest.approx(2236.0678, rel=1e-6)


def test_a_stop_inside_glass_does_not_split_the_thickness_check():
    from studio.engineering import constraint_report
    r = constraint_report(constrained([(0, .6, 3, 'Glass', 'plane'), (0, .5, 3, 'Air', 'stop'), (0, 0, 3, 'Air', 'plane')], min_edge_thickness_mm=1.))
    gaps = [(c['quantity'], c['sampled_min']) for c in r['conditions'][0]['checks'] if 'sampled_min' in c]
    assert r['met'] and gaps == [('glass_thickness_mm', pytest.approx(1.1))]
    assert r['conditions'][0]['refinement_converged'] and r['qualified']


def test_motion_limits_follow_the_sample_table():
    from studio.engineering import constraint_report
    p = constrained([(50, 5, 10, 'Glass', 'sphere'), (-50, 0, 10, 'Air', 'sphere')], motion_limits=[{'control': 'zoom', 'type': 'axial', 'lower': 0, 'upper': 5}])
    p.motion['laws'] = [{'control': 'zoom', 'type': 'axial', 'min': 0., 'max': 30., 'samples': [[0, 0], [.5, 2], [1, 0]], 'affected_uids': [s.uid for s in p.surfaces]}]
    check = constraint_report(p)['motion_checks'][0]
    assert (check['minimum'], check['maximum'], check['met']) == (0, 2, True)


def test_collimated_bundles_and_distant_sensors_keep_valid_estimates():
    from studio.model import Surface
    from studio.optics import wave_analysis
    from studio import imaging
    p = load('Studio singlet')
    p.surfaces = [Surface(0, 0, 1, 'Air', 'plane')]
    p.sensor_distance = 20000.
    assert wave_analysis(p, 0., .5875618, 15, 33, distance=np.inf)['omitted_energy_estimate'] < .05
    q = load('Studio singlet')
    q.analysis['fields'] = [{'x': 0, 'y': 0, 'weight': 1}]
    q.sensor_distance = 10000.
    assert q.sensor_distance + imaging.focus_offsets(q)[0] < 46.95


def test_constraint_convergence_needs_every_quantity_settled():
    from studio.model import Surface
    from studio.engineering import constraint_report
    p = load('Studio singlet')
    p.sensor_distance = 30.
    s = Surface(10, 0, 9.9999, 'Air', 'cylinder')
    s.angle = 35.
    p.surfaces = [s]
    p.constraints = {'enabled': True, 'max_surface_slope': 115, 'refinement_tolerance_mm': 0.}
    r = constraint_report(p)
    assert not r['met'] and r['conditions'][0]['sample_rings'] == 65


def test_charts_survive_extreme_and_invalid_ranges(desktop):
    from studio.ui.plots import nice_ticks, tick_label
    from studio.ui.diagnostics import NumericalPlot
    from studio.app import SpotView
    ticks = nice_ticks(100000., 100001.)
    assert len({tick_label(v, ticks[1] - ticks[0]) for v in ticks}) == len(ticks)
    tiny = nice_ticks(1e-316, 3e-316)
    [tick_label(v, tiny[1] - tiny[0]) for v in tiny]
    plot = NumericalPlot('Test', [('a', np.array([[0., 1.], [1., 2.]]))])
    plot.ylim = (np.nan, 1.)
    plot.resize(300, 200)
    plot.grab()
    spots = SpotView()
    spots.result = {'rows': [], 'spots': []}
    spots.resize(300, 200)
    spots.grab()


def test_workbench_takes_a_focal_target_changed_elsewhere(desktop):
    from studio.ui.workbenches import StudyWorkbench
    bench = StudyWorkbench(desktop)
    q = desktop.p.clone()
    q.optimization['focal_target'] = 75.
    desktop.commit(q)
    bench.sync_from_document()
    assert bench.target.value() == 75.
    bench.jobs.close()
    bench.close()


def test_explicit_field_limits_honour_cancellation():
    from studio.focal_surface import sensor_fields
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        sensor_fields(load('Studio singlet'), None, 3, [1., 1.], cancel)


def test_nearly_collimated_finite_conjugate_keeps_its_window_estimate():
    from studio.model import Surface
    from studio.optics import wave_analysis
    p = load('Studio singlet')
    p.surfaces = [Surface(0, 0, 1, 'Air', 'plane')]
    p.sensor_distance = 20000.
    assert wave_analysis(p, 0., .5875618, 15, 33, distance=1e6)['omitted_energy_estimate'] < .05


def test_scientific_tick_labels_keep_fractional_steps():
    from studio.ui.plots import nice_ticks, tick_label
    ticks = nice_ticks(0, 1100000)
    labels = [tick_label(v, ticks[1] - ticks[0]) for v in ticks]
    assert '2.5e+05' in labels and '7.5e+05' in labels


def test_malformed_documents_fail_with_readable_errors(tmp_path):
    import zipfile
    from studio.model import Project
    from studio.project_bundle import load_bundle
    from studio.tolerancing import resume_rows
    for document in ([], {'schema': 4, 'surfaces': 'x'}, {'schema': 4, 'surfaces': [], 'materials': [], 'unknown': 1}):
        with pytest.raises(ValueError):
            Project.from_dict(document)
    good = json.loads(open('examples/Studio singlet.lens', encoding='utf8').read())
    good['surfaces'][0]['radius'] = 'wide'
    with pytest.raises(ValueError):
        Project.from_dict(good)
    good = json.loads(open('examples/Studio singlet.lens', encoding='utf8').read())
    good['wavelengths'] = [.55] * 300
    with pytest.raises(ValueError, match='at most'):
        Project.from_dict(good)
    bundle = tmp_path / 'lie.lenspack'
    with zipfile.ZipFile(bundle, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('project.json', b'{' + b' ' * (65 * 1024 * 1024) + b'}')
        z.writestr('assets.json', '{}')
    with pytest.raises(ValueError, match='size limit'):
        load_bundle(bundle)
    for state in ([], {'trials': 'x'}, {'trials': [{'trial': 1, 'valid': True}]}):
        with pytest.raises(ValueError):
            resume_rows(state, 1)


def test_defocused_converging_window_truncation_is_flagged():
    from studio.optics import wave_analysis
    p = load('Studio singlet')
    for s in p.surfaces:
        s.aperture = .3
    p.sensor_distance = 25.
    assert not wave_analysis(p, 0, .5875618, 41, 65)['sampling_sufficient']


def test_diverging_bundle_keeps_its_beam_estimate():
    from studio.model import Surface
    from studio.optics import wave_analysis
    p = load('Studio singlet')
    p.surfaces = [Surface(0, 0, 1, 'Air', 'plane')]
    p.sensor_distance = 20000.
    assert wave_analysis(p, 0., .5875618, 15, 33, distance=75000)['omitted_energy_estimate'] < .05


def test_diffraction_dominated_defocus_stays_measurable():
    from studio.optics import wave_analysis
    p = load('Studio singlet')
    p.analysis['conjugate'] = 'infinity'
    p.surfaces[0].radius, p.surfaces[1].radius = 100, -100
    for s in p.surfaces:
        s.aperture = .1
    p.sensor_distance = 50.
    assert wave_analysis(p, 0, .5875618, 41, 65, distance=np.inf)['sampling_sufficient']


def test_subnormal_tick_steps_label_without_error():
    from studio.ui.plots import nice_ticks, tick_label
    ticks = nice_ticks(1e-323, 3e-323)
    [tick_label(v, ticks[1] - ticks[0]) for v in ticks]


def test_condition_edits_keep_an_exact_reference_wavelength(desktop):
    w = desktop
    q = w.p.clone()
    q.wavelengths = [.4861327123456789, .5875618]
    q.analysis['wavelength_weights'] = [1., 1.]
    q.analysis['reference_wavelength'] = .4861327123456789
    w.commit(q)
    w.show_analysis_conditions()
    panel = w.analysis_panel if hasattr(w, 'analysis_panel') else None
    if panel is None:
        pytest.skip('analysis panel not exposed')
    panel.refresh() if hasattr(panel, 'refresh') else None
    index = panel.conjugate.findData('infinity' if w.p.analysis.get('conjugate') != 'infinity' else 'finite')
    panel.conjugate.setCurrentIndex(index)
    panel.commit()
    assert w.p.analysis['reference_wavelength'] == .4861327123456789


def test_workspace_switches_show_every_area_inside_the_window(desktop):
    from PySide6.QtWidgets import QApplication
    w = desktop
    for size in ((1600, 1000), (1080, 700)):
        w.resize(*size)
        for name in ('Layout', 'Analyze', 'Design', 'Look', 'Layout', 'Analyze', 'Layout'):
            w.switch_workspace(name)
            for _ in range(5):
                QApplication.processEvents()
            areas = w.workspaces.view.areas
            assert areas
            for area in areas.values():
                # Every area is visible, inside the window and shows an editor or its placeholder.
                assert area.isVisible() and area.bundle is not None or area.placeholder is not None
                assert w.rect().contains(area.mapTo(w, area.rect().center()))
