"""Workspace manager and tree edge cases, with stub editors (no full application)."""
import copy
import json
import math
import os
from contextlib import contextmanager

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import QCoreApplication, QEvent
from PySide6.QtWidgets import QApplication, QMainWindow

from studio.ui.areas import tree
from studio.ui.areas import registry
from studio.ui.areas.registry import Bundle, EditorType
from studio.ui.areas.workspaces import VERSION, Workspace, WorkspaceManager

A = tree.Leaf


def H(*nodes):
    return tree.hsplit(*[(node, 1) for node in nodes])


class State(Bundle):
    def __init__(self):
        super().__init__()
        self.payload = {}

    def save_state(self):
        return copy.deepcopy(self.payload)

    def restore_state(self, state):
        self.payload = copy.deepcopy({k: v for k, v in state.items() if k != '_previous'})


@pytest.fixture(autouse=True)
def stub_registry():
    saved = dict(registry.REGISTRY)
    registry.REGISTRY.clear()
    for key in ('analysis', 'layout', 'image', 'outliner', 'properties', 'table', 'optimizer', 'tolerance'):
        registry.REGISTRY[key] = EditorType(key, key, 'layout', 'Lens', lambda w, s: State(), singleton=key != 'analysis')
    yield
    registry.REGISTRY.clear()
    registry.REGISTRY.update(saved)


@contextmanager
def manager(root):
    app = QApplication.instance() or QApplication([])
    window = QMainWindow()
    m = WorkspaceManager(window, persist=False)
    window.setCentralWidget(m.view)
    m.workspaces = [Workspace('Review', root, customized=True)]
    m.apply()
    try:
        yield m
    finally:
        m.closing = True
        m.save_timer.stop()
        app.removeEventFilter(m.events)
        app.focusChanged.disconnect(m.focus_changed)
        for area_window in m.area_windows:
            area_window.returning = True
        window.close()
        window.deleteLater()
        app.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)


def test_returning_one_window_keeps_the_others():
    with manager(H(A('analysis', {'type': 'spots'}), A('analysis', {'type': 'mtf'}), A('layout'))) as m:
        a, b, _ = tree.leaves(m.workspace().tree)
        m.pop_out(a.uid)
        m.pop_out(b.uid)
        m.return_window(m.area_windows[0])
        assert [e['leaf']['state']['type'] for e in m.workspace().windows] == ['mtf']


def test_mutations_keep_their_new_states():
    with manager(H(A('analysis', {'type': 'spots'}), A('analysis', {'type': 'mtf'}))) as m:
        a, b = tree.leaves(m.workspace().tree)
        m.swap(a.uid, b.uid)
        a, b = tree.leaves(m.workspace().tree)
        assert (a.state['type'], b.state['type']) == ('mtf', 'spots')
    with manager(A('analysis', {'type': 'spots'})) as m:
        leaf = tree.leaves(m.workspace().tree)[0]
        m.set_editor(leaf.uid, 'analysis', {'type': 'mtf'})
        assert tree.leaves(m.workspace().tree)[0].state['type'] == 'mtf'


def test_long_names_stay_loadable():
    with manager(A('layout')) as m:
        m.rename(m.current, 'X' * 64)
        m.add()
        m.load_document(m.document())
        assert all(len(name) <= 64 for name in m.names())


def test_malformed_documents_raise_value_error():
    data = {'type': 'split', 'orientation': 'h', 'ratios': [None, 1],
            'children': [{'type': 'area', 'editor': 'layout'}, {'type': 'area', 'editor': 'layout'}]}
    with pytest.raises(ValueError):
        tree.from_dict(data, {'layout'})
    deep = json.loads('{"type":"area","editor":"layout","state":' + '{"x":' * 600 + '{}' + '}' * 600 + '}')
    with pytest.raises(ValueError):
        tree.from_dict(deep, {'layout'})
    workspace = Workspace('Review', A('layout')).to_dict()
    workspace['windows'] = 1
    with pytest.raises(ValueError):
        WorkspaceManager.__new__(WorkspaceManager).load_document({'version': VERSION, 'active': 'Review', 'workspaces': [workspace]})


def test_returning_a_window_is_one_undo_step():
    with manager(H(A('analysis'), A('layout'))) as m:
        m.pop_out(tree.leaves(m.workspace().tree)[0].uid)
        prior = copy.deepcopy(m.workspace().tree.to_dict())
        m.return_window(m.area_windows[0])
        m.undo_layout()
        assert m.workspace().tree.to_dict() == prior and len(m.workspace().windows) == 1


def test_rejected_operation_keeps_redo():
    with manager(A('layout')) as m:
        uid = tree.leaves(m.workspace().tree)[0].uid
        m.split(uid, 'h')
        m.undo_layout()
        m.close_area(uid)  # rejected: the last area
        m.redo_layout()
        assert len(tree.leaves(m.workspace().tree)) == 2


def test_large_finite_ratios_and_geometry_preserving_collapse():
    root = H(A('layout'), A('layout'))
    tree.resize(root, root.uid, [1e308, 1e308])
    assert math.isclose(sum(root.ratios), 1)
    a, b, c, d = [A('layout', uid=uid) for uid in 'abcd']
    root = tree.hsplit((tree.vsplit((H(a, b), .5), (c, .5)), .02), (d, .98))
    before = tree.leaf_rects(root)[d.uid]
    root, _ = tree.close(root, c.uid)
    after = tree.leaf_rects(root)[d.uid]
    assert all(math.isclose(x, y) for x, y in zip(before, after))


def test_set_editor_rejects_bad_state_without_change():
    root = A('layout', {'value': 1})
    with pytest.raises(tree.AreaError):
        tree.set_editor(root, root.uid, 'image', 1)
    assert root.editor == 'layout'


def test_reveal_restores_a_maximised_layout():
    with manager(H(A('analysis'), A('layout'))) as m:
        a, b = tree.leaves(m.workspace().tree)
        m.toggle_maximise(b.uid)
        assert m.reveal('analysis', message=False) is not None
        assert m.workspace().maximised is None


def test_import_collapses_nesting_and_rejects_nan():
    root = tree.from_dict(H(H(A('layout'), A('layout')), A('layout')).to_dict(), {'layout'})
    assert not any(isinstance(p, tree.Split) and isinstance(n, tree.Split) and p.orientation == n.orientation for n, p in tree.walk(root))
    root = H(A('layout'), A('layout'))
    root.ratios = [float('nan'), float('nan')]
    with pytest.raises(ValueError):
        tree.validate(root)


def test_returned_area_goes_back_to_its_slot():
    with manager(tree.hsplit((A('outliner'), .14), (tree.vsplit((A('layout'), .5), (A('image'), .5)), .64), (A('properties'), .22))) as m:
        before = tree.leaf_rects(m.workspace().tree)
        outliner = tree.leaves(m.workspace().tree)[0]
        m.pop_out(outliner.uid)
        m.return_window(m.area_windows[0])
        after = tree.leaf_rects(m.workspace().tree)
        assert set(after) == set(before)
        assert all(all(abs(x - y) < 1e-9 for x, y in zip(before[uid], after[uid])) for uid in before)


def test_resizing_while_popped_out_is_kept_on_return():
    with manager(tree.hsplit((A('outliner'), .14), (A('layout'), .64), (A('properties'), .22))) as m:
        outliner = tree.leaves(m.workspace().tree)[0]
        m.pop_out(outliner.uid)
        root = m.workspace().tree
        tree.resize(root, root.uid, [.3, .7])
        m.return_window(m.area_windows[0])
        ratios = m.workspace().tree.ratios
        # The user's resize of the other two areas survives; the returned area takes its share.
        assert abs(ratios[1] / ratios[2] - .3 / .7) < 1e-9
