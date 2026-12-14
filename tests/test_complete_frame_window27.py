"""A finished frame must stop the preview loop and retain its actual qualification."""
import os
import sys
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication


@pytest.fixture
def window(tmp_path, monkeypatch):
    from studio.app import Window
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path/'local'))
    monkeypatch.setenv('LENSSTUDIO_SETTINGS_DIR', str(tmp_path/'settings'))
    monkeypatch.setenv('LENSSTUDIO_BACKEND', 'cpu')
    monkeypatch.setattr(sys, 'argv', [*sys.argv, '--smoke'])
    app = QApplication.instance() or QApplication([])
    w = Window()
    w.analyze = lambda: None
    w.render_timer.stop()
    w.auto_timer.stop()
    w.jobs.cancel()
    w.jobs.pool.waitForDone(2000)
    w.jobs.preview_pool.waitForDone(2000)
    app.processEvents()
    yield w, app
    w.close()
    deadline = time.monotonic()+5
    while not getattr(w, 'shutdown_complete', False):
        app.processEvents()
        if time.monotonic() > deadline:
            raise AssertionError('Owned test window did not close')


def result(quality='regular', resolved=True):
    return {'complete': True, 'completion': 'complete', 'quality': quality,
            'estimator': 'adaptive_area_beam', 'numerical_qualified': resolved,
            'qualified': False, 'estimate': True, 'rays': 1234, 'elapsed_ms': 12.,
            'backend': 'cpu', 'unresolved': {} if resolved else {'boundary': 1}}


@pytest.mark.parametrize('scene', ['Bokeh lights', 'Focus chart', 'Depth study'])
def test_final_frame_stops_without_repeating_it_as_1026_samples(window, monkeypatch, scene):
    w, app = window
    w.p.preview.update(scene=scene, mode='Physical reference')
    w.render_generation += 1
    generation = w.render_generation
    submitted = []
    monkeypatch.setattr(w.jobs, 'submit', lambda *args, **kwargs: submitted.append(args))
    image = np.full((16, 24, 3), .25, np.float32)
    report = result()
    w.job_done(w.revision, 'render', (generation, (image, report), None, None))
    assert w.last_image is image and w.current_preview_report is report
    assert report['qualified'] is False and report['estimate'] is True
    assert 'sample_count' not in report and w.sample == 1
    assert w.frame_complete_generation == generation
    assert 'Final' in w.preview_status.text() and 'samples' not in w.preview_status.text()
    w.show()
    w.render_next()
    assert submitted == []
    assert w.save_image_button.isEnabled()
    w.activity.update_state()
    assert w.activity.status.text() == 'Ready'
    assert w.image_progress.isHidden()


@pytest.mark.parametrize('scene', ['Bokeh lights', 'Focus chart', 'Depth study'])
def test_stale_and_unresolved_frames_do_not_become_exportable(window, scene):
    w, app = window
    w.p.preview.update(scene=scene, mode='Fast preview')
    w.render_generation += 1
    generation = w.render_generation
    image = np.full((16, 24, 3), .25, np.float32)
    w.job_done(w.revision, 'render', (generation-1, (image, result('fast')), None, None))
    assert w.last_image is None
    w.job_done(w.revision, 'render', (generation, (image, result('fast', False)), None, None))
    assert w.last_image is image
    assert not w.save_image_button.isEnabled()
    assert 'unresolved' in w.preview_status.text()


def test_flare_complete_frame_preserves_the_frame_and_does_not_start_another_pass(window, monkeypatch):
    w, app = window
    w.p.preview.update(scene='Flare bench', mode='Physical reference', flare_passes=4096)
    w.flare_generation = getattr(w, 'flare_generation', 0)+1
    generation = w.flare_generation
    submitted = []
    monkeypatch.setattr(w.jobs, 'submit', lambda *args, **kwargs: submitted.append(args))
    image = np.full((16, 24, 3), .5, np.float32)
    report = result()
    w.job_done(w.revision, 'flare_physical', (generation, (image, [], None, None, report)))
    assert w.last_image is image and w.flare_complete_generation == generation
    assert w.current_preview_report['qualified'] is False
    assert submitted == []
    assert 'pass' not in w.flare_panel.progress_label.text().lower()
    assert not w.flare_panel.stop.isEnabled()


@pytest.mark.parametrize('display_only', [True, False])
def test_inflight_flare_survives_a_display_edit_but_not_changed_transport(window, monkeypatch, display_only):
    w, app = window
    p = w.p.clone()
    p.preview.update(scene='Flare bench', mode='Physical reference')
    w.p = p
    snapshot = w.session.snapshot(calculation_only=True)
    w.flare_generation = getattr(w, 'flare_generation', 0)+1
    generation = w.flare_generation
    changed = w.p.clone()
    changed.preview['exposure' if display_only else 'light_x'] += .1
    monkeypatch.setattr(w, 'compute_flare', lambda *args: None)
    w.commit(changed)
    assert w.revision != snapshot.revision
    report = result()
    report['generation'] = {'session_id': snapshot.session_id, 'revision': snapshot.revision,
                             'scene_fingerprint': snapshot.scene_fingerprint, 'request': generation}
    image = np.full((16, 24, 3), .5, np.float32)
    w.job_done(snapshot.revision, 'flare_physical', (generation, (image, [], None, None, report)))
    assert (w.last_image is image) is display_only
    if display_only:
        assert w.image_revision == w.revision
        assert report['generation']['revision'] == snapshot.revision
