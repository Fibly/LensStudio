"""Shared interface components (design specification section 2).

Number fields are PrecisionSpin from controls (scrub, expressions, units,
display precision); this module adds the layout and state components that
editors, Properties and global windows share.
"""
from PySide6.QtCore import Qt, Signal, QSize, QRect, QPoint
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QFormLayout, QLabel, QToolButton,
    QPushButton, QSizePolicy, QProgressBar, QFrame, QLayout)
from ..icons import icon
from ..theme import scaled


class Section(QFrame):
    """A panel: a heading with a collapse chevron, followed by property rows."""
    toggled = Signal(bool)

    def __init__(self, title, parent=None, collapsed=False, key=None):
        super().__init__(parent)
        self.setObjectName('section')
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.key = key or title
        outer = QVBoxLayout(self)
        outer.setContentsMargins(scaled(6), scaled(2), scaled(10), scaled(8))
        outer.setSpacing(scaled(2))
        self.button = QToolButton()
        self.button.setObjectName('section_toggle')
        self.button.setText(title)
        self.button.setCheckable(True)
        self.button.setChecked(not collapsed)
        self.button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        # Icon chevrons scale with the interface; Qt's built-in arrows stay small.
        self.button.setIcon(icon('chevron_down' if not collapsed else 'chevron'))
        self.button.setIconSize(QSize(scaled(12), scaled(12)))
        self.button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.button.toggled.connect(self.set_expanded)
        self.button.setAccessibleName(title + ' section')
        outer.addWidget(self.button)
        self.body = QWidget()
        self.form = QFormLayout(self.body)
        self.form.setContentsMargins(scaled(4), 0, 0, 0)
        self.form.setHorizontalSpacing(scaled(10))
        self.form.setVerticalSpacing(scaled(5))
        self.form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        outer.addWidget(self.body)
        self.body.setVisible(not collapsed)
        self.title = title

    def set_expanded(self, expanded):
        self.button.blockSignals(True)
        self.button.setChecked(expanded)
        self.button.blockSignals(False)
        self.button.setIcon(icon('chevron_down' if expanded else 'chevron'))
        self.body.setVisible(expanded)
        self.toggled.emit(expanded)

    def setTitle(self, title):
        self.title = title
        self.button.setText(title)
        self.button.setAccessibleName(title + ' section')

    def row(self, label, control, details=None, tooltip=None):
        """A property row: label, control and an optional always-visible details line."""
        caption = QLabel(label) if isinstance(label, str) else label
        if isinstance(caption, QLabel):
            caption.setBuddy(control)
            caption.setObjectName('property_label')
        if tooltip:
            hint = control.toolTip()
            control.setToolTip(tooltip + ('\n' + hint if hint and hint != tooltip else ''))
            if isinstance(caption, QLabel):
                caption.setToolTip(tooltip)
        from PySide6.QtWidgets import QCheckBox
        if isinstance(control, QCheckBox):
            # Level with the label beside it.
            from ..theme import size
            control.setMinimumHeight(size('control.height'))
        from ..controls import PrecisionSpin
        if details or isinstance(control, PrecisionSpin):
            # Keep the correction in the form until the entry changes or is cancelled.
            note = QLabel(details or '')
            if not details:
                note.hide()
            note.setObjectName('details')
            note.setWordWrap(True)
            cell = QWidget()
            cell.setObjectName('property_cell')
            column = QVBoxLayout(cell)
            column.setContentsMargins(0, 0, 0, scaled(2))
            column.setSpacing(scaled(3))
            column.addWidget(control)
            column.addWidget(note)
            self.form.addRow(caption, cell)
            control.setProperty('details_label', note)
            if isinstance(control, PrecisionSpin):
                def validation(message):
                    note.setProperty('invalid', bool(message))
                    note.style().unpolish(note)
                    note.style().polish(note)
                    note.setText(message or details or '')
                    note.setVisible(bool(message or details))
                    if message:
                        from PySide6.QtWidgets import QScrollArea
                        from PySide6.QtCore import QTimer
                        def reveal():
                            parent = note.parentWidget()
                            while parent and not isinstance(parent, QScrollArea):
                                parent = parent.parentWidget()
                            if parent and note.isVisible():
                                parent.ensureWidgetVisible(cell, 0, scaled(6))
                        QTimer.singleShot(0, note, reveal)
                control.validationChanged.connect(validation)
        else:
            self.form.addRow(caption, control)
        return control

    def add(self, widget):
        self.form.addRow(widget)
        return widget

    def add_buttons(self, *buttons):
        """Actions at their natural width in one left-aligned row that wraps when narrow."""
        self.form.addRow(flow_row(*buttons))
        return buttons


def details(text):
    label = QLabel(text)
    label.setObjectName('details')
    label.setWordWrap(True)
    return label


class Badge(QLabel):
    """Result state: Current shows nothing; Updating, Stale and Failed show text."""
    KINDS = {'updating': 'badge_updating', 'stale': 'badge_stale', 'failed': 'badge_failed'}

    def __init__(self, parent=None):
        super().__init__(parent)
        self.kind = ''
        self.hide()

    def set_state(self, text='', kind='stale', tooltip=''):
        self.kind = kind if text else ''
        self.setObjectName(self.KINDS.get(kind, 'badge_stale'))
        self.setText(text)
        self.setToolTip(tooltip)
        self.style().unpolish(self)
        self.style().polish(self)
        self.setVisible(bool(text))


class EmptyState(QWidget):
    """Centered icon, heading, sentence and the button that fills the area."""
    def __init__(self, title, text='', button=None, callback=None, glyph='info', parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.addStretch(1)
        mark = QLabel()
        mark.setPixmap(icon(glyph).pixmap(QSize(scaled(20), scaled(20))))
        mark.setAlignment(Qt.AlignCenter)
        layout.addWidget(mark)
        self.heading = QLabel(title)
        self.heading.setObjectName('empty_title')
        self.heading.setAlignment(Qt.AlignCenter)
        self.heading.setWordWrap(True)
        layout.addWidget(self.heading)
        self.text = QLabel(text)
        self.text.setObjectName('muted')
        self.text.setAlignment(Qt.AlignCenter)
        self.text.setWordWrap(True)
        self.text.setVisible(bool(text))
        layout.addWidget(self.text)
        self.button = None
        if button:
            self.button = QPushButton(button)
            self.button.setObjectName('primary')
            self.button.clicked.connect(callback)
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(self.button)
            row.addStretch(1)
            layout.addLayout(row)
        layout.addStretch(2)

    def set_text(self, title, text=''):
        self.heading.setText(title)
        self.text.setText(text)
        self.text.setVisible(bool(text))


class Banner(QWidget):
    """One line at the top of an area or window: info, stale or error."""
    def __init__(self, text='', kind='info', action=None, callback=None, parent=None):
        super().__init__(parent)
        self.setObjectName('banner')
        self.setAttribute(Qt.WA_StyledBackground, True)
        row = QHBoxLayout(self)
        row.setContentsMargins(scaled(12), scaled(4), scaled(6), scaled(4))
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        row.addWidget(self.label, 1)
        self.action = None
        if action:
            self.action = QPushButton(action)
            self.action.clicked.connect(callback)
            row.addWidget(self.action)
        close = QToolButton()
        close.setIcon(icon('cancel'))
        close.setToolTip('Close')
        close.setAccessibleName('Close message')
        close.clicked.connect(self.hide)
        row.addWidget(close)
        self.set_kind(kind)
        self.setVisible(bool(text))

    def set_kind(self, kind):
        self.setProperty('kind', kind)
        self.style().unpolish(self)
        self.style().polish(self)

    def show_message(self, text, kind='info'):
        self.label.setText(text)
        self.set_kind(kind)
        self.show()


class ProgressStrip(QWidget):
    """A 4 px bar with a caption and Stop for long work inside an area."""
    stop = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(scaled(8), scaled(2), scaled(8), scaled(2))
        layout.setSpacing(scaled(2))
        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(scaled(4))
        layout.addWidget(self.bar)
        row = QHBoxLayout()
        self.caption = QLabel()
        self.caption.setObjectName('caption')
        row.addWidget(self.caption, 1)
        self.stop_button = QToolButton()
        self.stop_button.setText('Stop')
        self.stop_button.clicked.connect(self.stop.emit)
        row.addWidget(self.stop_button)
        layout.addLayout(row)
        self.hide()

    def set_progress(self, text, value=None, maximum=None):
        self.caption.setText(text)
        if value is None or maximum is None:
            self.bar.setRange(0, 0)
        else:
            self.bar.setRange(0, max(1, int(maximum)))
            self.bar.setValue(int(value))
        self.show()


def separator(vertical=True):
    line = QFrame()
    line.setFrameShape(QFrame.VLine if vertical else QFrame.HLine)
    line.setStyleSheet('color: palette(mid);')
    line.setFixedWidth(1) if vertical else line.setFixedHeight(1)
    return line


def icon_button(glyph, tooltip, callback=None, checkable=False, parent=None):
    button = QToolButton(parent)
    button.setIcon(icon(glyph))
    button.setIconSize(QSize(scaled(16), scaled(16)))
    button.setToolTip(tooltip)
    button.setAccessibleName(tooltip.split(' (')[0])
    button.setCheckable(checkable)
    button.setAutoRaise(True)
    if callback is not None:
        (button.toggled if checkable else button.clicked).connect(callback)
    return button


class ElidedLabel(QLabel):
    """A one-line label that shortens its text with an ellipsis instead of clipping it."""
    def __init__(self, text='', parent=None, *, elide=Qt.ElideRight):
        super().__init__(text, parent)
        self.full = text
        self.elide = elide
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setMinimumWidth(0)

    def setText(self, text):
        self.full = text
        super().setText(text)
        self.setToolTip(text)
        self.update()

    def paintEvent(self, event):
        from PySide6.QtGui import QPainter
        painter = QPainter(self)
        painter.setPen(self.palette().color(self.foregroundRole()))
        rect = self.contentsRect()
        text = self.fontMetrics().elidedText(self.full, self.elide, rect.width())
        painter.drawText(rect, int(self.alignment()) | Qt.AlignVCenter, text)


def align_labels(root):
    """One label column for every form inside a page, so fields line up from section to section."""
    from PySide6.QtWidgets import QFormLayout
    labels = []
    for form in root.findChildren(QFormLayout):
        # Nested forms use the same gap and alignment as section forms.
        form.setHorizontalSpacing(scaled(10))
        # Labels sit level with the first line of their field, also when a description follows it.
        form.setLabelAlignment(Qt.AlignLeft | Qt.AlignTop)
        for row in range(form.rowCount()):
            for role in (QFormLayout.FieldRole, QFormLayout.SpanningRole):
                field = form.itemAt(row, role)
                holder = field.widget() if field is not None else None
                # A plain row container in a form adds no inset of its own.
                if type(holder) is QWidget and holder.layout() is not None:
                    holder.layout().setContentsMargins(0, 0, 0, 0)
                # A check box beside a label takes the control height, so both share a centre line.
                from PySide6.QtWidgets import QCheckBox
                if isinstance(holder, QCheckBox) and role == QFormLayout.FieldRole:
                    from ..theme import size
                    holder.setMinimumHeight(size('control.height'))
            item = form.itemAt(row, QFormLayout.LabelRole)
            widget = item.widget() if item is not None else None
            if isinstance(widget, QLabel) and widget.text():
                labels.append(widget)
                from ..theme import size
                widget.setMinimumHeight(size('control.height'))
                widget.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
                # The label keeps the field's height instead of stretching over its description.
                policy = widget.sizePolicy()
                policy.setVerticalPolicy(QSizePolicy.Maximum if widget.wordWrap() else QSizePolicy.Fixed)
                widget.setSizePolicy(policy)
    if not labels:
        return
    width = min(max(label.fontMetrics().horizontalAdvance(label.text()) for label in labels) + label_padding(labels[0]), scaled(132))
    root._label_column = (labels, width)
    fit_label_column(root)


def label_padding(label):
    margins = label.contentsMargins()
    return margins.left() + margins.right() + 2 * label.margin() + 2


def fit_label_column(root, room=None):
    """Narrow the shared label column of a page in a narrow area: about a third of the room, never
    wider than the labels need. A label longer than the column wraps instead of being cut off."""
    import shiboken6
    labels, base = getattr(root, '_label_column', ((), 0))
    width = base if room is None else min(base, max(scaled(64), int(room * .36)))
    if getattr(root, '_label_width', None) == width:
        return
    root._label_width = width
    for label in labels:
        if not shiboken6.isValid(label):
            continue
        wrap = label.fontMetrics().horizontalAdvance(label.text()) + label_padding(label) > width
        label.setWordWrap(wrap)
        label.setMinimumWidth(width)
        label.setMaximumWidth(width if wrap else 16777215)


class ElidedButton(QPushButton):
    """A flat link button whose text shortens with an ellipsis when the area is narrow."""
    def __init__(self, text='', parent=None):
        super().__init__(text, parent)
        self.full = text
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setMinimumWidth(1)

    def text(self):
        return self.full

    def setText(self, text, *shorter):
        self.full = text
        self.shorter = shorter
        self.fit()

    def fit(self):
        room = max(0, self.width() - scaled(8))
        fm = self.fontMetrics()
        shown = self.full
        for option in getattr(self, 'shorter', ()):
            if fm.horizontalAdvance(shown) <= room:
                break
            shown = option
        shown = fm.elidedText(shown, Qt.ElideRight, room)
        super().setText(shown)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()


class FlowLayout(QLayout):
    """Buttons in a row that continue on the next line when the page is narrow."""
    def __init__(self, parent=None, spacing=None):
        super().__init__(parent)
        self.items = []
        self.gap = scaled(6) if spacing is None else spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item):
        self.items.append(item)

    def count(self):
        return len(self.items)

    def itemAt(self, index):
        return self.items[index] if 0 <= index < len(self.items) else None

    def takeAt(self, index):
        return self.items.pop(index) if 0 <= index < len(self.items) else None

    def expandingDirections(self):
        return Qt.Orientations(0)

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self.arrange(QRect(0, 0, width, 0), apply=False)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self.arrange(rect, apply=True)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self.items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        return size + QSize(margins.left() + margins.right(), margins.top() + margins.bottom())

    def arrange(self, rect, apply):
        margins = self.contentsMargins()
        area = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x, y, line = area.x(), area.y(), 0
        for item in self.items:
            if item.widget() is not None and item.widget().isHidden():
                continue
            hint = item.sizeHint()
            # An item wider than the whole row narrows to the row, down to its minimum.
            hint.setWidth(max(item.minimumSize().width(), min(hint.width(), area.width())))
            if x > area.x() and x + hint.width() > area.right() + 1:
                x, y, line = area.x(), y + line + self.gap, 0
            if apply:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self.gap
            line = max(line, hint.height())
        return y + line - rect.y() + margins.bottom()


def allow_narrow(root, minimum=None):
    """Fields inside root may narrow with their area instead of widening it.

    Each keeps its preferred width when there is room; an explicit minimum width set elsewhere is
    left alone. Combo boxes elide their text, spin boxes keep their value right aligned."""
    from PySide6.QtWidgets import QComboBox, QAbstractSpinBox, QLineEdit
    minimum = scaled(64) if minimum is None else minimum
    for widget in root.findChildren(QWidget):
        if widget.minimumWidth():
            continue
        if isinstance(widget, (QComboBox, QAbstractSpinBox)) or isinstance(widget, QLineEdit) and not isinstance(widget.parentWidget(), (QComboBox, QAbstractSpinBox)):
            widget.setMinimumWidth(minimum)


def flow_row(*widgets, spacing=None):
    """A row of controls that continues on the next line when its area is narrow."""
    holder = QWidget()
    flow = FlowLayout(holder, spacing)
    for widget in widgets:
        flow.addWidget(widget)
    return holder


def labelled(title, field):
    """A label kept together with its field, for flow rows."""
    holder = QWidget()
    row = QHBoxLayout(holder)
    row.setContentsMargins(0, 0, 0, 0)
    row.setSpacing(scaled(6))
    row.addWidget(QLabel(title))
    row.addWidget(field)
    return holder


def wrap_button_rows(root, minimum=3):
    """Rows of three or more buttons inside root wrap instead of widening the page."""
    from PySide6.QtWidgets import QBoxLayout, QAbstractButton
    for row in root.findChildren(QHBoxLayout):
        widgets = []
        plain = True
        for index in range(row.count()):
            item = row.itemAt(index)
            if item.widget() is not None:
                widgets.append(item.widget())
            elif item.spacerItem() is None:
                plain = False
        if not plain or len(widgets) < minimum or not all(isinstance(w, QAbstractButton) for w in widgets):
            continue
        parent = row.parent()
        if isinstance(parent, QBoxLayout):
            position = next((i for i in range(parent.count()) if parent.itemAt(i).layout() is row), None)
        elif isinstance(parent, QFormLayout):
            position, role = parent.getLayoutPosition(row)
            if position < 0 or role != QFormLayout.SpanningRole:
                continue
        else:
            continue
        if position is None:
            continue
        holder = QWidget()
        flow = FlowLayout(holder)
        for widget in widgets:
            row.removeWidget(widget)
            flow.addWidget(widget)
        if isinstance(parent, QFormLayout):
            # removeItem detaches the row layout without deleting it (takeRow hands the items to
            # Python, which frees them; deleting the layout again below would then corrupt memory).
            parent.removeItem(row)
            parent.setWidget(position, QFormLayout.SpanningRole, holder)
        else:
            parent.takeAt(position)
            parent.insertWidget(position, holder)
        row.deleteLater()
