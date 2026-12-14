"""Unrelated preview edits preserve optical editors and keep the visible state current."""
import math
import os
import sys

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLineEdit


@pytest.fixture
def desktop(monkeypatch):
    monkeypatch.setenv('LENSSTUDIO_BACKEND', 'cpu')
    monkeypatch.setenv('LENSSTUDIO_GRAPHICS', 'cpu')
    monkeypatch.setattr(sys, 'argv', [sys.argv[0], '--smoke'])
    from studio.app import Window
    from studio.model import example
    app = QApplication.instance() or QApplication([])
    window = Window()
    window.render_timer.stop()
    window.auto_timer.stop()
    project = example('Double Gauss study')
    project.preview.update(scene='Flare bench', mode='Fast preview', flare_refinement=0)
    window.replace_document(project)
    window.analysis_timer.stop()
    yield window
    window.dirty = False
    window.close()
    app.processEvents()


def test_light_edit_preserves_pending_prescription_text_and_its_later_commit(desktop):
    w = desktop
    table = w.table
    index = table.model().index(0, 1)
    original_radius = w.p.surfaces[0].radius
    table.openPersistentEditor(index)
    editor = table.viewport().findChild(QLineEdit)
    assert editor is not None
    editor.setText('51.23456789')

    project = w.p.clone()
    project.preview['light_x'] = .2
    w.commit(project)

    assert editor.text() == '51.23456789'
    assert w.p.surfaces[0].radius == original_radius
    table.commitData(editor)
    assert w.p.surfaces[0].radius == pytest.approx(51.23456789)
    assert w.p.preview['light_x'] == .2
    w.undo()
    assert w.p.surfaces[0].radius == original_radius
    assert w.p.preview['light_x'] == .2


def test_light_undo_redo_updates_fields_layout_and_document_history(desktop):
    w = desktop
    original = w.p.preview['light_x']
    optics = w.session.optical_fingerprint
    project = w.p.clone()
    project.preview['light_x'] = .25
    w.commit(project)
    assert w.session.optical_fingerprint == optics
    assert w.flare_panel.angles['x'].value() == pytest.approx(math.degrees(math.atan(.25)))
    assert w.lens_view.p is w.p
    assert w.table.model().project is w.p
    assert w.commands['undo'].isEnabled() and w.dirty
    w.undo()
    assert w.p.preview['light_x'] == original
    assert w.flare_panel.angles['x'].value() == pytest.approx(math.degrees(math.atan(original)))
    assert w.lens_view.p is w.p and w.table.model().project is w.p
    w.redo()
    assert w.p.preview['light_x'] == .25
    assert w.flare_panel.angles['x'].value() == pytest.approx(math.degrees(math.atan(.25)))
    assert w.session.optical_fingerprint == optics


def test_optical_edit_after_light_edit_refreshes_prescription_and_selection(desktop):
    w = desktop
    project = w.p.clone()
    project.preview['light_x'] = .3
    w.commit(project)
    project = w.p.clone()
    project.surfaces[0].radius = 48.75
    w.commit(project)
    assert float(w.table.model().index(0, 1).data(Qt.EditRole)) == 48.75
    assert w.radius.value() == 48.75
    assert w.lens_view.p is w.p
    assert w.flare_panel.angles['x'].value() == pytest.approx(math.degrees(math.atan(.3)))
    w.undo()
    assert w.radius.value() != 48.75
    assert w.p.preview['light_x'] == .3


def test_metadata_edit_and_undo_update_titles_and_provenance(desktop):
    w = desktop
    original_name = w.p.name
    project = w.p.clone()
    project.name = 'Bench comparison'
    project.provenance['designer'] = 'Optics team'
    w.commit(project)
    assert 'Bench comparison' in w.windowTitle()
    assert 'Bench comparison' in w.properties.title.text()
    assert 'Bench comparison' in w.lens_strip.document.text()
    assert w.design_details.widgets['designer'].text() == 'Optics team'
    w.undo()
    assert original_name in w.windowTitle()
    assert original_name in w.properties.title.text()
    assert original_name in w.lens_strip.document.text()
    assert w.design_details.widgets['designer'].text() == ''
