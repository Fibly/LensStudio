"""Interaction regressions for compact views, search and preview recovery."""
import os
import sys
import time
from threading import Event

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QCheckBox

from studio.app import Window
from studio.ui.theme import apply_theme


def wait_for(predicate):
    deadline = time.monotonic() + 6
    while not predicate():
        assert time.monotonic() < deadline, 'Timed out waiting for Qt'
        QTest.qWait(15)


@pytest.fixture
def desktop(monkeypatch, tmp_path):
    monkeypatch.setenv('LENSSTUDIO_BACKEND', 'cpu')
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path))
    monkeypatch.setenv('LENSSTUDIO_SETTINGS_DIR', str(tmp_path / 'settings'))
    monkeypatch.setattr(sys, 'argv', [*sys.argv, '--smoke'])
    app = QApplication.instance() or QApplication([])
    apply_theme(app)
    w = Window()
    w.render_timer.stop()
    w.auto_timer.stop()
    w.analyze = lambda: None
    w.resize(1080, 700)
    w.show()
    QTest.qWait(80)
    try:
        yield w
    finally:
        w.close()
        wait_for(lambda: getattr(w, 'shutdown_complete', False))


def test_compact_properties_stay_in_design_and_keep_the_table(desktop):
    w = desktop
    tabs = w.top_bar.tabs
    QTest.mouseClick(tabs.buttons[1], Qt.LeftButton)
    QTest.mouseClick(tabs.buttons[1], Qt.LeftButton)
    assert tabs.buttons[1].isChecked()
    m = w.workspaces
    table = m.bundle_area('table')
    assert table is not None and m.find_area('outliner')
    w.top_bar.fill_start()
    action = next(a for a in w.top_bar.start_menu.actions() if 'output size' in a.text())
    action.trigger()
    assert m.current == 'Design' and w.properties.isVisible()
    assert m.bundle_area('table') is table and w.properties.current == 'render'
    area = m.bundle_area('properties')
    m.set_editor(area.uid, 'outliner')
    assert len(area.leaf.tabs) == 2 and w.browser.isVisible()
    m.show_tab(area.uid, 1)
    assert w.properties.current == 'render'
    m.show_tab(area.uid, 0)
    w.browser.setCurrentItem(w.browser.sensor_item)
    assert w.browser.isVisible() and w.sensor_selected
    m.show_tab(area.uid, 1)
    assert w.properties.current == 'lens'
    m.show_tab(area.uid, 0)
    w.browser.setCurrentItem(w.browser.surface_item(w.p.surfaces[0].uid))
    m.show_tab(area.uid, 1)
    assert w.properties.current == 'element'
    tabs.begin_rename('Design')
    QTest.keyClicks(tabs.editor, 'Unwanted name')
    QTest.keyClick(tabs.editor, Qt.Key_Escape)
    assert tabs.editor is None and m.current == 'Design'


def test_compact_selector_and_export_sync(desktop):
    w = desktop
    w.resize(1600, 770)
    w.workspaces.adapt_size()
    w.switch_workspace('Analyze')
    QTest.qWait(60)
    p = w.properties
    assert p.selector.isVisible() and p.selector.currentData() == 'analysis'
    p.selector.setFocus()
    QTest.keyClick(p.selector, Qt.Key_Home)
    assert p.current == 'lens' and p.selector.hasFocus()
    dialog = w.open_global('export', 'image')
    box = dialog.pages['image']['widget'].findChild(QCheckBox)
    w.export_desqueezed.setChecked(True)
    assert box.isChecked()
    box.click()
    assert not w.export_desqueezed.isChecked()


def test_library_tracks_active_document_and_resets_filtered_plot(desktop):
    w = desktop
    library = w.open_global('library', 'glass')
    first = library.glass
    first.table.selectRow(0)
    assert first.plot.curves
    first.filter.setText('not a glass')
    assert not first.plot.curves and not first.source.toPlainText()
    w.new_tab()
    assert library.glass is not first and library.glass.document_session is w.session
    assert library.glass_holder.layout().count() == 1
    assert library.search.isHidden()
    library.show_page('preset')
    library.search.setText('no such preset')
    library.apply_filter()
    assert 'No matches' in library.lists['preset'].empty_text


def test_long_name_keeps_picker_accessible(desktop):
    strip = desktop.lens_strip
    desktop.p.name = 'Telephoto project ' * 14
    strip.sync_document()
    strip.fit()
    QTest.qWait(40)
    assert strip.picker.isVisible() and desktop.p.name in strip.document.toolTip()
    assert strip.document.width() < strip.document.sizeHint().width()


def test_picker_waits_for_index_and_opens_once(desktop, monkeypatch):
    w = desktop
    strip = w.lens_strip
    ready = Event()
    opened = []
    monkeypatch.setattr(w, 'open_library_entry', opened.append)
    monkeypatch.setattr(strip, 'read_entries', lambda cancel: (ready.wait(4), {'Lens A': 'a'})[1])
    strip.picker.setFocus()
    strip.load_entries()
    QTest.keyClicks(strip.picker, 'Lens A')
    QTest.keyClick(strip.picker, Qt.Key_Return)
    QTest.qWait(30)
    assert not opened and strip.pending_query == 'Lens A'
    ready.set()
    wait_for(lambda: bool(opened))
    assert opened == ['a'] and strip.picker.text() == ''
    QTest.keyClicks(strip.picker, 'Lens')
    QTest.keyClick(strip.picker, Qt.Key_Down)
    QTest.keyClick(strip.picker, Qt.Key_Return)
    QTest.qWait(60)
    assert opened == ['a', 'a']


def test_history_filter_cancels_old_inspection(desktop, monkeypatch):
    from studio.analysis_runs import save_run
    from studio.runtime import user_directory
    from studio.services import run_index
    w = desktop
    root = user_directory() / 'analysis-runs'
    for power in (2., 3.):
        save_run(w.p, 'system', {}, {'backend': 'CPU', 'power': power}, root)
    page = w.open_global('history', 'runs').pages['runs']['widget']
    wait_for(lambda: page.table.rowCount() >= 2)
    ready = Event()
    monkeypatch.setattr(run_index, 'load_run', lambda path, cancel: (ready.wait(3), {'old': 1})[1])
    page.table.selectRow(0)
    assert page.actions_by_name['Export CSV'].isEnabled()
    page.filter.setText('does not exist')
    wait_for(lambda: page.table.rowCount() == 0)
    ready.set()
    wait_for(lambda: not page.jobs.pending)
    assert not page.tree.topLevelItemCount() and page.loaded is None
    assert not page.actions_by_name['Export CSV'].isEnabled()
    assert 'No matching runs' in page.text.toPlainText()
    page.filter.clear()
    wait_for(lambda: page.table.rowCount() >= 2)
    page.table.selectAll()
    assert page.actions_by_name['Compare selected runs'].isEnabled()
    assert not page.actions_by_name['Export CSV'].isEnabled()


def test_failed_empty_preview_and_flare_restart(desktop, monkeypatch):
    w = desktop
    wait_for(lambda: not w.render_busy)
    w.job_failed(w.revision, 'render', 'No rays reached the sensor.')
    assert 'failed' in w.preview_image.text().lower() and w.preview_retry.isVisible()
    assert 'last valid' not in w.preview_image.badge
    assert w.workspaces.bundle_area('image.render').badge.isVisible()
    w.preview_retry.click()
    assert w.preview_retry.isHidden() and 'Rendering' in w.preview_image.text()
    w.stop_render()
    assert 'stopped' in w.preview_image.text().lower()
    calls = []
    monkeypatch.setattr(w, 'compute_flare', calls.append)
    w.p.preview['scene'] = 'Flare bench'
    w.flare_selected = [(1, 0)]
    w.commands['restart'].trigger()
    assert calls == [[(1, 0)]]


def test_tolerance_error_lands_on_the_missing_deviation(desktop):
    from studio.ui.editors import tolerance_page
    w = desktop
    w.switch_workspace('Tolerance')
    bench = tolerance_page(w)
    assert not bench.save_button.isEnabled() and not bench.remove_button.isEnabled()
    bench.add_variable()
    bench.add_variable()
    assert bench.variables.rowCount() == 1 and 'already' in bench.status.text()
    bench.variables.item(0, 1).setText('-0.05')
    bench.run_button.click()
    assert 'upper deviation' in bench.status.text()
    assert bench.variables.currentColumn() == 2 and bench.variables.hasFocus()
    assert bench.variables.selectedItems() == [bench.variables.item(0, 2)]
    assert not bench.jobs.pending
    bench.variables.item(0, 2).setText('0.05')
    assert bench.definition().tolerancing['variables'][0]['upper'] == .05
    bench.remove_button.click()
    assert not bench.variables.rowCount()


def test_command_search_empty_then_recover(desktop):
    from studio.ui.commands import CommandSearch
    w = desktop
    dialog = CommandSearch(w.commands, w)
    dialog.show()
    dialog.search.setText('a-nonexistent-action')
    assert 'No matching' in dialog.note.text()
    dialog.search.setText('Save preview image')
    assert dialog.list.count() > 0
    assert 'No matching' not in dialog.note.text()
    QTest.keyClick(dialog.search, Qt.Key_Escape)
    assert not dialog.isVisible()

def test_resize_across_breakpoint_preserves_inspector_and_draft(desktop):
    w = desktop
    w.activateWindow()
    w.reveal_properties('element')
    field = w.element_tab.thickness
    field.setFocus()
    field.selectAll()
    initial = field.value()
    QTest.keyClicks(field, '-1')
    QTest.keyClick(field, Qt.Key_Return)
    note = field.property('details_label')
    wait_for(note.isVisible)
    assert note.text() == field.accessibleDescription() == 'Enter 0 mm or more.'
    w.resize(1710, 970)
    QTest.qWait(300)
    assert field.hasFocus() and field.property('error') and '-1' in field.lineEdit().text()
    assert w.p.surfaces[0].thickness == initial
    QTest.keyClick(field, Qt.Key_Escape)
    wait_for(lambda: w.workspaces.workspace().size_class == 'standard')
    assert not note.isVisible() and field.value() == initial and field.hasFocus()
    assert w.browser.isVisible() and w.properties.isVisible()
    field.selectAll()
    QTest.keyClicks(field, '6')
    QTest.keyClick(field, Qt.Key_Return)
    assert w.p.surfaces[0].thickness == 6
    w.reveal_properties('render')
    w.resize(1000, 680)
    wait_for(lambda: w.workspaces.workspace().size_class == 'compact')
    assert w.properties.isVisible() and w.properties.current == 'render'
    assert w.p.surfaces[0].thickness == 6


def test_resize_leaves_custom_splits_and_maximised_area_alone(desktop):
    w = desktop
    manager = w.workspaces
    area = manager.bundle_area('layout')
    manager.toggle_maximise(area.uid)
    w.resize(1680, 920)
    QTest.qWait(300)
    assert list(manager.view.areas) == [area.uid]
    manager.toggle_maximise()
    wait_for(lambda: manager.workspace().size_class == 'standard')
    root = manager.workspace().tree
    manager.equalize(root.uid, 0)
    ratios = list(root.ratios)
    w.resize(1090, 700)
    QTest.qWait(300)
    assert manager.workspace().tree is root and root.ratios == ratios


def test_short_shape_rail_and_outliner_recovery(desktop):
    w = desktop
    tools = w.shape_palette
    assert tools.compact
    for i in range(tools.count()):
        item = tools.item(i)
        assert tools.viewport().rect().contains(tools.visualItemRect(item))
        assert item.text() in item.toolTip()
    w.resize(1750, 960)
    wait_for(lambda: w.browser.isVisible() and not tools.compact)
    selected = w.browser.currentItem()
    w.browser.filter_edit.setText('no such glass or surface')
    assert w.browser.no_results.isVisible()
    w.browser.filter_edit.clear()
    assert not w.browser.no_results.isVisible() and w.browser.currentItem() is selected
