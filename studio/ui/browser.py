"""Outliner: the lens as elements, surfaces, groups, stop and sensor, synchronized with the selection."""
from PySide6.QtCore import Qt, QSignalBlocker, QItemSelectionModel
from PySide6.QtWidgets import QAbstractItemView, QMenu, QLineEdit, QToolButton, QLabel
from .browser_model import ModelTree, Node as QTreeWidgetItem
from .icons import icon
from ..runtime import app_settings


class LensBrowser(ModelTree):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.setObjectName('lens_browser')
        self.setAccessibleName('Outliner')
        self.setHeaderHidden(True)
        self.setIndentation(14)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setColumnCount(1)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.context_menu)
        self.itemSelectionChanged.connect(self.selection_changed)
        self.items = {}
        self.elements = {}
        self.key = None
        self.no_results = QLabel('No matching items. Clear the filter to show the full lens.', self.viewport())
        self.no_results.setObjectName('muted')
        self.no_results.setWordWrap(True)
        self.no_results.setAlignment(Qt.AlignCenter)
        self.no_results.hide()
        self.filter_edit = QLineEdit()
        self.filter_edit.setObjectName('search')
        self.filter_edit.setPlaceholderText('Filter')
        self.filter_edit.setClearButtonEnabled(True)
        self.filter_edit.setAccessibleName('Filter the outliner')
        from .theme import scaled
        self.filter_edit.setFixedWidth(scaled(80))
        self.filter_edit.textChanged.connect(self.apply_filter)
        self.surfaces_toggle = QToolButton()
        self.surfaces_toggle.setText('Surfaces')
        self.surfaces_toggle.setCheckable(True)
        self.surfaces_toggle.setToolTip('Show the surfaces of each element')
        self.surfaces_toggle.setChecked(app_settings('Editor').value('outliner_surfaces', True, type=bool))
        self.surfaces_toggle.toggled.connect(self.show_surfaces)

    def surface_item(self, uid):
        return self.items.get(uid)

    def sync(self, p, selection, index, sensor=False):
        blocker = QSignalBlocker(self)
        key = (p.name, p.stop_uid, tuple((s.uid, s.kind, s.group, s.material, round(s.thickness, 6)) for s in p.surfaces))
        if key != self.key:
            self.clear()
            self.items = {}
            self.elements = {}
            root = QTreeWidgetItem(self, [p.name])
            root.setIcon(0, icon('lens'))
            root.setData(0, Qt.UserRole, 'system')
            root.setToolTip(0, 'Lens: format, focus and aperture are in Properties > Lens')
            self.root_item = root
            groups = {}
            element = None
            number = 0
            for i, surface in enumerate(p.surfaces):
                parent = root
                if surface.group:
                    # Group runs follow prescription order, including disjoint named runs.
                    if i == 0 or p.surfaces[i - 1].group != surface.group:
                        parent = QTreeWidgetItem(root, [surface.group])
                        parent.setIcon(0, icon('group'))
                        parent.setData(0, Qt.UserRole, 'group:' + surface.uid)
                        groups[surface.group] = parent
                    else:
                        parent = groups[surface.group]
                stop = surface.kind == 'stop' or surface.uid == p.stop_uid
                glass = surface.material != 'Air' and i + 1 < len(p.surfaces)
                if glass:
                    # A glass surface starts an element; its back surface follows it, unless
                    # the back surface is cemented and starts the next element.
                    number += 1
                    element = QTreeWidgetItem(parent, [f'Element {number} · {surface.material} · {surface.thickness:.4g} mm'])
                    element.setIcon(0, icon('element'))
                    element.setData(0, Qt.UserRole, 'element:' + surface.uid)
                    element.setToolTip(0, f'Element {number}: surfaces {i + 1} and {i + 2}, {surface.material}, center thickness {surface.thickness:.6g} mm')
                    self.elements[surface.uid] = (element, [i, i + 1])
                    holder = element
                elif element is not None and i > 0 and p.surfaces[i - 1].material != 'Air' and self.elements.get(p.surfaces[i - 1].uid, (None, []))[0] is element:
                    holder = element
                else:
                    holder = parent
                    element = None
                label = f'{i + 1:02d}   {surface.kind.title()}' + ('  ·  Stop' if stop and surface.kind != 'stop' else '')
                item = QTreeWidgetItem(holder, [label])
                item.setIcon(0, icon('stop' if stop else 'surface'))
                item.setData(0, Qt.UserRole, surface.uid)
                item.setToolTip(0, f'Surface {i + 1} · following medium: {surface.material}')
                self.items[surface.uid] = item
                if not glass and holder is element:
                    element = None
            self.sensor_item = QTreeWidgetItem(root, ['Sensor'])
            self.sensor_item.setIcon(0, icon('sensor'))
            self.sensor_item.setData(0, Qt.UserRole, 'sensor')
            self.sensor_item.setToolTip(0, 'Sensor: gap, format and focus offset are in Properties > Lens')
            self.key = key
            self.finish_reset()
            self.show_surfaces(self.surfaces_toggle.isChecked(), save=False)
            self.apply_filter(self.filter_edit.text())
        self.clearSelection()
        if sensor:
            current = self.currentItem()
            target = self.root_item if current and current.data(0, Qt.UserRole) == 'system' else self.sensor_item
            self.setCurrentItem(target)
            target.setSelected(True)
            del blocker
            return
        chosen = set(selection)
        for i in selection:
            if 0 <= i < len(p.surfaces):
                self.items[p.surfaces[i].uid].setSelected(True)
        # With surfaces hidden, an element reads as selected when its surfaces are.
        for element, indices in self.elements.values():
            if all(j in chosen for j in indices) and not self.surfaces_toggle.isChecked():
                element.setSelected(True)
        if not sensor and 0 <= index < len(p.surfaces):
            self.setCurrentItem(self.items[p.surfaces[index].uid], 0, QItemSelectionModel.NoUpdate)
        del blocker

    def show_surfaces(self, visible, save=True):
        if save:
            app_settings('Editor').setValue('outliner_surfaces', bool(visible))
        for element, _ in self.elements.values():
            self.setExpanded(self.indexFromItem(element), bool(visible))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.no_results.setGeometry(self.viewport().rect().adjusted(10, 0, -10, 0))

    def apply_filter(self, text):
        term = (text or '').strip().casefold()

        def visit(node):
            children = [visit(child) for child in node.children]
            match = not term or term in node.label.casefold() or any(children)
            index = self.indexFromItem(node)
            self.setRowHidden(index.row(), index.parent(), not match)
            return match
        matches = [visit(root) for root in self.model().roots]
        self.no_results.setVisible(bool(term) and not any(matches))
        if term:
            self.expandAll()
        else:
            self.show_surfaces(self.surfaces_toggle.isChecked(), save=False)

    def show_selection_properties(self, tab):
        w = self.window
        w.properties.show_tab(tab)
        # In compact layouts the Outliner and Properties share an area.
        # Keep the selection without forcing the user out of the tree.
        manager = getattr(w, 'workspaces', None)
        area = manager.bundle_area('outliner') if manager else None
        if area is not None:
            for key, state in area.leaf.tabs:
                if key == 'properties':
                    state['tab'] = w.properties.current

    def selection_changed(self):
        w = self.window
        if w.loading:
            return
        item = self.currentItem()
        if not item:
            return
        uid = item.data(0, Qt.UserRole)
        if uid in ('sensor', 'system'):
            self.show_selection_properties('lens')
            w.sensor_selected = True
            w.selection_group.setEnabled(False)
            w.refresh_ui()
            from .properties import sync_properties
            sync_properties(w)
            return
        ids = {s.uid: i for i, s in enumerate(w.p.surfaces)}
        selected = []
        for node in self.selectedItems():
            value = node.data(0, Qt.UserRole)
            if value in ids:
                selected.append(ids[value])
            elif value and value.startswith('element:') and value[8:] in self.elements:
                selected += self.elements[value[8:]][1]
        if uid and uid.startswith('group:'):
            def members(node):
                found = []
                for child in node.children:
                    value = child.data(0, Qt.UserRole)
                    found += [ids[value]] if value in ids else members(child)
                return found
            selected = members(item)
        if uid and uid.startswith('element:') and uid[8:] in self.elements:
            selected = sorted(set(selected) | set(self.elements[uid[8:]][1]))
            uid = uid[8:]
        if not selected:
            return
        selected = sorted(set(selected))
        surface_tab = w.properties.current == 'surface'
        w.sensor_selected = False
        w.selection_group.setEnabled(True)
        w.lens_view.selection = selected
        w.select_surface(ids.get(uid, selected[0]))
        # The sensor has no surface or element tab. Refresh applicability
        # before choosing the editor for the newly selected surface.
        self.show_selection_properties('surface' if surface_tab or 'element' not in w.properties.applicable else 'element')

    def context_menu(self, pos):
        menu = QMenu(self)
        for key in ('insert_element', 'duplicate', 'delete', 'group', 'ungroup', 'reorder', 'set_stop'):
            menu.addAction(self.window.commands[key])
        menu.exec(self.viewport().mapToGlobal(pos))
