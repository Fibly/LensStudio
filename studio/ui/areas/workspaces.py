"""Workspaces: saved area trees, switched from the top bar.

The manager owns the workspace list, the area view in the main window,
popped-out area windows, layout Undo, focus, and which area shows each
singleton editor. Workspaces are saved per user as versioned JSON; a version
mismatch or a corrupt file loads the factory defaults and keeps a backup.
"""
import base64
import copy
import math
import json
import time
from PySide6.QtCore import QObject, QEvent, QTimer, Qt, QByteArray
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout
from ...runtime import app_settings
from . import tree
from .tree import area, hsplit, vsplit
from .registry import REGISTRY
from .view import AreaView, AreaWidget, GapHandle

VERSION = 1
DEFAULT_NAMES = ('Layout', 'Design', 'Look', 'Analyze', 'Optimize', 'Tolerance')
SIZE_CLASSES = ('compact', 'standard', 'wide')


def size_class(width):
    return 'compact' if width < 1500 else 'standard' if width <= 2400 else 'wide'


def _tabs(*editors):
    """One area holding several editors as tabs; the first is shown."""
    leaf = area(editors[0][0], **editors[0][1])
    leaf.tabs = [(key, dict(state)) for key, state in editors]
    return leaf


def default_tree(name, klass='standard'):
    """The factory arrangement of a default workspace at a window size class."""
    A = lambda kind: area('analysis', type=kind)
    if klass == 'compact':
        side = lambda tab='lens': _tabs(('properties', {'tab': tab}), ('outliner', {}))
        return {
            'Layout': lambda: hsplit((vsplit((area('layout'), .5), (area('image', mode='render'), .5)), .7), (side('element'), .3)),
            'Design': lambda: hsplit((vsplit((area('layout'), .55), (area('table'), .45)), .7), (_tabs(('outliner', {}), ('properties', {'tab': 'element'})), .3)),
            'Look': lambda: hsplit((area('image', mode='render'), .7), (area('properties', tab='render'), .3)),
            'Analyze': lambda: hsplit((vsplit((hsplit((A('spots'), .5), (A('mtf'), .5)), .5), (hsplit((A('distortion'), .5), (A('field_curvature'), .5)), .5)), .7),
                                      (area('properties', tab='analysis'), .3)),
            'Optimize': lambda: hsplit((area('optimizer'), .45), (vsplit((area('image', mode='render'), .5), (area('properties', tab='optimize'), .5)), .55)),
            'Tolerance': lambda: hsplit((area('tolerance'), .55), (area('properties', tab='lens'), .45)),
        }[name]()
    standard = {
        'Layout': lambda: hsplit((area('outliner'), .14), (vsplit((area('layout'), .55), (area('image', mode='render'), .45)), .64),
                                 (area('properties', tab='element'), .22)),
        'Design': lambda: hsplit((area('outliner'), .14), (vsplit((area('layout'), .6), (area('table'), .4)), .62),
                                 (vsplit((area('image', mode='render'), .3), (area('properties', tab='element'), .7)), .24)),
        'Look': lambda: hsplit((vsplit((hsplit((area('image', mode='render'), .62), (area('image', mode='bokeh'), .38)), .7), (area('layout'), .3)), .78),
                               (area('properties', tab='render'), .22)),
        'Analyze': lambda: hsplit((vsplit((hsplit((A('spots'), .5), (A('mtf'), .5)), .5), (hsplit((A('distortion'), .5), (A('field_curvature'), .5)), .5)), .74),
                                  (vsplit((area('image', mode='render'), .4), (area('properties', tab='analysis'), .6)), .26)),
        'Optimize': lambda: hsplit((area('optimizer'), .36), (vsplit((area('layout'), .5), (area('image', mode='render'), .5)), .40),
                                   (vsplit((A('spots'), .4), (area('properties', tab='optimize'), .6)), .24)),
        'Tolerance': lambda: hsplit((area('tolerance'), .4), (vsplit((area('layout'), .5), (A('monte_carlo'), .5)), .36),
                                    (area('properties', tab='lens'), .24)),
    }
    if klass == 'wide':
        wide = {
            'Layout': lambda: hsplit((area('outliner'), .12), (vsplit((area('layout'), .55), (hsplit((area('image', mode='render'), .55), (area('image', mode='bokeh'), .45)), .45)), .68),
                                     (area('properties', tab='element'), .2)),
            'Look': lambda: hsplit((vsplit((hsplit((area('image', mode='render'), .6), (area('image', mode='bokeh'), .4)), .72),
                                            (hsplit((area('layout'), .6), (A('relative_illumination'), .4)), .28)), .8),
                                   (area('properties', tab='render'), .2)),
            'Analyze': lambda: hsplit((vsplit((hsplit((A('spots'), 1), (A('mtf'), 1), (A('lateral_color'), 1)), .5),
                                               (hsplit((A('distortion'), 1), (A('field_curvature'), 1), (A('relative_illumination'), 1)), .5)), .78),
                                      (vsplit((area('image', mode='render'), .4), (area('properties', tab='analysis'), .6)), .22)),
        }
        if name in wide:
            return wide[name]()
    return standard[name]()


class Workspace:
    def __init__(self, name, root, template=None, klass='standard', customized=False):
        self.name = name
        self.tree = root
        self.template = template if template in DEFAULT_NAMES else None
        self.size_class = klass
        self.customized = customized
        self.maximised = None
        self.windows = []  # popped-out areas: {'leaf': dict, 'return': {...}, 'geometry': str}
        self.owners = {}   # singleton content key -> preferred area uid
        self.undo = []
        self.redo = []

    def to_dict(self):
        return {'name': self.name, 'tree': self.tree.to_dict(), 'template': self.template,
                'size_class': self.size_class, 'customized': self.customized,
                'maximised': self.maximised, 'windows': copy.deepcopy(self.windows), 'owners': dict(self.owners)}

    @classmethod
    def from_dict(cls, data, known):
        if not isinstance(data, dict) or not isinstance(data.get('name'), str) or not data['name'].strip():
            raise ValueError('Workspace needs a name')
        root = tree.from_dict(data.get('tree'), known)
        if len(data['name']) > 64:
            raise ValueError('Workspace names are at most 64 characters')
        workspace = cls(data['name'], root, data.get('template'),
                        data.get('size_class') if data.get('size_class') in SIZE_CLASSES else 'standard',
                        bool(data.get('customized')))
        maximised = data.get('maximised')
        workspace.maximised = maximised if isinstance(tree.find(root, maximised)[0], tree.Leaf) else None
        windows = []
        items = data.get('windows', []) or []
        if not isinstance(items, list):
            raise ValueError('Workspace windows must be a list')
        for window in items:
            if isinstance(window, dict) and isinstance(window.get('leaf'), dict):
                leaf = tree.from_dict(window['leaf'], known)
                info = window.get('return') or {}
                if isinstance(leaf, tree.Leaf) and isinstance(info, dict):
                    windows.append({'id': window.get('id') if isinstance(window.get('id'), str) else tree.new_uid(),
                                    'leaf': leaf.to_dict(), 'return': clean_return(info, known),
                                    'geometry': window.get('geometry') if isinstance(window.get('geometry'), str) else ''})
        workspace.windows = windows
        owners = data.get('owners') or {}
        workspace.owners = {str(k): str(v) for k, v in owners.items()} if isinstance(owners, dict) else {}
        return workspace


MAX_WORKSPACES = 32


def clean_return(info, known):
    """Return metadata from a saved document, keeping only well-formed values."""
    clean = {}
    for key in ('parent', 'neighbour'):
        if isinstance(info.get(key), str):
            clean[key] = info[key]
    if info.get('orientation') in ('h', 'v'):
        clean['orientation'] = info['orientation']
    if isinstance(info.get('index'), int) and not isinstance(info.get('index'), bool):
        clean['index'] = info['index']
    clean['before'] = bool(info.get('before'))

    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0 < value <= 1
    if number(info.get('ratio')):
        clean['ratio'] = float(info['ratio'])
    for key in ('ratios', 'after'):
        values = info.get(key)
        if isinstance(values, list) and values and all(number(v) for v in values):
            clean[key] = [float(v) for v in values]
    if isinstance(info.get('siblings'), list) and all(isinstance(u, str) for u in info['siblings']):
        clean['siblings'] = list(info['siblings'])
    if isinstance(info.get('origin'), dict):
        try:
            tree.from_dict(info['origin'], known)
            clean['origin'] = info['origin']
        except ValueError:
            pass
    return clean


def close_all(origin, uids):
    """The arrangement `origin` with the given areas closed, in order."""
    root = tree.from_dict(origin, set(REGISTRY))
    for uid in uids:
        node, _ = tree.find(root, uid)
        if isinstance(node, tree.Leaf):
            root, _ = tree.close(root, uid)
    return root


class _Events(QObject):
    """Focus follows clicks and keyboard focus into areas; Escape ends picking."""
    def __init__(self, manager):
        super().__init__(manager.window)
        self.manager = manager

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Resize and obj is self.manager.window:
            self.manager.resize_timer.start()
        elif kind == QEvent.MouseButtonPress:
            if isinstance(obj, QWidget):
                self.manager.pressed(obj, event)
                if self.manager.picking and self.manager.pick_target(obj):
                    return True
        elif kind == QEvent.KeyPress and self.manager.picking and event.key() == Qt.Key_Escape:
            self.manager.end_pick()
            return True
        return False


class AreaWindow(QWidget):
    """A popped-out area; closing it returns the area to its workspace."""
    def __init__(self, manager, entry_id):
        super().__init__(manager.window, Qt.Window)
        self.manager = manager
        self.entry_id = entry_id
        self.setObjectName('area_window')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.view = AreaView(manager, popped=True)
        layout.addWidget(self.view)
        self.returning = False

    def changeEvent(self, event):
        super().changeEvent(event)
        # An Image area in this window resumes rendering when the window is restored.
        window = self.manager.window
        if event.type() == QEvent.WindowStateChange and not self.isMinimized() and getattr(window, 'render_paused_hidden', False):
            QTimer.singleShot(0, window.resume_hidden_render)

    def closeEvent(self, event):
        if not self.returning and not self.manager.closing:
            QTimer.singleShot(0, lambda: self.manager.return_window(self))
        super().closeEvent(event)


class WorkspaceManager:
    NAMES = DEFAULT_NAMES

    def __init__(self, window, persist=True):
        self.window = window
        self.settings = app_settings('Workspace') if persist else None
        self.memory = {}
        self.workspaces = []
        self.index = 0
        self.focused = None
        self.picking = None
        self.closing = False
        self.restoring = False
        self.instances = {}
        self.claims = {}
        self.area_windows = []
        self.last_resize = (None, 0.)
        self.parking = QWidget(window)
        self.parking.hide()
        self.view = AreaView(self)
        self.listeners = []
        self.save_timer = QTimer(window)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(800)
        self.save_timer.timeout.connect(self.save)
        self.resize_timer = QTimer(window)
        self.resize_timer.setSingleShot(True)
        self.resize_timer.setInterval(160)
        self.resize_timer.timeout.connect(self.resize_settled)
        self.events = _Events(self)
        QApplication.instance().installEventFilter(self.events)
        QApplication.instance().focusChanged.connect(self.focus_changed)
        self.warning = None

    # Workspaces -----------------------------------------------------------------
    @property
    def current(self):
        return self.workspaces[self.index].name if self.workspaces else None

    def workspace(self, name=None):
        if name is None:
            return self.workspaces[self.index]
        return next((w for w in self.workspaces if w.name == name), None)

    def names(self):
        return [w.name for w in self.workspaces]

    def size_class(self):
        return size_class(max(self.window.width(), 1))

    def factory(self, klass=None):
        klass = klass or self.size_class()
        return [Workspace(name, default_tree(name, klass), name, klass) for name in DEFAULT_NAMES]

    def get(self, key, default=None):
        return self.settings.value(key, default) if self.settings is not None else self.memory.get(key, default)

    def put(self, key, value):
        if self.settings is not None:
            self.settings.setValue(key, value)
        else:
            self.memory[key] = value

    def remove(self, key):
        if self.settings is not None:
            self.settings.remove(key)
        else:
            self.memory.pop(key, None)

    def document(self):
        self.store_states()
        return {'version': VERSION, 'active': self.current, 'workspaces': [w.to_dict() for w in self.workspaces]}

    def load_document(self, data):
        """Workspaces from a saved document; raises ValueError when it cannot be used."""
        if not isinstance(data, dict) or data.get('version') != VERSION:
            raise ValueError('Saved workspaces are from another version')
        items = data.get('workspaces')
        if not isinstance(items, list) or not items or len(items) > MAX_WORKSPACES:
            raise ValueError('Saved workspaces are missing')
        known = set(REGISTRY)
        try:
            workspaces = [Workspace.from_dict(item, known) for item in items]
        except (TypeError, AttributeError, KeyError, RecursionError) as error:
            raise ValueError(f'Saved workspaces are malformed: {error}') from None
        if len({w.name for w in workspaces}) != len(workspaces):
            raise ValueError('Workspace names must be unique')
        active = data.get('active')
        index = next((i for i, w in enumerate(workspaces) if w.name == active), 0)
        return workspaces, index

    def save(self):
        if not self.workspaces or self.restoring:
            return
        self.put('areas/v1/document', json.dumps(self.document()))
        self.put('areas/v1/geometry', bytes(self.window.saveGeometry()).hex())

    def schedule_save(self):
        self.save_timer.start()

    def startup(self, snapshot=None):
        if snapshot is not None:
            return self.restore_startup(snapshot)
        stored = self.get('areas/v1/document')
        loaded = None
        if stored:
            try:
                loaded = self.load_document(json.loads(stored))
            except (ValueError, TypeError, KeyError, json.JSONDecodeError) as error:
                self.put('areas/v1/backup', stored)
                self.warning = f'Saved workspaces could not be loaded ({error}). Default workspaces were opened and the previous workspace settings were backed up.'
        geometry = self.get('areas/v1/geometry')
        if isinstance(geometry, str) and geometry:
            try:
                self.window.restoreGeometry(QByteArray(bytes.fromhex(geometry)))
            except ValueError:
                pass
            if not self.on_screen(self.window.frameGeometry()):
                self.window.resize(1500, 960)
                screen = QGuiApplication.primaryScreen().availableGeometry()
                self.window.move(screen.topLeft())
        self.workspaces, self.index = loaded if loaded else (self.factory(), 0)
        self.apply()
        if self.warning:
            QTimer.singleShot(0, lambda: self.window.statusBar().showMessage(self.warning, 15000))
        return True

    @staticmethod
    def on_screen(rect):
        return any(screen.availableGeometry().intersects(rect) for screen in QGuiApplication.screens())

    def resize_settled(self):
        """Reflow only after the user finishes resizing, never during a draft or popup."""
        if self.closing or not self.workspaces or not self.window.isVisible():
            return
        if not any(ws.template and not ws.customized and ws.size_class != self.size_class()
                   for ws in self.workspaces):
            return
        from PySide6.QtWidgets import QLineEdit, QAbstractSpinBox
        focus = QApplication.focusWidget()
        entry = focus.lineEdit() if isinstance(focus, QAbstractSpinBox) else focus
        editing = (isinstance(entry, QLineEdit) and self.view.isAncestorOf(entry)
                   and (getattr(focus, '_typed', entry.isModified()) or focus.property('error')))
        if (editing or self.picking or QApplication.activePopupWidget() or QApplication.activeModalWidget()
                or getattr(self.window, 'interacting', False)):
            self.resize_timer.start()
            return
        if not self.workspace().maximised:
            self.adapt_size()

    def adapt_size(self):
        """Fit factory layouts while retaining the selected properties, image and analyses."""
        self.resize_timer.stop()
        klass = self.size_class()
        changing = [ws for ws in self.workspaces if ws.template and not ws.customized and ws.size_class != klass]
        if not changing or self.closing:
            return
        active = self.workspace() in changing
        focus = QApplication.focusWidget()
        focused = self.area_of(focus)
        preferred = focused.leaf.editor if focused and self.view.isAncestorOf(focus) else None
        if active:
            self.store_states()
        for workspace in changing:
            old = tree.leaves(workspace.tree)
            root = default_tree(workspace.template, klass)
            new = tree.leaves(root)
            # A compact sidebar stores the inactive editor's state in its tab.
            states = {key: state for leaf in old for key, state in leaf.tabs}
            states.update({leaf.editor: leaf.state for leaf in old})
            for leaf in new:
                if leaf.tabs:
                    leaf.tabs = [(key, dict(states.get(key, state))) for key, state in leaf.tabs]
                    if workspace is self.workspace() and preferred in dict(leaf.tabs):
                        leaf.editor = preferred
                if leaf.editor in ('properties', 'outliner'):
                    leaf.state = dict(states.get(leaf.editor, leaf.state))
            for kind in ('image', 'analysis'):
                sources = [leaf for leaf in old if leaf.editor == kind]
                targets = [leaf for leaf in new if leaf.editor == kind]
                if len(sources) == len(targets):
                    for source, target in zip(sources, targets):
                        target.state.update(source.state)
                elif len(targets) == 1 and sources:
                    source = focused.leaf if focused and focused.leaf in sources else sources[0]
                    targets[0].state.update(source.state)
                elif kind == 'analysis':
                    # Wide Analyze adds a third column. Keep user choices in their original slots.
                    previous = default_tree(workspace.template, workspace.size_class)
                    slots = [leaf.state['type'] for leaf in tree.leaves(previous) if leaf.editor == kind]
                    saved = dict(zip(slots, sources))
                    for target in targets:
                        source = saved.get(target.state.get('type'))
                        if source:
                            target.state.update(source.state)
            self.release_tree(workspace.tree)
            workspace.tree = root
            workspace.size_class = klass
            workspace.owners = {}
            workspace.maximised = None
        if active:
            self.apply()
            from shiboken6 import isValid
            if focus is not None and isValid(focus) and self.view.isAncestorOf(focus) and focus.isVisibleTo(self.window):
                focus.setFocus(Qt.OtherFocusReason)

    # View ---------------------------------------------------------------------------
    def apply(self):
        """Rebuild the view of the current workspace and its popped-out windows."""
        w = self.window
        painting = w.updatesEnabled()
        w.setUpdatesEnabled(False)
        self.restoring = True
        before = getattr(w, 'before_area_rebuild', None)
        kept = before() if before else None
        try:
            self.view.clear(self.parking)
            for window in self.area_windows:
                window.returning = True
                window.view.clear(self.parking)
                window.close()
                window.deleteLater()
            self.area_windows = []
            self.claims = {}
            workspace = self.workspace()
            self.view.build(workspace.tree, workspace.maximised)
            views = [self.view]
            for entry in workspace.windows:
                entry.setdefault('id', tree.new_uid())
                window = AreaWindow(self, entry['id'])
                leaf = tree.from_dict(entry['leaf'], set(REGISTRY))
                window.view.build(leaf)
                window.setWindowTitle(REGISTRY[leaf.editor].title + ' - Lens Studio')
                if entry.get('geometry'):
                    try:
                        window.restoreGeometry(QByteArray(bytes.fromhex(entry['geometry'])))
                    except ValueError:
                        window.resize(900, 600)
                else:
                    window.resize(900, 600)
                self.area_windows.append(window)
                views.append(window.view)
            self.populate(views, workspace)
            for window in self.area_windows:
                if not self.on_screen(window.frameGeometry()):
                    window.move(w.geometry().center() - window.rect().center())
                window.show()
            if self.focused not in self.all_areas():
                self.focused = None
            if self.focused is None:
                self.focused = self.default_focus()
            self.mark_focus()
        finally:
            self.restoring = False
            w.setUpdatesEnabled(painting)
        after = getattr(w, 'after_area_rebuild', None)
        if after:
            after(kept)
        for listener in self.listeners:
            listener()
        # Tab order is set once the arrangement has settled (debounced).
        if getattr(self, 'focus_timer', None) is None:
            self.focus_timer = QTimer(self.view)
            self.focus_timer.setSingleShot(True)
            self.focus_timer.setInterval(250)
            self.focus_timer.timeout.connect(self.order_focus)
        self.focus_timer.start()

    def order_focus(self):
        """Tab moves through the lens strip, then each area left to right and top to bottom,
        its header controls before its content (spec 9)."""
        w = self.window
        if self.closing or not w.isVisible():
            return
        from PySide6.QtWidgets import QAbstractSpinBox, QComboBox
        areas = self.view.areas
        rects = tree.leaf_rects(self.workspace().tree) if self.workspace().maximised is None else {}
        ordered = sorted(areas, key=lambda uid: (round(rects.get(uid, (0, 0))[0], 3), round(rects.get(uid, (0, 0))[1], 3)))
        buckets = {uid: ([], []) for uid in ordered}

        def focusable(widget):
            return (widget.focusPolicy() & Qt.TabFocus and widget.isVisibleTo(w) and widget.isEnabled()
                    and not isinstance(widget.parentWidget(), (QAbstractSpinBox, QComboBox)))
        # Widgets are gathered from their containers; tree order follows the layout order.
        strip = getattr(w, 'lens_strip', None)
        leading = [x for x in strip.findChildren(QWidget)] if strip is not None else []
        leading = [x for x in leading if focusable(x)]
        for uid in ordered:
            area = areas[uid]
            header = getattr(area, 'header', None)
            for widget in area.findChildren(QWidget):
                if focusable(widget) and self.area_of(widget) is area:
                    buckets[uid][0 if header is not None and header.isAncestorOf(widget) else 1].append(widget)
        chain = leading + [item for uid in ordered for part in buckets[uid] for item in part]
        for first, second in zip(chain, chain[1:]):
            QWidget.setTabOrder(first, second)

    def all_areas(self):
        areas = dict(self.view.areas)
        for window in self.area_windows:
            areas.update(window.view.areas)
        return areas

    def default_focus(self):
        areas = self.all_areas()
        if not areas:
            return None
        return max(areas, key=lambda uid: areas[uid].width() * areas[uid].height() if areas[uid].isVisible() else 0)

    def populate(self, views, workspace):
        """Give each area its editor; a singleton goes to one area, the others show a placeholder."""
        rects = tree.leaf_rects(workspace.tree)
        entries = []
        for view in views:
            for uid, widget in view.areas.items():
                share = rects.get(uid, (0, 0, .5, .5))
                entries.append((uid, widget, share[2] * share[3] if view is self.view else 2.))
        live = set()
        # Preferred owners first, then larger areas.
        def order(entry):
            uid, widget, share = entry
            editor = REGISTRY.get(widget.leaf.editor)
            key = editor.content_key(widget.leaf.state) if editor else None
            return (0 if key and workspace.owners.get(key) == uid else 1, -share)
        for uid, widget, _ in sorted(entries, key=order):
            live.add(uid)
            editor = REGISTRY.get(widget.leaf.editor)
            if editor is None:
                widget.show_placeholder('Unknown editor', 'Choose an editor for this area from its header.')
                continue
            if editor.area_controls is not None:
                widget.set_controls(editor.area_controls(self.window, widget))
            else:
                widget.set_controls(None)
            if editor.singleton:
                key = editor.content_key(widget.leaf.state)
                if key in self.claims:
                    widget.show_placeholder(f'{editor.title} is shown in another area',
                                            'Each document has one ' + editor.title.lower() + ' view.',
                                            'Show here', lambda checked=False, u=uid, k=key: self.claim(u, k), editor.icon)
                    continue
                bundle = self.singleton(editor, key, widget.leaf.state)
                self.claims[key] = widget
            else:
                bundle = self.instance(editor, widget.leaf)
            widget.adopt(bundle)
            bundle.restore_state(widget.leaf.state)

    def readopt(self, uid):
        """Give one area the content its new state asks for, leaving the other areas in place.
        Moving every area's widgets out and back restyles them all, which takes a noticeable
        fraction of a second; a full rebuild remains for changes that involve another area."""
        widget = self.all_areas().get(uid)
        editor = REGISTRY.get(widget.leaf.editor) if widget is not None else None
        if editor is None or not editor.singleton or widget.bundle is None:
            self.apply()
            return
        key = editor.content_key(widget.leaf.state)
        old = next((k for k, holder in self.claims.items() if holder is widget), None)
        for other in self.all_areas().values():
            if other is widget:
                continue
            other_editor = REGISTRY.get(other.leaf.editor)
            if other_editor is not None and other_editor.singleton and other_editor.content_key(other.leaf.state) in (key, old):
                self.apply()
                return
        if old == key:
            return
        widget.release_bundle(self.parking)
        if old is not None:
            del self.claims[old]
        widget.set_controls(editor.area_controls(self.window, widget) if editor.area_controls is not None else None)
        bundle = self.singleton(editor, key, widget.leaf.state)
        self.claims[key] = widget
        widget.adopt(bundle)
        bundle.restore_state(widget.leaf.state)
        self.mark_focus()
        for listener in self.listeners:
            listener()

    def singleton(self, editor, key, state):
        bundles = self.window.__dict__.setdefault('bundles', {})
        if key not in bundles:
            bundles[key] = editor.build(self.window, state)
        return bundles[key]

    def instance(self, editor, leaf):
        current = self.instances.get(leaf.uid)
        if current is not None and current[0] == leaf.editor:
            return current[1]
        if current is not None:
            current[1].release()
        bundle = editor.build(self.window, leaf.state)
        self.instances[leaf.uid] = (leaf.editor, bundle)
        return bundle

    def release_tree(self, root):
        for leaf in tree.leaves(root):
            current = self.instances.pop(leaf.uid, None)
            if current is not None:
                current[1].release()
                for widget in (current[1].header, current[1].body):
                    widget.setParent(None)
                    widget.deleteLater()

    def release_windows(self, workspace):
        """Release the editors of a workspace's popped-out areas."""
        for entry in workspace.windows:
            uid = entry.get('leaf', {}).get('uid')
            if uid:
                self.release_leaf(uid)

    def store_states(self):
        """Copy each shown editor's view state into its area."""
        for widget in self.all_areas().values():
            if widget.bundle is not None:
                try:
                    widget.leaf.state.update(widget.bundle.save_state())
                except RuntimeError:
                    pass
        entries = {entry.get('id'): entry for entry in self.workspace().windows}
        for window in self.area_windows:
            entry = entries.get(window.entry_id)
            if entry is not None and window.view.areas:
                leaf = next(iter(window.view.areas.values())).leaf
                entry['leaf'] = leaf.to_dict()
                entry['geometry'] = bytes(window.saveGeometry()).hex()

    def bundle_area(self, key):
        """The area widget currently showing a singleton bundle, if any."""
        widget = self.claims.get(key)
        return widget if widget is not None and widget.bundle is not None else None

    def claim(self, uid, key):
        self.store_states()
        self.workspace().owners[key] = uid
        self.apply()
        self.focus(uid)

    # Focus -------------------------------------------------------------------------
    def area_of(self, widget):
        while widget is not None:
            if isinstance(widget, AreaWidget):
                return widget
            widget = widget.parentWidget()
        return None

    def pressed(self, obj, event):
        area = self.area_of(obj)
        if area is not None and area.uid in self.all_areas() and area.uid != self.focused:
            self.focused = area.uid
            self.mark_focus()

    def focus_changed(self, old, new):
        area = self.area_of(new)
        if area is not None and area.uid in self.all_areas() and area.uid != self.focused:
            self.focused = area.uid
            self.mark_focus()

    def mark_focus(self):
        for uid, widget in self.all_areas().items():
            widget.set_focused(uid == self.focused)

    def focus(self, uid):
        areas = self.all_areas()
        if uid in areas:
            self.focused = uid
            self.mark_focus()
            widget = areas[uid]
            if widget.bundle is not None:
                widget.bundle.body.setFocus(Qt.OtherFocusReason)

    def focused_area(self):
        return self.all_areas().get(self.focused)

    def pointer_over_chrome(self):
        """True when the pointer is over an area header or gap: Undo then acts on the layout."""
        from PySide6.QtGui import QCursor
        widget = QApplication.widgetAt(QCursor.pos())
        while widget is not None:
            if isinstance(widget, GapHandle) or widget.objectName() == 'area_header':
                return True
            if isinstance(widget, AreaWidget):
                return False
            widget = widget.parentWidget()
        return False

    # Layout operations --------------------------------------------------------------
    def checkpoint(self):
        workspace = self.workspace()
        self.store_states()
        workspace.undo.append({'tree': workspace.tree.to_dict(), 'maximised': workspace.maximised,
                               'windows': copy.deepcopy(workspace.windows), 'owners': dict(workspace.owners)})
        del workspace.undo[:-50]
        workspace.redo.clear()
        refresh = getattr(self.window, 'update_undo_actions', None)
        if refresh:
            refresh()

    def changed(self, rebuild=True):
        workspace = self.workspace()
        workspace.customized = True
        tree.validate(workspace.tree)
        if rebuild:
            self.apply()
        self.schedule_save()

    def operate(self, function):
        workspace = self.workspace()
        redo, undo = list(workspace.redo), list(workspace.undo)
        self.last_resize = (None, 0.)
        self.checkpoint()
        snapshot = workspace.undo[-1]
        try:
            result = function(workspace)
            if not tree.within_limits(workspace.tree):
                raise tree.AreaError('This arrangement has as many areas as a workspace can hold.')
        except tree.AreaError as error:
            # A rejected operation changes nothing: arrangement, maximise, windows and both histories.
            workspace.tree = tree.from_dict(snapshot['tree'], set(REGISTRY))
            workspace.maximised = snapshot['maximised']
            workspace.windows = copy.deepcopy(snapshot['windows'])
            workspace.owners = dict(snapshot['owners'])
            workspace.undo, workspace.redo = undo, redo
            refresh = getattr(self.window, 'update_undo_actions', None)
            if refresh:
                refresh()
            self.apply()
            self.window.statusBar().showMessage(str(error), 6000)
            return None
        self.changed()
        return result

    def split(self, uid, orientation):
        def run(workspace):
            workspace.maximised = None
            workspace.tree, new = tree.split(workspace.tree, uid, orientation)
            return new
        new = self.operate(run)
        if new:
            self.focus(new)
        return new

    def close_area(self, uid):
        if uid not in self.view.areas:
            # A popped-out area closes with its window.
            window = next((w for w in self.area_windows if uid in w.view.areas), None)
            if window is not None:
                window.close()
            return
        def run(workspace):
            workspace.maximised = None
            workspace.tree, receiver = tree.close(workspace.tree, uid)
            self.release_leaf(uid)
            return receiver
        receiver = self.operate(run)
        if receiver:
            self.focus(receiver)

    def release_leaf(self, uid):
        current = self.instances.pop(uid, None)
        if current is not None:
            current[1].release()
            for widget in (current[1].header, current[1].body):
                widget.setParent(None)
                widget.deleteLater()

    def join_candidates(self, uid):
        root = self.workspace().tree
        return [other for other in tree.neighbours(root, uid) if tree.joinable(root, uid, other)]

    def join(self, uid, other):
        def run(workspace):
            workspace.maximised = None
            workspace.tree = tree.join(workspace.tree, uid, other)
            self.release_leaf(other)
        self.operate(run)
        self.focus(uid)

    def swap(self, uid, other):
        def run(workspace):
            tree.swap(workspace.tree, uid, other)
            for key, owner in list(workspace.owners.items()):
                workspace.owners[key] = other if owner == uid else uid if owner == other else owner
            a, b = self.instances.pop(uid, None), self.instances.pop(other, None)
            if a is not None:
                self.instances[other] = a
            if b is not None:
                self.instances[uid] = b
        self.operate(run)

    def set_editor(self, uid, key, state=None):
        if key not in REGISTRY:
            return
        leaf, _ = tree.find(self.workspace().tree, uid)
        if isinstance(leaf, tree.Leaf) and state is None:
            if leaf.editor == key:
                return
            for i, (tab, _) in enumerate(leaf.tabs):
                if tab == key:
                    self.show_tab(uid, i)
                    return
        def run(workspace):
            node, _ = tree.find(workspace.tree, uid)
            if node is None:
                for entry in workspace.windows:
                    if entry['leaf'].get('uid') == uid:
                        leaf = entry['leaf']
                        current = dict(leaf.get('state') or {})
                        previous = current.pop('_previous', {})
                        previous[leaf.get('editor')] = current
                        restored = dict(previous.get(key, {}))
                        restored.update(state or {})
                        restored['_previous'] = previous
                        leaf['editor'] = key
                        leaf['state'] = restored
                        leaf.pop('tabs', None)
                self.release_leaf(uid)
                return
            # A different editor keeps the previous editor's view state for switching back.
            node.state.setdefault('_previous', {})
            saved = {k: v for k, v in node.state.items() if k != '_previous'}
            node.state['_previous'][node.editor] = saved
            previous = node.state.pop('_previous')
            restored = dict(previous.get(key, {}))
            restored.update(state or {})
            restored['_previous'] = previous
            node.editor = key
            node.state = restored
            if node.tabs:
                node.tabs = []
            self.release_leaf(uid)
            if REGISTRY[key].singleton:
                workspace.owners[REGISTRY[key].content_key(node.state)] = uid
        self.operate(run)
        self.focus(uid)

    def show_tab(self, uid, index):
        workspace = self.workspace()
        node, _ = tree.find(workspace.tree, uid)
        if not isinstance(node, tree.Leaf) or not 0 <= index < len(node.tabs):
            return
        self.store_states()
        for i, (key, state) in enumerate(node.tabs):
            if key == node.editor:
                node.tabs[i] = (key, dict(node.state))
        key, state = node.tabs[index]
        if key == node.editor:
            return
        # Switching between the two compact side panels need not detach and
        # restyle every editor, or interrupt the active preview.
        widget = self.view.areas.get(uid)
        local = widget is not None and {node.editor, key} == {'properties', 'outliner'}
        self.release_leaf(uid)
        node.editor, node.state = key, dict(state)
        if REGISTRY[key].singleton:
            workspace.owners[REGISTRY[key].content_key(node.state)] = uid
        if local:
            widget.update_title()
            self.readopt(uid)
            if self.focus_timer is not None:
                self.focus_timer.start()
        else:
            self.apply()
        self.focus(uid)
        self.schedule_save()

    def toggle_maximise(self, uid=None):
        uid = uid or self.focused
        workspace = self.workspace()
        if uid is None:
            return
        if workspace.maximised is None and uid not in self.view.areas:
            return
        self.store_states()
        workspace.maximised = None if workspace.maximised else uid
        self.apply()
        self.focus(uid)
        if not workspace.maximised and workspace.size_class != self.size_class():
            self.resize_timer.start()
        self.schedule_save()

    def equalize(self, split_uid, index):
        self.checkpoint()
        tree.equalize(self.workspace().tree, split_uid, index)
        self.workspace().customized = True
        self.view.apply_ratios(self.workspace().tree)
        self.schedule_save()

    def splitter_moved(self, splitter):
        if self.restoring:
            return
        sizes = splitter.sizes()
        if not sum(sizes):
            return
        workspace = self.workspace()
        node, _ = tree.find(workspace.tree, splitter.split_uid)
        if not isinstance(node, tree.Split) or len(sizes) != len(node.children):
            return
        # One Undo step per drag: a resize of the same split within a second continues it.
        uid, when = self.last_resize
        if uid != splitter.split_uid or time.monotonic() - when > 1.:
            self.checkpoint()
        self.last_resize = (splitter.split_uid, time.monotonic())
        node.ratios = tree.normalize([max(1, s) for s in sizes])
        workspace.customized = True
        self.schedule_save()

    def undo_layout(self):
        self._history(self.workspace().undo, self.workspace().redo)

    def redo_layout(self):
        self._history(self.workspace().redo, self.workspace().undo)

    def _history(self, source, target):
        workspace = self.workspace()
        self.last_resize = (None, 0.)
        if not source:
            self.window.statusBar().showMessage('No layout change to undo' if source is workspace.undo else 'No layout change to redo', 4000)
            return
        self.store_states()
        target.append({'tree': workspace.tree.to_dict(), 'maximised': workspace.maximised,
                       'windows': copy.deepcopy(workspace.windows), 'owners': dict(workspace.owners)})
        entry = source.pop()
        before = {leaf.uid for leaf in tree.leaves(workspace.tree)}
        workspace.tree = tree.from_dict(entry['tree'], set(REGISTRY))
        workspace.maximised = entry['maximised']
        workspace.windows = entry['windows']
        workspace.owners = entry['owners']
        after = {leaf.uid for leaf in tree.leaves(workspace.tree)}
        for uid in before - after:
            self.release_leaf(uid)
        self.apply()
        self.schedule_save()

    # Join and swap picking --------------------------------------------------------------
    def begin_pick(self, mode, uid):
        candidates = self.join_candidates(uid) if mode == 'join' else [u for u in self.view.areas if u != uid]
        if not candidates:
            self.window.statusBar().showMessage('No area can be joined with this one. Areas join when they share a full edge.', 6000)
            return
        self.picking = (mode, uid, set(candidates))
        for other, widget in self.view.areas.items():
            widget.set_pick_target(other in candidates)
        self.window.statusBar().showMessage(('Click the area to join with this one.' if mode == 'join' else 'Click the area to swap with this one.') + ' Escape cancels.')

    def pick_target(self, obj):
        area = self.area_of(obj)
        mode, uid, candidates = self.picking
        if area is None or area.uid not in candidates:
            if area is not None:
                return True
            self.end_pick()
            return False
        self.end_pick()
        if mode == 'join':
            self.join(uid, area.uid)
        else:
            self.swap(uid, area.uid)
        return True

    def end_pick(self):
        self.picking = None
        for widget in self.view.areas.values():
            widget.set_pick_target(False)
        self.window.statusBar().clearMessage()

    # Popped-out windows -----------------------------------------------------------------
    def pop_out(self, uid):
        workspace = self.workspace()
        node, parent = tree.find(workspace.tree, uid)
        if not isinstance(node, tree.Leaf):
            return
        if parent is None:
            self.window.statusBar().showMessage('The last area of a workspace stays in the main window.', 6000)
            return
        self.checkpoint()
        self.store_states()
        index = parent.children.index(node)
        neighbour = parent.children[index - 1] if index > 0 else parent.children[index + 1]
        # The slot: the parent split and position, or beside the whole neighbouring node.
        info = {'parent': parent.uid, 'index': index, 'neighbour': neighbour.uid, 'orientation': parent.orientation,
                'before': index == 0, 'ratio': parent.ratios[index],
                'siblings': [c.uid for c in parent.children], 'ratios': list(parent.ratios)}
        origins = [entry['return'].get('origin') for entry in workspace.windows]
        if not workspace.windows:
            info['origin'] = workspace.tree.to_dict()
        elif origins and all(o is not None and o == origins[0] for o in origins):
            info['origin'] = copy.deepcopy(origins[0])
        workspace.maximised = None
        workspace.tree, _ = tree.close(workspace.tree, uid)
        survivor, _ = tree.find(workspace.tree, parent.uid)
        if isinstance(survivor, tree.Split):
            info['after'] = list(survivor.ratios)
        workspace.windows.append({'id': tree.new_uid(), 'leaf': node.to_dict(), 'return': info, 'geometry': ''})
        self.changed()

    def return_window(self, window):
        if window not in self.area_windows:
            return
        workspace = self.workspace()
        index = next((i for i, entry in enumerate(workspace.windows) if entry.get('id') == window.entry_id), None)
        if index is None:
            return
        self.checkpoint()
        snapshot = workspace.undo[-1]
        try:
            self._return(workspace, index)
        except (tree.AreaError, ValueError, TypeError, KeyError) as error:
            # Damaged return data: the area goes beside the largest area instead, and nothing is lost.
            workspace.tree = tree.from_dict(snapshot['tree'], set(REGISTRY))
            workspace.windows = copy.deepcopy(snapshot['windows'])
            entry = workspace.windows.pop(index)
            leaf = tree.from_dict(entry['leaf'], set(REGISTRY))
            node = tree.Leaf(leaf.editor, dict(leaf.state), leaf.uid, leaf.tabs)
            rects = tree.leaf_rects(workspace.tree)
            target = max(rects, key=lambda u: rects[u][2] * rects[u][3])
            workspace.tree = tree.insert_beside(workspace.tree, target, node, 'h', .5)
            self.window.statusBar().showMessage(f'The area returned beside the largest area ({error}).', 6000)
        self.changed()

    def _return(self, workspace, index):
        entry = workspace.windows.pop(index)
        leaf = tree.from_dict(entry['leaf'], set(REGISTRY))
        info = entry.get('return') or {}
        origin = info.get('origin')
        others = [e['leaf'].get('uid') for e in workspace.windows]
        if origin is not None and all(e['return'].get('origin') == origin for e in workspace.windows):
            # Nothing else changed since the first pop-out: rebuild that arrangement without the others.
            popped = [e['leaf'].get('uid') for e in workspace.windows[:index]] + [leaf.uid] + \
                     [e['leaf'].get('uid') for e in workspace.windows[index:]]
            if close_all(origin, popped).to_dict() == workspace.tree.to_dict():
                workspace.tree = close_all(origin, others)
                return
        orientation = info.get('orientation') if info.get('orientation') in ('h', 'v') else 'h'
        ratio = info.get('ratio', .5) if isinstance(info.get('ratio'), (int, float)) else .5
        ratio = min(.98, max(.02, float(ratio)))
        # The same area identity, so its editor keeps its instance and singleton ownership.
        node = tree.Leaf(leaf.editor, dict(leaf.state), leaf.uid, leaf.tabs)
        parent, _ = tree.find(workspace.tree, info.get('parent'))
        neighbour, _ = tree.find(workspace.tree, info.get('neighbour'))
        index = info.get('index', 0) if isinstance(info.get('index'), int) else 0
        if isinstance(parent, tree.Split) and parent.orientation == orientation and 0 <= index <= len(parent.children):
            # Back into the split it left, at its position and share.
            unchanged = ([c.uid for c in parent.children] == [u for u in info.get('siblings', []) if u != node.uid]
                         and isinstance(info.get('after'), list) and len(info['after']) == len(parent.ratios)
                         and all(abs(a - b) < 1e-9 for a, b in zip(info['after'], parent.ratios)))
            parent.ratios = [r * (1 - ratio) for r in parent.ratios]
            parent.children.insert(index, node)
            parent.ratios.insert(index, ratio)
            saved = info.get('ratios')
            try:
                # Nothing else changed in that split: its proportions return exactly.
                exact = unchanged and isinstance(saved, list) and len(saved) == len(parent.children)
                parent.ratios = tree.scale(saved if exact else parent.ratios)
            except ValueError:
                parent.ratios = tree.scale(parent.ratios)
        elif neighbour is not None:
            workspace.tree = tree.insert_beside(workspace.tree, neighbour.uid, node, orientation, ratio, bool(info.get('before')),
                                                limits=(.02, .98))
        else:
            rects = tree.leaf_rects(workspace.tree)
            target = max(rects, key=lambda u: rects[u][2] * rects[u][3])
            workspace.tree = tree.insert_beside(workspace.tree, target, node, orientation, ratio, bool(info.get('before')),
                                                limits=(.02, .98))

    # Workspace list ---------------------------------------------------------------------
    def switch(self, name):
        index = next((i for i, w in enumerate(self.workspaces) if w.name == name), None)
        if index is None:
            raise ValueError('Unknown workspace: ' + name)
        if index == self.index:
            return
        self.end_pick() if self.picking else None
        self.store_states()
        self.index = index
        self.focused = None
        self.apply()
        self.schedule_save()

    def cycle(self, step):
        if self.workspaces:
            self.switch(self.workspaces[(self.index + step) % len(self.workspaces)].name)

    def unique_name(self, base):
        names = set(self.names())
        base = (base.strip() or 'Workspace')[:64]
        if base not in names:
            return base
        number = 2
        while True:
            suffix = f' {number}'
            name = base[:64 - len(suffix)] + suffix
            if name not in names:
                return name
            number += 1

    def add(self, template='duplicate', name=None):
        """Add a workspace from the current one, an empty one or a default."""
        if len(self.workspaces) >= MAX_WORKSPACES:
            self.window.statusBar().showMessage(f'A window holds at most {MAX_WORKSPACES} workspaces.', 6000)
            return None
        self.store_states()
        if template == 'duplicate':
            source = self.workspace()
            workspace = Workspace(self.unique_name(name or source.name), tree.from_dict(self._fresh(source.tree.to_dict()), set(REGISTRY)),
                                  None, source.size_class, True)
        elif template == 'empty':
            workspace = Workspace(self.unique_name(name or 'Workspace'), area('layout'), None, self.size_class(), True)
        elif template in DEFAULT_NAMES:
            workspace = Workspace(self.unique_name(name or template), default_tree(template, self.size_class()), None, self.size_class(), True)
        else:
            raise ValueError('Unknown workspace template')
        self.workspaces.insert(self.index + 1, workspace)
        self.index += 1
        self.apply()
        self.schedule_save()
        return workspace

    @staticmethod
    def _fresh(data):
        """A copy of a tree with new uids."""
        def visit(item):
            item['uid'] = tree.new_uid()
            for child in item.get('children', []):
                visit(child)
            return item
        return visit(copy.deepcopy(data))

    def rename(self, name, new):
        new = (new or '').strip()[:64]
        if not new:
            raise ValueError('Enter a workspace name')
        if new != name and new in self.names():
            raise ValueError('A workspace with that name already exists')
        workspace = self.workspace(name)
        workspace.name = new
        self.schedule_save()
        for listener in self.listeners:
            listener()

    def delete(self, name):
        if len(self.workspaces) == 1:
            raise ValueError('The last workspace cannot be deleted')
        self.store_states()
        workspace = self.workspace(name)
        index = self.workspaces.index(workspace)
        self.release_tree(workspace.tree)
        self.release_windows(workspace)
        self.workspaces.pop(index)
        if index < self.index or self.index >= len(self.workspaces):
            self.index = max(0, self.index - 1)
        self.apply()
        self.schedule_save()

    def move(self, name, position):
        workspace = self.workspace(name)
        current = self.workspace()
        self.workspaces.remove(workspace)
        position = max(0, min(len(self.workspaces), position))
        self.workspaces.insert(position, workspace)
        self.index = self.workspaces.index(current)
        self.schedule_save()
        for listener in self.listeners:
            listener()

    def reset(self, name=None):
        """Restore a workspace's factory arrangement at the current window size."""
        workspace = self.workspace(name)
        self.checkpoint() if workspace is self.workspace() else self.store_states()
        template = workspace.template or 'Layout'
        self.release_tree(workspace.tree)
        self.release_windows(workspace)
        workspace.tree = default_tree(template, self.size_class())
        workspace.size_class = self.size_class()
        workspace.customized = False
        workspace.maximised = None
        workspace.windows = []
        workspace.owners = {}
        self.apply()
        self.schedule_save()

    def restore_factory(self):
        for workspace in self.workspaces:
            self.release_tree(workspace.tree)
            self.release_windows(workspace)
        self.workspaces = self.factory()
        self.index = 0
        self.remove('areas/v1/geometry')
        self.apply()
        w = self.window
        w.layout_mode.setCurrentText('YZ')
        w.lens_view.saved_3d_camera = None
        w.lens_view.view_scale = None
        w.lens_view.selection = [0]
        w.lens_view.index = 0
        w.sensor_selected = False
        w.lens_view.auto_fit = True
        self.save()

    # Startup file -----------------------------------------------------------------------
    def capture_startup(self):
        self.save()
        window = self.window
        camera = window.lens_view.navigation_snapshot() or getattr(window.lens_view, 'saved_3d_camera', None)
        return {'version': 2, 'areas': self.document(), 'geometry': base64.b64encode(bytes(window.saveGeometry())).decode('ascii'),
                'view': {'layout_mode': window.layout_mode.currentText(), 'camera_3d': camera,
                         'selected_uids': [window.p.surfaces[i].uid for i in window.lens_view.selection],
                         'sensor_selected': window.sensor_selected}}

    def restore_startup(self, snapshot):
        restored = False
        if isinstance(snapshot, dict) and snapshot.get('version') == 2:
            try:
                self.workspaces, self.index = self.load_document(snapshot.get('areas'))
                restored = True
            except (ValueError, TypeError, KeyError):
                restored = False
        if not restored:
            self.workspaces, self.index = self.factory(), 0
        geometry = snapshot.get('geometry') if isinstance(snapshot, dict) else None
        if restored and isinstance(geometry, str) and len(geometry) < 131072:
            try:
                self.window.restoreGeometry(QByteArray(base64.b64decode(geometry, validate=True)))
            except ValueError:
                pass
        self.apply()
        if not restored:
            self.restore_factory()
            return False
        view = snapshot.get('view', {})
        if isinstance(view, dict):
            w = self.window
            mode = view.get('layout_mode', 'YZ')
            w.layout_mode.setCurrentText(mode if mode in ('YZ', 'XZ', '3D') else 'YZ')
            camera = view.get('camera_3d')
            if isinstance(camera, dict):
                w.lens_view.saved_3d_camera = camera
                if w.lens_view.view_3d:
                    w.lens_view.restore_navigation(camera)
                identity = w.session.identity

                def settled_camera():
                    if not w.closing and w.session.identity == identity and w.lens_view.view_3d:
                        w.lens_view.restore_navigation(camera)
                QTimer.singleShot(0, w, settled_camera)
            selected = view.get('selected_uids', [])
            if isinstance(selected, list):
                w.lens_view.selection = [i for i, s in enumerate(w.p.surfaces) if s.uid in selected] or [0]
                w.lens_view.index = w.lens_view.selection[0]
            w.sensor_selected = view.get('sensor_selected') is True
        return True

    # Reveal ---------------------------------------------------------------------------------
    def find_area(self, editor, predicate=None, workspace=None):
        workspace = workspace or self.workspace()
        for leaf in tree.leaves(workspace.tree):
            if leaf.editor == editor and (predicate is None or predicate(leaf.state)):
                return leaf.uid
        for entry in workspace.windows if workspace is self.workspace() else ():
            leaf = entry['leaf']
            if leaf.get('editor') == editor and (predicate is None or predicate(leaf.get('state', {}))):
                return leaf.get('uid')
        return None

    def reveal(self, editor, predicate=None, convert=None, message=True):
        """Bring an editor forward in the current workspace.

        Finds an area of the editor (matching `predicate` on its state); else
        changes a convertible area (`convert(leaf)` -> new state) of the same
        editor; else switches to the first workspace that has one. Returns the
        area widget or None.
        """
        uid = self.find_area(editor, predicate)
        # The compact layouts share one area between Outliner and Properties.
        # Activate its other tab before looking in another workspace.
        if uid is None:
            for leaf in tree.leaves(self.workspace().tree):
                index = next((i for i, (key, state) in enumerate(leaf.tabs)
                              if key == editor and key != leaf.editor and (predicate is None or predicate(state))), None)
                if index is not None:
                    self.show_tab(leaf.uid, index)
                    uid = leaf.uid
                    break
        if uid is None and convert is not None:
            for leaf in tree.leaves(self.workspace().tree):
                if leaf.editor == editor:
                    state = convert(leaf)
                    if state is not None:
                        self.store_states()
                        leaf.state.update(state)
                        self.release_leaf(leaf.uid) if not REGISTRY[editor].singleton else None
                        self.apply()
                        uid = leaf.uid
                        break
        if uid is None:
            for workspace in self.workspaces:
                if workspace is self.workspace():
                    continue
                if self.find_area(editor, predicate, workspace):
                    self.switch(workspace.name)
                    uid = self.find_area(editor, predicate)
                    if message:
                        self.window.statusBar().showMessage(f'Switched to the {workspace.name} workspace to show the {REGISTRY[editor].title.lower()} editor.', 6000)
                    break
        if uid is None:
            return None
        areas = self.all_areas()
        if uid not in areas and self.workspace().maximised is not None:
            # Another area is maximised: restore the layout to show this one.
            self.store_states()
            self.workspace().maximised = None
            self.apply()
            areas = self.all_areas()
        widget = areas.get(uid)
        if widget is not None and widget.bundle is None and REGISTRY[editor].singleton:
            self.claim(uid, REGISTRY[editor].content_key(widget.leaf.state))
            widget = self.all_areas().get(uid)
        if widget is not None:
            self.focus(uid)
            window = widget.window()
            if window is not self.window:
                window.raise_()
        return widget

    def editor_visible(self, key):
        """True when a singleton bundle is shown in a visible area."""
        widget = self.bundle_area(key)
        return widget is not None and widget.isVisible()

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.view.discard_cached_shells()
        self.save_timer.stop()
        self.resize_timer.stop()
        app = QApplication.instance()
        app.removeEventFilter(self.events)
        app.focusChanged.disconnect(self.focus_changed)
        self.store_states()
        for window in self.area_windows:
            window.returning = True
            window.close()
