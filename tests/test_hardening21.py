"""Whole-program regressions for worker failure and object ownership."""
import threading
import gc
import os
import sys
import time
import weakref

import numpy as np
import pytest
from studio import optics


def test_aiming_worker_timeout_is_reported_without_waiting_for_cancellation():
    cancel = threading.Event()
    worker_raised = threading.Event()
    finished = threading.Event()
    errors = []

    def failed(tile):
        worker_raised.set()
        raise TimeoutError('Aiming device timed out')

    def run():
        try:
            optics._aim_tiles(failed, 32, cancel)
        except Exception as error:
            errors.append(error)
        finally:
            finished.set()

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    try:
        assert worker_raised.wait(2)
        assert finished.wait(1), 'A completed worker error must not be mistaken for a polling timeout'
        assert len(errors) == 1 and type(errors[0]) is TimeoutError
        assert str(errors[0]) == 'Aiming device timed out'
    finally:
        cancel.set()
        thread.join(2)


def test_slow_aiming_worker_can_complete_after_polling_timeouts():
    release = threading.Event()
    entered = threading.Event()
    result = []

    def slow(tile):
        entered.set()
        assert release.wait(2)
        return np.full((tile.stop - tile.start, 9), tile.start)

    thread = threading.Thread(target=lambda: result.append(optics._aim_tiles(slow, 32, None)))
    thread.start()
    try:
        assert entered.wait(2)
        thread.join(.05)
        assert thread.is_alive()
        release.set()
        thread.join(2)
        assert not thread.is_alive()
        assert result[0].shape == (32, 9)
        np.testing.assert_array_equal(result[0][:16], 0)
        np.testing.assert_array_equal(result[0][16:], 16)
    finally:
        release.set()
        thread.join(2)


def test_closed_windows_release_their_python_graph_and_hidden_widgets(monkeypatch):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QApplication, QWidget
    from studio.app import Window
    from studio.ui.theme import apply_theme

    monkeypatch.setenv('LENSSTUDIO_BACKEND', 'cpu')
    monkeypatch.setattr(sys, 'argv', [*sys.argv, '--smoke'])
    app = QApplication.instance() or QApplication([])
    if not app.property('lens_test_theme'):
        apply_theme(app)
        app.setProperty('lens_test_theme', True)

    def pump():
        app.processEvents()
        app.sendPostedEvents(None, QEvent.DeferredDelete)

    refs = []
    for _ in range(3):
        window = Window()
        window.auto_timer.stop()
        window.render_timer.stop()
        window.show()
        pump()
        refs.extend(weakref.ref(value) for value in
                    (window, window.documents, window.jobs, window.preview_service,
                     window.workspaces, *window.findChildren(QWidget)))
        window.dirty = False
        window.close()
        deadline = time.monotonic() + 5
        while not getattr(window, 'shutdown_complete', False) and time.monotonic() < deadline:
            pump()
            time.sleep(.002)
        assert window.shutdown_complete
        window.deleteLater()
        pump()
        del window
    # Startup callbacks are allowed to finish; their lifetime is separately
    # bounded by the QObject that owns them.
    deadline = time.monotonic() + 3
    while any(ref() is not None for ref in refs) and time.monotonic() < deadline:
        pump()
        gc.collect()
        time.sleep(.005)
    assert all(ref() is None for ref in refs), 'Closed windows must release hidden editors, workers and caches'


@pytest.mark.parametrize('accepted', [False, True])
@pytest.mark.parametrize('kind', ['render', 'scene', 'goal', 'inline'])
def test_modal_settings_release_dialogs_after_reading_the_result(accepted, kind):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtCore import QEvent, QTimer
    from PySide6.QtWidgets import QApplication, QDialog, QWidget, QSpinBox
    from studio.model import example
    from studio.ui.render_settings import edit_render_settings
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    refs = []

    def finish():
        dialog = app.activeModalWidget()
        refs.append(weakref.ref(dialog))
        if kind == 'render':
            dialog.scale.setValue(35)
        dialog.accept() if accepted else dialog.reject()
        if dialog.isVisible():
            dialog.reject()

    try:
        for _ in range(8):
            p = example()
            QTimer.singleShot(0, finish)
            if kind == 'render':
                result = edit_render_settings(parent, p)
            elif kind == 'scene':
                from studio.ui.scene_settings import scene_options
                result = scene_options(parent)
            elif kind == 'goal':
                from studio.ui.goal_conditions import edit_goal
                result = edit_goal(parent, {'type': 'focal_length', 'target': 50., 'weight': 1., 'tolerance': 1.})
            else:
                from studio.ui.inline_editors import finish as finish_editor
                dialog = QDialog(parent)
                control = QSpinBox(dialog)
                control.setValue(43)
                result = finish_editor(parent, dialog, control.value)
                del dialog, control
            if accepted:
                if kind == 'render':
                    assert result.preview['preview_scale'] == 35
                    assert p.preview.get('preview_scale') != 35
                elif kind == 'scene':
                    assert result['source_unit'] == 'm' and result['center']
                elif kind == 'goal':
                    assert result['type'] == 'focal_length' and result['target'] == 50.
                else:
                    assert result == 43
            else:
                assert result is None
            app.processEvents()
            app.sendPostedEvents(None, QEvent.DeferredDelete)
            gc.collect()
        assert not parent.findChildren(QDialog)
        assert all(ref() is None for ref in refs)
    finally:
        parent.deleteLater()
        app.sendPostedEvents(None, QEvent.DeferredDelete)


def test_modal_cleanup_tolerates_parent_retirement_during_exec():
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QDialog, QWidget
    import shiboken6
    from studio.ui.inline_editors import finish
    app = QApplication.instance() or QApplication([])
    parent = QWidget()
    dialog = QDialog(parent)
    dialog.setWindowTitle('Physical models')
    QTimer.singleShot(0, parent.deleteLater)
    assert finish(parent, dialog, lambda: 'accepted') is None
    assert not shiboken6.isValid(parent) and not shiboken6.isValid(dialog)
    app.processEvents()


def test_recovery_prompt_parent_retirement_cancels_without_touching_the_autosave(tmp_path):
    from types import SimpleNamespace
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QWidget
    import shiboken6
    from studio.model import example
    from studio.window_files import FileCommands
    app = QApplication.instance() or QApplication([])
    autosave = tmp_path / 'recovered.lens'
    example().save(autosave)
    applied = []

    class Parent(QWidget, FileCommands):
        def guard(self, function):
            applied.append(function)

    parent = Parent()
    parent.recovery = SimpleNamespace(candidates=lambda: [autosave])
    QTimer.singleShot(0, parent.deleteLater)
    parent.offer_recovery()
    assert not shiboken6.isValid(parent)
    assert autosave.is_file() and not applied
    app.processEvents()


def test_sensor_origin_grids_cannot_retain_many_full_frames():
    from studio.pupil_sampling import _sensor_origins
    _sensor_origins.cache_clear()
    refs = []
    try:
        for index in range(10):
            origins = _sensor_origins(36., 24., 49. + index, 1024, 683)
            refs.append(weakref.ref(origins))
            del origins
        gc.collect()
        retained = sum(ref().nbytes for ref in refs if ref() is not None)
        assert retained <= 64 * 1024**2, 'A global pixel-grid cache must have a practical byte bound'
    finally:
        _sensor_origins.cache_clear()


def test_oversize_sensor_origin_grid_remains_usable_without_cache_retention(monkeypatch):
    import studio.pupil_sampling as sampling
    sampling._sensor_origins.cache_clear()
    monkeypatch.setattr(sampling, '_SENSOR_GRID_ENTRY_BYTES', 4096)
    origins = sampling._sensor_origins(36., 24., 49., 32, 24)
    assert origins.shape == (32 * 24, 3) and not origins.flags.writeable
    ref = weakref.ref(origins)
    del origins
    gc.collect()
    assert ref() is None
    assert sampling._sensor_origins.cache_info().currsize == 0


def test_cone_geometry_cache_cannot_pin_many_full_frame_origins():
    import studio.pupil_sampling as sampling
    sampling._sensor_origins.cache_clear()
    sampling._geometry.clear()
    domain = sampling.ConeDomain(np.array([0., 0., 0.]), 2.)
    try:
        for index in range(10):
            origins = sampling._sensor_origins(36., 24., 49. + index, 320, 200)
            domain.geometry(origins)
        amount = sum(origins.nbytes + sum(array.nbytes for array in data)
                     for origins, data in sampling._geometry.values())
        assert amount <= 64 * 1024**2, 'Cone frames must count the origin buffers they retain'
    finally:
        sampling._sensor_origins.cache_clear()
        sampling._geometry.clear()


def test_uncached_oversize_cone_frames_are_identical_and_release_origins(monkeypatch):
    import studio.pupil_sampling as sampling
    sampling._geometry.clear()
    sampling._sensor_origins.cache_clear()
    domain = sampling.ConeDomain(np.array([0., 0., 0.]), 2.)
    origins = sampling._sensor_origins(36., 24., 49., 32, 24)
    u, v = sampling.random_coordinates(len(origins), 7)
    cached = domain.sample(origins, u, v)
    sampling._geometry.clear()
    monkeypatch.setattr(sampling, '_GEOMETRY_BYTES', 4096)
    uncached = domain.sample(origins, u, v)
    for a, b in zip(cached, uncached):
        np.testing.assert_array_equal(a, b)
    assert not sampling._geometry
    ref = weakref.ref(origins)
    del origins
    sampling._sensor_origins.cache_clear()
    gc.collect()
    assert ref() is None


def test_superseded_recovery_write_keeps_the_previous_autosave(tmp_path, monkeypatch):
    import json
    import studio.services.persistence as persistence
    from studio.model import example

    path = tmp_path / 'autosave.lens'
    document = json.dumps(example().to_dict())
    path.write_text(document, encoding='utf-8')
    cancel = threading.Event()
    publish = persistence.atomic_json

    def superseded(target, data, cancel=None, **options):
        cancel.set()  # a newer autosave cancels this write before its rename
        return publish(target, data, cancel=cancel, **options)

    monkeypatch.setattr(persistence, 'atomic_json', superseded)
    snapshot = type('Snapshot', (), {'document': document})()
    with pytest.raises(InterruptedError):
        persistence.save_document(snapshot, path, cancel, recovery=True)
    assert path.read_text(encoding='utf-8') == document
