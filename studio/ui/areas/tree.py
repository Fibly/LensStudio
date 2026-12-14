"""Area tree: nested splits whose leaves are areas, each holding one editor.

The model is independent of Qt. A split's orientation is 'h' (children side
by side, left to right) or 'v' (children stacked, top to bottom); its ratios
are positive and sum to one. Every node has a unique uid. Operations mutate
the tree in place and keep it valid; layout Undo keeps whole-tree snapshots.
"""
import copy
import itertools
import json
import math
import uuid

ORIENTATIONS = ('h', 'v')
MIN_RATIO = 0.02


def new_uid():
    return uuid.uuid4().hex[:12]


class Leaf:
    __slots__ = ('uid', 'editor', 'state', 'tabs')

    def __init__(self, editor, state=None, uid=None, tabs=None):
        self.uid = uid or new_uid()
        self.editor = str(editor)
        self.state = dict(state or {})
        # Compact arrangements may hold a second editor as a tab in the header:
        # a list of (editor, state) pairs; the active one is editor/state.
        self.tabs = list(tabs or [])

    def to_dict(self):
        data = {'type': 'area', 'uid': self.uid, 'editor': self.editor, 'state': copy.deepcopy(self.state)}
        if self.tabs:
            data['tabs'] = [{'editor': e, 'state': copy.deepcopy(s)} for e, s in self.tabs]
        return data


class Split:
    __slots__ = ('uid', 'orientation', 'children', 'ratios')

    def __init__(self, orientation, children, ratios=None, uid=None):
        if orientation not in ORIENTATIONS:
            raise ValueError('Split orientation must be h or v')
        self.uid = uid or new_uid()
        self.orientation = orientation
        self.children = list(children)
        self.ratios = scale(ratios if ratios is not None else [1.] * len(self.children))

    def to_dict(self):
        return {'type': 'split', 'uid': self.uid, 'orientation': self.orientation,
                'ratios': list(self.ratios), 'children': [c.to_dict() for c in self.children]}


def scale(ratios):
    """Positive finite ratios scaled to sum to one, keeping their proportions."""
    if not isinstance(ratios, (list, tuple)) or not ratios:
        raise ValueError('Area ratios must be a list of numbers')
    values = []
    for r in ratios:
        if isinstance(r, bool) or not isinstance(r, (int, float)):
            raise ValueError('Area ratios must be numbers')
        values.append(float(r))
    if any(not math.isfinite(v) or v <= 0 for v in values):
        raise ValueError('Area ratios must be positive and finite')
    largest = max(values)
    total = math.fsum(values) if largest < 1e300 else math.inf
    if abs(total - 1) < 1e-12:
        # Already normalized: kept exactly, so saved layouts load back unchanged.
        return values
    values = [v / largest for v in values]  # no overflow for very large finite ratios
    total = math.fsum(values)
    return [v / total for v in values]


def normalize(ratios):
    """Ratios for a sizing operation: scaled, with every share at least MIN_RATIO."""
    values = scale(ratios)
    if min(values) >= MIN_RATIO:
        return values
    if len(values) * MIN_RATIO >= 1:
        return [1 / len(values)] * len(values)
    # Raise small shares to the minimum and take the difference proportionally
    # from the others, until every share is at least the minimum.
    fixed = set()
    while True:
        low = [i for i, v in enumerate(values) if i not in fixed and v < MIN_RATIO]
        if not low:
            break
        fixed.update(low)
        free = [i for i in range(len(values)) if i not in fixed]
        remaining = 1 - MIN_RATIO * len(fixed)
        share = sum(values[i] for i in free)
        for i in fixed:
            values[i] = MIN_RATIO
        for i in free:
            values[i] = values[i] * remaining / share
    return values


# Construction helpers for default workspaces ---------------------------------

def area(editor, **state):
    return Leaf(editor, state)


def hsplit(*pairs):
    """hsplit((node, ratio), ...): children side by side."""
    return Split('h', [n for n, _ in pairs], [r for _, r in pairs])


def vsplit(*pairs):
    """vsplit((node, ratio), ...): children stacked top to bottom."""
    return Split('v', [n for n, _ in pairs], [r for _, r in pairs])


# Queries -----------------------------------------------------------------------

def walk(node, parent=None):
    yield node, parent
    if isinstance(node, Split):
        for child in node.children:
            yield from walk(child, node)


def leaves(node):
    return [n for n, _ in walk(node) if isinstance(n, Leaf)]


def find(root, uid):
    """(node, parent) for a uid, or (None, None)."""
    for node, parent in walk(root):
        if node.uid == uid:
            return node, parent
    return None, None


def leaf_rects(root, rect=(0., 0., 1., 1.)):
    """Normalized (x, y, w, h) of every leaf, keyed by uid."""
    out = {}

    def visit(node, x, y, w, h):
        if isinstance(node, Leaf):
            out[node.uid] = (x, y, w, h)
            return
        offset = 0.
        for child, ratio in zip(node.children, node.ratios):
            if node.orientation == 'h':
                visit(child, x + offset * w, y, ratio * w, h)
            else:
                visit(child, x, y + offset * h, w, ratio * h)
            offset += ratio
    visit(root, *rect)
    return out


def neighbours(root, uid):
    """Leaves that share an edge with the leaf, longest shared edge first."""
    rects = leaf_rects(root)
    if uid not in rects:
        return []
    x, y, w, h = rects[uid]
    eps = 1e-6
    found = []
    for other, (ox, oy, ow, oh) in rects.items():
        if other == uid:
            continue
        shared = 0.
        if abs(ox + ow - x) < eps or abs(x + w - ox) < eps:
            shared = max(0., min(y + h, oy + oh) - max(y, oy))
        elif abs(oy + oh - y) < eps or abs(y + h - oy) < eps:
            shared = max(0., min(x + w, ox + ow) - max(x, ox))
        if shared > eps:
            found.append((shared, other))
    found.sort(key=lambda item: -item[0])
    return [other for _, other in found]


# Operations ----------------------------------------------------------------------

class AreaError(ValueError):
    pass


def split(root, uid, orientation, editor=None, ratio=.5, before=False, state=None):
    """Split a leaf; the new leaf takes `ratio` of its space. Returns (root, new uid)."""
    node, parent = find(root, uid)
    if not isinstance(node, Leaf):
        raise AreaError('Only an area can be split')
    if orientation not in ORIENTATIONS:
        raise AreaError('Split orientation must be h or v')
    ratio = min(.9, max(.1, float(ratio)))
    new = Leaf(editor or node.editor, copy.deepcopy(node.state) if editor is None and state is None else state)
    if parent is not None and parent.orientation == orientation:
        index = parent.children.index(node)
        share = parent.ratios[index]
        parent.ratios[index] = share * (1 - ratio)
        position = index if before else index + 1
        parent.children.insert(position, new)
        parent.ratios.insert(position, share * ratio)
        parent.ratios = normalize(parent.ratios)
        return root, new.uid
    children = [new, node] if before else [node, new]
    ratios = [ratio, 1 - ratio] if before else [1 - ratio, ratio]
    replacement = Split(orientation, children, ratios)
    if parent is None:
        return replacement, new.uid
    index = parent.children.index(node)
    parent.children[index] = replacement
    return root, new.uid


def insert_beside(root, uid, leaf, orientation, ratio=.5, before=False, limits=(.05, .9)):
    """Place a leaf beside any node (an area or a split); it takes `ratio` of that node's space."""
    node, parent = find(root, uid)
    if node is None or orientation not in ORIENTATIONS:
        raise AreaError('No place to insert the area')
    ratio = min(limits[1], max(limits[0], float(ratio)))
    if parent is not None and parent.orientation == orientation:
        index = parent.children.index(node)
        share = parent.ratios[index]
        parent.ratios[index] = share * (1 - ratio)
        position = index if before else index + 1
        parent.children.insert(position, leaf)
        parent.ratios.insert(position, share * ratio)
        parent.ratios = scale(parent.ratios)
        return root
    pair = Split(orientation, [leaf, node] if before else [node, leaf], [ratio, 1 - ratio] if before else [1 - ratio, ratio])
    if parent is None:
        return collapse(pair)
    parent.children[parent.children.index(node)] = pair
    return collapse(root)


def close(root, uid):
    """Remove a leaf; its space goes to the neighbour sharing the longest edge.
    Returns (root, uid of the area that received the space)."""
    node, parent = find(root, uid)
    if not isinstance(node, Leaf):
        raise AreaError('Only an area can be closed')
    if parent is None:
        raise AreaError('The last area cannot be closed')
    index = parent.children.index(node)
    share = parent.ratios[index]
    # Siblings in the same split share a whole edge; the adjacent one with the
    # larger share takes the space, as the longest shared edge.
    candidates = [i for i in (index - 1, index + 1) if 0 <= i < len(parent.children)]
    target = max(candidates, key=lambda i: parent.ratios[i])
    parent.ratios[target] += share
    del parent.children[index]
    del parent.ratios[index]
    receiver = parent.children[target - 1 if target > index else target]
    root = collapse(root)
    receiver_leaf = receiver if isinstance(receiver, Leaf) else leaves(receiver)[0]
    return root, receiver_leaf.uid


def collapse(root):
    """Remove single-child splits and merge nested splits of the same orientation."""
    def fix(node):
        if isinstance(node, Leaf):
            return node
        children, ratios = [], []
        for child, ratio in zip(node.children, node.ratios):
            child = fix(child)
            if isinstance(child, Split) and child.orientation == node.orientation:
                children += child.children
                ratios += [ratio * r for r in child.ratios]
            else:
                children.append(child)
                ratios.append(ratio)
        if len(children) == 1:
            return children[0]
        node.children = children
        node.ratios = scale(ratios)
        return node
    return fix(root)


def joinable(root, uid, other):
    """True when `other` is an area adjacent to `uid` in the same split."""
    node, parent = find(root, uid)
    target, target_parent = find(root, other)
    if not isinstance(node, Leaf) or not isinstance(target, Leaf) or parent is None or parent is not target_parent:
        return False
    return abs(parent.children.index(node) - parent.children.index(target)) == 1


def join(root, uid, other):
    """The area `uid` absorbs its adjacent area `other`. Returns root."""
    if not joinable(root, uid, other):
        raise AreaError('Areas can be joined only with an adjacent area that shares a full edge')
    node, parent = find(root, uid)
    target, _ = find(root, other)
    i, j = parent.children.index(node), parent.children.index(target)
    parent.ratios[i] += parent.ratios[j]
    del parent.children[j]
    del parent.ratios[j]
    return collapse(root)


def swap(root, uid, other):
    a, _ = find(root, uid)
    b, _ = find(root, other)
    if not isinstance(a, Leaf) or not isinstance(b, Leaf):
        raise AreaError('Only areas can be swapped')
    a.editor, b.editor = b.editor, a.editor
    a.state, b.state = b.state, a.state
    a.tabs, b.tabs = b.tabs, a.tabs
    return root


def resize(root, uid, ratios):
    node, _ = find(root, uid)
    if not isinstance(node, Split) or len(ratios) != len(node.children):
        raise AreaError('Resize needs one ratio per child of a split')
    node.ratios = normalize(ratios)
    return root


def equalize(root, uid, index):
    """Make the two children either side of a handle equal (double-click on a gap)."""
    node, _ = find(root, uid)
    if not isinstance(node, Split) or not 0 <= index < len(node.children) - 1:
        raise AreaError('No handle at that position')
    total = node.ratios[index] + node.ratios[index + 1]
    node.ratios[index] = node.ratios[index + 1] = total / 2
    return root


def set_editor(root, uid, editor, state=None):
    node, _ = find(root, uid)
    if not isinstance(node, Leaf):
        raise AreaError('Only an area holds an editor')
    if not isinstance(editor, str) or not editor:
        raise AreaError('An editor needs a name')
    if state is not None and not isinstance(state, dict):
        raise AreaError('Editor state must be an object')
    node.editor = editor
    node.state = dict(state or {})
    return root


# Serialization and validation -------------------------------------------------------

MAX_NODES = 256
MAX_DEPTH = 32


def depth(root):
    """Nesting depth of splits; a single area has depth 0."""
    return max((level for _, level in _levels(root)), default=0)


def _levels(root):
    stack = [(root, 0)]
    while stack:
        node, level = stack.pop()
        yield node, level
        if isinstance(node, Split):
            stack.extend((child, level + 1) for child in node.children)


def within_limits(root):
    """Whether a saved document can hold this tree (the loader's node and depth limits)."""
    count = sum(1 for _ in _levels(root))
    return count <= MAX_NODES and depth(root) <= MAX_DEPTH


def from_dict(data, known_editors=None):
    """Rebuild and validate a tree; raises ValueError for anything malformed."""
    count = itertools.count()
    seen = set()

    def build(item, depth):
        if next(count) > MAX_NODES or depth > MAX_DEPTH:
            raise ValueError('Area tree is too large')
        if not isinstance(item, dict):
            raise ValueError('Area node must be an object')
        uid = item.get('uid') or new_uid()
        if not isinstance(uid, str) or uid in seen:
            raise ValueError('Area uids must be unique strings')
        seen.add(uid)
        kind = item.get('type')
        if kind == 'area':
            editor = item.get('editor')
            if not isinstance(editor, str) or (known_editors is not None and editor not in known_editors):
                raise ValueError(f'Unknown editor: {editor!r}')
            state = checked_state(item.get('state', {}))
            tabs = []
            items = item.get('tabs', []) or []
            if not isinstance(items, list):
                raise ValueError('Area tabs must be a list')
            for tab in items:
                if not isinstance(tab, dict) or not isinstance(tab.get('editor'), str):
                    raise ValueError('Area tab must name an editor')
                if known_editors is not None and tab['editor'] not in known_editors:
                    raise ValueError(f'Unknown editor: {tab["editor"]!r}')
                tabs.append((tab['editor'], checked_state(tab.get('state') or {})))
            return Leaf(editor, state, uid, tabs)
        if kind == 'split':
            children = item.get('children')
            if not isinstance(children, list) or len(children) < 2:
                raise ValueError('A split needs at least two children')
            ratios = item.get('ratios', [1.] * len(children))
            if not isinstance(ratios, list) or len(ratios) != len(children):
                raise ValueError('A split needs one ratio per child')
            return Split(item.get('orientation'), [build(c, depth + 1) for c in children], ratios, uid)
        raise ValueError(f'Unknown area node type: {kind!r}')
    try:
        result = collapse(build(data, 0))
        validate(result)
        return result
    except (TypeError, AttributeError, RecursionError, OverflowError) as error:
        raise ValueError(f'Malformed area tree: {error}') from None


MAX_STATE = 65536


def checked_state(state):
    """A copy of an editor state: a JSON object of bounded size and depth."""
    if not isinstance(state, dict):
        raise ValueError('Area state must be an object')
    try:
        text = json.dumps(state)
    except (TypeError, ValueError, RecursionError, OverflowError):
        raise ValueError('Area state must be plain JSON') from None
    if len(text) > MAX_STATE:
        raise ValueError('Area state is too large')
    copy = json.loads(text)
    # Depth of containers; brackets inside strings do not count.
    deepest, stack = 0, [(copy, 1)]
    while stack:
        value, level = stack.pop()
        deepest = max(deepest, level)
        if level > 16:
            raise ValueError('Area state is nested too deeply')
        children = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
        stack.extend((child, level + 1) for child in children if isinstance(child, (dict, list)))
    return copy


def validate(root):
    seen = set()
    for node, _ in walk(root):
        if node.uid in seen:
            raise ValueError('Duplicate area uid')
        seen.add(node.uid)
        if isinstance(node, Split):
            if len(node.children) < 2 or len(node.ratios) != len(node.children):
                raise ValueError('Malformed split')
            if not all(isinstance(r, float) and math.isfinite(r) and r > 0 for r in node.ratios) or abs(math.fsum(node.ratios) - 1) > 1e-6:
                raise ValueError('Split ratios must be positive, finite and sum to one')
            if any(isinstance(child, Split) and child.orientation == node.orientation for child in node.children):
                raise ValueError('A split cannot hold a split of the same orientation')
    return True


def clone(root):
    return from_dict(root.to_dict())
