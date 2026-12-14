"""Defects found in the full tester-readiness audit: editor keys, layout Undo, cancelled slider
drags, display scrubs, linked saves, the saved point, duplicate drafts, run retention,
coefficient labels and number formatting."""
import json
import os
import sys
import time

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt, QEvent, QPoint, QPointF
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QStyle, QStyleOptionSlider

from studio.app import Window
from studio.model import Project, Surface, example
from studio.session import DocumentSession
from studio.ui.theme import apply_theme


def settle(seconds, until=None):
    app = QApplication.instance()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if until is not None and until():
            return True
        time.sleep(.02)
    return until is None


@pytest.fixture
def w(tmp_path):
    app = QApplication.instance() or QApplication([])
    if not app.property('lens_test_theme'):
        apply_theme(app)
        app.setProperty('lens_test_theme', True)
    if '--smoke' not in sys.argv:
        sys.argv.append('--smoke')
    window = Window()
    window.auto_timer.stop()
    window.render_timer.stop()
    window.autosave = tmp_path / 'recovery'
    window.resize(1600, 1000)
    window.show()
    settle(.5)
    yield window
    window.lens_view.cancel_gesture()
    if window.interacting:
        window.cancel_interaction()
    for session in window.documents.sessions:
        session.dirty = False
    window.close()
    settle(5, lambda: getattr(window, 'shutdown_complete', False))


def test_factory_delete_key_reaches_its_action():
    QApplication.instance() or QApplication([])
    from studio.keymap import Keymap
    keys = Keymap(load=False)
    assert keys.action(QKeyEvent(QEvent.KeyPress, Qt.Key_Delete, Qt.NoModifier)) == 'delete'
    assert keys.action(QKeyEvent(QEvent.KeyPress, Qt.Key_Home, Qt.NoModifier)) == 'frame_all'


def test_session_undo_to_the_saved_content_is_clean():
    session = DocumentSession(example())
    q = session.project.clone()
    q.surfaces[0].radius = 62.
    session.commit(q)
    assert session.dirty
    session.undo()
    assert not session.dirty
    session.redo()
    assert session.dirty


def test_a_document_marked_unsaved_stays_unsaved_after_undo():
    session = DocumentSession(example())
    session.dirty = True
    q = session.project.clone()
    q.surfaces[0].radius = 62.
    session.commit(q)
    session.undo()
    assert session.dirty


def test_a_merge_group_that_returns_to_its_start_keeps_redo():
    session = DocumentSession(example())
    q = session.project.clone()
    q.surfaces[0].radius += 1
    session.commit(q)
    session.undo()
    assert len(session.redo_stack) == 1
    start = session.project.clone()
    q = start.clone()
    q.preview['exposure'] = 2.
    session.commit(q, ('preview', 'exposure'))
    assert not session.redo_stack
    session.commit(start.clone(), ('preview', 'exposure'))
    assert len(session.redo_stack) == 1 and not session.undo_stack


def test_cancelled_zoom_drag_commits_nothing(w):
    p = example()
    p.surfaces = [Surface(0., 10., 5., 'Air', 'plane') for _ in range(4)]
    p.sensor_distance = 20.
    p.surfaces[1].group = p.surfaces[2].group = 'zoom group'
    p.configurations[1]['groups']['zoom group'] = 1.
    p.validate()
    w.replace_document(p, dirty=False)
    # A slider wired like Properties > Lens > Zoom position, independent of the panel layout.
    from PySide6.QtWidgets import QSlider
    from studio.ui.controls import SliderGesture
    slider = QSlider(Qt.Horizontal)
    slider.setRange(0, 1000)
    slider.valueChanged.connect(w.zoom_changed)
    SliderGesture(w, slider)
    slider.resize(300, 28)
    slider.show()
    settle(.2)
    def key(code):
        QApplication.sendEvent(slider, QKeyEvent(QEvent.KeyPress, code, Qt.NoModifier))

    def mouse(kind, button, buttons, x=200):
        point = QPointF(x, 14)
        QApplication.sendEvent(slider, QMouseEvent(kind, point, QPointF(slider.mapToGlobal(point.toPoint())), button, buttons, Qt.NoModifier))

    try:
        before = w.p.to_dict()
        # Escape during a drag restores the start and commits nothing.
        slider.setSliderDown(True)
        slider.setValue(600)
        assert w.interacting and w.interaction_candidate is not None
        key(Qt.Key_Escape)
        mouse(QEvent.MouseMove, Qt.NoButton, Qt.LeftButton, 280)
        mouse(QEvent.MouseButtonRelease, Qt.LeftButton, Qt.NoButton)
        settle(.2)
        assert w.p.to_dict() == before and not w.undo_stack and not w.interacting
        assert slider.value() == 0
        # A right click cancels; releasing the right button does not resume the drag.
        slider.setSliderDown(True)
        slider.setValue(600)
        mouse(QEvent.MouseButtonPress, Qt.RightButton, Qt.LeftButton | Qt.RightButton)
        mouse(QEvent.MouseButtonRelease, Qt.RightButton, Qt.LeftButton)
        mouse(QEvent.MouseMove, Qt.NoButton, Qt.LeftButton, 280)
        mouse(QEvent.MouseButtonRelease, Qt.LeftButton, Qt.NoButton)
        settle(.2)
        assert w.p.to_dict() == before and not w.undo_stack and slider.value() == 0
        # A completed drag commits one step.
        slider.setSliderDown(True)
        slider.setValue(500)
        slider.setSliderDown(False)
        settle(.2)
        assert w.p.zoom == pytest.approx(.5) and len(w.undo_stack) == 1
    finally:
        slider.close()
        slider.deleteLater()


def test_linked_values_are_saved_after_evaluation(w, tmp_path):
    p = example()
    p.links = [{'target': {'surface_uid': p.surfaces[1].uid, 'property': 'radius'}, 'expression': '-r',
                'inputs': {'r': {'surface_uid': p.surfaces[0].uid, 'property': 'radius'}}}]
    p.validate()
    w.replace_document(p, dirty=False)
    w.edit_surface('radius', 61.125)
    w.path = tmp_path / 'linked.lens'
    w.save()
    settle(5, lambda: not w.persistence.jobs.pending)
    assert json.loads(w.path.read_text(encoding='utf-8'))['surfaces'][1]['radius'] == -61.125
    depth = len(w.undo_stack)
    w.commit(w.p.clone())
    assert len(w.undo_stack) == depth


def test_duplicate_draft_keeps_the_inspector_in_sync(w):
    errors = []
    hook = sys.excepthook
    sys.excepthook = lambda kind, value, tb: errors.append(value)
    try:
        w.lens_view.setFocus()
        w.activateWindow()
        settle(.2)
        QTest.keyClick(w.lens_view, Qt.Key_D, Qt.ShiftModifier)
        QTest.keyClick(w.lens_view, Qt.Key_X)
        QTest.keyClicks(w.lens_view, '2.5')
        settle(.3)
    finally:
        sys.excepthook = hook
    assert not errors
    assert not w.loading and not w.table.signalsBlocked()


def test_layout_history_keeps_undo_enabled_after_the_status_refresh(w):
    from studio.ui.areas import tree
    manager = w.workspaces
    leaf = next(l for l in tree.leaves(manager.workspace().tree) if l.editor == 'image')
    manager.split(leaf.uid, 'h')
    settle(.3)
    assert manager.workspace().undo and not w.undo_stack
    w.activity.update_state()
    assert w.commands['undo'].isEnabled()


def test_optimizer_coefficients_use_their_polynomial_power():
    from studio.parameter_catalog import parameters
    labels = [entry['label'] for entry in parameters(example())]
    assert 'Surface 1 · A4' in labels and 'Surface 1 · A26' in labels
    assert 'Surface 1 · A0' not in labels


def test_failed_run_saves_leave_no_folder(tmp_path):
    import threading
    from studio.analysis_runs import save_run
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(BaseException):
        save_run(example(), 'spots', {}, {'rows': []}, tmp_path, cancel)
    assert not any(tmp_path.iterdir())


def test_run_retention_can_prune_one_folder(tmp_path):
    from studio.retention import prune
    runs = tmp_path / 'analysis-runs'
    runs.mkdir()
    for index in range(55):
        folder = runs / f'{index:02d}'
        folder.mkdir()
        os.utime(folder, (1e9 + index, time.time() - 60 + index))
    (tmp_path / 'startup').mkdir()
    for index in range(25):
        (tmp_path / 'startup' / f'{index}.json').write_text('{}')
    assert prune(tmp_path, only='analysis-runs') == 5
    assert len(list(runs.iterdir())) == 50
    assert len(list((tmp_path / 'startup').iterdir())) == 25


def test_sensor_lengths_use_readable_precision():
    from studio.ui.optical_previews import length
    assert length(1.14953) == '1.15 mm'
    assert length(.153531) == '154 µm'
    assert length(.0583969) == '58.4 µm'
    assert length(.0012) == '1.20 µm'


def test_jitter_apply_needs_a_run_that_matches_the_design_and_settings(w):
    from PySide6.QtWidgets import QPushButton
    from studio.jitter_contract import JitterRequest
    w.examples.setCurrentText('Double Gauss study')
    w.new_from_example()
    settle(.3)
    w.switch_workspace('Optimize')
    bench = w.open_optimizer('Jitter search')
    settle(.2)
    bench.goal_picker.setCurrentIndex(bench.goal_picker.findData('artist:sharper_corners'))
    button = {b.text(): b for b in bench.findChildren(QPushButton)}
    button['Add goal'].click()
    w.lens_view.choose(0)
    w.lens_view.choose(1, extend=True)
    button['Add selected surfaces'].click()
    bench.preset.setCurrentText('Quick')
    bench.condition_fields['fields'].setText('0,0;5,0')
    bench.run_button.click()
    assert settle(240, lambda: bench.result is not None)
    assert bench.result.report['apply_allowed'] and bench.apply_button.isEnabled()
    # Narrowed bounds no longer match the verified run: Apply refuses.
    row, ref = next((row, ref) for row, ref in enumerate(bench.references) if ref['property'] in ('radius', 'thickness'))
    start = getattr(next(s for s in w.p.surfaces if s.uid == ref['surface_uid']), ref['property'])
    bench.variables.item(row, 1).setText(repr(start - 1e-4))
    bench.variables.item(row, 2).setText(repr(start + 1e-4))
    JitterRequest.create(w.p, bench.settings())
    before, history = w.p.to_dict(), len(w.undo_stack)
    bench.apply_button.click()
    assert w.p.to_dict() == before and len(w.undo_stack) == history
    assert not bench.apply_button.isEnabled()
    # A design edit after the run disables Apply at once.
    bench.select_candidate(0)
    w.reveal_properties('surface')
    w.lens_view.choose(0)
    w.radius.setValue(w.radius.value() + .01)
    settle(.5)
    assert not bench.apply_button.isEnabled()


def test_damaged_gltf_is_rejected_before_loading(tmp_path):
    from studio.scene import load_scene
    (tmp_path / 'broken.gltf').write_text('{"asset":', encoding='utf-8')
    with pytest.raises(ValueError, match='damaged or incomplete'):
        load_scene(tmp_path / 'broken.gltf')
    (tmp_path / 'broken.glb').write_bytes(b'nope')
    with pytest.raises(ValueError, match='binary glTF'):
        load_scene(tmp_path / 'broken.glb')


def test_file_failures_read_in_plain_words():
    from studio.errors import JobError
    try:
        json.loads('')
    except ValueError as error:
        message = JobError.from_exception(error)
    assert message == 'The file is empty.' and 'Expecting value' in message.details
    message = JobError.from_exception(PermissionError(13, 'Access is denied', r'C:\x\.ls-write-1.tmp'))
    assert '.ls-write' not in message and 'another program' in message
    assert str(JobError.from_exception(ValueError('Chief ray is clipped'))) == 'Chief ray is clipped'


def test_failed_export_removes_its_request_marker(tmp_path):
    from studio.storage import export_destination
    target = tmp_path / 'image.png'
    with pytest.raises(RuntimeError):
        with export_destination(target) as staged:
            staged.write_bytes(b'x')
            raise RuntimeError('stop')
    assert not list(tmp_path.glob('.ls-export-*.json'))
    assert not target.exists()


def test_library_entry_is_removed_when_the_catalog_rejects_it(tmp_path, monkeypatch):
    from studio.library import Library
    library = Library(tmp_path)
    before = {item.name for item in tmp_path.iterdir() if item.is_dir()}

    def refuse(entry):
        raise PermissionError(13, 'Access is denied')
    monkeypatch.setattr(library, '_register', refuse)
    with pytest.raises(PermissionError):
        library.save_project(example())
    assert {item.name for item in tmp_path.iterdir() if item.is_dir()} == before


@pytest.mark.parametrize('name,field,reference_um', [
    ('Studio singlet', 0., 682.99677), ('Double Gauss study', 0., 144.92), ('Achromatic doublet', 0., 50.08167),
    ('Double Gauss study', 10., 89.10), ('Zoom study', 10., 788.58)])
def test_spot_rms_integrates_the_whole_pupil(name, field, reference_um):
    """References: independent exact traces on axis (singlet, doublet) and the mean of two 400,000-ray
    Monte Carlo runs elsewhere (Double Gauss with its stop, clipped at the rim on axis; vignetted fields)."""
    from pathlib import Path
    from studio.optics import analyze
    p = Project.load(Path(__file__).resolve().parents[1] / 'examples' / f'{name}.lens')
    p.analysis['backend'] = 'cpu'
    row = next(r for r in analyze(p, 25)['rows'] if r['field_deg'] == field and not r.get('field_y_deg') and abs(r['wavelength_um'] - .5875618) < 1e-6)
    assert row['rms_mm'] * 1000 == pytest.approx(reference_um, rel=.005)


def test_optimizer_measures_match_the_spot_statistics():
    """Jitter's polychromatic RMS of one wavelength equals its RMS spot, and batched evaluations
    measure as single ones do."""
    from studio.jitter_contract import JitterRequest
    from studio.jitter_metrics import Evaluator
    from studio.optimize import evaluate_many
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / 'examples'
    p = Project.load(root / 'Studio singlet.lens')
    p.analysis['backend'] = 'cpu'
    request = JitterRequest.create(p, {'sample_grid': 25, 'validation_grid': 25, 'constraints': {'geometry': False},
                                       'conditions': {'fields': [[0, 0]], 'wavelengths': [.5875618], 'distances': [2000.]},
                                       'goals': [{'type': t} for t in ('rms_spot', 'polychromatic_rms')]})
    values = [v['value'] for v in Evaluator(request.settings)(request.project(), 25)['objectives']]
    assert values[0] == pytest.approx(values[1], rel=1e-12)
    p = Project.load(root / 'Double Gauss study.lens')
    p.analysis['backend'] = 'cpu'
    p.optimization.update(zooms=[p.zoom], distances=[2000.])
    operand = [{'type': 'transmission', 'target': .5, 'relation': 'min', 'tolerance': .0001}]
    single = evaluate_many([p], operand, n=25)[0]['report'][0]['value']
    batch = [r['report'][0]['value'] for r in evaluate_many([p, p], operand, n=25)]
    assert batch == [pytest.approx(single, rel=1e-12)] * 2


def _aperture_fixture(kind):
    R = 9.95
    p = example()
    p.surfaces = [Surface(0, 10, 10, 'Air', 'stop'), Surface(0, 10, 50, 'Air', 'plane'), Surface(0, 0, 50, 'Air', 'plane')]
    p.stop_uid = p.surfaces[0].uid
    p.sensor_distance, p.sensor_offset = 30., 0.
    if kind in ('narrow', 'wide'):
        a, b = (.31, .42) if kind == 'narrow' else (.3, .6)
        p.barrel = {'enabled': True, 'sections': [dict(z_min=2., z_max=2., inner_radius=a * R * 1.001, outer_radius=b * R * 1.001)]}
    else:
        size = {'blocked': .2, 'offset': .1, 'offset_small': .05}.get(kind, .05)
        p.surfaces[1].aperture = size * R * 1.005
        if kind != 'small':
            p.surfaces[1].decenter = [.8 * R * 1.005, 0., 0.]
    p.wavelengths = [.5875618]
    field = 5. if kind == 'offset_small' else 0.
    p.analysis.update(backend='cpu', wavelength_weights=[], fields=[dict(x=field, y=0., weight=1.)])
    return p


@pytest.mark.parametrize('kind,rms_mm,throughput', [
    ('small', .360580264, .0025), ('narrow', 7.4359159, .9197), ('wide', 7.9089937, .730013), ('blocked', 1.4427874, None),
    ('offset', .721, None), ('offset_small', .36126, None)])
def test_vignetted_pupils_integrate_each_transmitted_interval(kind, rms_mm, throughput):
    """A tiny opening, a ring-shaped obstruction (narrow and wide), a blocked centre and small openings
    away from the centre (one off axis). References are exact or analytic (small, narrow throughput,
    offset), or Monte Carlo with 1.28 million rays (or 130,000 rays inside the opening, offset_small)."""
    from studio.optics import analyze
    row = analyze(_aperture_fixture(kind), 25, mappings=False)['rows'][0]
    assert row['rms_mm'] == pytest.approx(rms_mm, rel=.005)
    if throughput is not None:
        assert row['throughput_fraction'] == pytest.approx(throughput, abs=.001)


def test_vignetting_edge_cases_are_found():
    """A 0.02R opening the base samples miss, a thin baffle at the rim, and a fully blocked pupil."""
    from studio.optics import analyze
    R = 9.95

    def fixture(size=None, center=.8, baffle=None):
        p = _aperture_fixture('narrow')
        p.barrel = {'enabled': False, 'sections': []}
        if size is not None:
            p.surfaces[1].aperture = size * R * 1.005
            p.surfaces[1].decenter = [center * R * 1.005, 0., 0.]
        if baffle:
            p.barrel = {'enabled': True, 'sections': [dict(z_min=2., z_max=2., inner_radius=baffle[0] * R * 1.001, outer_radius=baffle[1] * R * 1.001)]}
        return p
    tiny = analyze(fixture(size=.02, center=.79), 25, mappings=False)['rows'][0]
    assert tiny['throughput_fraction'] == pytest.approx(.0004, rel=.02)
    assert tiny['rms_mm'] == pytest.approx(.721 / 5, rel=.01)
    rim = analyze(fixture(baffle=(.983, .993)), 25, mappings=False)['rows'][0]
    assert rim['throughput_fraction'] == pytest.approx(.98024, abs=2e-4)
    blocked = analyze(fixture(size=.02, center=3.), 25, mappings=False)['rows'][0]
    assert blocked['throughput_fraction'] == 0
    crossed = analyze(fixture(size=.02, baffle=(.781, .782)), 25, mappings=False)['rows'][0]
    assert 0 < crossed['throughput_fraction'] < .0004


def test_two_baffles_keep_the_exact_transmitted_area():
    """Annular baffles over 0.3-0.6R and 0.72707-0.74304R: exact throughput 0.706522."""
    from studio.optics import analyze
    R = 9.95
    p = _aperture_fixture('narrow')
    p.barrel = {'enabled': True, 'sections': [dict(z_min=2., z_max=2., inner_radius=.3 * R * 1.001, outer_radius=.6 * R * 1.001),
                                              dict(z_min=2.5, z_max=2.5, inner_radius=.72707 * R * 1.001, outer_radius=.74304 * R * 1.001)]}
    row = analyze(p, 25, mappings=False)['rows'][0]
    assert row['throughput_fraction'] == pytest.approx(.706522, abs=2e-4)


def test_small_opening_away_from_the_centre_is_mapped_from_inside():
    """A 0.025R opening at 0.79R, slightly off the scan azimuths: throughput 0.000625 exactly."""
    import numpy as np
    from studio.optics import analyze
    R = 9.95
    p = _aperture_fixture('narrow')
    p.barrel = {'enabled': False, 'sections': []}
    p.surfaces[1].aperture = .025 * R * 1.005
    p.surfaces[1].decenter = [.79 * R * 1.005 * np.cos(.01), .79 * R * 1.005 * np.sin(.01), 0.]
    row = analyze(p, 25, mappings=False)['rows'][0]
    assert row['throughput_fraction'] == pytest.approx(.000625, rel=.005)
    assert row['rms_mm'] == pytest.approx(.721 / 4, rel=.005)


def test_thin_transmitted_sliver_between_scan_points_is_found():
    """A decentred 0.615R opening with a 0.38-0.53R baffle leaves slivers narrower than the scan
    step; independently integrated RMS 4.19670 mm."""
    from studio.optics import analyze
    R = 9.95
    p = _aperture_fixture('narrow')
    p.surfaces[1].aperture = .615 * R * 1.005
    p.surfaces[1].decenter = [.05 * R * 1.005, .07 * R * 1.005, 0.]
    p.barrel = {'enabled': True, 'sections': [dict(z_min=2., z_max=2., inner_radius=.38 * R * 1.001, outer_radius=.53 * R * 1.001)]}
    row = analyze(p, 25, mappings=False)['rows'][0]
    assert row['rms_mm'] == pytest.approx(4.19670, rel=.005)


def test_narrow_gap_between_baffles_keeps_its_light():
    """Baffles over 0.3-0.485R and 0.493-0.507R leave a 0.008R gap: analytic throughput 0.840775."""
    from studio.optics import analyze
    R = 9.95
    p = _aperture_fixture('narrow')
    p.barrel = {'enabled': True, 'sections': [dict(z_min=2., z_max=2., inner_radius=.3 * R * 1.001, outer_radius=.485 * R * 1.001),
                                              dict(z_min=2.5, z_max=2.5, inner_radius=.493 * R * 1.001, outer_radius=.507 * R * 1.001)]}
    row = analyze(p, 25, mappings=False)['rows'][0]
    assert row['throughput_fraction'] == pytest.approx(.840775, abs=2e-4)


def _infinite_air_fixture(opening, decenter, angle, baffle=None):
    import numpy as np
    from studio.model import Material
    R = 9.95
    p = Project(materials={'Air': Material('Air', coefficients=[1.])})
    p.surfaces = [Surface(0, 10, 10, 'Air', 'stop'), Surface(0, 10, 50, 'Air', 'plane'), Surface(0, 0, 50, 'Air', 'plane')]
    p.stop_uid = p.surfaces[0].uid
    p.sensor_distance, p.sensor_offset = 30., 0.
    p.surfaces[1].aperture = opening * R * 1.005
    p.surfaces[1].decenter = [decenter * R * 1.005 * np.cos(angle), decenter * R * 1.005 * np.sin(angle), 0.]
    if baffle:
        p.barrel = {'enabled': True, 'sections': [dict(z_min=2., z_max=2., inner_radius=baffle[0] * R * 1.001, outer_radius=baffle[1] * R * 1.001)]}
    p.wavelengths = [.5875618]
    p.analysis.update(backend='cpu', conjugate='infinity', wavelength_weights=[], fields=[dict(x=0., y=0., weight=1.)])
    return p


def test_openings_are_found_when_the_pupil_centre_is_blocked():
    """Parallel rays through flat surfaces: the image is the transmitted pupil region itself, so the
    references are exact. A tiny opening between scan spokes, and an opening split by a baffle."""
    import numpy as np
    from studio.optics import analyze
    tiny = analyze(_infinite_air_fixture(.02, .95, np.pi / 144), 25, mappings=False)['rows'][0]
    assert tiny['throughput_fraction'] == pytest.approx(.000404, rel=.01)
    assert tiny['rms_mm'] == pytest.approx(.141418, rel=.005)
    split = analyze(_infinite_air_fixture(.13, .58, np.pi / 6 + .01, (.48, .565)), 25, mappings=False)['rows'][0]
    assert split['throughput_fraction'] == pytest.approx(.011264, abs=2e-4)
    assert split['rms_mm'] == pytest.approx(.87557, rel=.01)
    crescents = analyze(_infinite_air_fixture(.19, .3, 3.76, (.195, .285)), 25, mappings=False)['rows'][0]
    assert crescents['throughput_fraction'] == pytest.approx(.027122, abs=1e-4)
    assert crescents['rms_mm'] == pytest.approx(1.358015, rel=.005)
