"""Read-only structured view of nested results, in place of raw JSON text."""
import math

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QTreeWidget, QTreeWidgetItem, QHeaderView

from .labels import column_label


def _value_text(value):
    if isinstance(value, bool):
        return 'Yes' if value else 'No'
    if isinstance(value, float):
        if not math.isfinite(value):
            return 'unavailable' if math.isnan(value) else ('infinity' if value > 0 else '-infinity')
        return format(value, '.9g')
    if value is None:
        return ''
    return str(value)


class JsonTree(QTreeWidget):
    """Nested dictionaries and lists as an expandable two-column tree.

    Long numeric lists are summarized so a large result stays responsive."""
    LIST_PREVIEW = 64

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setColumnCount(2)
        self.setHeaderLabels(['Field', 'Value'])
        self.header().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.setAlternatingRowColors(True)
        self.setUniformRowHeights(True)
        self.setAccessibleName('Structured result')

    def set_data(self, data, expand=1):
        self.clear()
        self._add(self.invisibleRootItem(), data)
        self.expandToDepth(expand - 1)

    def _add(self, parent, value, depth=0):
        if isinstance(value, dict):
            for key, child in value.items():
                item = QTreeWidgetItem([column_label(key) if isinstance(key, str) else str(key), ''])
                item.setToolTip(0, str(key))
                parent.addChild(item)
                self._fill(item, child, depth)
        elif isinstance(value, (list, tuple)):
            for index, child in enumerate(value[:self.LIST_PREVIEW]):
                item = QTreeWidgetItem([str(index + 1), ''])
                parent.addChild(item)
                self._fill(item, child, depth)
            if len(value) > self.LIST_PREVIEW:
                parent.addChild(QTreeWidgetItem(['…', f'{len(value) - self.LIST_PREVIEW} more entries in the export']))

    def _fill(self, item, value, depth):
        if isinstance(value, (dict, list, tuple)):
            if isinstance(value, (list, tuple)) and value and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value) and len(value) <= 6:
                item.setText(1, ', '.join(_value_text(v) for v in value))
            else:
                item.setText(1, f'{len(value)} entries' if isinstance(value, (list, tuple)) else '')
                if depth < 12:
                    self._add(item, value, depth + 1)
        else:
            item.setText(1, _value_text(value))
            item.setToolTip(1, _value_text(value))
        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
