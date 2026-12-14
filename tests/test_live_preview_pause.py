import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import numpy as np
import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from studio.bridge import StateServer, Bridge


def report(server, **values):
    request = urllib.request.Request(
        f'http://127.0.0.1:{server.server.server_port}/status',
        data=json.dumps({'status': 'Applied', 'applied_revision': 0, **values}).encode(),
        headers={'Authorization': 'Bearer '+server.token, 'Content-Type': 'application/json'})
    with urllib.request.urlopen(request, timeout=2) as response:
        assert response.status == 204


def test_rendered_viewport_lease_and_legacy_connection():
    server = StateServer()
    try:
        report(server, viewport_rendered=True, connected=True)
        assert server.rendered_viewport_active()
        report(server, viewport_rendered=False, connected=True)
        assert not server.rendered_viewport_active()
        report(server, viewport_rendered=True, connected=False)
        assert not server.rendered_viewport_active()
        report(server)  # Old companions keep working without pausing.
        assert not server.rendered_viewport_active()
        report(server, viewport_rendered=True, connected=True)
        server.viewport_contact = time.monotonic()-10
        request = urllib.request.Request(f'http://127.0.0.1:{server.server.server_port}/state',
                                        headers={'Authorization': 'Bearer '+server.token})
        with urllib.request.urlopen(request, timeout=2):
            pass
        assert not server.rendered_viewport_active()  # GET cannot prolong a stale mode.
    finally:
        server.close()


@pytest.mark.parametrize('bad', [{'viewport_rendered': 'false'}, {'connected': 1},
                               {'applied_revision': 'invalid'}, {'applied_revision': True}])
def test_bad_viewport_reports_are_atomic(bad):
    server = StateServer()
    try:
        report(server, viewport_rendered=True, connected=True)
        before = (server.status, server.applied_revision, server.last_contact, server.viewport_contact)
        with pytest.raises(urllib.error.HTTPError) as error:
            report(server, status='Broken', **bad)
        assert error.value.code == 400
        assert server.rendered_viewport_active()
        assert before == (server.status, server.applied_revision, server.last_contact, server.viewport_contact)
    finally:
        server.close()


@pytest.fixture
def window(tmp_path, monkeypatch):
    from studio.app import Window
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path/'user'))
    monkeypatch.setenv('LENSSTUDIO_BACKEND', 'cpu')
    if '--smoke' not in sys.argv:
        monkeypatch.setattr(sys, 'argv', [*sys.argv, '--smoke'])
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(tmp_path/'settings'))
    app = QApplication.instance() or QApplication([])
    w = Window(); w.analyze = lambda: None; w.render_timer.stop(); w.auto_timer.stop()
    w.jobs.cancel(); w.jobs.pool.waitForDone(2000); w.jobs.preview_pool.waitForDone(2000)
    app.processEvents()
    yield w, app
    w.close()
    deadline = time.monotonic()+5
    while w.isVisible() or not w.jobs.drained():
        app.processEvents()
        if time.monotonic()>deadline:
            raise AssertionError('Window did not close')
    app.processEvents()


def test_pause_preserves_image_cancels_only_preview_and_blocks_new_work(window, monkeypatch):
    w, app = window
    w.render_generation = getattr(w, 'render_generation', 0)
    identity = w.jobs.identity
    image = np.full((8, 8, 3), .3)
    w.publish_image(image, 'render', w.render_generation); w.preview_image.show_array(image)
    old_image = w.preview_image.image.cacheKey(); generation = w.render_generation
    release = threading.Event(); started = threading.Event()
    def slow_preview(cancel):
        started.set(); release.wait(3)
        return generation, (image*2, {}), None, None
    w.render_job_id = w.jobs.submit(w.revision, 'render', slow_preview); w.render_busy = True
    assert started.wait(2)
    analysis_done = []
    w.jobs.submit(w.revision, 'pause_test_analysis', lambda cancel: analysis_done.append(not cancel.is_set()))
    try:
        w.set_blender_preview_paused(True); w.set_blender_preview_paused(True)
        assert w.render_generation == generation and w.last_image is image
        assert w.save_image_button.isEnabled() and not w.render_timer.isActive()
        assert 'Blender' in w.preview_image.badge
        assert w.jobs.active['render'][1].is_set()
        w.render_next(); w.render_draft(); w.compute_flare(); w.next_flare_pass(0)
        assert w.jobs.identity == identity+2
        release.set(); w.jobs.pool.waitForDone(2000); w.jobs.preview_pool.waitForDone(2000); app.processEvents()
        assert analysis_done == [True] and w.preview_image.image.cacheKey() == old_image
        # Also reject a queued/manual old completion after entering pause.
        w.job_done(w.revision, 'draft', (w.interaction_generation, image*2))
        assert w.preview_image.image.cacheKey() == old_image
        w.p.sensor_distance += 1; w.revision += 1; w.restart_render(); app.processEvents()
        assert w.last_image is None and w.preview_image.image.cacheKey() == old_image
        assert w.blender_preview_paused and 'Paused' in w.preview_image.badge
        w.render_timer.start(100)  # User has the automatic loop enabled on resume.
        w.render_timer.stop()
        queued = []; monkeypatch.setattr(w, 'render_next', lambda: queued.append(w.revision))
        w.set_blender_preview_paused(False); app.processEvents()
        assert queued == [w.revision]
        assert not w.render_timer.isActive()  # Preserve a manually stopped loop.
    finally:
        release.set()


def test_bridge_monitors_after_setup_and_resumes_on_timeout(window):
    w, app = window
    bridge = Bridge(w)
    try:
        w.render_timer.start(100)
        report(bridge.server, viewport_rendered=True, connected=True)
        bridge.poll_viewport()
        assert w.blender_preview_paused and not w.render_timer.isActive()
        bridge.server.viewport_contact = time.monotonic()-10
        bridge.poll_viewport()
        assert not w.blender_preview_paused and w.render_timer.isActive()
        w.closing = True
        report(bridge.server, viewport_rendered=True, connected=True)
        bridge.poll_viewport()
        assert not w.blender_preview_paused
        w.closing = False
    finally:
        bridge.close()


def test_reference_publishes_one_complete_frame_and_rejects_partial_batches(window, monkeypatch):
    # The renderer now integrates the whole frame before passing it to the GUI.
    w, app = window
    order = []
    monkeypatch.setattr(w, 'render_next', lambda: order.append(('next', w.sample)))
    publish = w.publish_image
    monkeypatch.setattr(w, 'publish_image', lambda *args: (order.append(('publish', w.sample)), publish(*args)))
    w.render_generation = getattr(w, 'render_generation', 0); w.sample = 0; w.accum = None; w.render_busy = True
    image = np.full((4, 4, 3), .5, np.float32)
    with pytest.raises(RuntimeError, match='did not complete'):
        w.job_done(w.revision, 'render', (w.render_generation, (image, {'sample_count': 3}), None, None))
    assert not order
    report = {'sample_count': 3, 'complete': True, 'quality': 'regular', 'numerical_qualified': True}
    w.job_done(w.revision, 'render', (w.render_generation, (image, report), None, None))
    assert order == [('publish', 3)]
    assert not w.render_busy and w.frame_complete_generation == w.render_generation
    np.testing.assert_allclose(w.last_image, .5)
