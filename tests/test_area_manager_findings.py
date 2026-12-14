"""Area manager regressions found by a randomized stress review: limits, pop-out returns, history and state."""
import copy
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_area_manager import A, H, manager, stub_registry  # noqa: F401  (fixture used implicitly)
from studio.ui.areas import tree
from studio.ui.areas import workspaces as wm


@pytest.mark.parametrize('case', ('workspaces', 'depth'))
def test_generated_layout_survives_restart(case):
    with manager(A('layout')) as m:
        if case == 'workspaces':
            for i in range(40):
                m.add('empty', f'W{i}')
            assert len(m.workspaces) == wm.MAX_WORKSPACES
        else:
            uid = m.workspace().tree.uid
            for i in range(40):
                m.split(uid, 'hv'[i % 2])
            assert tree.depth(m.workspace().tree) <= tree.MAX_DEPTH
        expected = m.document()
        m.save()
        m.startup()
        assert m.document() == expected, m.warning


def test_corrupt_return_metadata_recovers_without_crash():
    root = H(A('analysis'), A('layout'), A('image'))
    uid = root.children[0].uid
    with manager(root) as m:
        m.pop_out(uid)
        data = m.document()
        data['workspaces'][0]['windows'][0]['return']['after'][0] = None
        data['workspaces'][0]['windows'][0]['return']['ratio'] = 'wide'
        m.memory['areas/v1/document'] = json.dumps(data)
        m.startup()
        assert m.area_windows
        m.return_window(m.area_windows[0])
        assert uid in {leaf.uid for leaf in tree.leaves(m.workspace().tree)}
        assert m.workspace().windows == []


def test_resize_after_undo_starts_new_history(monkeypatch):
    root = H(A('layout'), A('image'))
    clock = [100.0]
    monkeypatch.setattr(wm, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
    with manager(root) as m:
        splitter = SimpleNamespace(split_uid=root.uid, sizes=lambda: [3, 7])
        m.splitter_moved(splitter)
        m.undo_layout()
        clock[0] += 0.1
        m.splitter_moved(splitter)
        assert len(m.workspace().undo) == 1
        assert not m.workspace().redo


@pytest.mark.parametrize('case', ('factory', 'bounds', 'multiple', 'reverse'))
def test_pop_return_restores_geometry(case):
    if case == 'factory':
        root = wm.default_tree('Layout', 'wide')
        ids = [tree.leaves(root)[1].uid]
    elif case == 'bounds':
        root = tree.hsplit((A('analysis'), .02), (A('layout'), .98))
        ids = [root.children[0].uid]
    else:
        root = tree.hsplit((A('outliner'), .14), (A('layout'), .64), (A('properties'), .22))
        ids = [n.uid for n in root.children[:2]]
    before = tree.leaf_rects(root)
    with manager(root) as m:
        for uid in ids:
            m.pop_out(uid)
        for uid in (reversed(ids) if case == 'reverse' else ids):
            window = next(w for w in m.area_windows if uid in w.view.areas)
            m.return_window(window)
        after = tree.leaf_rects(m.workspace().tree)
        for uid in before:
            assert after[uid] == pytest.approx(before[uid])


def test_popped_editor_switch_preserves_view_state():
    root = H(A('analysis', {'type': 'mtf'}), A('layout'))
    uid = root.children[0].uid
    with manager(root) as m:
        m.pop_out(uid)
        m.set_editor(uid, 'layout')
        m.set_editor(uid, 'analysis')
        assert m.all_areas()[uid].leaf.state.get('type') == 'mtf'


@pytest.mark.parametrize('operation', ('reset', 'delete'))
def test_removed_popped_instance_is_released(operation):
    root = H(A('analysis'), A('layout'))
    uid = root.children[0].uid
    with manager(root) as m:
        released = []
        m.instances[uid][1].release = lambda: released.append(True)
        m.pop_out(uid)
        if operation == 'reset':
            m.reset()
        else:
            name = m.current
            m.add('empty')
            m.delete(name)
        assert released
        assert uid not in m.instances


def test_adapt_size_does_not_swallow_maximise():
    with manager(wm.default_tree('Layout')) as m:
        w = m.workspace()
        w.template, w.customized, w.size_class = 'Layout', False, 'standard'
        m.window.resize(1920, 1080)
        m.toggle_maximise(tree.leaves(w.tree)[0].uid)
        m.window.resize(1499, 900)
        m.adapt_size()
        uid = tree.leaves(w.tree)[0].uid
        m.toggle_maximise(uid)
        assert set(m.view.areas) == {uid}


@pytest.mark.parametrize('case', ('maximised', 'full_history'))
def test_rejected_operation_is_atomic(case):
    with manager(A('layout')) as m:
        uid = m.workspace().tree.uid
        if case == 'maximised':
            m.toggle_maximise(uid)
        else:
            for i in range(50):
                m.set_editor(uid, 'layout', {'i': i})
        before = copy.deepcopy((m.workspace().to_dict(), m.workspace().undo))
        m.close_area(uid)
        assert (m.workspace().to_dict(), m.workspace().undo) == before


def test_flat_json_string_is_not_deep_state():
    state = {'text': '[' * 16}
    assert tree.checked_state(state) == state
    with pytest.raises(ValueError):
        tree.checked_state({'a': [[[[[[[[[[[[[[[[[1]]]]]]]]]]]]]]]]]})
