"""A document-backed prescription model with atomic rectangular editing."""

from ..runtime import app_settings
import csv
import io
import math
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt, Signal, QTimer
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QTableView, QApplication, QMenu, QAbstractItemDelegate

HEADERS = [
    "Type",
    "Radius · mm",
    "Following gap · mm",
    "Clear radius · mm",
    "Medium",
    "Conic",
    "A4",
    "A6",
    "A8",
    "A10",
    "Axis · °",
    "Group",
] + [f"A{i}" for i in range(12, 28, 2)]
ATTRIBUTES = {
    0: "kind",
    1: "radius",
    2: "thickness",
    3: "aperture",
    4: "material",
    5: "conic",
    10: "angle",
    11: "group",
}


def value_at(surface, column):
    if column in ATTRIBUTES:
        return getattr(surface, ATTRIBUTES[column])
    return surface.coefficients[column - 6 if column < 12 else column - 8]


def put_cell(project, row, column, text):
    surface = project.surfaces[row]
    try:
        if column in (0, 4, 11):
            value = str(text).strip()
            if column == 0 and value not in ("sphere", "plane", "asphere", "cylinder", "stop"):
                raise ValueError("unsupported surface type")
            if column == 4 and value not in project.materials:
                raise ValueError("unknown medium")
        else:
            text = str(text).strip()
            if text.count(",") == 1 and "." not in text:
                text = text.replace(",", ".")
            value = float(text)
            if not math.isfinite(value):
                raise ValueError("enter a finite value")
            if column == 2 and value < 0:
                raise ValueError("spacing must be nonnegative")
            if column == 3 and value <= 0:
                raise ValueError("clear radius must be positive")
        if column in ATTRIBUTES:
            setattr(surface, ATTRIBUTES[column], value)
        else:
            surface.coefficients[column - 6 if column < 12 else column - 8] = value
    except (TypeError, ValueError) as error:
        raise ValueError(f"Surface {row + 1}, {HEADERS[column]}: {error}") from error


class PrescriptionModel(QAbstractTableModel):
    rejected = Signal(str)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.project = window.p

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.project.surfaces)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(HEADERS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole:
            return HEADERS[section] if orientation == Qt.Horizontal else str(section + 1)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self.project.surfaces):
            return None
        surface = self.project.surfaces[index.row()]
        value = value_at(surface, index.column())
        if role in (Qt.DisplayRole, Qt.EditRole):
            return repr(value) if isinstance(value, float) else str(value)
        if role == Qt.UserRole:
            return surface.uid
        if role == Qt.ToolTipRole:
            power = (
                2 * (index.column() - 6) + 4
                if 6 <= index.column() <= 9
                else 2 * (index.column() - 8) + 4
                if index.column() >= 12
                else None
            )
            return f"Surface {index.row() + 1} · {HEADERS[index.column()]} · {value!r}" + (
                f" · mm^{1 - power}" if power else ""
            )

    def flags(self, index):
        return (
            Qt.ItemIsSelectable | Qt.ItemIsEnabled | Qt.ItemIsEditable if index.isValid() else Qt.NoItemFlags
        )

    def setData(self, index, value, role=Qt.EditRole):
        if role != Qt.EditRole or not index.isValid():
            return False
        return self.apply_rectangle([[str(value)]], index.row(), index.column())

    def set_project(self, project):
        changed = [s.uid for s in self.project.surfaces] != [s.uid for s in project.surfaces]
        if changed:
            self.beginResetModel()
        self.project = project
        if changed:
            self.endResetModel()
        elif self.rowCount():
            self.dataChanged.emit(
                self.index(0, 0),
                self.index(self.rowCount() - 1, self.columnCount() - 1),
                [Qt.DisplayRole, Qt.EditRole],
            )

    def apply_cells(self, cells):
        """Apply (row, logical column, text) edits as one validated Undo step."""
        try:
            if not cells:
                raise ValueError("Nothing to paste")
            project = self.window.p.clone()
            for row, column, text in cells:
                if not (0 <= row < self.rowCount() and 0 <= column < self.columnCount()):
                    raise ValueError("Paste extends beyond the prescription")
                put_cell(project, row, column, text)
            project.validate()
            self.window.commit(project)
            return True
        except (ValueError, TypeError, IndexError) as error:
            self.rejected.emit(str(error))
            return False

    def apply_rectangle(self, rows, start_row, start_column):
        try:
            width = len(rows[0]) if rows else 0
            if not rows or not width or any(len(row) != width for row in rows):
                raise ValueError("Paste must be a nonempty rectangle")
            if (
                min(start_row, start_column) < 0
                or start_row + len(rows) > self.rowCount()
                or start_column + width > self.columnCount()
            ):
                raise ValueError("Paste extends beyond the prescription")
            project = self.window.p.clone()
            for i, row in enumerate(rows):
                for j, text in enumerate(row):
                    put_cell(project, start_row + i, start_column + j, text)
            project.validate()
            self.window.commit(project)
            return True
        except (ValueError, TypeError, IndexError) as error:
            self.rejected.emit(str(error))
            return False


class CellHandle:
    """Compatibility for existing desktop automation, without duplicated cell data."""

    def __init__(self, view, row, column):
        self.view, self.row_index, self.column_index = view, row, column

    def text(self):
        return self.view.model().data(self.view.model().index(self.row_index, self.column_index), Qt.EditRole)

    def setText(self, text):
        return self.view.model().setData(self.view.model().index(self.row_index, self.column_index), text)


class PrescriptionView(QTableView):
    cellClicked = Signal(int, int)
    cellDoubleClicked = Signal(int, int)

    def __init__(self, window):
        super().__init__()
        self.window = window
        self.last_error = ""
        self.setObjectName("prescription")
        self.setModel(PrescriptionModel(window))
        self.model().rejected.connect(self.rejected)
        self.settings = (
            None if "--smoke" in __import__("sys").argv else app_settings("Prescription")
        )
        self.horizontalHeader().setSectionsMovable(True)
        # Axis and group follow the asphere terms, so A4 to A26 read in order.
        for column in (10, 11):
            self.horizontalHeader().moveSection(self.horizontalHeader().visualIndex(column), len(HEADERS) - 1)
        self.shown, self.hidden = set(), set()
        self.model().modelReset.connect(self.update_relevance)
        self.model().dataChanged.connect(self.update_relevance)
        self.update_relevance()
        if self.settings is not None:
            QTimer.singleShot(0, self.restore_columns)
        self.clicked.connect(lambda index: self.cellClicked.emit(index.row(), index.column()))
        self.doubleClicked.connect(lambda index: self.cellDoubleClicked.emit(index.row(), index.column()))
        self.setAccessibleName("Optical prescription")
        self.setAccessibleDescription(
            "Surface rows in optical order. Values retain full precision. Paste a validated rectangle with Control V; one paste is one undo step."
        )
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.column_menu)

    def rejected(self, error):
        self.last_error = error
        self.window.statusBar().showMessage(error)

    def paste_order(self):
        """Columns in display order for copy and paste. Columns hidden only because the
        design does not use them still take pasted values; columns the user hid do not."""
        header = self.horizontalHeader()
        return [header.logicalIndex(v) for v in range(header.count()) if header.logicalIndex(v) not in self.hidden]

    def visible_columns(self):
        """Logical columns in the order the user sees them, hidden ones skipped."""
        header = self.horizontalHeader()
        return [header.logicalIndex(v) for v in range(header.count()) if not self.isColumnHidden(header.logicalIndex(v))]

    def paste_text(self, text, row=None, column=None):
        """Pasted cells fill by position: whole rows in logical column order, other text
        along the visible columns and, when wider, into columns hidden as unused."""
        rows = [r for r in csv.reader(io.StringIO(text.rstrip("\r\n")), delimiter="\t")]
        start_row = self.currentRow() if row is None else row
        start_column = self.currentColumn() if column is None else column
        selected = [i for i in self.selectedIndexes() if not self.isColumnHidden(i.column())]
        if len(rows) == 1 and len(rows[0]) == 1 and len(selected) > 1 and row is None:
            # One copied value fills every selected cell.
            return self.model().apply_cells([(i.row(), i.column(), rows[0][0]) for i in selected])
        if rows and len({len(r) for r in rows}) > 1:
            self.rejected("Paste rows must all have the same number of cells")
            return False
        order = self.visible_columns()
        if start_column in order and any(order.index(start_column) + len(r) > len(order) for r in rows):
            order = self.paste_order()
        if rows and all(len(r) == len(HEADERS) for r in rows):
            # Whole rows carry every column in logical order, so they keep their
            # meaning whatever columns either design shows or how they are arranged.
            order = list(range(len(HEADERS)))
            start_column = 0
        if start_column not in order:
            return self.model().apply_rectangle(rows, start_row, start_column)
        first = order.index(start_column)
        if any(first + len(r) > len(order) for r in rows):
            self.rejected("Paste extends beyond the visible columns")
            return False
        return self.model().apply_cells(
            [(start_row + i, order[first + j], value) for i, r in enumerate(rows) for j, value in enumerate(r)]
        )

    def closeEditor(self, editor, hint):
        # Enter applies the value and moves down, as in a spreadsheet.
        moved = hint == QAbstractItemDelegate.SubmitModelCache
        current = self.currentIndex()
        super().closeEditor(editor, QAbstractItemDelegate.NoHint if moved else hint)
        if moved and current.isValid() and current.row() + 1 < self.model().rowCount():
            self.setCurrentIndex(self.model().index(current.row() + 1, current.column()))

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Paste):
            self.paste_text(QApplication.clipboard().text())
            event.accept()
            return
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace) and self.state() != QTableView.EditingState:
            # Delete clears coefficients, conic and axis to zero and the group to empty.
            cells = [(i.row(), i.column(), "" if i.column() == 11 else "0") for i in self.selectedIndexes()
                     if i.column() in (5, 10, 11) or 6 <= i.column() <= 9 or i.column() >= 12]
            if cells:
                self.model().apply_cells(cells)
            event.accept()
            return
        if event.matches(QKeySequence.Copy):
            indexes = self.selectedIndexes()
            if indexes:
                rows = sorted({i.row() for i in indexes})
                selected = {i.column() for i in indexes}
                columns = [c for c in self.visible_columns() if c in selected]
                if set(self.visible_columns()) <= selected:
                    columns = list(range(len(HEADERS)))
                text = (
                    "\n".join(
                        "\t".join(
                            str(self.model().data(self.model().index(r, c), Qt.EditRole)) for c in columns
                        )
                        for r in rows
                    )
                )
                QApplication.clipboard().setText(text)
            event.accept()
            return
        super().keyPressEvent(event)

    def column_menu(self, pos):
        menu = QMenu(self)
        for title, columns in [
            ("Geometry", range(0, 6)),
            ("Asphere A4 to A10", range(6, 10)),
            ("Axis and group", range(10, 12)),
            ("Asphere A12 to A26", range(12, 20)),
        ]:
            sub = menu.addMenu(title)
            for column in columns:
                action = sub.addAction(HEADERS[column])
                action.setCheckable(True)
                action.setChecked(not self.isColumnHidden(column))
                action.toggled.connect(lambda checked, c=column: self.toggle_column(c, checked))
        menu.exec(self.viewport().mapToGlobal(pos))

    def relevant(self, column):
        """Asphere terms, the cylinder axis and the group appear when the design uses them."""
        surfaces = self.model().project.surfaces
        if 6 <= column <= 9:
            return any(s.kind == "asphere" for s in surfaces)
        if column >= 12:
            index = column - 8
            return any(s.kind == "asphere" and any(s.coefficients[index:]) for s in surfaces)
        if column == 10:
            return any(s.kind == "cylinder" for s in surfaces)
        if column == 11:
            return any(s.group for s in surfaces)
        return True

    def update_relevance(self, *args):
        for column in range(len(HEADERS)):
            visible = column not in self.hidden and (column in self.shown or self.relevant(column))
            if self.isColumnHidden(column) == visible:
                self.setColumnHidden(column, not visible)

    def toggle_column(self, column, visible):
        (self.shown if visible else self.hidden).add(column)
        (self.hidden if visible else self.shown).discard(column)
        self.update_relevance()
        self.save_columns()

    def save_columns(self, *args):
        if self.settings is not None:
            self.settings.setValue("columns/v2", self.horizontalHeader().saveState())
            self.settings.setValue("columns/v2/shown", sorted(self.shown))
            self.settings.setValue("columns/v2/hidden", sorted(self.hidden))

    def restore_columns(self):
        state = self.settings.value("columns/v2")
        if state is not None:
            self.horizontalHeader().restoreState(state)
        for name, target in (("shown", self.shown), ("hidden", self.hidden)):
            value = self.settings.value("columns/v2/" + name) or []
            target.update(int(c) for c in (value if isinstance(value, list) else [value]) if 0 <= int(c) < len(HEADERS))
        self.update_relevance()
        self.horizontalHeader().sectionMoved.connect(self.save_columns)
        self.horizontalHeader().sectionResized.connect(self.save_columns)

    def rowCount(self):
        return self.model().rowCount()

    def columnCount(self):
        return self.model().columnCount()

    def currentRow(self):
        return self.currentIndex().row()

    def currentColumn(self):
        return self.currentIndex().column()

    def item(self, row, column):
        return CellHandle(self, row, column)

    def setCurrentCell(self, row, column):
        self.setCurrentIndex(self.model().index(row, column))

    def setCurrentItem(self, item):
        self.setCurrentCell(item.row_index, item.column_index)

    def editItem(self, item):
        self.edit(self.model().index(item.row_index, item.column_index))

    def visualItemRect(self, item):
        return self.visualRect(self.model().index(item.row_index, item.column_index))
