"""Window and tool lifecycles: shutdown, page replacement, document switches and Escape in embedded pages."""
import os
import sys
import time

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QLineEdit, QVBoxLayout, QWidget
import shiboken6

from studio.app import Window, STYLE
from studio.model import example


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
    settle(.3)
    yield window
    if shiboken6.isValid(window) and not getattr(window, 'shutdown_complete', False):
        for session in window.documents.sessions:
            session.dirty = False
        window.close()
        settle(.3, lambda: getattr(window, 'shutdown_complete', False))


class FakeJobs:
    def __init__(self):
        self.running = True
        self.closing = False
        self.pending = []

    def begin_close(self):
        self.closing = True

    def drained(self):
        return not self.running

    def close(self):
        pass


def test_global_windows_close_with_the_main_window(w):
    from studio.ui.global_windows import open_window
    preferences = open_window(w, 'preferences')
    settle(.1)
    assert preferences.isVisible()
    for session in w.documents.sessions:
        session.dirty = False
    w.close()
    assert settle(10, lambda: getattr(w, 'shutdown_complete', False))
    assert not preferences.isVisible()


def test_replaced_page_waits_for_its_workers(w):
    from studio.ui.global_windows import GlobalWindow
    built = []

    def builder():
        page = QDialog()
        page.jobs = FakeJobs()
        built.append(page)
        return page

    class Probe(GlobalWindow):
        KEY, TITLE, GLYPH, SIZE = 'probe', 'Probe', 'settings', (600, 400)
    window = Probe(w, [('page', 'Page', builder)])
    window.show_page('page')
    old = built[0]
    window.page_current = lambda key, widget: False
    window.show_page('page')
    assert len(built) == 2
    settle(.1)
    assert shiboken6.isValid(old) and old.jobs.closing and not old.isVisible()
    old.jobs.running = False
    assert settle(2, lambda: not shiboken6.isValid(old))
    window.close()


def test_old_document_tool_does_not_publish(w):
    from studio.ui.workbenches import StudyWorkbench
    bench = StudyWorkbench(w, False)
    w.documents.add(example('Achromatic doublet'))
    settle(.1)
    assert bench.document_id != w.session.identity
    w.optimization_report = None
    bench.job_finished(w.revision, 'optimize', (None, {'summary': 'old document'}, None))
    assert w.optimization_report is None
    bench.jobs.begin_close()


def test_area_tool_page_is_retired_on_document_switch(w):
    from studio.ui.editors import HostBundle
    made = []

    def make(window):
        if made and made[-1].document_id == window.session.identity:
            return made[-1]
        page = QDialog()
        page.document_id = window.session.identity
        page.jobs = FakeJobs()
        made.append(page)
        return page
    bundle = HostBundle(w, make, 'Probe')
    bundle.area = object()
    bundle.refresh()
    first = made[0]
    w.documents.add(example('Achromatic doublet'))
    bundle.refresh()
    settle(.1)
    assert len(made) == 2 and first in w.documents.retired_tools and first.jobs.closing
    first.jobs.running = False
    assert settle(2, lambda: not shiboken6.isValid(first))
    bundle.area = None


def test_escape_keeps_embedded_pages(w):
    from studio.ui.global_windows import GlobalWindow, embed
    inner = []

    def builder():
        page = QDialog()
        nested = QDialog(page)
        layout = QVBoxLayout(nested)
        edit = QLineEdit()
        layout.addWidget(edit)
        QVBoxLayout(page).addWidget(nested)
        inner.append((nested, edit))
        return embed(page)

    class Probe(GlobalWindow):
        KEY, TITLE, GLYPH, SIZE = 'probe', 'Probe', 'settings', (600, 400)
    window = Probe(w, [('page', 'Page', builder)])
    window.show()
    window.show_page('page')
    settle(.1)
    nested, edit = inner[0]
    nested.setWindowFlags(Qt.Widget)
    nested.show()
    edit.setFocus()
    QTest.keyClick(edit, Qt.Key_Escape)
    settle(.1)
    assert nested.isVisible() or not window.isVisible()
    assert not nested.isHidden()
    window.close()


def test_collect_tools_drops_deleted_entries(w):
    page = QDialog()
    w.documents.retired_tools.append(page)
    shiboken6.delete(page)
    w.documents.collect_tools()
    assert w.documents.retired_tools == []


def test_imaging_failure_settles_only_its_document(w):
    hub = w.analysis_hub
    w.__dict__.setdefault('imaging_jobs', {})['system_report'] = 'imaging_report#old'
    w.__dict__.setdefault('imaging_owners', {})['imaging_report#old'] = w.session.identity
    w.documents.add(example('Achromatic doublet'))
    settle(.1)
    hub.started_report('system_report')
    w.job_failed(w.revision, 'imaging_report#old', 'boom')
    assert hub.state('system_report')[0] == 'updating'


def test_shutdown_polls_use_one_collector(w):
    calls = []
    original = w.documents.collect_tools

    def counted():
        calls.append(1)
        original()
    w.documents.collect_tools = counted
    w.documents.collector.timeout.disconnect()
    w.documents.collector.timeout.connect(counted)
    page = QDialog()
    page.jobs = FakeJobs()
    w.documents.retire(page)
    for session in w.documents.sessions:
        session.dirty = False
    w.close()
    settle(.5)
    # One 25 ms collector plus one call per 25 ms shutdown poll: no growing chains.
    assert len(calls) < 60
    page.jobs.running = False
    assert settle(5, lambda: getattr(w, 'shutdown_complete', False))


def test_escape_in_a_later_optimizer_page_keeps_the_area(w):
    from studio.ui.editors import optimizer_page
    host = QWidget()
    QVBoxLayout(host)
    window = optimizer_page(w)
    host.layout().addWidget(window)
    window.setWindowFlags(Qt.Widget)
    host.show()
    page = window.page('Jitter search')
    settle(.1)
    page.reject()
    settle(.1)
    assert window.isVisible() and page.isVisible()
    host.close()


def test_gesture_never_lands_in_another_document(w):
    first = w.session
    w.begin_interaction()
    draft = w.p.clone()
    draft.surfaces[0].radius *= 1.5
    w.update_draft(draft)
    w.scene_controls.gesture = ('scene', None, None, None, None, None, Qt.MiddleButton)
    second = w.documents.add(example('Achromatic doublet'))
    settle(.1)
    before = second.project.to_dict()
    assert w.session is second and w.scene_controls.gesture is None
    # The mouse is released after the switch.
    w.finish_zoom()
    settle(.1)
    assert w.session.project.to_dict() == before
    assert first.project.surfaces[0].radius != draft.surfaces[0].radius


def test_scrub_started_in_another_document_is_dropped(w):
    w.begin_interaction()
    draft = w.p.clone()
    draft.surfaces[0].radius *= 1.5
    w.update_draft(draft)
    w.interaction_session = 'another-document'
    before = w.p.to_dict()
    w.finish_zoom()
    assert w.p.to_dict() == before and not w.interacting


@pytest.mark.gpu  # Automatic exposure measures a completed preview frame.
def test_a_new_example_opens_exposed_without_an_undo_step(w):
    w.dirty = False
    w.examples.setCurrentText('Double Gauss study')
    w.new_from_example()
    assert settle(60, lambda: getattr(w, 'expose_new_example', None) is None)
    assert w.p.preview['exposure'] > 1
    assert not w.undo_stack
