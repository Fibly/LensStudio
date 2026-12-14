"""Regressions for the 2026-10-15 tester fixes: automatic analysis, flare stop, prescription paste."""
import os
import sys
import time

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication


def pump(seconds=0.0, until=None):
    app = QApplication.instance()
    deadline = time.monotonic() + seconds
    while True:
        app.processEvents()
        if until is not None and until():
            return True
        if time.monotonic() >= deadline:
            return until is None
        time.sleep(.005)


@pytest.fixture
def desktop(monkeypatch):
    monkeypatch.setenv('LENSSTUDIO_BACKEND', 'cpu')
    QApplication.instance() or QApplication([])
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


def test_an_optical_edit_recalculates_ray_analysis(desktop):
    w = desktop
    pump(10, lambda: w.analysis_result is not None)
    q = w.p.clone(); q.surfaces[0].radius *= 1.02; w.commit(q)
    assert w.analysis_result is None and w.analysis_timer.isActive()
    assert w.analysis_hub.state('analysis')[0] == 'updating'
    assert pump(20, lambda: w.analysis_result is not None and w.analysis_hub.state('analysis')[0] == '')


def test_ray_analysis_uses_the_analysis_pupil_grid(desktop, monkeypatch):
    w = desktop
    import json, threading
    import studio.services.calculations as calculations
    works, seen = [], []
    monkeypatch.setattr(w.jobs, 'submit', lambda revision, kind, work: works.append((kind, work)))
    monkeypatch.setattr(calculations, 'calculate', lambda request, cancel: seen.append(request.settings) or (_ for _ in ()).throw(InterruptedError()))
    w.p.analysis['pupil_grid'] = 9
    w.analyze()
    assert [kind for kind, _ in works] == ['analysis'] and w.analysis_hub.state('analysis')[0] == 'updating'
    with pytest.raises(InterruptedError):
        works[0][1](threading.Event())
    assert seen == [{'grid': 9}]


def test_cancel_stops_a_pending_automatic_refresh(desktop):
    w = desktop
    q = w.p.clone(); q.surfaces[0].radius *= 1.01; w.commit(q)
    assert w.analysis_timer.isActive()
    w.cancel_calculations()
    assert not w.analysis_timer.isActive()


def test_automatic_wave_refresh_uses_the_current_image_sampling(desktop, monkeypatch):
    w = desktop
    calls = []
    monkeypatch.setattr(w, 'run_wave', lambda settings: calls.append(settings))
    monkeypatch.setattr(w, 'analyze_when_idle', lambda attempt=0: None)
    w.wave_settings = {'field': w.p.fields[0], 'wavelength': w.p.wavelengths[0], 'grid': 31, 'pixels': 65}
    w.p.analysis['wave_pixels'] = 129
    w.refresh_analysis()
    assert calls[-1]['pixels'] == 129


def test_stop_withdraws_a_queued_flare_start(desktop):
    w = desktop
    request = getattr(w, 'flare_request', 0); generation = getattr(w, 'flare_generation', 0)
    w.stop_flare()
    assert w.flare_request == request + 1 and w.flare_generation == generation + 1
    assert not w.flare_panel.stop.isEnabled()


def test_whole_rows_keep_their_columns_between_designs(desktop):
    from studio.model import Surface
    w = desktop
    p = w.p.clone(); p.surfaces[0].kind = 'cylinder'; p.surfaces[0].angle = 45.; w.commit(p)
    table = w.table
    pump(.1)
    assert not table.isColumnHidden(10)
    table.selectRow(0)
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeyEvent, QKeySequence
    from PySide6.QtCore import QEvent
    table.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_C, Qt.ControlModifier))
    copied = QApplication.clipboard().text()
    q = w.p.clone(); q.surfaces[0].kind = 'sphere'; q.surfaces[0].angle = 0.; w.commit(q)
    pump(.1)
    assert table.isColumnHidden(10)
    table.setCurrentIndex(table.model().index(1, 0))
    assert table.paste_text(copied)
    pasted = w.p.surfaces[1]
    assert pasted.kind == 'cylinder' and pasted.angle == 45. and pasted.coefficients[0] == 0.


def test_partial_rows_fill_columns_hidden_only_because_unused(desktop):
    w = desktop
    table = w.table
    assert table.isColumnHidden(6)  # A4 is hidden in a sphere-only design
    table.setCurrentIndex(table.model().index(0, 0))
    row = '\t'.join(['asphere', '40', '5', '6', w.p.surfaces[0].material, '-1', '0.001', '0', '0', '0'])
    assert table.paste_text(row)
    surface = w.p.surfaces[0]
    assert surface.kind == 'asphere' and surface.conic == -1 and surface.coefficients[0] == 0.001


def test_whole_rows_survive_rearranged_columns(desktop):
    from PySide6.QtCore import Qt, QEvent
    from PySide6.QtGui import QKeyEvent
    w = desktop
    p = w.p.clone(); p.surfaces[0].kind = 'cylinder'; p.surfaces[0].angle = 45.; w.commit(p)
    table = w.table; header = table.horizontalHeader()
    table.selectRow(0)
    table.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_C, Qt.ControlModifier))
    copied = QApplication.clipboard().text()
    header.moveSection(header.visualIndex(6), header.visualIndex(10))
    try:
        table.setCurrentIndex(table.model().index(1, 0))
        assert table.paste_text(copied)
        assert w.p.surfaces[1].kind == 'cylinder' and w.p.surfaces[1].angle == 45. and w.p.surfaces[1].coefficients[0] == 0.
    finally:
        header.moveSection(header.visualIndex(6), 6)


def test_adjacent_visible_cells_paste_along_visible_columns(desktop):
    """In a cylinder-only design A4 to A10 are hidden, so Conic and Axis are adjacent."""
    from PySide6.QtCore import Qt, QEvent, QItemSelectionModel
    from PySide6.QtGui import QKeyEvent
    w = desktop
    p = w.p.clone()
    for s in p.surfaces:
        s.kind = 'cylinder'; s.angle = 30.
    p.surfaces[0].conic = -.5; w.commit(p)
    table = w.table; model = table.model()
    assert table.isColumnHidden(6) and not table.isColumnHidden(10)
    table.selectionModel().clearSelection()
    for column in (5, 10):
        table.selectionModel().select(model.index(0, column), QItemSelectionModel.Select)
    table.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_C, Qt.ControlModifier))
    table.selectionModel().clearSelection()
    q = w.p.clone(); q.surfaces[1].angle = 0.; w.commit(q)
    table.setCurrentIndex(model.index(1, 5))
    table.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_V, Qt.ControlModifier))
    second = w.p.surfaces[1]
    assert second.conic == -.5 and second.angle == 30. and second.coefficients[0] == 0.


def copy_cells(w, cells):
    from PySide6.QtCore import Qt, QEvent, QItemSelectionModel
    from PySide6.QtGui import QKeyEvent
    table = w.table; model = table.model()
    table.selectionModel().clearSelection()
    for row, column in cells:
        table.selectionModel().select(model.index(row, column), QItemSelectionModel.Select)
    table.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_C, Qt.ControlModifier))
    table.selectionModel().clearSelection()


def paste_at(w, row, column):
    from PySide6.QtCore import Qt, QEvent
    from PySide6.QtGui import QKeyEvent
    w.table.setCurrentIndex(w.table.model().index(row, column))
    w.table.keyPressEvent(QKeyEvent(QEvent.KeyPress, Qt.Key_V, Qt.ControlModifier))


def test_identical_text_from_elsewhere_pastes_by_position(desktop):
    w = desktop
    copy_cells(w, [(0, 1), (0, 3)])  # radius and clear radius
    # Another widget or application writes the same text: a new clipboard payload.
    QApplication.clipboard().setText(QApplication.clipboard().text())
    radius, aperture = w.p.surfaces[0].radius, w.p.surfaces[0].aperture
    paste_at(w, 1, 1)
    assert w.p.surfaces[1].radius == radius and w.p.surfaces[1].thickness == aperture


def path_metrics(paths):
    return [{'path': list(p), 'energy': 1e-4, 'valid_rays': 10, 'centroid_mm': [0., 0.], 'bounds_mm': [-1., 1., -1., 1.]} for p in paths]


def test_a_new_set_of_paths_reaches_the_table_at_once(desktop):
    w = desktop
    w.queue_path_table(path_metrics([(1, 0), (2, 0)]))
    w.queue_path_table(path_metrics([(1, 0)]))
    assert w.flare_panel.table.model().paths == ((1, 0),)


def test_queued_path_updates_stay_with_their_document(desktop):
    w = desktop
    w.queue_path_table(path_metrics([(1, 0)]))
    w.queue_path_table(path_metrics([(1, 0)]))  # same paths: coalesced behind the timer
    assert w.path_table_timer.isActive()
    w.new_tab(); pump(.1)
    w.flare_panel.table.set_metrics([])
    pump(.4)
    assert w.flare_panel.table.model().paths == ()


def test_starting_a_flare_calculation_enables_stop(desktop):
    w = desktop
    w.stop_flare()
    assert not w.flare_panel.stop.isEnabled()
    w.compute_flare()
    assert w.flare_panel.stop.isEnabled()
