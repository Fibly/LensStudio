"""Read-only table models for reports and indexes, with shared Qt selection."""

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QTableView, QAbstractItemView, QApplication


class DataTableModel(QAbstractTableModel):
    def __init__(self, headers=(), rows=(), parent=None):
        super().__init__(parent)
        self.headers = list(headers)
        self.rows = list(rows)

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.headers)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        value = self.rows[index.row()][index.column()]
        if role in (Qt.DisplayRole, Qt.ToolTipRole):
            return format(value, ".9g") if isinstance(value, float) else str(value)
        if role == Qt.EditRole:
            return value

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role == Qt.DisplayRole:
            return self.headers[section] if orientation == Qt.Horizontal else str(section + 1)

    def replace(self, headers, rows):
        self.beginResetModel()
        self.headers = list(headers)
        self.rows = list(rows)
        self.endResetModel()


class DataCell:
    def __init__(self, table, row, column):
        self.table, self.row, self.column = table, row, column

    def text(self):
        return str(self.table.model().data(self.table.model().index(self.row, self.column)))


class DataTable(QTableView):
    def __init__(self, headers=(), parent=None):
        super().__init__(parent)
        self.setModel(DataTableModel(headers, parent=self))
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setAlternatingRowColors(True)
        self.horizontalHeader().setStretchLastSection(True)

    def rowCount(self):
        return self.model().rowCount()

    def columnCount(self):
        return self.model().columnCount()

    def item(self, row, column):
        return DataCell(self, row, column)

    def set_records(self, headers, rows):
        self.model().replace(headers, rows)
        if len(rows) <= 500:  # column fitting reads every cell
            self.resizeColumnsToContents()
            header = self.horizontalHeader()
            metrics = header.fontMetrics()
            for column, text in enumerate(headers):
                width = min(max(header.sectionSize(column), metrics.horizontalAdvance(str(text)) + 28), 360)
                header.resizeSection(column, width)

    def setRowCount(self, count):
        if count == 0:
            self.model().replace(self.model().headers, [])
        else:
            raise ValueError("Use set_records to supply report rows")

    def keyPressEvent(self, event):
        if event.matches(QKeySequence.Copy):
            rows = sorted({i.row() for i in self.selectedIndexes()})
            columns = sorted({i.column() for i in self.selectedIndexes()})
            QApplication.clipboard().setText(
                "\n".join(
                    "\t".join(str(self.model().data(self.model().index(r, c), Qt.EditRole)) for c in columns)
                    for r in rows
                )
            )
            event.accept()
            return
        super().keyPressEvent(event)
