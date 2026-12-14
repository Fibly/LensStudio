"""Regression checks for the 2026-10-10 interface redesign (docs/plans/2026-10-10-ui-redesign.md)."""
import os
import re
import sys
import time

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QDockWidget, QGroupBox, QLabel,
                               QTabWidget)

# R8: one name per concept. These phrases were replaced and must not return in visible text.
REPLACED = re.compile(r'fast preview|fast estimate|fast sampled|physical reference|flare bench|flare previewer|flare inspector|'
                      r'\bghosts?\b|object distance|sensor distance|simulated bokeh|traced bokeh|geometric bokeh|light slope|source x', re.I)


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
def desktop(tmp_path, monkeypatch):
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


def visible_strings(w):
    strings = []
    for action in w.commands.actions.values():
        strings += [action.text(), action.toolTip()]
    for widget in w.findChildren(QLabel):
        strings += [widget.text(), widget.toolTip()]
    for widget in w.findChildren(QAbstractButton):
        strings += [widget.text(), widget.toolTip()]
    for widget in w.findChildren(QGroupBox):
        strings.append(widget.title())
    for widget in w.findChildren(QDockWidget):
        strings.append(widget.windowTitle())
    for widget in w.findChildren(QTabWidget):
        strings += [widget.tabText(i) for i in range(widget.count())]
    for widget in w.findChildren(QComboBox):
        strings += [widget.itemText(i) for i in range(widget.count())]
    return [s for s in strings if s]


def test_replaced_terms_do_not_appear_in_the_interface_or_help(desktop):
    from studio.help_topics import TOPICS, GROUPS
    from studio.jitter_registry import GOALS
    from studio.imaging_editors import OPERANDS, COMPENSATORS
    strings = visible_strings(desktop)
    for topic in TOPICS.values():
        strings += [topic.title, topic.body, *topic.steps, *(visual.caption for visual in topic.visuals)]
    strings += [title for title, _keys in GROUPS]
    strings += [goal['label'] for goal in GOALS.values()] + list(OPERANDS.values()) + list(COMPENSATORS.values())
    found = sorted({REPLACED.search(s).group(0).lower() + ': ' + s[:80] for s in strings if REPLACED.search(s)})
    assert not found, found


def test_flare_creates_no_dock_and_quality_and_content_are_independent(desktop):
    w = desktop
    assert not w.findChildren(QDockWidget)
    w.select_reference_mode()
    w.open_flare()
    pump(.2)
    assert not w.findChildren(QDockWidget)
    assert w.p.preview['scene'] == 'Flare bench' and w.p.preview['mode'] == 'Physical reference'
    assert w.commands['flare'].isChecked() and w.commands['reference_mode'].isChecked()
    # The flare frame is in the Image area and its settings in Properties > Flare.
    assert w.workspaces.editor_visible('image.render') and w.properties.current == 'flare'
    w.toggle_fast_mode()
    assert w.p.preview['scene'] == 'Flare bench' and w.commands['fast_mode'].isChecked()
    w.show_image_mode()
    assert w.p.preview['scene'] != 'Flare bench' and w.commands['show_image'].isChecked() and w.commands['fast_mode'].isChecked()


def test_each_setting_has_one_command_and_one_menu_entry(desktop):
    w = desktop
    names = {}
    for key, action in w.commands.actions.items():
        names.setdefault(action.text(), []).append(key)
    assert not {name: keys for name, keys in names.items() if len(keys) > 1}
    for removed in ('imaging_settings', 'glass_compare', 'panel_activity', 'panel_optical_previews'):
        assert removed not in w.commands.actions
    homes = {}

    def walk(menu, path):
        for action in menu.actions():
            if action.menu():
                walk(action.menu(), path + ' > ' + action.text())
            elif not action.isSeparator() and action.text():
                homes.setdefault(id(action), []).append(path)
    for item in w.menuBar().actions():
        if item.text().replace('&', '') != 'Window':  # Window gathers workspace, area and global window commands
            walk(item.menu(), item.text())
    assert all(len(paths) == 1 for paths in homes.values())
    titles = [a.text().replace('&', '') for a in w.menuBar().actions()]
    assert titles == ['File', 'Edit', 'Lens', 'Render', 'Analyze', 'Optimize', 'Window', 'Help']


def test_help_menu_order_and_one_reused_help_window(desktop):
    w = desktop
    menu = next(a.menu() for a in w.menuBar().actions() if a.text().replace('&', '') == 'Help')
    assert [a.text() for a in menu.actions() if not a.isSeparator()] == [
        'Learn Lens Studio', 'Getting started', 'Search help…', 'Messages and troubleshooting',
        'Keyboard shortcuts', "What's new", 'Troubleshooting tools', 'About Lens Studio']
    trouble = next(a.menu() for a in menu.actions() if a.text() == 'Troubleshooting tools')
    assert [a.text() for a in trouble.actions()] == ['Activity', 'Check installation', 'Retry GPU on next launch', 'Export diagnostics…']
    from studio.ui.help import show_help
    first = show_help(w, 'flare')
    assert 'How to' in first.body.toPlainText()
    assert show_help(w, 'shortcuts') is first and 'Ctrl+Shift+P' in first.body.toPlainText()
    first.go_back()
    assert first.current == 'flare'
    w.commands['learning_path'].trigger()
    assert w.help_dialog is first and first.current == 'learning_path'
    w.commands['message_help'].trigger()
    assert w.help_dialog is first and first.current == 'messages'
    w.commands['workflow_guide'].trigger()
    assert w.help_dialog is first and first.current == 'doc:user-guide.md'
    first.close()


def test_optimizer_editor_holds_both_methods(desktop):
    from studio.ui.optimize_window import METHODS
    w = desktop
    w.jitter_dialog()
    pump(.2)
    window = w.optimize_window
    # Optimization opens in the Optimizer editor of the Optimize workspace, not a separate window.
    assert w.workspaces.current == 'Optimize' and not window.isWindow() and window.isVisible()
    assert window.tabs.tabText(window.tabs.currentIndex()) == 'Jitter search'
    w.optimize()
    pump(.2)
    assert w.optimize_window is window and [window.tabs.tabText(i) for i in range(window.tabs.count())] == list(METHODS)
    assert window.tabs.tabText(window.tabs.currentIndex()) == 'Local least squares'


def test_goal_conditions_form_keeps_unknown_options_and_full_precision():
    QApplication.instance() or QApplication([])
    from studio.ui.goal_conditions import GoalConditions, parse_numbers
    goal = {'type': 'mtf', 'target': .5, 'relation': 'min', 'weight': 1, 'tolerance': .1, 'reduction': 'mean',
            'selector': {'wavelengths': [0.5875618], 'controls': {'iris': [2.8]}}, 'custom': 3}
    dialog = GoalConditions(None, goal)
    dialog.selector['fields'].setText('0, 0; 5, 3')
    result = dialog.collect()
    assert result['selector'] == {'controls': {'iris': [2.8]}, 'fields': [[0., 0.], [5., 3.]], 'wavelengths': [0.5875618]}
    assert result['custom'] == 3 and result['frequency'] == 30.
    assert parse_numbers('infinity, 1200', 'Subject distances') == ['infinity', 1200.]
    flare = GoalConditions(None, {'type': 'flare_energy', 'path': [3, 1]})
    assert flare.options['path'].text() == '4 · 2' and flare.collect()['path'] == [3, 1]


def test_layout_view_selector_follows_the_canvas(desktop):
    w = desktop
    w.lens_view.set_view('3D')
    assert w.layout_mode.currentText() == '3D'
    w.lens_view.set_view('YZ')
    assert w.layout_mode.currentText() == 'YZ'


def test_shortcut_hint_follows_context_and_can_be_hidden(desktop):
    w = desktop
    w.lens_view.set_view('3D')
    pump(.05)
    assert 'orbit' in w.editor_guide.text()
    w.lens_view.set_view('YZ')
    pump(.05)
    assert 'move' in w.editor_guide.text() and 'orbit' not in w.editor_guide.text()
    w.commands['shortcut_hints'].trigger()
    assert not w.editor_guide.isVisible()
    w.commands['shortcut_hints'].trigger()
    assert w.editor_guide.isVisible() or getattr(w, 'compact_layout', False)
