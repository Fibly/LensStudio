"""Behavioral coverage for the configurable desktop and shared command surfaces."""
import os
import sys
import pytest
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt, QSettings
from PySide6.QtWidgets import QApplication, QDockWidget, QTreeView, QLineEdit
from PySide6.QtTest import QTest
from studio.app import Window, STYLE


@pytest.fixture
def desktop(tmp_path):
    app = QApplication.instance() or QApplication([])
    if app.styleSheet() != STYLE:
        app.setStyleSheet(STYLE)  # restyling every open test window is slow
    if '--smoke' not in sys.argv:
        sys.argv.append('--smoke')
    w = Window()
    w.auto_timer.stop()
    w.render_timer.stop()
    w.autosave = tmp_path / 'recovery'
    w.show()
    app.processEvents()
    yield w
    w.dirty = False
    w.close()
    app.processEvents()


def test_browser_selection_and_reorder_follow_surface_identity(desktop):
    w = desktop
    browser = w.findChild(QTreeView, 'lens_browser')
    assert browser is not None, 'The lens browser must expose the design hierarchy'
    w.construct('insert', 'element')
    selected_uid = w.p.surfaces[w.lens_view.index].uid
    item = w.browser.surface_item(selected_uid)
    browser.setCurrentItem(item)
    assert w.p.surfaces[w.lens_view.index].uid == selected_uid
    w.construct('reorder', len(w.p.surfaces))
    assert browser.currentItem().data(0, Qt.UserRole) == w.p.surfaces[w.lens_view.index].uid
    w.undo()
    assert browser.currentItem().data(0, Qt.UserRole) == w.p.surfaces[w.lens_view.index].uid


def test_workspace_switch_preserves_document_and_closed_areas_are_recoverable(desktop):
    w = desktop
    before = w.p.to_dict()
    assert not w.findChildren(QDockWidget), 'Areas replace docks'
    w.lens_view.choose(1)
    for name in ('Design', 'Analyze', 'Look', 'Layout'):
        w.switch_workspace(name)
        QApplication.processEvents()
        assert w.p.to_dict() == before
        assert w.lens_view.index == 1
    manager = w.workspaces
    manager.close_area(manager.find_area('properties'))
    QApplication.processEvents()
    assert manager.find_area('properties') is None
    w.reset_layout()
    QApplication.processEvents()
    assert manager.find_area('properties') and w.properties.isVisible()
    assert w.preview_image.isVisible() and w.lens_view.isVisible()


def test_command_search_executes_shared_undo_and_does_not_steal_text_input(desktop):
    w = desktop
    p = w.p.clone()
    p.sensor_distance += 2
    w.commit(p)
    QTest.keyClick(w, Qt.Key_P, Qt.ControlModifier | Qt.ShiftModifier)
    QApplication.processEvents()
    search = w.findChild(QLineEdit, 'command_search')
    assert search is not None and search.isVisible(), 'Ctrl+Shift+P must open command search'
    QTest.keyClicks(search, 'Undo')
    QTest.keyClick(search, Qt.Key_Return)
    QApplication.processEvents()
    assert w.p.sensor_distance == p.sensor_distance - 2
    search = w.findChild(QLineEdit, 'command_search')
    assert search is None or not search.isVisible()


def test_invalid_saved_layout_falls_back_and_valid_layout_restores(desktop, tmp_path):
    w = desktop
    manager = w.workspaces
    settings = QSettings(str(tmp_path / 'workspace.ini'), QSettings.IniFormat)
    manager.settings = settings
    settings.setValue('areas/v1/document', '{"version": 1, "workspaces": "invalid"}')
    manager.startup()
    QApplication.processEvents()
    assert manager.names() == list(manager.NAMES) and manager.warning
    assert settings.value('areas/v1/backup')
    # A changed layout is saved and restored.
    manager.split(manager.find_area('layout'), 'v')
    manager.save()
    saved = manager.workspace().tree.to_dict()
    manager.warning = None
    manager.startup()
    QApplication.processEvents()
    assert manager.workspace('Layout').tree.to_dict() == saved and not manager.warning


def test_scientific_coefficient_edits_preserve_precision_and_undo(desktop):
    w = desktop
    p = w.p.clone()
    p.surfaces[0].kind = 'asphere'
    w.commit(p)
    w.reveal_editor('table')
    QApplication.processEvents()
    item = w.table.item(0, 6)
    w.table.setCurrentItem(item)
    w.table.editItem(item)
    QApplication.processEvents()
    edit = w.table.findChild(QLineEdit)
    assert edit is not None
    QTest.keyClick(edit, Qt.Key_A, Qt.ControlModifier)
    QTest.keyClicks(edit, '1.234567890123456e-12')
    QTest.keyClick(edit, Qt.Key_Return)
    QApplication.processEvents()
    assert w.p.surfaces[0].coefficients[0] == 1.234567890123456e-12
    w.undo()
    assert w.p.surfaces[0].coefficients[0] == 0


def test_sensor_selection_disables_surface_commands_and_keeps_system_editing(desktop):
    w = desktop
    w.browser.setCurrentItem(w.browser.sensor_item)
    assert w.properties.current == 'lens'
    assert not w.commands['delete'].isEnabled()
    assert not w.commands['insert_element'].isEnabled()
    before = w.p.sensor_distance
    w.sensor.setValue(before + 1)
    assert w.p.sensor_distance == before + 1
    w.lens_view.choose(0)
    assert w.commands['delete'].isEnabled()


def test_text_undo_is_local_while_typing_an_inspector_value(desktop):
    w = desktop
    p = w.p.clone()
    p.sensor_distance += 1
    w.commit(p)
    edit = w.radius.lineEdit()
    edit.setFocus()
    QTest.keyClick(edit, Qt.Key_A, Qt.ControlModifier)
    QTest.keyClicks(edit, '62')
    QTest.keyClick(edit, Qt.Key_Z, Qt.ControlModifier)
    assert w.p.sensor_distance == p.sensor_distance


def test_reset_returns_moved_and_popped_out_areas(desktop):
    w = desktop
    manager = w.workspaces
    w.switch_workspace('Layout')
    QApplication.processEvents()
    factory = [leaf.editor for leaf in __import__('studio.ui.areas.tree', fromlist=['leaves']).leaves(manager.workspace().tree)]
    manager.swap(manager.find_area('outliner'), manager.find_area('properties'))
    manager.pop_out(manager.find_area('image'))
    manager.area_windows[0].move(-40000, -40000)
    w.reset_layout()
    QApplication.processEvents()
    from studio.ui.areas.tree import leaves
    assert [leaf.editor for leaf in leaves(manager.workspace().tree)] == factory
    assert not manager.area_windows and w.preview_image.window() is w


def test_enter_on_unchanged_inspector_keeps_exact_value_and_history(desktop):
    w = desktop
    p = w.p.clone()
    p.surfaces[0].radius = 62.123456789012344
    w.commit(p)
    before = w.p.to_dict()
    history = len(w.undo_stack)
    w.radius.setFocus()
    QApplication.processEvents()
    QTest.keyClick(w.radius.lineEdit(), Qt.Key_Return)
    QApplication.processEvents()
    assert w.p.to_dict() == before
    assert len(w.undo_stack) == history


def test_compact_numeric_text_keeps_original_value_without_focus(desktop):
    from studio.ui.controls import PrecisionSpin
    spin = PrecisionSpin()
    spin.setRange(-1000, 1000)
    original = 62.123456789012344
    spin.setValue(original)
    assert not spin.hasFocus()
    QTest.keyClick(spin.lineEdit(), Qt.Key_Return)
    assert spin.value() == original


def test_keyboard_table_selection_updates_browser_and_inspector(desktop):
    w = desktop
    w.reveal_editor('table')
    w.table.setCurrentCell(0, 0)
    w.table.setFocus()
    QTest.keyClick(w.table, Qt.Key_Down)
    QApplication.processEvents()
    assert w.lens_view.index == 1
    assert w.lens_view.selection == [1]
    assert w.browser.currentItem().data(0, Qt.UserRole) == w.p.surfaces[1].uid
    assert w.radius.value() == w.p.surfaces[1].radius


def test_disjoint_named_browser_group_selects_only_its_children(desktop):
    w = desktop
    w.construct('duplicate')
    w.construct('duplicate')
    p = w.p.clone()
    for i, s in enumerate(p.surfaces):
        s.group = 'Shared' if i in (0, len(p.surfaces)-1) else ''
    w.commit(p)
    w.browser.setCurrentItem(w.browser.root_item.child(0))
    assert w.lens_view.selection == [0]


def test_sensor_selection_blocks_schematic_delete(desktop):
    w = desktop
    before = w.p.to_dict()
    w.browser.setCurrentItem(w.browser.sensor_item)
    w.lens_view.setFocus()
    QTest.keyClick(w.lens_view, Qt.Key_Delete)
    assert w.p.to_dict() == before


def test_clicking_current_prescription_row_exits_sensor_context(desktop):
    w = desktop
    w.reveal_editor('table')
    w.table.setCurrentCell(0, 0)
    QApplication.processEvents()
    w.browser.setCurrentItem(w.browser.sensor_item)
    rect = w.table.visualItemRect(w.table.item(0, 0))
    QTest.mouseClick(w.table.viewport(), Qt.LeftButton, pos=rect.center())
    QApplication.processEvents()
    assert not w.sensor_selected
    assert w.commands['delete'].isEnabled()
    assert w.browser.currentItem().data(0, Qt.UserRole) == w.p.surfaces[0].uid


def test_legacy_dock_layouts_are_ignored(desktop):
    w = desktop
    manager = w.workspaces
    manager.memory.clear()
    manager.put('ui/v1/Overview/state', b'\x00\x00\x00\xff legacy')
    manager.put('views', b'legacy splitter')
    manager.startup()
    QApplication.processEvents()
    assert manager.current == 'Layout' and manager.names() == list(manager.NAMES)


def test_factory_workspaces_follow_the_window_size(desktop):
    w = desktop
    manager = w.workspaces
    w.resize(1300, 800)
    QApplication.processEvents()
    manager.restore_factory()
    QApplication.processEvents()
    assert manager.workspace().size_class == 'compact'
    w.resize(2600, 1400)
    QApplication.processEvents()
    manager.adapt_size()
    QApplication.processEvents()
    assert all(ws.size_class == 'wide' for ws in manager.workspaces)


