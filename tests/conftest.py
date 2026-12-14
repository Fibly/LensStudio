"""Session isolation: tests never read or write the real per-user profile or registry."""
import os
import tempfile
from pathlib import Path

import pytest

_PROFILE = Path(tempfile.mkdtemp(prefix='lensstudio-test-profile-'))
os.environ['LOCALAPPDATA'] = str(_PROFILE / 'local')
os.environ['LENSSTUDIO_SETTINGS_DIR'] = str(_PROFILE / 'settings')
(_PROFILE / 'local').mkdir(parents=True, exist_ok=True)
(_PROFILE / 'settings').mkdir(parents=True, exist_ok=True)
_FORCED_CPU = os.environ.get('LENSSTUDIO_BACKEND') == 'cpu'
if _FORCED_CPU:
    # Also isolate native helpers and child processes that bypass Window.
    os.environ['CUDA_VISIBLE_DEVICES'] = '-1'


def pytest_configure(config):
    config.addinivalue_line('markers', 'gpu: requires the CUDA/OptiX device path; skipped when LENSSTUDIO_BACKEND=cpu')


def pytest_collection_modifyitems(config, items):
    if not _FORCED_CPU:
        return
    skip = pytest.mark.skip(reason='GPU test skipped because LENSSTUDIO_BACKEND=cpu')
    for item in items:
        if 'gpu' in item.keywords:
            item.add_marker(skip)


@pytest.fixture
def stub_export_gpu(monkeypatch):
    """Exercise export setup without opening a hardware context or rendering pixels."""
    from types import SimpleNamespace
    monkeypatch.delenv('LENSSTUDIO_BACKEND', raising=False)
    monkeypatch.setattr('studio.render.GPU', lambda: SimpleNamespace(close=lambda: None))


@pytest.fixture(autouse=True)
def _delete_closed_windows():
    """Closed windows a test created are deleted afterwards, so later restyling does not walk them."""
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:
        yield
        return
    app = QApplication.instance()
    if app is not None:
        # Windows that exist before the test (module fixtures) are marked and kept.
        for widget in app.topLevelWidgets():
            widget.setProperty('_kept_by_tests', True)
    yield
    app = QApplication.instance()
    if app is None:
        return
    import time
    from PySide6.QtCore import QEvent
    from PySide6.QtWidgets import QMainWindow, QDialog
    for widget in app.topLevelWidgets():
        # Only closed windows: hidden helper widgets (editors not yet placed in an area) belong to live windows.
        # A Lens Studio window that is closing still shows while its jobs drain, so it is waited for.
        closing = bool(getattr(widget, 'closing', False))
        if (not isinstance(widget, (QMainWindow, QDialog)) or widget.property('_kept_by_tests')
                or widget.parentWidget() is not None or widget.isVisible() and not closing):
            continue
        if hasattr(widget, 'closing'):
            # A Lens Studio window: never closed by the test, or still draining its jobs, stays.
            if not widget.closing:
                continue
            deadline = time.monotonic() + 10
            while not getattr(widget, 'shutdown_complete', False) and time.monotonic() < deadline:
                app.processEvents()
                time.sleep(.01)
            if not getattr(widget, 'shutdown_complete', False):
                continue
        widget.deleteLater()
    app.sendPostedEvents(None, QEvent.DeferredDelete)
