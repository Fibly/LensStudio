"""Qt view of an area tree: splitters with 2 px gaps and areas with headers."""
from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QSplitterHandle, QToolButton,
    QMenu, QSizePolicy, QWidgetAction, QFrame)
from ..icons import icon
from ..theme import scaled, size, SIZES
from ..kit import Badge, EmptyState
from . import tree
from .registry import REGISTRY, ordered, GROUPS


class GapHandle(QSplitterHandle):
    """The gap between areas; double-click equalizes its two neighbours."""
    def mouseDoubleClickEvent(self, event):
        splitter = self.splitter()
        index = splitter.indexOf(self) - 1
        view = getattr(splitter, 'area_view', None)
        if view is not None and index >= 0:
            view.manager.equalize(splitter.split_uid, index)
        event.accept()


class AreaSplitter(QSplitter):
    def __init__(self, orientation, split_uid, view):
        super().__init__(Qt.Horizontal if orientation == 'h' else Qt.Vertical)
        self.split_uid = split_uid
        self.area_view = view
        self.setChildrenCollapsible(False)
        self.setHandleWidth(scaled(SIZES['area.gap']))
        self.setOpaqueResize(True)
        self.splitterMoved.connect(lambda *_: view.manager.splitter_moved(self))

    def createHandle(self):
        handle = GapHandle(self.orientation(), self)
        handle.setObjectName('area_gap')
        return handle


class AreaWidget(QWidget):
    """One area: header with the editor-type menu and area actions, then the editor."""
    def __init__(self, view, leaf):
        super().__init__()
        self.view = view
        self.leaf = leaf
        self.uid = leaf.uid
        self.bundle = None
        self.setObjectName('area')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setMinimumSize(scaled(SIZES['area.min.width']), scaled(SIZES['area.min.height']))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.header = QWidget()
        self.header.setObjectName('area_header')
        self.header.setAttribute(Qt.WA_StyledBackground, True)
        self.header.setFixedHeight(size('area.header.height'))
        row = QHBoxLayout(self.header)
        row.setContentsMargins(scaled(5), 0, scaled(5), 0)
        row.setSpacing(scaled(4))
        self.editor_button = QToolButton()
        self.editor_button.setObjectName('editor_menu')
        self.editor_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.editor_button.setPopupMode(QToolButton.InstantPopup)
        self.editor_button.setIconSize(QSize(scaled(16), scaled(16)))
        self.editor_menu = QMenu(self.editor_button)
        self.editor_menu.aboutToShow.connect(self.fill_editor_menu)
        self.editor_button.setMenu(self.editor_menu)
        row.addWidget(self.editor_button)
        self.tab_bar = QWidget()
        self.tab_row = QHBoxLayout(self.tab_bar)
        self.tab_row.setContentsMargins(0, 0, 0, 0)
        self.tab_row.setSpacing(0)
        self.tab_bar.hide()
        row.addWidget(self.tab_bar)
        self.controls_slot = QWidget()
        controls = QHBoxLayout(self.controls_slot)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.setSpacing(scaled(4))
        row.addWidget(self.controls_slot)
        self.header_slot = QWidget()
        slot = QHBoxLayout(self.header_slot)
        slot.setContentsMargins(0, 0, 0, 0)
        slot.setSpacing(scaled(4))
        self.header_slot.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.header_slot.setMinimumWidth(0)
        row.addWidget(self.header_slot, 1)
        self.badge = Badge()
        row.addWidget(self.badge)
        self.restore_button = QToolButton()
        self.restore_button.setText('Restore')
        self.restore_button.setToolTip('Restore the workspace layout (Ctrl+Space)')
        self.restore_button.clicked.connect(lambda: view.manager.toggle_maximise(self.uid))
        self.restore_button.hide()
        row.addWidget(self.restore_button)
        self.overflow = QToolButton()
        self.overflow.setObjectName('icon_menu')
        self.overflow.setIcon(icon('more'))
        self.overflow.setToolTip('Area actions')
        self.overflow.setAccessibleName('Area actions')
        self.overflow.setPopupMode(QToolButton.InstantPopup)
        self.overflow_menu = QMenu(self.overflow)
        self.overflow_menu.aboutToShow.connect(self.fill_overflow)
        self.overflow_menu.aboutToHide.connect(self.return_header)
        self.overflow.setMenu(self.overflow_menu)
        row.addWidget(self.overflow)
        outer.addWidget(self.header)
        self.content = QWidget()
        self.content.setObjectName('area_content')
        self.content.setAttribute(Qt.WA_StyledBackground, True)
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(0, 0, 0, 0)
        self.body.setSpacing(0)
        outer.addWidget(self.content, 1)
        self.placeholder = None
        self.fit_level = 0
        self.picking = None
        # Editor header controls that do not fit wait here, rightmost first, and show in the ⋯ menu.
        self.shelf = QWidget(self)
        shelf_row = QHBoxLayout(self.shelf)
        shelf_row.setContentsMargins(0, 0, 0, 0)
        shelf_row.setSpacing(scaled(4))
        self.shelf.hide()
        self.shelved = []
        self.update_title()

    # Editor -----------------------------------------------------------------------
    def editor_type(self):
        return REGISTRY.get(self.leaf.editor)

    def update_title(self):
        editor = self.editor_type()
        title = editor.title if editor else self.leaf.editor
        self.editor_button.setText(title)
        self.editor_button.setIcon(icon(editor.icon if editor else 'layout'))
        purpose = editor.description if editor else title
        self.editor_button.setToolTip(f'{title} · {purpose}\nChoose another editor for this area')
        self.editor_button.setAccessibleName(f'{title} editor type')
        self.setAccessibleName(f'{title} area')
        self.update_tabs()

    def update_tabs(self):
        while self.tab_row.count():
            item = self.tab_row.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
        if not self.leaf.tabs:
            self.tab_bar.hide()
            return
        for index, (key, _) in enumerate(self.leaf.tabs):
            editor = REGISTRY.get(key)
            button = QToolButton()
            button.setObjectName('workspace_tab')
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setChecked(key == self.leaf.editor)
            button.setText(editor.title if editor else key)
            button.setToolTip('Show ' + (editor.title if editor else key) + ' in this area')
            button.clicked.connect(lambda checked=False, i=index: self.view.manager.show_tab(self.uid, i))
            button.setFocusPolicy(Qt.StrongFocus)
            self.tab_row.addWidget(button)
        self.tab_bar.show()

    def fill_editor_menu(self):
        menu = self.editor_menu
        menu.clear()
        menu.setToolTipsVisible(True)
        current = self.leaf.editor
        groups = {}
        for editor in ordered():
            groups.setdefault(editor.group, []).append(editor)
        for group in GROUPS:
            if group not in groups:
                continue
            menu.addSection(group)
            for editor in groups[group]:
                action = menu.addAction(icon(editor.icon), editor.title)
                action.setCheckable(True)
                action.setChecked(editor.key == current)
                if editor.description:
                    action.setToolTip(editor.description)
                action.triggered.connect(lambda checked=False, key=editor.key: self.view.manager.set_editor(self.uid, key))

    def fill_overflow(self):
        menu = self.overflow_menu
        menu.clear()
        manager = self.view.manager
        if self.leaf.tabs and self.tab_bar.isHidden():
            for index, (key, _) in enumerate(self.leaf.tabs):
                editor = REGISTRY.get(key)
                action = menu.addAction(editor.title if editor else key, lambda checked=False, i=index: manager.show_tab(self.uid, i))
                action.setCheckable(True)
                action.setChecked(key == self.leaf.editor)
            menu.addSeparator()
        hidden = [widget for widget, level in ((self.controls_slot, 2), (self.header_slot, 1))
                  if self.fit_level >= level and widget.layout().count()]
        if self.shelved and self.fit_level < 1:
            hidden.append(self.shelf)
        if hidden:
            # Controls that did not fit the header are reachable here.
            holder = QWidgetAction(menu)
            box = QWidget()
            box.setObjectName('area_header')
            layout = QVBoxLayout(box)
            layout.setContentsMargins(scaled(8), scaled(4), scaled(8), scaled(4))
            self.parked_controls = hidden
            for widget in hidden:
                layout.addWidget(widget)
                widget.show()
            holder.setDefaultWidget(box)
            menu.addAction(holder)
            menu.addSeparator()
        maximised = manager.workspace().maximised == self.uid
        entries = [
            ('Split side by side', 'split_h', lambda: manager.split(self.uid, 'h')),
            ('Split stacked', 'split_v', lambda: manager.split(self.uid, 'v')),
            None,
            ('Join with a neighbour…', 'join', lambda: manager.begin_pick('join', self.uid)),
            ('Swap with another area…', 'swap', lambda: manager.begin_pick('swap', self.uid)),
            None,
            ('Restore layout' if maximised else 'Maximise', 'restore' if maximised else 'maximise', lambda: manager.toggle_maximise(self.uid)),
            ('Open in window', 'pop_out', lambda: manager.pop_out(self.uid)),
            None,
            ('Close area', 'close_area', lambda: manager.close_area(self.uid)),
        ]
        for entry in entries:
            if entry is None:
                menu.addSeparator()
                continue
            text, glyph, callback = entry
            action = menu.addAction(icon(glyph), text)
            action.triggered.connect(callback)
            if glyph == 'join':
                action.setEnabled(bool(manager.join_candidates(self.uid)))
            if glyph in ('close_area', 'swap') and len(tree.leaves(manager.workspace().tree)) < 2:
                action.setEnabled(False)
            if glyph == 'maximise':
                action.setShortcut('Ctrl+Space')
            if glyph == 'pop_out' and getattr(self.view, 'popped', False):
                action.setEnabled(False)

    def return_header(self):
        parked = getattr(self, 'parked_controls', None)
        if not parked:
            return
        self.parked_controls = None
        row = self.header.layout()
        row.insertWidget(row.indexOf(self.tab_bar) + 1, self.controls_slot)
        row.insertWidget(row.indexOf(self.controls_slot) + 1, self.header_slot, 1)
        self.shelf.setParent(self)
        self.shelf.hide()
        self.fit_header()

    # Bundle -----------------------------------------------------------------------
    def set_controls(self, widget):
        layout = self.controls_slot.layout()
        while layout.count():
            item = layout.takeAt(0)
            if item.widget():
                # Hidden at once, so the old controls never paint beside the new ones.
                item.widget().hide()
                item.widget().deleteLater()
        if widget is not None:
            layout.addWidget(widget)
        self.fit_header()

    def adopt(self, bundle):
        self.clear_placeholder()
        self.bundle = bundle
        self.header_slot.layout().addWidget(bundle.header)
        self.body.addWidget(bundle.body, 1)
        bundle.header.show()
        bundle.body.show()
        bundle.shown(self)
        # Properties needs room for a label and a readable field; other editors use the area minimum.
        width = SIZES['area.properties.min.width'] if self.leaf.editor == 'properties' else SIZES['area.min.width']
        self.setMinimumWidth(scaled(width))
        self.refresh_status()
        self.fit_header()

    def release_bundle(self, parking):
        bundle = self.bundle
        if bundle is None:
            return None
        self.unshelve()
        self.bundle = None
        for widget in (bundle.header, bundle.body):
            widget.hide()
            widget.setParent(parking)
        bundle.hidden()
        return bundle

    def show_placeholder(self, title, text='', button=None, callback=None, glyph='info'):
        self.clear_placeholder()
        self.placeholder = EmptyState(title, text, button, callback, glyph)
        self.body.addWidget(self.placeholder, 1)

    def clear_placeholder(self):
        if self.placeholder is not None:
            self.placeholder.deleteLater()
            self.body.removeWidget(self.placeholder)
            self.placeholder = None

    def refresh_status(self):
        text, kind = self.bundle.status() if self.bundle is not None else ('', '')
        if self.badge.text() == text and self.badge.kind == kind:
            return
        self.badge.set_state(text, kind or 'stale')
        self.fit_header()

    def set_focused(self, focused):
        value = 'true' if focused else 'false'
        if self.header.property('focused') == value:
            return
        self.header.setProperty('focused', value)
        self.header.style().unpolish(self.header)
        self.header.style().polish(self.header)

    # Size -----------------------------------------------------------------------
    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_header()
        if self.picking is not None:
            self.picking.setGeometry(self.rect())

    def fit_header(self):
        """Header controls give way from the right: the editor's controls go to the
        overflow menu first, then the area controls, then the editor name."""
        if getattr(self, 'parked_controls', None):
            return
        self.unshelve()
        row = self.header.layout()
        margins = row.contentsMargins()
        spacing = row.spacing()
        available = self.width() - margins.left() - margins.right()
        fixed = self.overflow.sizeHint().width() + spacing
        if self.badge.isVisibleTo(self):
            fixed += self.badge.sizeHint().width() + spacing
        if self.restore_button.isVisibleTo(self):
            fixed += self.restore_button.sizeHint().width() + spacing
        if self.leaf.tabs:
            tabs = self.tab_bar.sizeHint().width() + spacing
            show_tabs = fixed + tabs + size('control.height') + spacing <= available
            self.tab_bar.setVisible(show_tabs)
            if show_tabs:
                fixed += tabs
        # An area holding tabs names its editors in the tabs; the menu shows only its icon.
        # Measured without the square marker, which would cap the named width at one control height.
        from ..theme import mark_icon_only
        self.editor_button.setToolButtonStyle(Qt.ToolButtonIconOnly if self.tab_bar.isVisibleTo(self) else Qt.ToolButtonTextBesideIcon)
        mark_icon_only(self.editor_button)
        name = self.editor_button.sizeHint().width() + spacing
        controls = self.controls_slot.sizeHint().width() + spacing if self.controls_slot.layout().count() else 0
        header = self.header_slot.sizeHint().width() if self.header_slot.layout().count() else 0
        # An icon-only editor button is a square of the control height.
        icon_only = size('control.height') + spacing
        # Keep the editor name beside primary controls when trailing tools can move.
        compact_name = False
        if fixed + name + controls + header <= available:
            level = 0
        elif not self.leaf.tabs and self.shelve(available - fixed - name - controls):
            level = 0
        elif fixed + icon_only + controls + header <= available:
            level, compact_name = 0, True
        elif fixed + icon_only + controls <= available and self.shelve(available - fixed - icon_only - controls):
            # The editor header keeps the controls that fit; the rest wait in the ⋯ menu.
            level, compact_name = 0, True
        elif fixed + icon_only + controls <= available:
            level, compact_name = 1, True
        else:
            level, compact_name = 2, fixed + name > available
        if level == 1 and fixed + name + controls <= available:
            compact_name = False
        self.fit_level = level
        self.header_slot.setVisible(level < 1)
        self.controls_slot.setVisible(level < 2 and self.controls_slot.layout().count() > 0)
        if compact_name:
            self.editor_button.setToolButtonStyle(Qt.ToolButtonIconOnly)
        from ..theme import mark_icon_only
        mark_icon_only(self.editor_button)

    def header_items(self):
        """The editor header's own layout and its widgets, in order."""
        header = self.bundle.header if self.bundle is not None else None
        layout = header.layout() if header is not None else None
        if layout is None:
            return None, []
        return layout, [layout.itemAt(i).widget() for i in range(layout.count()) if layout.itemAt(i).widget() is not None]

    def shelve(self, room):
        """Move the editor header's trailing controls to the shelf until the rest fits in room.
        False when not even the first control fits."""
        layout, widgets = self.header_items()
        if layout is None:
            return False
        spacing = layout.spacing()
        shown = [w for w in widgets if not w.isHidden()]
        used = 0
        keep = 0
        for widget in shown:
            width = min(widget.maximumWidth(), widget.sizeHint().width()) + spacing
            if used + width > room:
                break
            used += width
            keep += 1
        if keep == 0:
            return False
        for widget in shown[keep:]:
            self.shelved.append((widget, layout.indexOf(widget)))
        for widget, _ in self.shelved:
            # Reparenting hides a widget; its own visibility is kept so the editor stays in charge of it.
            visible = not widget.isHidden()
            layout.removeWidget(widget)
            self.shelf.layout().addWidget(widget)
            widget.setVisible(visible)
        return True

    def unshelve(self):
        """Return shelved controls to their places in the editor header."""
        if not self.shelved:
            return
        layout, _ = self.header_items()
        shelved, self.shelved = self.shelved, []
        for widget, index in sorted(shelved, key=lambda entry: entry[1]):
            visible = not widget.isHidden()
            self.shelf.layout().removeWidget(widget)
            if layout is not None:
                layout.insertWidget(index, widget)
                widget.setVisible(visible)
            else:
                widget.setParent(None)

    # Picking for Join and Swap ---------------------------------------------------
    def set_pick_target(self, enabled):
        if enabled and self.picking is None:
            self.picking = QFrame(self)
            self.picking.setObjectName('pick_target')
            self.picking.setAttribute(Qt.WA_TransparentForMouseEvents, True)
            self.picking.setGeometry(self.rect())
            self.picking.show()
            self.picking.raise_()
        elif not enabled and self.picking is not None:
            self.picking.deleteLater()
            self.picking = None


class AreaView(QWidget):
    """The area tree of one workspace (or of one popped-out window)."""
    def __init__(self, manager, popped=False):
        super().__init__()
        self.manager = manager
        self.popped = popped
        self.areas = {}
        self.splitters = {}
        self.setObjectName('area_view')
        self.setAttribute(Qt.WA_StyledBackground, True)
        layout = QVBoxLayout(self)
        gap = scaled(SIZES['area.gap'])
        layout.setContentsMargins(gap, 0 if not popped else gap, gap, gap)
        layout.setSpacing(0)
        self.root_widget = None
        self._active_shell_key = None
        self._shell_cache = {}

    @staticmethod
    def shell_key(node):
        """Identify the frames, independently of editor state and split ratios."""
        if isinstance(node, tree.Leaf):
            return ('leaf', node.uid)
        return ('split', node.uid, node.orientation,
                tuple(AreaView.shell_key(child) for child in node.children))

    def discard_cached_shells(self):
        for root, _, _ in self._shell_cache.values():
            root.deleteLater()
        self._shell_cache.clear()

    def clear(self, parking):
        root = self.root_widget
        if root is not None:
            root.hide()
        for widget in self.areas.values():
            widget.editor_menu.close()
            widget.overflow_menu.close()
            widget.return_header()
            widget.release_bundle(parking)
            widget.set_controls(None)
            widget.clear_placeholder()
            widget.set_pick_target(False)
            # An inactive frame must not retain an obsolete tree's document state.
            widget.leaf = tree.Leaf(widget.leaf.editor, uid=widget.uid)
        if root is not None:
            self.layout().removeWidget(root)
            if self._active_shell_key is not None and not self.popped and not self.manager.closing:
                self._shell_cache[self._active_shell_key] = (root, self.areas, self.splitters)
                # Bound both ordinary workspace reuse and repeated layout editing.
                while len(self._shell_cache) > 8 or sum(len(entry[1]) for entry in self._shell_cache.values()) > 64:
                    oldest = next(iter(self._shell_cache))
                    self._shell_cache.pop(oldest)[0].deleteLater()
            else:
                root.deleteLater()
        if self.manager.closing:
            self.discard_cached_shells()
        self.root_widget = None
        self._active_shell_key = None
        self.areas = {}
        self.splitters = {}

    def build(self, root, maximised=None):
        if maximised is not None:
            node, _ = tree.find(root, maximised)
            if isinstance(node, tree.Leaf):
                root = node
        # Fixed dimensions are created at the current scale and density.
        key = (scaled(100), size('area.header.height'), self.shell_key(root))
        restored = self._shell_cache.pop(key, None) if not self.popped else None
        if restored is None:
            self.root_widget = self.make(root)
        else:
            self.root_widget, self.areas, self.splitters = restored
            for node, _ in tree.walk(root):
                if isinstance(node, tree.Leaf):
                    widget = self.areas[node.uid]
                    widget.leaf = node
                    widget.setMinimumWidth(scaled(SIZES['area.min.width']))
                    widget.update_title()
                else:
                    splitter = self.splitters[node.uid]
                    blocked = splitter.blockSignals(True)
                    splitter.setSizes([max(1, round(r * 100000)) for r in node.ratios])
                    for index, ratio in enumerate(node.ratios):
                        splitter.setStretchFactor(index, max(1, round(ratio * 1000)))
                    splitter.blockSignals(blocked)
        # Save before any later tree mutation; clear() may see a changed model.
        self._active_shell_key = key
        self.layout().addWidget(self.root_widget)
        self.root_widget.show()
        for uid, widget in self.areas.items():
            widget.restore_button.setVisible(maximised == uid)

    def make(self, node):
        if isinstance(node, tree.Leaf):
            widget = AreaWidget(self, node)
            self.areas[node.uid] = widget
            return widget
        splitter = AreaSplitter(node.orientation, node.uid, self)
        self.splitters[node.uid] = splitter
        for child in node.children:
            splitter.addWidget(self.make(child))
        splitter.setSizes([max(1, round(r * 100000)) for r in node.ratios])
        for index in range(len(node.children)):
            splitter.setStretchFactor(index, max(1, round(node.ratios[index] * 1000)))
        return splitter

    def apply_ratios(self, root):
        for node, _ in tree.walk(root):
            if isinstance(node, tree.Split) and node.uid in self.splitters:
                splitter = self.splitters[node.uid]
                splitter.blockSignals(True)
                splitter.setSizes([max(1, round(r * 100000)) for r in node.ratios])
                splitter.blockSignals(False)
