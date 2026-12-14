"""Workspaces of areas in the main window: editors, layout operations, persistence and global windows."""
import json
import os
import sys

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QDockWidget

from studio.app import Window, STYLE
from studio.ui.areas import tree
from studio.ui.areas.registry import REGISTRY
from studio.ui.areas.workspaces import DEFAULT_NAMES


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
    w.resize(1920, 1080)
    w.show()
    app.processEvents()
    w.workspaces.adapt_size()
    app.processEvents()
    yield w
    w.dirty = False
    w.close()
    app.processEvents()


def shown(w):
    return {uid: area for uid, area in w.workspaces.all_areas().items()}


def test_default_workspaces_show_every_editor_once(desktop):
    w = desktop
    assert w.workspaces.names() == list(DEFAULT_NAMES)
    assert not w.findChildren(QDockWidget), 'Areas replace docks'
    seen = set()
    for name in DEFAULT_NAMES:
        w.switch_workspace(name)
        QApplication.processEvents()
        claims = {}
        for uid, area in shown(w).items():
            seen.add(area.leaf.editor)
            editor = REGISTRY[area.leaf.editor]
            assert area.bundle is not None or area.placeholder is not None
            if editor.singleton and area.bundle is not None:
                key = editor.content_key(area.leaf.state)
                assert key not in claims, f'{key} shown twice in {name}'
                claims[key] = uid
    assert seen == set(REGISTRY), 'Every editor type is in a default workspace'


def test_layout_operations_keep_singleton_widgets_alive_and_undo(desktop):
    w = desktop
    m = w.workspaces
    w.switch_workspace('Layout')
    QApplication.processEvents()
    before = m.workspace().tree.to_dict()
    layout = m.find_area('layout')
    new = m.split(layout, 'h')
    QApplication.processEvents()
    assert len(tree.leaves(m.workspace().tree)) == len(tree.leaves(tree.from_dict(before))) + 1
    # The new area shows the same editor; the layout canvas stays in one area.
    assert m.all_areas()[new].leaf.editor == 'layout'
    assert m.all_areas()[new].placeholder is not None
    assert w.lens_view.isVisible()
    m.toggle_maximise(layout)
    QApplication.processEvents()
    assert list(m.view.areas) == [layout] and w.lens_view.isVisible()
    m.toggle_maximise(layout)
    m.close_area(new)
    QApplication.processEvents()
    # Maximise is a view toggle; Undo steps through the split and the close.
    m.undo_layout()
    m.undo_layout()
    QApplication.processEvents()
    assert m.workspace().tree.to_dict() == before
    assert w.lens_view.isVisible() and w.preview_image.isVisible()


def test_editor_switch_keeps_previous_view_state(desktop):
    w = desktop
    m = w.workspaces
    w.switch_workspace('Analyze')
    QApplication.processEvents()
    uid = m.find_area('analysis', lambda s: s.get('type') == 'mtf')
    m.set_editor(uid, 'layout')
    QApplication.processEvents()
    assert m.all_areas()[uid].leaf.editor == 'layout'
    m.set_editor(uid, 'analysis')
    QApplication.processEvents()
    assert m.all_areas()[uid].leaf.state.get('type') == 'mtf'


def test_pop_out_and_return(desktop):
    w = desktop
    m = w.workspaces
    w.switch_workspace('Layout')
    QApplication.processEvents()
    image = m.find_area('image')
    count = len(tree.leaves(m.workspace().tree))
    m.pop_out(image)
    QApplication.processEvents()
    assert len(m.area_windows) == 1 and len(tree.leaves(m.workspace().tree)) == count - 1
    assert w.preview_image.window() is m.area_windows[0]
    m.area_windows[0].close()
    QApplication.processEvents()
    QApplication.processEvents()
    assert not m.area_windows and len(tree.leaves(m.workspace().tree)) == count
    assert w.preview_image.window() is w


def test_workspace_document_round_trip_and_corrupt_recovery(desktop):
    w = desktop
    m = w.workspaces
    m.add('duplicate', 'Flare')
    m.rename('Flare', 'Flare study')
    document = json.loads(json.dumps(m.document()))
    workspaces, index = m.load_document(document)
    assert [x.name for x in workspaces] == m.names() and workspaces[index].name == 'Flare study'
    for bad in ({'version': 99, 'workspaces': document['workspaces']}, {'version': 1, 'workspaces': []},
                {'version': 1, 'workspaces': [{'name': 'A', 'tree': {'type': 'area', 'editor': 'missing'}}]}):
        with pytest.raises(ValueError):
            m.load_document(bad)
    m.memory['areas/v1/document'] = '{not json'
    m.startup()
    assert m.names() == list(DEFAULT_NAMES)
    assert m.memory['areas/v1/backup'] == '{not json' and m.warning


def test_old_startup_layouts_open_factory_workspaces(desktop):
    w = desktop
    assert w.workspaces.restore_startup({'version': 1, 'active': 'Render', 'states': {}}) is False
    assert w.workspaces.names() == list(DEFAULT_NAMES)
    snapshot = w.workspaces.capture_startup()
    assert snapshot['version'] == 2
    assert w.workspaces.restore_startup(json.loads(json.dumps(snapshot))) is True


@pytest.mark.parametrize('key', ['preferences', 'history', 'export', 'activity', 'library', 'help'])
def test_global_windows_never_change_the_workspace(desktop, key):
    w = desktop
    m = w.workspaces
    for name in ('Layout', 'Analyze'):
        w.switch_workspace(name)
        QApplication.processEvents()
        before = json.dumps(m.document(), sort_keys=True)
        window = w.open_global(key)
        QApplication.processEvents()
        assert window is not None and window.isVisible()
        again = w.open_global(key)
        assert again is window, 'One instance of each global window'
        assert json.dumps(m.document(), sort_keys=True) == before
        window.close()


def test_reveal_brings_editors_forward(desktop):
    w = desktop
    w.switch_workspace('Layout')
    QApplication.processEvents()
    area = w.reveal_analysis('spots')
    QApplication.processEvents()
    assert area is not None and area.leaf.editor == 'analysis' and area.leaf.state['type'] == 'spots'
    area = w.reveal_editor('table')
    assert area is not None and area.leaf.editor == 'table'


def test_bokeh_command_adds_an_area_in_compact_workspaces(desktop):
    w = desktop
    w.resize(1300, 800)
    QApplication.processEvents()
    w.workspaces.restore_factory()
    QApplication.processEvents()
    assert w.workspaces.find_area('image', lambda s: s.get('mode') == 'bokeh') is None
    area = w.reveal_image('bokeh')
    QApplication.processEvents()
    assert area is not None and area.leaf.state.get('mode') == 'bokeh' and w.optical_previews.isVisible()
    assert w.preview_image.isVisible(), 'The rendered image stays in its own area'
