"""Native hidden-preview device ownership and completion after a device change."""
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest


@pytest.mark.gpu
@pytest.mark.skipif(sys.platform != 'win32', reason='Native Windows RHI regression')
@pytest.mark.parametrize('api', ['d3d11', 'vulkan'])
@pytest.mark.parametrize('target_initialized', [True, False])
def test_hidden_preview_moves_to_the_new_window_device_before_old_window_dies(tmp_path, api, target_initialized):
    # A subprocess contains a native access violation in the faulty implementation.
    code = '''
import sys, time
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtGui import QImage, QColor
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
import shiboken6
from studio.ui.graphics import RhiCanvas

app = QApplication([])
def pump():
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
first, second = QWidget(), QWidget()
holder = QWidget(first)
moving = RhiCanvas(holder)
anchor = RhiCanvas(second) if sys.argv[1] == '1' else None
QVBoxLayout(holder).addWidget(moving)
QVBoxLayout(first).addWidget(holder)
if anchor is not None:
    QVBoxLayout(second).addWidget(anchor)
frame = QImage(64, 64, QImage.Format_RGBA8888)
frame.fill(QColor(40, 80, 120))
moving.set_frame(frame)
for window in (first, second) if anchor is not None else (first,):
    window.resize(256, 160)
    window.show()
end = time.monotonic() + 10
while not (moving.initialized and (anchor is None or anchor.initialized)):
    pump()
    time.sleep(.001)
    assert time.monotonic() < end, 'Native RHI did not initialize'
assert not moving.failed and (anchor is None or not anchor.failed)
before = moving.grabFramebuffer().pixelColor(50, 50)
previous_device = shiboken6.getCppPointer(moving.rhi())
parking = QWidget(second)
parking.hide()
holder.hide()
holder.setParent(parking)
# No paint or show is requested after this ancestor move. The old native
# window can disappear while the editor is still parked or on another tab.
assert moving.rhi() is not None
if anchor is not None:
    assert shiboken6.getCppPointer(moving.rhi()) == shiboken6.getCppPointer(anchor.rhi()), 'Stale previous-window device'
else:
    assert shiboken6.getCppPointer(moving.rhi()) != previous_device, 'Stale previous-window device'
first.close()
first.deleteLater()
pump()
# A never-shown destination has not propagated its native backing-store
# geometry yet. Verify its first visible frame after the old window is gone.
if anchor is None:
    second.resize(256, 160)
    second.show()
    parking.show()
    holder.show()
    moving.show()
    pump()
after = moving.grabFramebuffer().pixelColor(50, 50)
assert before == after == QColor(40, 80, 120), (before, after)
shiboken6.delete(holder)
second.close()
second.deleteLater()
pump()
print('native hidden-preview ownership and pixels passed')
'''
    env = {**os.environ, 'QT_QPA_PLATFORM': 'windows', 'LENSSTUDIO_GRAPHICS': api,
           'LENSSTUDIO_PRESENTATION_FENCE': '1', 'LOCALAPPDATA': str(tmp_path / 'user'),
           'LENSSTUDIO_SETTINGS_DIR': str(tmp_path / 'settings')}
    result = subprocess.run([sys.executable, '-u', '-c', code, '1' if target_initialized else '0'],
        cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'native hidden-preview ownership and pixels passed' in result.stdout


def test_recreated_device_cannot_reuse_the_previous_completion_fence():
    from studio.ui.graphics import RhiCanvas

    frame = object()
    canvas = SimpleNamespace(resources=[], initialized=True, _uploaded_linear=frame, _uploaded_comparison=None,
        fence_enabled=True, rendered_serial=8, completed_serial=8, failed=False, completion_error=None,
        last_completion_ms=1.)
    assert RhiCanvas.frame_completed(canvas, frame)
    RhiCanvas.releaseResources(canvas)
    # The same logical image is uploaded on a new graphics device, before
    # that device's completed-frame callback arrives.
    canvas.initialized = True
    canvas._uploaded_linear = frame
    canvas.rendered_serial = 8
    assert not RhiCanvas.frame_completed(canvas, frame)
