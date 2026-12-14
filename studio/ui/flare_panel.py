"""Flare controls beside the flare image: light direction, calculation progress,
quality and reflection paths."""
import math

from PySide6.QtWidgets import (QCheckBox, QComboBox, QGridLayout, QLabel, QProgressBar,
                               QPushButton, QVBoxLayout, QWidget)

from .controls import configure_table, integer, numeric
from .ghost_table import GhostTable

# The light-direction dial reaches tan(1.3 rad); the angle fields share that range.
MAX_ANGLE = math.degrees(1.3)


def _group(title):
    from .kit import Section
    group = Section(title)
    return group, group.form


class FlarePanel(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        self.setObjectName('flare_panel')
        layout = QVBoxLayout(self)
        # The Properties page supplies the margins; sections keep the page's spacing.
        from .theme import scaled
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(scaled(6))

        group, form = _group('Light source')
        self.angles = {}
        for axis in ('x', 'y'):
            spin = numeric(-MAX_ANGLE, MAX_ANGLE, '°', 3, step=.5, default=0.)
            spin.setAccessibleName(f'Light angle {axis.upper()}')
            spin.valueChanged.connect(lambda value, a=axis: self.window.edit_preview('light_' + a, math.tan(math.radians(value))))
            form.addRow(f'Angle {axis.upper()}', spin)
            self.angles[axis] = spin
        self.source_status = QLabel()
        self.source_status.setObjectName('muted')
        self.source_status.setWordWrap(True)
        form.addRow(self.source_status)
        self.source_status.hide()
        hint = QLabel('Drag the light direction dial in the image corner to aim. Shift: fine. Ctrl: whole degrees.')
        hint.setObjectName('section_note')
        hint.setWordWrap(True)
        form.addRow(hint)
        layout.addWidget(group)

        group, form = _group('Calculation')
        self.progress_label = QLabel('Not calculated')
        self.progress_label.setWordWrap(True)
        form.addRow(self.progress_label)
        self.progress_bar = QProgressBar()
        self.progress_bar.setTextVisible(False)
        self.progress_bar.setMaximumHeight(6)
        self.progress_bar.setRange(0, 1)
        form.addRow(self.progress_bar)
        buttons = QWidget()
        row = QGridLayout(buttons)
        row.setContentsMargins(0, 0, 0, 0)
        self.recalculate = QPushButton('Recalculate')
        self.recalculate.setToolTip('Trace every enabled reflection path again.')
        self.stop = QPushButton('Stop')
        self.stop.setToolTip('Cancel the calculation and keep the last completed image on screen.')
        row.addWidget(self.recalculate, 0, 0)
        row.addWidget(self.stop, 0, 1)
        form.addRow(buttons)
        layout.addWidget(group)

        group, form = _group('Quality')
        self.order = QComboBox()
        self.order.addItems(['2', '4', '6', '8'])
        self.order.setToolTip('Number of internal reflections in each traced path.')
        self.order.currentTextChanged.connect(lambda text: self._edit_int('reflection_order', text))
        form.addRow('Reflection order', self.order)
        self.counts = {}
        for key, label, low, high, suffix, tip in [
                ('path_budget', 'Path budget', 1, 2048, '', 'Calculation stops with an error if more paths than this would be traced.')]:
            spin = integer(low, high, suffix)
            spin.setToolTip(tip)
            spin.valueChanged.connect(lambda value, k=key: self.window.edit_preview(k, int(value)))
            form.addRow(label, spin)
            self.counts[key] = (spin, form)
        self.quality_note = QLabel('Fast and Final each render one complete image. Final refines boundaries and transmitted power more closely.')
        self.quality_note.setObjectName('section_note')
        self.quality_note.setWordWrap(True)
        form.addRow(self.quality_note)
        layout.addWidget(group)

        group, form = _group('Reflection paths')
        self.summary = QLabel('Paths appear after the first calculation.')
        self.summary.setObjectName('muted')
        self.summary.setWordWrap(True)
        form.addRow(self.summary)
        self.table = GhostTable()
        configure_table(self.table, readonly=True)
        self.table.setMinimumHeight(160)
        self.table.verticalHeader().hide()
        from PySide6.QtWidgets import QHeaderView
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.table.cellClicked.connect(lambda row, column: self.window.isolate_ghost(row, column))
        form.addRow(self.table)
        actions = QWidget()
        grid = QGridLayout(actions)
        grid.setContentsMargins(0, 0, 0, 0)
        self.buttons = {}
        for index, (key, title, tip) in enumerate([
                ('isolate', 'Show selected only', 'Recalculate the selected path only.'),
                ('all', 'Show all paths', 'Recalculate every path.'),
                ('fit_selected', 'Fit selected', 'Zoom the image to the selected path.'),
                ('fit_all', 'Fit all', 'Zoom the image to every path.')]):
            button = QPushButton(title)
            button.setToolTip(tip)
            grid.addWidget(button, index // 2, index % 2)
            self.buttons[key] = button
        form.addRow(actions)
        self.show_bounds = QCheckBox('Outline every path')
        form.addRow(self.show_bounds)
        self.details = QLabel('Select a path to inspect its intersections.')
        self.details.setWordWrap(True)
        form.addRow(self.details)
        note = QLabel('Energy integrates linear RGB irradiance over the sensor.')
        note.setObjectName('section_note')
        note.setWordWrap(True)
        form.addRow(note)
        layout.addWidget(group)
        layout.addStretch()

    def _edit_int(self, key, text):
        if text:
            self.window.edit_preview(key, int(text))

    def sync(self, p):
        preview = p.preview
        for axis, spin in self.angles.items():
            spin.blockSignals(True)
            spin.setValue(math.degrees(math.atan(preview.get('light_' + axis, .1 if axis == 'x' else .05))))
            spin.blockSignals(False)
        self.order.blockSignals(True)
        self.order.setCurrentText(str(int(preview.get('reflection_order', 2))))
        self.order.blockSignals(False)
        defaults = {'path_budget': 2048}
        for key, (spin, form) in self.counts.items():
            spin.blockSignals(True)
            spin.setValue(int(preview.get(key, defaults[key])))
            spin.blockSignals(False)

    def set_source(self, text):
        self.source_status.setText(text)
        self.source_status.setVisible(bool(text))

    def set_progress(self, text, done=None, total=None):
        """Known work units, or a cancellable busy state until the complete frame arrives."""
        self.progress_label.setText(text)
        if done is None:
            self.progress_bar.setRange(0, 0)
        else:
            self.progress_bar.setRange(0, max(1, total))
            self.progress_bar.setValue(min(done, total))
        self.stop.setEnabled(done is None or done < total)
        self.progress_bar.setVisible(done is None or done < total)
