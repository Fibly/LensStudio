"""A displayed problem must lead to its explanation without changing the design."""
from types import SimpleNamespace

import pytest
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QApplication, QMainWindow, QPlainTextEdit, QPushButton


MISSING_SURFACE = 'The referenced surface was removed.'


@pytest.fixture
def help_host():
    from studio.ui.commands import Commands
    from studio.ui.help import install_help_commands

    app = QApplication.instance() or QApplication([])
    host = QMainWindow()
    host.commands = Commands(host)
    install_help_commands(host)
    yield app, host
    host.close()


def button(widget, label):
    return next((item for item in widget.findChildren(QPushButton) if item.text() == label), None)


def test_help_menu_opens_the_message_reference(help_host):
    from studio.ui.panels import MENUS, fill_menus

    _app, host = help_host
    menus = {name: host.menuBar().addMenu(name) for name in MENUS}
    fill_menus(host, menus)
    action = next((a for a in menus['Help'].actions() if a.text() == 'Messages and troubleshooting'), None)
    assert action is not None, 'Messages need a visible entry in Help.'
    action.trigger()
    assert host.help_dialog.current == 'messages'


def test_activity_explains_the_selected_message_instead_of_the_last_one(help_host):
    from studio.ui.global_windows import ActivityWindow

    _app, host = help_host
    log = QPlainTextEdit()
    log.setPlainText('12:00:00  Error: ' + MISSING_SURFACE + '\n12:00:01  Ready')
    host.activity = SimpleNamespace(log_view=log)
    activity = ActivityWindow(host)
    cursor = log.textCursor()
    cursor.setPosition(0)
    cursor.select(QTextCursor.BlockUnderCursor)
    log.setTextCursor(cursor)
    explain = button(activity, 'Explain message')
    assert explain is not None, 'Activity needs a direct explanation action.'
    explain.click()
    text = host.help_dialog.body.toPlainText()
    assert MISSING_SURFACE in text
    assert 'Allowed changes' in text
    activity.close()


def test_jitter_explains_its_current_status_without_changing_inputs(help_host):
    from studio.model import example
    from studio.session import DocumentSession
    from studio.ui.jitter import JitterWorkbench
    from studio.ui.panels import UiEvents

    _app, host = help_host
    host.session = DocumentSession(example('Double Gauss study'))
    host.p = host.session.project
    host.aux_jobs = []
    host.ui_events = UiEvents(host)
    bench = JitterWorkbench(host)
    before = host.p.to_dict()
    inputs = bench.settings()
    bench.status.setText(MISSING_SURFACE)
    explain = button(bench, 'Explain message')
    assert explain is not None, 'Jitter needs a direct explanation for its status.'
    explain.click()
    assert MISSING_SURFACE in host.help_dialog.body.toPlainText()
    assert 'Allowed changes' in host.help_dialog.body.toPlainText()
    assert host.p.to_dict() == before
    assert bench.settings() == inputs
    bench.close()


def test_jitter_refreshes_available_inputs_without_remapping_selected_rows(help_host):
    from studio.model import example
    from studio.session import DocumentSession
    from studio.ui.jitter import JitterWorkbench
    from studio.ui.panels import UiEvents

    _app, host = help_host
    host.session = DocumentSession(example('Double Gauss study'))
    host.p = host.session.project
    host.aux_jobs = []
    host.ui_events = UiEvents(host)
    bench = JitterWorkbench(host)
    bench.variable_picker.setCurrentIndex(next(
        index for index in range(bench.variable_picker.count())
        if bench.variable_picker.itemData(index)['independent']
        and bench.variable_picker.itemData(index)['reference'].get('property') == 'radius'
    ))
    bench.add_variable()
    inputs = bench.settings()
    host.p = host.p.clone()
    host.p.surfaces[0].uid = 'replacement-surface-for-help-test'
    refresh = button(bench, 'Refresh list')
    assert refresh is not None, 'The documented recovery must expose current surfaces.'
    refresh.click()
    choices = [bench.variable_picker.itemData(i)['reference'] for i in range(bench.variable_picker.count())]
    assert any(ref.get('surface_uid') == 'replacement-surface-for-help-test' for ref in choices)
    assert bench.settings() == inputs, 'Refreshing choices must preserve explicit user inputs and bounds.'
    bench.close()
