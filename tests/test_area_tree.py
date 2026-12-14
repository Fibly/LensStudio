"""Area tree model: every operation keeps the tree valid, and saved trees round-trip."""
import json
import random

import pytest

from studio.ui.areas import tree
from studio.ui.areas.tree import area, hsplit, vsplit
from studio.ui.areas.workspaces import default_tree, DEFAULT_NAMES, SIZE_CLASSES, Workspace, size_class

EDITORS = ('layout', 'image', 'outliner', 'properties', 'table', 'analysis', 'optimizer', 'tolerance')


def ratios_ok(root):
    tree.validate(root)
    for node, _ in tree.walk(root):
        if isinstance(node, tree.Split):
            assert abs(sum(node.ratios) - 1) < 1e-9
            assert min(node.ratios) > 0
            assert len(node.children) >= 2
            # Collapsed: no split directly holds a split of the same orientation.
            assert not any(isinstance(c, tree.Split) and c.orientation == node.orientation for c in node.children)


def test_split_inserts_beside_and_collapses_same_orientation():
    root = hsplit((area('outliner'), .2), (area('layout'), .8))
    layout = root.children[1]
    root, new = tree.split(root, layout.uid, 'h', 'image')
    assert [c.editor for c in root.children] == ['outliner', 'layout', 'image']
    assert root.ratios[1] == pytest.approx(.4) and root.ratios[2] == pytest.approx(.4)
    root, stacked = tree.split(root, new, 'v')
    assert isinstance(root.children[2], tree.Split) and root.children[2].orientation == 'v'
    assert tree.find(root, stacked)[0].editor == 'image'
    ratios_ok(root)


def test_close_gives_space_to_neighbour_and_collapses():
    root = hsplit((area('outliner'), .2), (vsplit((area('layout'), .5), (area('image'), .5)), .6), (area('properties'), .2))
    image = root.children[1].children[1]
    root, receiver = tree.close(root, image.uid)
    assert [getattr(c, 'editor', None) for c in root.children] == ['outliner', 'layout', 'properties']
    assert root.ratios[1] == pytest.approx(.6)
    assert tree.find(root, receiver)[0].editor == 'layout'
    with pytest.raises(tree.AreaError):
        tree.close(area('layout'), tree.leaves(area('layout'))[0].uid)


def test_join_only_adjacent_leaves_in_the_same_split():
    root = hsplit((area('a'), .3), (area('b'), .3), (vsplit((area('c'), .5), (area('d'), .5)), .4))
    a, b = root.children[0], root.children[1]
    c = root.children[2].children[0]
    assert tree.joinable(root, a.uid, b.uid)
    assert not tree.joinable(root, a.uid, c.uid)
    root = tree.join(root, a.uid, b.uid)
    assert root.children[0].editor == 'a' and root.ratios[0] == pytest.approx(.6)
    with pytest.raises(tree.AreaError):
        tree.join(root, a.uid, c.uid)


def test_swap_exchanges_editors_and_state():
    root = hsplit((area('layout'), .5), (area('analysis', type='mtf'), .5))
    a, b = root.children
    tree.swap(root, a.uid, b.uid)
    assert (a.editor, b.editor) == ('analysis', 'layout') and a.state == {'type': 'mtf'}


def test_neighbours_ordered_by_shared_edge():
    root = hsplit((area('left'), .5), (vsplit((area('top'), .7), (area('bottom'), .3)), .5))
    left = root.children[0]
    order = [tree.find(root, uid)[0].editor for uid in tree.neighbours(root, left.uid)]
    assert order == ['top', 'bottom']


def test_round_trip_and_rejection_of_bad_documents():
    root = default_tree('Analyze', 'standard')
    data = json.loads(json.dumps(root.to_dict()))
    rebuilt = tree.from_dict(data, set(EDITORS))
    assert rebuilt.to_dict() == root.to_dict()
    bad = [
        {'type': 'split', 'orientation': 'h', 'children': [data]},
        {'type': 'split', 'orientation': 'x', 'children': [data, data]},
        {'type': 'area', 'editor': 'nonexistent'},
        {'type': 'split', 'orientation': 'h', 'ratios': [1, -1], 'children': [{'type': 'area', 'editor': 'layout'}, {'type': 'area', 'editor': 'image'}]},
        {'type': 'area', 'editor': 'layout', 'state': []},
        'not a node',
    ]
    for item in bad:
        with pytest.raises(ValueError):
            tree.from_dict(item, set(EDITORS))
    duplicate = {'type': 'split', 'orientation': 'h', 'children': [{'type': 'area', 'uid': 'x', 'editor': 'layout'}, {'type': 'area', 'uid': 'x', 'editor': 'image'}]}
    with pytest.raises(ValueError):
        tree.from_dict(duplicate, set(EDITORS))


@pytest.mark.parametrize('klass', SIZE_CLASSES)
@pytest.mark.parametrize('name', DEFAULT_NAMES)
def test_default_workspaces_are_valid(name, klass):
    root = default_tree(name, klass)
    ratios_ok(root)
    workspace = Workspace(name, root, name, klass)
    again = Workspace.from_dict(json.loads(json.dumps(workspace.to_dict())), set(EDITORS))
    assert again.tree.to_dict() == root.to_dict()
    for leaf in tree.leaves(root):
        assert leaf.editor in EDITORS


def test_size_classes():
    assert size_class(1366) == 'compact' and size_class(1920) == 'standard' and size_class(2560) == 'wide'


def test_randomised_operation_sequences_keep_the_tree_valid():
    rng = random.Random(20261018)
    for trial in range(60):
        root = default_tree(rng.choice(DEFAULT_NAMES), rng.choice(SIZE_CLASSES))
        history = [root.to_dict()]
        for step in range(40):
            leaves = tree.leaves(root)
            target = rng.choice(leaves).uid
            operation = rng.choice(('split', 'close', 'join', 'swap', 'resize', 'equalize', 'editor', 'undo'))
            try:
                if operation == 'split':
                    root, _ = tree.split(root, target, rng.choice('hv'), rng.choice(EDITORS), rng.uniform(.1, .9), rng.random() < .5)
                elif operation == 'close' and len(leaves) > 1:
                    root, receiver = tree.close(root, target)
                    assert isinstance(tree.find(root, receiver)[0], tree.Leaf)
                elif operation == 'join':
                    candidates = [o for o in tree.neighbours(root, target) if tree.joinable(root, target, o)]
                    if candidates:
                        root = tree.join(root, target, rng.choice(candidates))
                elif operation == 'swap' and len(leaves) > 1:
                    tree.swap(root, target, rng.choice(leaves).uid)
                elif operation == 'resize':
                    splits = [n for n, _ in tree.walk(root) if isinstance(n, tree.Split)]
                    if splits:
                        node = rng.choice(splits)
                        tree.resize(root, node.uid, [rng.uniform(.01, 5) for _ in node.children])
                elif operation == 'equalize':
                    splits = [n for n, _ in tree.walk(root) if isinstance(n, tree.Split)]
                    if splits:
                        node = rng.choice(splits)
                        tree.equalize(root, node.uid, rng.randrange(len(node.children) - 1))
                elif operation == 'editor':
                    tree.set_editor(root, target, rng.choice(EDITORS), {'type': 'spots'})
                elif operation == 'undo' and len(history) > 1:
                    history.pop()
                    root = tree.from_dict(history[-1], set(EDITORS))
                    continue
            except tree.AreaError:
                pass
            ratios_ok(root)
            rects = tree.leaf_rects(root)
            assert sum(w * h for _, _, w, h in rects.values()) == pytest.approx(1)
            history.append(root.to_dict())
            assert tree.from_dict(history[-1], set(EDITORS)).to_dict() == history[-1]
