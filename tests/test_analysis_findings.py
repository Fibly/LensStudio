"""Analysis result provenance and states: export origin, rename-only edits, failures and Update analyses."""
import json
import os
import sys
import threading
import time

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QFileDialog

from studio.app import Window, STYLE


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
    if app.styleSheet() != STYLE:
        app.setStyleSheet(STYLE)
    if '--smoke' not in sys.argv:
        sys.argv.append('--smoke')
    window = Window()
    window.auto_timer.stop()
    window.render_timer.stop()
    window.autosave = tmp_path / 'recovery'
    window.resize(1920, 1080)
    window.show()
    settle(.5)
    yield window
    window.dirty = False
    window.close()
    settle(.3)


def analysed(w):
    w.analyze()
    assert settle(30, lambda: w.analysis_result is not None and not w.job_running('analysis'))
    return w.analysis_hub.origin('analysis')


def export_record(w, monkeypatch, during_dialog=None):
    from studio.ui.analysis_editor import AnalysisBundle
    import studio.storage
    records = []
    monkeypatch.setattr(studio.storage, 'atomic_json', lambda path, record, **k: records.append(record))

    def dialog(*args, **kwargs):
        if during_dialog:
            during_dialog()
        return ('analysis.json', 'JSON (*.json)')
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', staticmethod(dialog))
    monkeypatch.setattr(w.jobs, 'submit', lambda revision, kind, fn, **k: fn(threading.Event()))
    bundle = AnalysisBundle(w, {'type': 'spots'})
    bundle.export()
    return records[-1]


def test_export_keeps_the_origin_of_the_numbers_shown(w, monkeypatch):
    origin = analysed(w)

    def edit_during_dialog():
        p = w.p.clone()
        p.surfaces[0].radius *= 1.05
        w.commit(p)
        w.analysis_hub.record_origin('analysis', w.revision, w.session.optical_fingerprint)
    record = export_record(w, monkeypatch, edit_during_dialog)
    assert record['revision'] == origin['revision']
    assert record['current'] is False


def test_rename_keeps_the_calculation_revision(w, monkeypatch):
    origin = analysed(w)
    p = w.p.clone()
    p.name = 'Renamed design'
    w.commit(p)
    record = export_record(w, monkeypatch)
    assert record['revision'] == origin['revision']
    assert record['current'] is True


def test_failed_report_for_an_older_revision_does_not_stay_updating(w):
    hub = w.analysis_hub
    hub.started_report('system_report')
    w.__dict__.setdefault('imaging_jobs', {})['system_report'] = 'imaging_report#system_report'
    w.job_failed(w.revision - 1, 'imaging_report#system_report', 'boom')
    assert hub.state('system_report')[0] == 'failed'


def test_update_analyses_follows_a_calculation_for_older_optics(w, monkeypatch):
    hub = w.analysis_hub
    monkeypatch.setattr(hub, 'shown_sources', lambda: {'system_report'})
    hub.started_report('system_report')
    p = w.p.clone()
    p.surfaces[0].radius *= 1.05
    w.commit(p)
    w.update_analyses()
    assert 'system_report' in hub.pending


def test_wave_with_a_removed_field_is_settled(w):
    from studio.optics import field_specs
    fields = field_specs(w.p)
    w.run_wave({'field': [99., 0.], 'wavelength': w.p.wavelengths[0], 'pixels': 33, 'grid': 17})
    assert w.wave_settings is None
    assert w.analysis_hub.state('wave')[0] == 'stale'
