"""Defects found in the tester-readiness pass: popped-out fields, unchanged Apply, signed focal
targets, encoded glTF names, Ctrl+Z during a transform and Optimizer teardown."""
import json
import os
import sys
import time

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from studio.app import Window
from studio.model import example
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
        # Once per process: restyling every live widget is slow.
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
    for session in window.documents.sessions:
        session.dirty = False
    window.close()
    settle(5, lambda: getattr(window, 'shutdown_complete', False))


def test_fields_in_a_popped_out_area_edit_the_document(w):
    from studio.ui.areas import tree
    manager = w.workspaces
    leaf = next(l for l in tree.leaves(manager.workspace().tree) if l.editor == 'properties')
    manager.pop_out(leaf.uid)
    settle(.5)
    assert manager.area_windows
    w.reveal_properties('element')
    settle(.3)
    assert w.element_tab.thickness.interaction_owner() is w


def test_noncoaxial_pupil_disables_f_number_with_an_explanation(w):
    from studio.model import Surface
    p = example()
    p.surfaces[-1].thickness = 10.
    p.surfaces.append(Surface(0., 0., 2., 'Air', 'stop'))
    p.surfaces[0].decenter[0] = 1.
    w.replace_document(p)
    field = w.lens_strip.f_number
    assert not field.isEnabled()
    assert field.specialValueText() == 'Unavailable'
    assert 'coaxial' in field.toolTip().lower()


def test_save_includes_unconfirmed_number_in_a_popped_out_area(w, tmp_path):
    from studio.ui.areas import tree
    from studio.model import Project

    leaf = next(l for l in tree.leaves(w.workspaces.workspace().tree) if l.editor == 'properties')
    w.workspaces.pop_out(leaf.uid)
    w.reveal_properties('element')
    settle(.3)
    field = w.element_tab.thickness
    field.window().activateWindow()
    field.setFocus()
    settle(.1)
    field.lineEdit().selectAll()
    QTest.keyClicks(field, '7.125')
    assert field.lineEdit().isModified()
    w.path = tmp_path / 'typed.lens'
    w.save()
    assert settle(5, lambda: not w.persistence.jobs.pending)
    assert Project.load(w.path).surfaces[0].thickness == 7.125


def test_replacing_a_clean_document_checks_unconfirmed_number(w, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    w.reveal_properties('element')
    settle(.2)
    field = w.element_tab.thickness
    field.setFocus()
    settle(.1)
    field.lineEdit().selectAll()
    QTest.keyClicks(field, '7.125')
    assert not w.dirty
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.Cancel)
    assert not w.confirm_unsaved()
    assert w.p.surfaces[0].thickness == 7.125 and w.dirty


def test_save_includes_unconfirmed_prescription_cell(w, tmp_path):
    from PySide6.QtWidgets import QLineEdit
    from studio.model import Project

    w.switch_workspace('Design')
    settle(.2)
    index = w.table.model().index(0, 2)
    w.table.setCurrentIndex(index)
    w.table.edit(index)
    settle(.1)
    field = w.table.findChild(QLineEdit)
    field.setFocus()
    field.selectAll()
    QTest.keyClicks(field, '7.125')
    w.path = tmp_path / 'typed-cell.lens'
    w.save()
    assert settle(5, lambda: not w.persistence.jobs.pending)
    assert Project.load(w.path).surfaces[0].thickness == 7.125


@pytest.mark.parametrize('action', ['undo', 'save', 'replace', 'discard'])
@pytest.mark.parametrize('phase', ['before_write', 'atomic_rename'])
def test_delayed_autosave_does_not_restore_saved_or_discarded_edits(w, tmp_path, monkeypatch, action, phase):
    from threading import Event
    from PySide6.QtWidgets import QMessageBox
    from studio.services import persistence
    from studio import storage

    original = persistence.save_document
    started, resume = Event(), Event()
    recovery = w.recovery.path

    def pause():
        started.set()
        if not resume.wait(5):
            raise TimeoutError('Test did not release autosave')

    def delayed(snapshot, path, cancel=None, **options):
        if path == recovery and phase == 'before_write':
            pause()
        return original(snapshot, path, cancel, **options)

    replace = storage.os.replace

    def delayed_replace(source, destination):
        if destination == recovery and phase == 'atomic_rename':
            # The writer already checked cancellation; the rename can still happen after Discard.
            pause()
        return replace(source, destination)

    monkeypatch.setattr(persistence, 'save_document', delayed)
    monkeypatch.setattr(storage.os, 'replace', delayed_replace)
    p = w.p.clone()
    p.surfaces[0].thickness = 7.125
    w.commit(p)
    w.documents.recover()
    try:
        assert started.wait(5)
        if action == 'undo':
            w.undo()
            assert not w.dirty
        elif action == 'save':
            w.path = tmp_path / 'saved.lens'
            w.save()
            assert settle(5, lambda: not w.dirty)
        elif action == 'replace':
            w.replace_document(example('Achromatic doublet'), dirty=False)
        else:
            monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.Discard)
            w.documents.close_tab(0)
    finally:
        resume.set()
    assert settle(5, lambda: not w.persistence.jobs.pending)
    assert not recovery.exists()


def test_discarding_recovered_document_removes_the_original_autosave(w, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    source = tmp_path / 'old.autosave'
    p = example()
    p.save(source)
    w.replace_document(p, dirty=True, recovered_from=source)
    monkeypatch.setattr(QMessageBox, 'question', lambda *args: QMessageBox.Discard)
    w.documents.close_tab(0)
    assert not source.exists()


def test_pending_number_stays_in_its_document_when_switching_from_a_popped_out_area(w):
    from studio.ui.areas import tree

    first = w.session
    second = w.documents.add(example('Achromatic doublet'))
    w.documents.activate(0)
    leaf = next(l for l in tree.leaves(w.workspaces.workspace().tree) if l.editor == 'properties')
    w.workspaces.pop_out(leaf.uid)
    w.reveal_properties('element')
    settle(.2)
    field = w.element_tab.thickness
    field.window().activateWindow()
    field.setFocus()
    settle(.1)
    field.lineEdit().selectAll()
    QTest.keyClicks(field, '7.125')
    other = second.project.to_dict()
    w.documents.activate(1)
    settle(.2)
    assert first.project.surfaces[0].thickness == 7.125 and first.dirty
    assert second.project.to_dict() == other and not second.dirty


@pytest.mark.parametrize('key', ['designer', 'notes'])
def test_save_includes_unconfirmed_design_details(w, tmp_path, key):
    from studio.model import Project

    w.reveal_properties('lens')
    w.design_details.widgets[key].show()
    field = w.design_details.widgets[key]
    field.setFocus()
    settle(.1)
    QTest.keyClicks(field, 'Pending author text')
    w.path = tmp_path / 'typed-provenance.lens'
    w.save()
    assert settle(5, lambda: not w.persistence.jobs.pending)
    assert Project.load(w.path).provenance[key] == 'Pending author text'


@pytest.mark.parametrize('switch_at', ['before_receipt', 'before_continuation'])
def test_save_continuation_never_replaces_another_document(w, tmp_path, switch_at):
    from studio.services.persistence import save_document

    first = w.session
    p = first.project.clone()
    p.surfaces[0].thickness = 7.125
    w.commit(p)
    snapshot = first.snapshot()
    receipt = save_document(snapshot, tmp_path / 'saved-first.lens')
    # This is the continuation installed when choosing Save in the New confirmation.
    w.save_callbacks[(first.identity, first.revision)] = w.new
    other = example('Achromatic doublet')
    before = other.to_dict()
    if switch_at == 'before_receipt':
        second = w.documents.add(other)
    w.persistence_done(snapshot.revision, 'save-' + first.identity, receipt)
    if switch_at == 'before_continuation':
        second = w.documents.add(other)
    settle(.2)
    assert second.project.to_dict() == before
    assert w.session is second and not second.dirty
    assert not first.dirty and first.path == receipt.path


def test_save_continuation_runs_for_the_document_that_was_saved(w, tmp_path):
    identity = w.session.identity
    w.edit_surface('radius', 61.125)
    w.path = tmp_path / 'before-new.lens'
    w.save(on_saved=w.new)
    assert settle(5, lambda: w.session.identity != identity)
    assert w.p.surfaces[0].radius == 50.0 and not w.dirty and w.path is None


def test_saving_an_older_revision_keeps_recovery_for_newer_edits(w, tmp_path):
    from studio.model import Project
    from studio.services.persistence import save_document

    w.edit_surface('radius', 61.125)
    snapshot = w.session.snapshot()
    w.edit_surface('radius', 71.25)
    w.documents.recover()
    assert settle(5, lambda: not w.persistence.jobs.pending)
    recovery = w.recovery.path
    receipt = save_document(snapshot, tmp_path / 'older.lens')
    w.persistence_done(snapshot.revision, 'save-' + snapshot.session_id, receipt)
    assert w.dirty
    assert Project.load(recovery).surfaces[0].radius == 71.25


def test_unchanged_physical_source_apply_changes_nothing():
    _app = QApplication.instance() or QApplication([])
    from studio.ui.physical_authoring import SourceEditor
    p = example('Double Gauss study')
    assert SourceEditor(p).data() == {}
    p.physics['source_stokes'] = [1e13, 0., 0., 0.]
    editor = SourceEditor(p)
    assert editor.data() == {}
    assert editor.data(changed_only=False)['source_stokes'][0] == 1e13


def test_a_negative_focal_target_is_kept(w):
    from studio.ui.workbenches import StudyWorkbench
    p = w.p.clone()
    p.optimization['focal_target'] = -50.
    w.commit(p)
    bench = StudyWorkbench(w, False)
    assert bench.target.value() == -50.
    bench.jobs.begin_close()


def test_percent_encoded_gltf_buffers_load(tmp_path):
    from studio.scene import load_scene
    positions = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0]], np.float32).tobytes()
    (tmp_path / 'buffer 0.bin').write_bytes(positions)
    gltf = {'asset': {'version': '2.0'}, 'buffers': [{'uri': 'buffer%200.bin', 'byteLength': len(positions)}],
            'bufferViews': [{'buffer': 0, 'byteLength': len(positions)}],
            'accessors': [{'bufferView': 0, 'componentType': 5126, 'count': 3, 'type': 'VEC3', 'min': [0, 0, 0], 'max': [1, 1, 0]}],
            'meshes': [{'primitives': [{'attributes': {'POSITION': 0}}]}], 'nodes': [{'mesh': 0}], 'scenes': [{'nodes': [0]}], 'scene': 0}
    path = tmp_path / 'encoded.gltf'
    path.write_text(json.dumps(gltf))
    assert load_scene(str(path)) is not None


def test_ctrl_z_cancels_a_transform_without_history(w):
    w.lens_view.choose(0)
    w.lens_view.setFocus()
    settle(.2)
    assert not w.undo_stack
    before = w.p.to_dict()
    QTest.keyClick(w.lens_view, Qt.Key_G)
    QTest.keyClicks(w.lens_view, '2')
    settle(.2)
    assert w.lens_view.gesture is not None
    QTest.keyClick(w.lens_view, Qt.Key_Z, Qt.ControlModifier)
    settle(.2)
    assert w.lens_view.gesture is None and not w.interacting
    assert w.p.to_dict() == before


def test_optimizer_teardown_builds_no_page(w, monkeypatch):
    from studio.ui.optimize_window import OptimizeWindow
    errors = []
    monkeypatch.setattr(sys, 'excepthook', lambda *info: errors.append(info))
    window = OptimizeWindow(w)
    window.page('Local least squares')
    window.setEnabled(False)
    window.tabs.clear()
    settle(.2)
    assert errors == []


def test_a_key_metric_finds_an_analysis_area_elsewhere(w):
    w.switch_workspace('Layout')
    settle(.3)
    target = w.reveal_analysis('distortion')
    settle(.3)
    assert target is not None and target.bundle.kind == 'distortion'


def test_csv_headings_match_the_values(tmp_path):
    import csv
    from studio import exchange
    p = example('Zoom study')
    path = tmp_path / 'zoom.csv'
    exchange.write_csv(p, path)
    rows = list(csv.reader(path.open(encoding='utf8')))
    assert all(len(row) == len(rows[0]) for row in rows)
    assert rows[1][rows[0].index('Group')] == 'Front'


def test_reopening_a_native_project_keeps_its_source(tmp_path):
    from studio.importing import import_project
    p = example('Double Gauss study')
    p.provenance['source'] = 'Original study template'
    path = tmp_path / 'study.lens'
    path.write_text(json.dumps(p.to_dict()), encoding='utf8')
    assert import_project(path).project.provenance['source'] == 'Original study template'


def test_design_exports_record_the_document_revision(w, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog
    import studio.services.exports as exports
    p = w.p.clone()
    p.surfaces[0].radius *= 1.01
    w.commit(p)
    seen = []
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', staticmethod(lambda *a, **k: (str(tmp_path / 'design.svg'), '')))
    monkeypatch.setattr(exports, 'design', lambda snapshot, path, approximation, cancel: seen.append(snapshot.revision))
    monkeypatch.setattr(w.jobs, 'submit', lambda revision, kind, fn, **k: fn(None))
    import studio.window_files as window_files
    # No compatibility questions: the export goes straight to the job.
    monkeypatch.setattr(window_files.exchange, 'conversion_report', lambda p, format: {'warnings': [], 'errors': []})
    w.export()
    assert seen == [w.revision] and w.revision > 0


def test_the_quick_start_jitter_goal_runs_with_default_conditions(w):
    from studio.ui.jitter import JitterWorkbench
    from studio.jitter_contract import JitterRequest
    w.dirty = False
    w.examples.setCurrentText('Double Gauss study')
    w.new_from_example()
    settle(1)
    bench = JitterWorkbench(w)
    bench.goal_picker.setCurrentIndex(bench.goal_picker.findData('artist:sharper_corners'))
    bench.add_goal()
    w.lens_view.choose(0)
    w.lens_view.choose(1, extend=True)
    bench.add_selection()
    JitterRequest.create(w.session.snapshot().project(), bench.settings())
    bench.jobs.begin_close()


def test_element_properties_follow_a_drag(w):
    w.lens_view.choose(0)
    w.reveal_properties('element')
    settle(.2)
    w.begin_interaction()
    from studio.construction import move_selection
    draft = move_selection(w.p, [0, 1], 1.5)
    w.update_draft(draft)
    w.sync_selection(draft)
    assert w.element_tab.position.value() == pytest.approx(draft.positions()[0])
    w.cancel_interaction()


def test_cancelled_element_drag_keeps_both_surfaces(w):
    from PySide6.QtCore import QPointF, QEvent
    from PySide6.QtGui import QMouseEvent
    view = w.lens_view
    view.choose(0)
    start = QPointF(view.rect().center())
    view.body_pending = (start, w.p.clone(), [0], False)
    end = start + QPointF(40, 0)
    move = QMouseEvent(QEvent.MouseMove, end, QPointF(view.mapToGlobal(end.toPoint())), Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
    QApplication.sendEvent(view, move)
    assert view.gesture is not None
    view.cancel_gesture()
    assert view.selection == [0, 1]


def test_escape_in_library_glass_keeps_the_page(w):
    w.open_library()
    settle(.5)
    glass = w.library_window.glass_page(True)
    glass.filter.setFocus()
    QTest.keyClick(glass.filter, Qt.Key_Escape)
    settle(.3)
    assert not glass.isHidden()


def test_minimised_window_pauses_rendering(w):
    w.showMinimized()
    settle(.3)
    w.render_paused_hidden = False
    w.render_next()
    assert w.render_paused_hidden
    w.showNormal()
    settle(.3)


def test_saving_a_recovered_document_removes_its_autosave(w, tmp_path):
    old = tmp_path / 'old-autosave.lens'
    old.write_text('{}', encoding='utf8')
    w.session.restored_autosave = old
    from types import SimpleNamespace
    target = tmp_path / 'saved.lens'
    w.documents.mark_saved(SimpleNamespace(snapshot=w.session.snapshot(), path=target))
    assert not old.exists()


def test_escape_cancels_shortcut_recording(w):
    from studio.ui.editor_tools import KeymapEditor
    editor = KeymapEditor(w.lens_view, w)
    editor.show()
    field = next(iter(editor.fields.values()))
    before = field.keySequence().toString()
    field.setFocus()
    settle(.1)
    QTest.keyClick(field, Qt.Key_Escape)
    assert field.keySequence().toString() == before
    editor.close()


def test_example_exposure_keeps_redo_history(w):
    w.dirty = False
    w.examples.setCurrentText('Double Gauss study')
    w.new_from_example()
    w.expose_new_example = w.session.identity
    p = w.p.clone()
    p.surfaces[0].radius *= 1.01
    w.commit(p)
    w.undo()
    assert w.session.redo_stack
    w.expose_example()
    assert w.session.redo_stack


def test_replaced_document_carries_its_recovery_source(w, tmp_path):
    source = tmp_path / 'autosave.lens'
    w.replace_document(w.p.clone(), dirty=True, recovered_from=source)
    assert w.session.restored_autosave == source
    w.replace_document(w.p.clone(), dirty=True)
    assert w.session.restored_autosave is None


def test_properties_rail_follows_interface_scale(w):
    from studio.ui.theme import set_scale, apply_style
    app = QApplication.instance()
    try:
        set_scale(160)
        apply_style(app)
        settle(.3)
        button = next(iter(w.properties.buttons.values()))
        assert w.properties.rail.width() >= button.width()
        assert w.properties.rail.viewport().width() >= button.width()
    finally:
        set_scale(100)
        apply_style(app)
        settle(.3)


def test_area_header_fit_is_stable(w):
    areas = list(w.workspaces.all_areas().values())
    area = areas[0]
    for width in (260, 320, 420):
        area.resize(width, area.height())
        settle(.05)
        area.fit_header()
        first = (area.fit_level, area.editor_button.toolButtonStyle(), len(area.shelved))
        area.fit_header()
        area.fit_header()
        assert (area.fit_level, area.editor_button.toolButtonStyle(), len(area.shelved)) == first
