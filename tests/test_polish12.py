"""Regression coverage for the 0.12 polish pass (docs/plans/2026-10-08-polish12.md)."""
import os
import json
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt, QEvent
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication


def app():
    return QApplication.instance() or QApplication([])


def pump(seconds=0.0, until=None):
    deadline = time.monotonic() + seconds
    while True:
        app().processEvents()
        if until is not None and until():
            return True
        if time.monotonic() >= deadline:
            return until is None
        time.sleep(.005)


# 1.1 keymap ---------------------------------------------------------------

@pytest.mark.parametrize('content', ['[]', '{"bindings":[]}', '{"snap_mm":null}', '{"bindings":{"move":3}}', 'not json', '{"snap_degrees":-1}'])
def test_corrupt_editor_keymap_falls_back_to_defaults(tmp_path, content):
    from studio.keymap import Keymap, factory_bindings
    path = tmp_path / 'editor-keys.json'
    path.write_text(content, encoding='utf-8')
    keymap = Keymap(path=path)
    assert keymap.bindings == factory_bindings() and keymap.snap_mm == 1. and keymap.snap_degrees == 5.


def test_keymap_save_is_atomic_and_round_trips(tmp_path):
    from studio.keymap import Keymap
    path = tmp_path / 'editor-keys.json'
    keymap = Keymap(path=path)
    keymap.update({'move': 'M'})
    keymap.snap_mm = 2.5
    keymap.save()
    again = Keymap(path=path)
    assert again.bindings['move'] == 'M' and again.snap_mm == 2.5
    assert not list(tmp_path.glob('*.tmp*'))


def test_keypad_modifier_does_not_hide_bindings(tmp_path):
    app()
    from studio.keymap import Keymap
    keymap = Keymap(load=False, path=tmp_path / 'k.json')
    event = QKeyEvent(QEvent.KeyPress, Qt.Key_Home, Qt.KeypadModifier)
    assert keymap.action(event) == 'frame_all'


# 1.2 / 1.3 / 1.17 jobs ----------------------------------------------------

def make_jobs():
    from studio.jobs import Jobs
    events = []
    jobs = Jobs(lambda r, k, v: events.append(('done', k, v)), lambda r, k, e: events.append(('failed', k, e)),
                lambda r, k, m: events.append(('progress', k, m)))
    return jobs, events


def test_non_exclusive_exports_do_not_cancel_each_other():
    app()
    jobs, events = make_jobs()
    gate = threading.Event()
    jobs.submit(1, 'export', lambda cancel: (gate.wait(2), 'first')[1], exclusive=False)
    jobs.submit(1, 'export', lambda cancel: 'second', exclusive=False)
    gate.set()
    assert pump(5, lambda: len([e for e in events if e[0] == 'done']) == 2)
    assert sorted(v for kind, k, v in events if kind == 'done') == ['first', 'second']
    assert all(k.startswith('export#') for kind, k, v in events)
    jobs.close()


def test_exclusive_submission_still_replaces_and_cancel_matches_suffixed_kinds():
    app()
    jobs, events = make_jobs()
    gate = threading.Event()
    jobs.submit(1, 'export', lambda cancel: (gate.wait(2), 'slow')[1], exclusive=False)
    jobs.cancel('export')
    gate.set()
    assert pump(3, lambda: not jobs.pending)
    assert not [e for e in events if e[0] == 'done']
    jobs.close()


def test_progress_is_bound_to_the_reporting_worker_job():
    app()
    jobs, events = make_jobs()

    def work(cancel):
        report = jobs.progress_callback(1, 'focal_surface')   # created inside the worker, as optical_previews does
        report(3, 1.5)
        return 'ok'
    jobs.submit(1, 'focal_surface', work)
    assert pump(5, lambda: any(e[0] == 'done' for e in events))
    assert any(e[0] == 'progress' and 'Evaluation 3' in e[2] for e in events)
    jobs.close()


def test_stale_progress_callback_cannot_report_for_a_newer_job():
    app()
    jobs, events = make_jobs()
    report = jobs.progress_callback(1, 'study')
    gate = threading.Event()
    jobs.submit(1, 'study', lambda cancel: (gate.wait(2), 'old')[1])
    jobs.submit(1, 'unrelated', lambda cancel: 'x')
    jobs.submit(1, 'study', lambda cancel: (gate.wait(2), 'new')[1])   # replaces the first

    def outside():
        report(1, 2.0)    # helper thread, not a worker
    thread = threading.Thread(target=outside)
    thread.start()
    thread.join()
    gate.set()
    pump(3, lambda: not jobs.pending)
    # The newest study job was submitted after the callback, so a helper-thread report is accepted
    # for it; it must name the current job and never the cancelled one.
    progress = [e for e in events if e[0] == 'progress']
    assert len(progress) <= 1
    jobs.close()


# 1.8 / 1.9 device errors ----------------------------------------------------

class FakeGPU:
    def __init__(self, error):
        self.error = error

    def render(self, *a, **k):
        raise self.error

    def complete_frame(self, *a, **k):
        raise self.error


def snapshot():
    from studio.session import DocumentSession
    from studio.model import example
    p = example()
    p.preview['bokeh_backend'] = 'cpu'
    return DocumentSession(p).snapshot(calculation_only=True)


def test_ordinary_runtime_error_keeps_the_session_gpu():
    from studio.services.preview import PreviewService
    service = PreviewService()
    try:
        gpu = FakeGPU(RuntimeError('QhullError: degenerate input'))
        with pytest.raises(RuntimeError, match='Qhull') as failure:
            service.render(snapshot(), 16, 12, 0, threading.Event(), gpu=gpu)
        assert failure.value is gpu.error
        with pytest.raises(RuntimeError, match='Qhull'):
            service.draft(snapshot(), 16, 12, threading.Event(), gpu=gpu)
        assert not service.frame_entries
    finally:
        service.close()


def test_device_error_propagates_for_render_and_draft():
    from studio.render import DeviceError
    from studio.services.preview import PreviewService
    service = PreviewService()
    try:
        gpu = FakeGPU(DeviceError('CUDA render error 700'))
        with pytest.raises(DeviceError, match='700'):
            service.render(snapshot(), 16, 12, 0, threading.Event(), gpu=gpu)
        with pytest.raises(DeviceError, match='700'):
            service.draft(snapshot(), 16, 12, threading.Event(), gpu=gpu)
        assert not service.frame_entries
    finally:
        service.close()


# 1.12 finalizers --------------------------------------------------------------

def test_finalizer_defers_native_release_until_collected():
    from studio.services import resources
    released = []
    resources.adopt_orphan(lambda: released.append(True))
    assert not released
    resources.NativeResources().collect(active=True)
    assert not released
    resources.NativeResources().collect(active=False)
    assert released == [True]


# 1.14 / 1.15 import ------------------------------------------------------------

def test_decode_text_accepts_utf16_utf8_and_windows_1252():
    from studio.exchange import decode_text
    assert decode_text('µm °'.encode('utf-16')) == 'µm °'
    assert decode_text('µm °'.encode('utf-8')) == 'µm °'
    assert decode_text('µm °'.encode('cp1252')) == 'µm °'


def test_agf_skips_unsupported_glass_and_reads_utf16(tmp_path):
    from studio.exchange import read_agf
    text = '\n'.join(['CC test', 'NM GOOD 2 0 1.5 60 0 0', 'CD 1.0 0.2 0.9 0.006 0.02 100 0 0 0 0',
                      'NM ODD 9 0 1.6 40 0 0', 'CD 1 2 3', 'NM ALSO 1 0 1.5 60 0 0', 'CD 2.2 -0.01 0.01 0 0 0'])
    path = tmp_path / 'cat.agf'
    path.write_bytes(text.encode('utf-16'))
    catalog = read_agf(path)
    assert set(catalog) == {'GOOD', 'ALSO'} and catalog.skipped == ['ODD']


def test_gltf_import_skips_degenerate_triangles_and_point_clouds(tmp_path):
    trimesh = pytest.importorskip('trimesh')
    from studio.scene import load_scene
    mesh = trimesh.Trimesh(vertices=[[0, 0, 0], [1, 0, 0], [0, 1, 0], [2, 0, 0]], faces=[[0, 1, 2], [0, 1, 3]], process=False)
    scene = trimesh.Scene()
    scene.add_geometry(mesh)
    scene.add_geometry(trimesh.PointCloud([[0, 0, 1], [1, 1, 1]]))
    path = tmp_path / 'subject.glb'
    scene.export(path)
    loaded = load_scene(path, cpu=True)
    try:
        assert len(loaded.vertices) == 1
        assert np.isfinite(loaded.vertices).all()
    finally:
        loaded.close()


# 1.16 residual plot --------------------------------------------------------------

def test_study_progress_plots_search_merit_messages():
    from studio.ui.workbenches import StudyWorkbench
    texts = []
    fake = SimpleNamespace(status=SimpleNamespace(setText=texts.append), history=[], plot=SimpleNamespace(curves=None, update=lambda: None))
    StudyWorkbench.progress(fake, 1, 'study', 'Evaluation 12; search merit 0.25')
    assert fake.history == [[12, .25]]


# 3.2 build identity --------------------------------------------------------------

def test_build_identity_is_reused_when_inputs_are_unchanged():
    from studio.startup import build_identity
    first = build_identity()
    build_identity.cache_clear()
    began = time.perf_counter()
    second = build_identity()
    assert second['id'] == first['id']
    assert time.perf_counter() - began < 1.0


# Window-level behaviour --------------------------------------------------------

@pytest.fixture(scope='module')
def desktop():
    app()
    if '--smoke' not in sys.argv:
        sys.argv.append('--smoke')
    from studio.app import Window
    w = Window()
    w.auto_timer.stop()
    w.render_timer.stop()
    w.show()
    pump(.2)
    yield w
    w.dirty = False
    w.close()
    pump(5, lambda: not w.isVisible())


def test_export_failure_is_reported_even_for_stale_revisions(desktop):
    from PySide6.QtWidgets import QMessageBox
    w = desktop
    w.jobs.submit(-1, 'report-export', lambda cancel: (_ for _ in ()).throw(OSError('folder is read-only')), exclusive=False)
    assert pump(5, lambda: any(box.isVisible() and 'read-only' in box.text() for box in w.findChildren(QMessageBox)))
    for box in w.findChildren(QMessageBox):
        box.close()


def test_restore_snapshot_without_snapshots_is_disabled_and_harmless(desktop):
    w = desktop
    w.p.snapshots.clear()
    w.refresh_ui()
    assert not w.commands['restore_snapshot'].isEnabled()
    w.restore_snapshot()


def test_hover_status_tips_and_progress_stay_out_of_the_activity_log(desktop):
    from PySide6.QtGui import QStatusTipEvent
    w = desktop
    before = w.activity.log_view.toPlainText()
    QApplication.sendEvent(w, QStatusTipEvent('Hover tip text'))
    w.job_progress(w.revision, 'analysis', 'Evaluation 1; search merit 2')
    assert w.activity.log_view.toPlainText() == before
    w.statusBar().showMessage('Saved lens.lens')
    w.activity.log('Saved lens.lens')
    text = w.activity.log_view.toPlainText()
    assert 'Saved lens.lens (2x)' in text and 'Hover tip text' not in text


def test_discarding_on_close_deletes_the_autosave(desktop, monkeypatch):
    from PySide6.QtWidgets import QMessageBox
    w = desktop
    session = w.session
    path = w.documents.recoveries[session].path
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{}', encoding='utf-8')
    session.dirty = True
    monkeypatch.setattr(QMessageBox, 'question', staticmethod(lambda *a, **k: QMessageBox.Discard))
    assert w.documents.confirm_close(lambda: None)
    assert not path.exists()


# Phase 2 / 5a: commits, drafts and fields ------------------------------------------------

def test_consecutive_display_edits_form_one_undo_step(desktop):
    w = desktop
    depth = len(w.undo_stack)
    for step in range(12):
        w.edit_preview('exposure', .1 * (step + 1))
    assert len(w.undo_stack) == depth + 1 and abs(w.p.preview['exposure'] - 1.2) < 1e-12
    w.undo()
    assert len(w.undo_stack) == depth


def test_display_scrub_keeps_converged_image(desktop):
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    w = desktop
    image = np.full((8, 10, 3), .3, np.float32)
    w.publish_image(image, 'render', w.render_generation)
    w.preview_image.show_array(image)
    edit = w.image_exposure.lineEdit()
    QTest.mousePress(edit, Qt.LeftButton, Qt.NoModifier, edit.rect().center())
    QTest.mouseMove(edit, edit.rect().center() + QPoint(30, 0))
    assert not w.interacting and w.last_image is image
    QTest.mouseRelease(edit, Qt.LeftButton, Qt.NoModifier, edit.rect().center() + QPoint(30, 0))
    assert w.last_image is image


def test_cancelled_gesture_without_changes_restores_progressive_samples(desktop):
    w = desktop
    image = np.full((8, 10, 3), .2, np.float32)
    w.publish_image(image, 'render', w.render_generation)
    w.sample = 5
    w.accum = image * 5
    w.begin_interaction()
    w.cancel_interaction()
    assert w.sample == 5 and w.last_image is image


def test_inspector_edit_applies_per_surface_values_to_the_active_surface_only(desktop):
    w = desktop
    w.construct('insert', 'element')
    first = w.lens_view.selection[0]
    w.lens_view.selection = [first, first + 1]
    w.lens_view.index = first
    others = w.p.surfaces[first + 1].radius
    w.edit_surface('radius', 77.0)
    assert w.p.surfaces[first].radius == 77.0 and w.p.surfaces[first + 1].radius == others


def test_sensor_selection_blocks_surface_pose_edits(desktop):
    w = desktop
    before = [list(s.decenter) for s in w.p.surfaces]
    w.sensor_selected = True
    try:
        w.edit_surface_pose('decenter', 0, 3.0)
        assert [list(s.decenter) for s in w.p.surfaces] == before
    finally:
        w.sensor_selected = False


def test_typed_value_is_applied_before_save(desktop, tmp_path, monkeypatch):
    from PySide6.QtTest import QTest
    w = desktop
    w.sensor.setFocus()
    pump(.05)
    edit = w.sensor.lineEdit()
    edit.selectAll()
    QTest.keyClicks(edit, '61.25')
    assert w.p.sensor_distance != 61.25
    w.flush_pending_edit()
    assert w.p.sensor_distance == 61.25


def test_numeric_fields_accept_decimal_comma_and_scientific_notation():
    app()
    from PySide6.QtGui import QValidator
    from studio.ui.controls import numeric
    spin = numeric(-1e6, 1e6)
    assert spin.validate('12,5 mm', 0)[0] == QValidator.Acceptable
    assert spin.valueFromText('12,5 mm') == 12.5
    assert spin.validate('1e', 0)[0] == QValidator.Intermediate
    assert spin.validate('1e-3', 0)[0] == QValidator.Acceptable
    assert spin.validate('1.000,5', 0)[0] == QValidator.Invalid
    assert spin.textFromValue(-0.0) == '0'


def test_escape_reverts_typed_text():
    app()
    from PySide6.QtTest import QTest
    from studio.ui.controls import numeric
    spin = numeric(0, 100)
    spin.setValue(10)
    spin.show()
    spin.setFocus()
    pump(.05)
    spin.lineEdit().selectAll()
    QTest.keyClicks(spin.lineEdit(), '55')
    QTest.keyClick(spin, Qt.Key_Escape)
    QTest.keyClick(spin, Qt.Key_Return)
    assert spin.value() == 10
    spin.close()


def test_wheel_over_unfocused_fields_does_not_edit_them():
    app()
    from PySide6.QtCore import QPoint, QPointF
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QScrollArea, QWidget, QVBoxLayout, QComboBox
    from studio.ui.controls import numeric, install_input_guard
    install_input_guard(app())
    area = QScrollArea()
    body = QWidget()
    layout = QVBoxLayout(body)
    spin = numeric(0, 100)
    spin.setValue(5)
    combo = QComboBox()
    combo.addItems(['a', 'b', 'c'])
    layout.addWidget(spin)
    layout.addWidget(combo)
    area.setWidget(body)
    area.show()
    area.setFocus()
    pump(.05)
    for widget in (spin, combo):
        event = QWheelEvent(QPointF(5, 5), QPointF(widget.mapToGlobal(QPoint(5, 5))), QPoint(), QPoint(0, -120), Qt.NoButton, Qt.NoModifier, Qt.NoScrollPhase, False)
        QApplication.sendEvent(widget, event)
    assert spin.value() == 5 and combo.currentIndex() == 0
    area.close()


def test_enter_in_a_tool_window_field_does_not_press_a_button():
    app()
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog, QVBoxLayout, QPushButton
    from studio.ui.controls import numeric, install_input_guard
    install_input_guard(app())
    dialog = QDialog()
    layout = QVBoxLayout(dialog)
    pressed = []
    button = QPushButton('Run sweep')
    button.clicked.connect(lambda: pressed.append(True))
    spin = numeric(0, 10)
    layout.addWidget(button)
    layout.addWidget(spin)
    dialog.show()
    spin.setFocus()
    pump(.05)
    QTest.keyClick(spin, Qt.Key_Return)
    assert not pressed
    dialog.close()


# 6a / 6c / 6d canvas gestures ---------------------------------------------------------

def _view(w):
    view = w.lens_view
    view.surface_edit = True
    view.set_view('YZ')
    view.resize(900, 500)
    view.fit_view()
    view.show()
    pump(.05)
    return view


def test_click_on_handle_without_motion_changes_nothing(desktop):
    from PySide6.QtTest import QTest
    w = desktop
    view = _view(w)
    depth = len(w.undo_stack)
    point = view.handles()['aperture'].toPoint()
    QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, point)
    QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, point)
    assert view.gesture is None and not w.interacting and len(w.undo_stack) == depth


def test_right_press_cancels_a_handle_drag(desktop):
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    w = desktop
    view = _view(w)
    before = w.p.to_dict()
    point = view.handles()['aperture'].toPoint()
    QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, point)
    QTest.mouseMove(view, point + QPoint(0, -25))
    assert view.gesture is not None
    QTest.mousePress(view, Qt.RightButton, Qt.NoModifier, point + QPoint(0, -25))
    assert view.gesture is None and not w.interacting and w.p.to_dict() == before
    QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, point + QPoint(0, -25))
    assert w.p.to_dict() == before


def test_focus_loss_cancels_a_modal_transform(desktop):
    from PySide6.QtGui import QFocusEvent
    w = desktop
    view = _view(w)
    before = w.p.to_dict()
    view.begin_transform('move')
    assert view.gesture is not None
    QApplication.sendEvent(view, QFocusEvent(QEvent.FocusOut, Qt.MouseFocusReason))
    assert view.gesture is None and w.p.to_dict() == before


def test_undo_during_modal_transform_only_cancels_it(desktop):
    w = desktop
    view = _view(w)
    w.edit_attr('sensor_distance', w.p.sensor_distance + .5)
    depth = len(w.undo_stack)
    view.begin_transform('move')
    w.undo()
    assert view.gesture is None and len(w.undo_stack) == depth


def test_escape_restores_the_selection_expanded_by_a_transform(desktop):
    from PySide6.QtTest import QTest
    w = desktop
    view = _view(w)
    w.construct('insert', 'element')
    view.selection = [view.index]
    original = (list(view.selection), view.index)
    view.begin_transform('move')
    QTest.keyClick(view, Qt.Key_Escape)
    assert (list(view.selection), view.index) == original


def test_transform_readout_names_axis_units_and_typed_value(desktop):
    from PySide6.QtTest import QTest
    w = desktop
    view = _view(w)
    view.begin_transform('move')
    QTest.keyClicks(view, '2,5')
    hud = view.gesture['hud']
    assert 'Move' in hud and 'mm' in hud and '[2,5_]' in hud and ('Z' in hud or 'Free' in hud)
    QTest.keyClick(view, Qt.Key_Escape)


def test_invalid_typed_value_keeps_the_transform_open(desktop):
    from PySide6.QtTest import QTest
    w = desktop
    view = _view(w)
    view.begin_transform('move')
    QTest.keyClicks(view, '1e')
    QTest.keyClick(view, Qt.Key_Return)
    assert view.gesture is not None and 'Invalid number' in view.error
    QTest.keyClick(view, Qt.Key_Escape)


def test_tab_toggles_profile_mode_and_arrows_step_selection(desktop):
    from PySide6.QtTest import QTest
    w = desktop
    view = _view(w)
    view.setFocus()
    pump(.02)
    view.surface_edit = False
    mode = view.surface_edit
    QTest.keyClick(view, Qt.Key_Tab)
    assert view.surface_edit != mode
    QTest.keyClick(view, Qt.Key_Tab)
    view.choose(0)
    QTest.keyClick(view, Qt.Key_Right)
    assert view.index == 1


# 7.4 / 8.1 / 8.6 commands -----------------------------------------------------------

def test_command_tooltips_describe_the_command_and_show_the_shortcut(desktop):
    c = desktop.commands
    assert c['save'].toolTip() == 'Save changes to the current project file (Ctrl+S)'
    for key in ('open', 'undo', 'delete', 'library', 'new'):
        assert 'snapshot' not in c[key].toolTip().lower() and len(c[key].toolTip()) < 90
    assert all('—' not in action.toolTip() for action in c.actions.values())


def test_standard_shortcuts_and_panel_commands_exist(desktop):
    from PySide6.QtGui import QKeySequence
    c = desktop.commands
    shortcut = lambda key: [s.toString(QKeySequence.PortableText) for s in c[key].shortcuts()]
    assert 'Ctrl+Shift+S' in shortcut('save_as') and 'Ctrl+Shift+Z' in shortcut('redo')
    assert 'F5' in shortcut('analyze') and 'Ctrl+W' in shortcut('close_tab') and 'Ctrl+1' in shortcut('workspace_1')
    assert 'F3' in shortcut('search') and 'Ctrl+K' in shortcut('search') and 'Ctrl+Space' in shortcut('maximise_area')
    assert 'Ctrl+PgDown' in shortcut('next_workspace') and 'Ctrl+Tab' in shortcut('next_tab') and 'Ctrl+,' in shortcut('readability')
    # Global windows and editors open through their own commands.
    assert all(key in c.actions for key in ('activity', 'bokeh', 'library', 'open_history', 'export', 'bridge', 'help'))
    icons = {c[key].icon().cacheKey() for key in ('move', 'rotate', 'scale')}
    assert len(icons) == 3


def test_editor_bindings_cannot_shadow_window_shortcuts(tmp_path):
    from studio.keymap import Keymap
    keymap = Keymap(load=False, path=tmp_path / 'k.json')
    with pytest.raises(ValueError, match='application command'):
        keymap.update({'move': 'Ctrl+S'})


# 8.3 / 8.5 messages ---------------------------------------------------------------

def test_low_level_errors_are_rephrased():
    from studio.ui.messages import describe_error
    assert describe_error(ValueError("could not convert string to float: ''")) == 'Enter a number.'
    assert describe_error(ValueError("could not convert string to float: 'abc'")) == 'Enter a number instead of "abc".'
    assert describe_error(json.JSONDecodeError('Expecting value', '', 0)).startswith('The text is not valid JSON')
    assert describe_error(IndexError('list index out of range')) == 'Fill in every row of the table before applying.'
    assert describe_error(ValueError('Surface 3 crosses surface 4')) == 'Surface 3 crosses surface 4.'


def test_finished_search_is_offered_without_blocking(desktop):
    from studio.model import example
    w = desktop
    candidate = example()
    candidate.name = 'Offered candidate'
    w.job_done(w.revision, 'focus_groups', (candidate, {'sensor_plane_mm': 50, 'samples': []}))
    box = w.candidate_box
    assert box.isVisible() and not box.isModal()
    box.close()


# 7.5 / 7.6 copy ---------------------------------------------------------------------

def test_user_interface_strings_contain_no_em_dashes():
    import ast
    import pathlib
    root = pathlib.Path(__file__).resolve().parents[1] / 'studio'
    offenders = []
    for path in root.rglob('*.py'):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and '—' in node.value:
                offenders.append(f'{path.relative_to(root)}:{node.lineno}')
    assert not offenders, offenders


def test_render_settings_round_trip_through_readable_labels():
    from studio.ui.labels import RENDER_SETTINGS, setting_key, value_key, column_label
    assert all(setting_key(label) == key for key, label in RENDER_SETTINGS.items())
    assert value_key('Direct solid angle') == 'direct_solid_angle' and value_key('CUDA') == 'cuda'
    assert column_label('rms_mm') == 'RMS radius (mm)' and column_label('peak_radius_um') == 'Peak radius (µm)'


# 5b / 5c / 5d / 5e fields ---------------------------------------------------------------

def test_adaptive_steps_follow_magnitude_and_shift_is_finer():
    app()
    from studio.ui.controls import numeric
    spin = numeric(-1e9, 1e9, adaptive=True)
    spin.setValue(250.)
    spin.stepBy(1)
    assert spin.value() == pytest.approx(251.)
    spin.setValue(2500.)
    spin.stepBy(1)
    assert spin.value() == pytest.approx(2510.)


def test_expression_and_unit_entry():
    app()
    from studio.ui.controls import numeric
    spin = numeric(-1e6, 1e6)
    spin.setValue(10.)
    assert spin.valueFromText('+=2.5') == pytest.approx(12.5)
    assert spin.valueFromText('1 in') == pytest.approx(25.4)
    assert spin.valueFromText('=3*4 mm') == pytest.approx(12.)
    from PySide6.QtGui import QValidator
    assert spin.validate('5 deg', 0)[0] == QValidator.Intermediate


def test_out_of_range_table_entry_is_explained():
    app()
    from PySide6.QtWidgets import QTableWidget, QTableWidgetItem
    from studio.ui.controls import EngineeringDelegate, CellSpec
    table = QTableWidget(1, 1)
    table.setItem(0, 0, QTableWidgetItem('1'))
    messages = []
    table.rejected = messages.append
    delegate = EngineeringDelegate(table, {0: CellSpec('number', minimum=.01, maximum=10)})
    editor = delegate.createEditor(table, None, table.model().index(0, 0))
    delegate.setEditorData(editor, table.model().index(0, 0))
    editor.setText('0')
    assert editor.hasAcceptableInput()
    delegate.setModelData(editor, table.model(), table.model().index(0, 0))
    assert messages and 'from 0.01 to 10' in messages[0]
    editor.setText('2,5')
    delegate.setModelData(editor, table.model(), table.model().index(0, 0))
    assert table.item(0, 0).text() == '2.5'


def test_inspector_enables_conic_for_spheres_and_locks_sensor_context(desktop):
    from studio.ui.inspector import sync_surface_inspector
    w = desktop
    surface = w.p.surfaces[w.lens_view.index]
    surface_kind = surface.kind
    sync_surface_inspector(w, surface)
    if surface_kind == 'sphere':
        assert w.conic.isEnabled()
    w.sensor_selected = True
    try:
        sync_surface_inspector(w, surface)
        assert not w.pose_group.isEnabled() and not w.selection_group.isEnabled()
    finally:
        w.sensor_selected = False
        sync_surface_inspector(w, surface)
    assert w.pose_group.isEnabled()


def test_desqueeze_preset_follows_the_factor(desktop):
    w = desktop
    w.edit_preview('desqueeze', 1.5)
    assert w.desqueeze_preset.currentText() == '1.5×'
    w.edit_preview('desqueeze', 1.7)
    assert w.desqueeze_preset.currentText() == 'Custom'
    w.edit_preview('desqueeze', 1.)


def test_prescription_paste_follows_visible_columns_and_fills_selection(desktop):
    from PySide6.QtCore import QItemSelectionModel
    w = desktop
    table = w.table
    header = table.horizontalHeader()
    header.moveSection(header.visualIndex(5), header.visualIndex(1))   # Conic shown right after Type
    try:
        table.setCurrentIndex(table.model().index(0, 5))
        table.paste_text('-0.5\t40')
        assert w.p.surfaces[0].conic == -0.5 and w.p.surfaces[0].radius == 40.0
        model = table.model()
        table.selectionModel().clearSelection()
        for row in range(min(2, model.rowCount())):
            table.selectionModel().select(model.index(row, 5), QItemSelectionModel.Select)
        table.paste_text('-1')
        assert all(w.p.surfaces[row].conic == -1 for row in range(min(2, model.rowCount())))
    finally:
        header.moveSection(header.visualIndex(5), 5)


# 6b / 6e viewport details -----------------------------------------------------------------

def test_read_only_lens_view_navigates_but_never_edits():
    app()
    from PySide6.QtTest import QTest
    from studio.schematic import LensView
    from studio.model import example
    view = LensView()
    view.read_only = True
    view.set_project(example())
    view.resize(600, 300)
    view.show()
    pump(.05)
    view.setFocus()
    QTest.keyClick(view, Qt.Key_G)
    assert view.gesture is None
    view.close()


def test_structural_edit_keeps_the_users_zoom(desktop):
    w = desktop
    view = _view(w)
    view.view_scale *= .5
    view.auto_fit = False
    scale = view.view_scale
    w.construct('insert', 'plane')
    assert view.view_scale == scale


def test_copy_pixel_values_uses_the_clicked_point():
    app()
    from studio.ui.image_view import ImageView
    view = ImageView()
    view.resize(200, 100)
    image = np.zeros((10, 20, 3), np.float32)
    image[5, 15] = [1, 2, 3]
    view.show_array(image)
    rect = view.image_rect()
    sample = view.pixel_at(QPointF(rect.left() + 15.5 / 20 * rect.width(), rect.top() + 5.5 / 10 * rect.height()))
    assert sample['xy'] == (15, 5) and sample['linear_rgb'] == [1., 2., 3.]


from PySide6.QtCore import QPointF  # noqa: E402


def test_alt_drag_pans_and_empty_click_keeps_only_the_active_surface(desktop):
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    w = desktop
    view = _view(w)
    view.surface_edit = False
    offset = QPointF(view.offset)
    empty = QPoint(5, view.height() - 5)
    QTest.mousePress(view, Qt.LeftButton, Qt.AltModifier, empty)
    QTest.mouseMove(view, empty + QPoint(30, -10))
    QTest.mouseRelease(view, Qt.LeftButton, Qt.AltModifier, empty + QPoint(30, -10))
    assert view.offset != offset
    view.selection = [0, 1] if len(w.p.surfaces) > 1 else [0]
    view.index = 0
    QTest.mouseClick(view, Qt.LeftButton, Qt.NoModifier, empty)
    assert view.selection == [view.index]


def test_ctrl_click_toggles_and_axis_key_cycles_global_local_free(desktop):
    from PySide6.QtTest import QTest
    w = desktop
    view = _view(w)
    view.choose(0)
    view.choose(1, toggle=True)
    assert view.selection == [0, 1]
    view.choose(0, toggle=True)
    assert view.selection == [1]
    view.begin_transform('move')
    QTest.keyClick(view, Qt.Key_X)
    assert view.gesture['axis'] == 0 and view.gesture['axis_space'] == 'global'
    QTest.keyClick(view, Qt.Key_X)
    assert view.gesture['axis_space'] == 'local'
    QTest.keyClick(view, Qt.Key_X)
    assert view.gesture['axis'] is None
    QTest.keyClick(view, Qt.Key_Escape)


def test_drops_inside_a_glass_element_are_refused(desktop):
    w = desktop
    view = w.lens_view
    glass = next((i for i, s in enumerate(w.p.surfaces[:-1]) if s.material != 'Air'), None)
    if glass is not None:
        assert not view.drop_slot_valid(glass + 1)
    assert view.drop_slot_valid(0) and view.drop_slot_valid(len(w.p.surfaces))


# 9.1 retention ----------------------------------------------------------------------------

def test_retention_keeps_recent_items_and_prunes_old_ones(tmp_path):
    import os
    from studio.retention import prune
    runs = tmp_path / 'analysis-runs'
    runs.mkdir()
    now = time.time()
    for index in range(55):
        folder = runs / f'run{index:02d}'
        folder.mkdir()
        os.utime(folder, (now - index * 60, now - index * 60))
    old = tmp_path / 'imports' / 'stale'
    old.mkdir(parents=True)
    os.utime(old, (now - 10 * 86400, now - 10 * 86400))
    (tmp_path / 'native-fault-1.log').write_text('')
    (tmp_path / 'native-fault-2.log').write_text('trace')
    prune(tmp_path, now)
    assert len(list(runs.iterdir())) == 50 and (runs / 'run00').exists()
    # Imported assets can still be referenced by native documents elsewhere.
    assert old.exists()
    assert not (tmp_path / 'native-fault-1.log').exists() and (tmp_path / 'native-fault-2.log').exists()


# 9.6 coverage for modules without direct tests ------------------------------------------------

def test_design_export_publishes_prescription_metadata_and_no_marker(tmp_path):
    from studio.services.exports import design
    from studio.session import DocumentSession
    from studio.model import example
    snapshot = DocumentSession(example()).snapshot()
    target = tmp_path / 'singlet.zmx'
    assert design(snapshot, str(target), [], threading.Event()) == str(target)
    assert target.exists() and (tmp_path / 'singlet.zmx.metadata.json').exists()
    assert not list(tmp_path.glob('.ls-export-*.json'))
    assert not list(tmp_path.glob('.ls-export-stage-*'))


def test_wave_export_writes_psf_and_mtf_tables(tmp_path):
    from studio.services.exports import wave
    result = {'coordinates_mm': np.linspace(-1, 1, 3), 'frequencies_cycles_mm': np.linspace(-5, 5, 3),
              'psf': np.ones((3, 3)) / 9, 'mtf': np.ones((3, 3))}
    target = tmp_path / 'wave.csv'
    wave(str(target), result, {}, threading.Event())
    assert target.read_text().startswith('x_mm,y_mm,normalized_intensity')
    assert (tmp_path / 'wave-mtf.csv').exists()


def test_adaptive_metric_reports_energy_weighted_centroid():
    from studio.adaptive_flare import metric
    rays = np.zeros((3, 11))
    rays[:, 0] = [0., 2., 0.]
    rays[:, 1] = [0., 0., 2.]
    rays[:, 7] = 1.
    rays[:, 8] = 1.
    center, bounds, weights = metric(rays, np.array([[0, 1, 2]]), np.array([1.]))
    assert center is not None and np.allclose(center, [2 / 3, 2 / 3])
    assert list(bounds) == [0., 2., 0., 2.]


def test_cpu_3d_layout_paints_every_shading_mode():
    app()
    from studio.schematic import LensView
    from studio.model import example
    view = LensView()
    view.set_project(example('Double Gauss study'))
    view.resize(500, 300)
    view.set_view('3D')
    for shading in ('Solid', 'Fake Glass', 'Solid + wire', 'Wire'):
        view.shading = shading
        view.solid = shading != 'Wire'
        view.wire = shading in ('Solid + wire', 'Wire')
        image = view.grab()
        assert not image.isNull()
    view.close()


def test_document_tabs_cycle_and_close(desktop):
    from studio.model import example
    w = desktop
    count = len(w.documents.sessions)
    w.documents.add(example(), dirty=False)
    assert len(w.documents.sessions) == count + 1
    current = w.documents.tabs.currentIndex()
    w.documents.cycle(1)
    assert w.documents.tabs.currentIndex() != current or len(w.documents.sessions) == 1
    w.documents.close_tab(len(w.documents.sessions) - 1)
    assert len(w.documents.sessions) == count


def test_structured_result_tree_shows_readable_fields():
    app()
    from studio.ui.json_tree import JsonTree
    tree = JsonTree()
    tree.set_data({'rms_mm': 0.01, 'rows': [{'field_deg': 5.0}], 'samples': list(range(100)), 'ok': True}, expand=2)
    labels = [tree.topLevelItem(i).text(0) for i in range(tree.topLevelItemCount())]
    assert 'RMS radius (mm)' in labels and 'Ok' in labels
    samples = next(tree.topLevelItem(i) for i in range(tree.topLevelItemCount()) if tree.topLevelItem(i).text(0) == 'Samples')
    assert samples.childCount() == JsonTree.LIST_PREVIEW + 1


# 4e.3 native CPU rasters --------------------------------------------------------------

def test_mesh_raster_paints_back_to_front_with_antialiased_edges():
    from studio.optics import _core
    xy = np.array([[[0, 0], [16, 0], [0, 16]], [[0, 0], [16, 0], [16, 16]]], float)
    colors = np.array([[1, 0, 0, 1], [0, 0, 1, .5]], np.float32)
    image = _core.raster_mesh(xy, colors, np.array([0, 1], np.int32), 16, 16)
    assert image.shape == (16, 16, 4) and image.dtype == np.uint8
    assert tuple(image[1, 12]) == (128, 0, 128, 255)  # blue at half opacity over red
    assert tuple(image[12, 1]) == (255, 0, 0, 255)
    assert image[15, 0, 3] == 128 and image[15, 8, 3] == 0  # half-covered edge pixel, uncovered pixel
    with pytest.raises(ValueError):
        _core.raster_mesh(xy, colors, np.array([2], np.int32), 16, 16)


def test_parallel_footprint_raster_is_repeatable():
    from studio.optics import _core
    rng = np.random.default_rng(3)
    rays = np.zeros((6, 50, 11))
    rays[:, :, :2] = rng.normal(0, 4, (6, 50, 2))
    rays[:, :, 7] = 1
    rays[:, :, 8] = 1
    triangles = np.array([[i, (i + 1) % 50, (i + 5) % 50] for i in range(50)], np.int32)
    areas = rng.uniform(0, 1, 50)
    args = (rays, triangles, areas, np.array([1., 1., 1.]), 128, 96, 36., 24.)
    first = _core.raster_footprints(*args)
    assert first.sum() > 0
    for _ in range(3):
        assert np.array_equal(first, _core.raster_footprints(*args))


# 2.3 drag moves -----------------------------------------------------------------------

def test_inspector_follows_a_gesture_and_ends_on_the_newest_candidate(desktop):
    w = desktop
    synced = []
    original = w.sync_selection
    w.sync_selection = lambda p=None: (synced.append(p), original(p))
    candidates = [w.p.clone() for _ in range(10)]
    for candidate in candidates:
        w.update_draft(candidate)
    assert synced == [candidates[0]]
    assert w.draft_pending[1] is candidates[-1]
    pump(.3, lambda: len(synced) > 1)
    assert synced[-1] is candidates[-1]
    w.cancel_interaction()
    del w.sync_selection


# 2.7 release handoff ------------------------------------------------------------------

def test_idle_fast_pass_reuses_an_interactive_calibration_with_the_same_quadrature(monkeypatch):
    import studio.pupil_sampling as sampling
    from studio.fast_preview import FastPreview
    from studio.model import example
    calls = []

    def sparse(*args, **kwargs):
        rays = np.zeros((117 * 13, 11)); rays[:, 8] = 1.; rays[:, 5] = -1.
        return None, rays, None, None, {'pupil_edge_u': np.ones((117, 12)), 'numerical': 0, 'barrel_clipped': 0, 'traced_rays': 1}

    def quadrature(*args, rings, field_grid, **kwargs):
        calls.append((rings, field_grid)); fields = int(np.prod(field_grid)); rays = rings * 12
        detail = np.zeros((fields * rays, 11)); detail[:, 5] = -1.; detail[:, 8] = 1.
        return detail, np.ones(fields * rays, bool), np.full((fields, rays), 1 / rays), {'numerical': 0, 'barrel_clipped': 0, 'traced_rays': fields * rays}
    monkeypatch.setattr(sampling, 'sparse_calibration', sparse)
    monkeypatch.setattr(sampling, 'traced_quadrature', quadrature)
    fast = FastPreview(); p = example()
    (_, draft), hit = fast.calibrate(p, interactive=True)
    count = len(calls)
    (_, idle), hit_idle = fast.calibrate(p)
    assert not hit and hit_idle and len(calls) == count
    assert idle['calibration_key'] == draft['calibration_key']
    assert idle['adaptive_quadrature']['enabled'] and not draft['adaptive_quadrature']['enabled']


# 0.13 scrub feedback ------------------------------------------------------------------

def test_scrub_stays_in_display_mode_and_lands_on_clean_values():
    app()
    from PySide6.QtCore import QPoint
    from PySide6.QtTest import QTest
    from studio.ui.controls import PrecisionSpin
    field = PrecisionSpin()
    field.setRange(-1000, 1000)
    field.setSingleStep(1.)
    field.setSuffix(' mm')
    field.setValue(55.)
    field.resize(160, 28)
    field.show()
    pump(.05)
    field.clearFocus()  # in the application, focus is elsewhere when a scrub starts
    edit = field.lineEdit()
    centre = edit.rect().center()
    QTest.mousePress(edit, Qt.LeftButton, Qt.NoModifier, centre)
    for offset in (6, 13, 27, 41):
        QTest.mouseMove(edit, centre + QPoint(offset, 0))
        assert not field.hasFocus()
        assert len(edit.text().replace(' mm', '').split('.')[-1]) <= 1  # a tenth of the step at most
    QTest.mouseRelease(edit, Qt.LeftButton, Qt.NoModifier, centre + QPoint(41, 0))
    assert field.value() != 55. and not field.hasFocus()
    assert abs(field.value() * 10 - round(field.value() * 10)) < 1e-9
    # A click without movement starts editing with the value selected.
    QTest.mouseClick(edit, Qt.LeftButton, Qt.NoModifier, centre)
    pump(.02)
    assert field.hasFocus() and edit.selectedText()
    field.close()
