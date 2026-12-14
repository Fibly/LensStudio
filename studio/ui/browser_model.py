"""Qt item model with stable domain identities and lightweight tree handles."""

from PySide6.QtCore import QAbstractItemModel, QModelIndex, Qt, Signal, QItemSelectionModel
from PySide6.QtWidgets import QTreeView


class Node:
    def __init__(self, parent, labels):
        self.parent_node = parent if isinstance(parent, Node) else None
        self.view = parent.view if self.parent_node else parent
        self.children = []
        self.label = labels[0]
        self.values = {}
        self.expanded = True
        (self.parent_node.children if self.parent_node else self.view.model().roots).append(self)

    def text(self, column):
        return self.label

    def setIcon(self, column, value):
        self.values[Qt.DecorationRole] = value

    def setData(self, column, role, value):
        self.values[role] = value

    def data(self, column, role):
        return self.values.get(role)

    def setToolTip(self, column, value):
        self.values[Qt.ToolTipRole] = value

    def childCount(self):
        return len(self.children)

    def child(self, index):
        return self.children[index]

    def isExpanded(self):
        return self.view.isExpanded(self.view.indexFromItem(self))

    def setExpanded(self, value):
        self.expanded = value

    def setSelected(self, value):
        self.view.selectionModel().select(
            self.view.indexFromItem(self),
            QItemSelectionModel.Select if value else QItemSelectionModel.Deselect,
        )


class BrowserModel(QAbstractItemModel):
    def __init__(self, parent):
        super().__init__(parent)
        self.roots = []
        self.resetting = False

    def rowCount(self, parent=QModelIndex()):
        return len(parent.internalPointer().children) if parent.isValid() else len(self.roots)

    def columnCount(self, parent=QModelIndex()):
        return 1

    def index(self, row, column, parent=QModelIndex()):
        children = parent.internalPointer().children if parent.isValid() else self.roots
        return (
            self.createIndex(row, column, children[row])
            if column == 0 and 0 <= row < len(children)
            else QModelIndex()
        )

    def parent(self, index):
        if not index.isValid():
            return QModelIndex()
        parent = index.internalPointer().parent_node
        if parent is None:
            return QModelIndex()
        siblings = parent.parent_node.children if parent.parent_node else self.roots
        return self.createIndex(siblings.index(parent), 0, parent)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        node = index.internalPointer()
        return node.label if role in (Qt.DisplayRole, Qt.AccessibleTextRole) else node.values.get(role)

    def flags(self, index):
        return Qt.ItemIsEnabled | Qt.ItemIsSelectable if index.isValid() else Qt.NoItemFlags


class ModelTree(QTreeView):
    itemSelectionChanged = Signal()

    def __init__(self):
        super().__init__()
        self.setModel(BrowserModel(self))
        self.setAccessibleName("Optical document browser")
        self.selectionModel().selectionChanged.connect(lambda *args: self.itemSelectionChanged.emit())
        self.selectionModel().currentChanged.connect(lambda *args: self.itemSelectionChanged.emit())
        self.clicked.connect(lambda *args: self.itemSelectionChanged.emit())

    def setColumnCount(self, count):
        pass

    def topLevelItemCount(self):
        return len(self.model().roots)

    def topLevelItem(self, index):
        return self.model().roots[index]

    def indexFromItem(self, node):
        siblings = node.parent_node.children if node.parent_node else self.model().roots
        return self.model().createIndex(siblings.index(node), 0, node)

    def itemFromIndex(self, index):
        return index.internalPointer() if index.isValid() else None

    def currentItem(self):
        return self.itemFromIndex(self.currentIndex())

    def setCurrentItem(self, node, column=0, flags=QItemSelectionModel.ClearAndSelect):
        self.selectionModel().setCurrentIndex(self.indexFromItem(node), flags)
        self.itemSelectionChanged.emit()

    def selectedItems(self):
        return [index.internalPointer() for index in self.selectionModel().selectedRows()]

    def visualItemRect(self, node):
        return self.visualRect(self.indexFromItem(node))

    def clear(self):
        self.model().beginResetModel()
        self.model().resetting = True
        self.model().roots = []

    def finish_reset(self):
        if self.model().resetting:
            self.model().resetting = False
            self.model().endResetModel()
            self.expandAll()
