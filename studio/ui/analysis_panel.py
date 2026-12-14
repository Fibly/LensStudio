"""Analysis conditions in the inspector: the one place to edit fields,
wavelengths, conjugate, aperture stop, sampling and calculation backend."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                               QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .controls import CellSpec, configure_table, integer

BACKENDS = [('Automatic', 'auto'), ('CUDA', 'cuda'), ('CPU', 'cpu')]


def _group(title):
    from .kit import Section
    group = Section(title)
    return group, group.form


class ConditionTable(QTableWidget):
    def __init__(self, headers, on_change):
        super().__init__(0, len(headers))
        self.setHorizontalHeaderLabels(headers)
        configure_table(self, {i: CellSpec('number') for i in range(len(headers))})
        self.verticalHeader().hide()
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.setMinimumHeight(110)
        self.itemChanged.connect(lambda _item: on_change())

    def set_rows(self, rows):
        self.blockSignals(True)
        self.setRowCount(len(rows))
        for r, row in enumerate(rows):
            for c, value in enumerate(row):
                # repr is the shortest text that reads back to the same value,
                # so an untouched cell does not change when the table reparses.
                item = QTableWidgetItem(repr(float(value)))
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.setItem(r, c, item)
        self.blockSignals(False)

    def rows(self):
        values = []
        for r in range(self.rowCount()):
            row = []
            for c in range(self.columnCount()):
                item = self.item(r, c)
                text = item.text().strip().replace(',', '.') if item else ''
                if not text:
                    raise ValueError('Fill in every cell, or remove the row')
                row.append(float(text))
            values.append(row)
        return values


class AnalysisPanel(QWidget):
    def __init__(self, window):
        super().__init__()
        self.window = window
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        from .theme import scaled
        layout.setSpacing(scaled(6))

        group, form = _group('Fields')
        self.fields = ConditionTable(['X (°)', 'Y (°)', 'Weight'], self.commit)
        form.addRow(self.fields)
        form.addRow(self._row_buttons(self.fields, [0., 0., 1.], 'field'))
        layout.addWidget(group)

        group, form = _group('Wavelengths')
        self.wavelengths = ConditionTable(['Wavelength (µm)', 'Weight'], self.commit)
        form.addRow(self.wavelengths)
        form.addRow(self._row_buttons(self.wavelengths, [.5875618, 1.], 'wavelength'))
        self.reference = QComboBox()
        self.reference.setToolTip('Wavelength used for chief rays, focus and single-wavelength results.')
        self.reference.activated.connect(lambda _index: self.commit())
        form.addRow('Reference', self.reference)
        layout.addWidget(group)

        group, form = _group('Conditions')
        self.conjugate = QComboBox()
        self.conjugate.addItem('Subject distance', 'finite')
        self.conjugate.addItem('Infinity', 'infinity')
        self.conjugate.setToolTip('Object conjugate for ray and wave analysis. EFL is always an infinity-conjugate quantity.')
        self.conjugate.activated.connect(lambda _index: self.commit())
        form.addRow('Object', self.conjugate)
        self.stop = QComboBox()
        self.stop.setToolTip('Aperture stop for pupil aiming. Automatic uses the designated stop surface, or the front surface when there is none.')
        self.stop.activated.connect(lambda _index: self.commit())
        form.addRow('Aperture stop', self.stop)
        self.pupil = integer(5, 201)
        self.pupil.setToolTip('Pupil samples per side for ray analysis.')
        self.pupil.valueChanged.connect(lambda value: self.window.edit_analysis('pupil_grid', int(value)))
        form.addRow('Pupil grid', self.pupil)
        self.pixels = integer(17, 1025)
        self.pixels.setToolTip('PSF and MTF samples per side for wave optics.')
        self.pixels.valueChanged.connect(lambda value: self.window.edit_analysis('wave_pixels', int(value)))
        form.addRow('Wave pixels', self.pixels)
        self.backend = QComboBox()
        for label, value in BACKENDS:
            self.backend.addItem(label, value)
        self.backend.setToolTip('Automatic uses CUDA when it is available and faster for the calculation.')
        self.backend.activated.connect(lambda _index: self.window.edit_analysis('backend', self.backend.currentData()))
        form.addRow('Calculation', self.backend)
        layout.addWidget(group)

        group, form = _group('Optimization conditions')
        self.distances = QLineEdit()
        self.distances.setPlaceholderText('Current subject distance')
        self.distances.setToolTip('Subject distances in mm, comma separated; "infinity" is allowed.')
        self.distances.editingFinished.connect(self.commit)
        form.addRow('Distances', self.distances)
        self.zooms = QLineEdit()
        self.zooms.setPlaceholderText('Configured positions')
        self.zooms.setToolTip('Zoom factors from 0 to 1, comma separated.')
        self.zooms.editingFinished.connect(self.commit)
        form.addRow('Zoom factors', self.zooms)
        layout.addWidget(group)

        self.message = QLabel()
        self.message.setObjectName('warning')
        self.message.setWordWrap(True)
        self.message.hide()
        layout.addWidget(self.message)
        recalculate = QPushButton('Recalculate ray analysis')
        recalculate.setToolTip('Recalculate ray analysis (F5)')
        recalculate.clicked.connect(self.window.analyze)
        layout.addWidget(recalculate)

    def _row_buttons(self, table, default, noun):
        row = QWidget()
        buttons = QHBoxLayout(row)
        buttons.setContentsMargins(0, 0, 0, 0)
        add = QPushButton('Add ' + noun)
        remove = QPushButton('Remove')
        def add_row():
            rows = self._safe_rows(table)
            if rows is None:
                return
            table.set_rows(rows + [default])
            self.commit()
        def remove_rows():
            selected = sorted({index.row() for index in table.selectedIndexes()}, reverse=True)
            rows = self._safe_rows(table)
            if rows is None or not selected:
                return
            for index in selected:
                rows.pop(index)
            table.set_rows(rows)
            self.commit()
        add.clicked.connect(add_row)
        remove.clicked.connect(remove_rows)
        buttons.addWidget(add)
        buttons.addWidget(remove)
        buttons.addStretch()
        return row

    def _safe_rows(self, table):
        try:
            return table.rows()
        except ValueError as error:
            self.show_message(str(error))
            return None

    def show_message(self, text):
        self.message.setText(text)
        self.message.setVisible(bool(text))

    def _numbers(self, text, allow_infinity=False):
        values = []
        for part in [v.strip() for v in text.replace(';', ',').split(',') if v.strip()]:
            if allow_infinity and part.lower() in ('infinity', 'inf'):
                values.append('infinity')
            else:
                values.append(float(part))
        return values

    def project(self):
        """The edited conditions as a new project; raises ValueError with a field-specific message."""
        p = self.window.p
        q = p.clone()
        fields = self.fields.rows()
        if not fields:
            raise ValueError('Add at least one field')
        if sum(row[2] for row in fields) <= 0:
            raise ValueError('At least one field needs a positive weight')
        waves = self.wavelengths.rows()
        if not waves:
            raise ValueError('Add at least one wavelength')
        if any(w <= 0 for w, _ in waves):
            raise ValueError('Wavelengths must be positive')
        q.analysis['fields'] = [{'x': x, 'y': y, 'weight': weight} for x, y, weight in fields]
        q.fields = [x for x, _, _ in fields]
        q.wavelengths = [w for w, _ in waves]
        q.analysis['wavelength_weights'] = [weight for _, weight in waves]
        reference = self.reference.currentData()
        match = [w for w in q.wavelengths if reference is not None and abs(w - reference) <= 1e-12 * max(abs(w), 1.)]
        q.analysis['reference_wavelength'] = match[0] if match else q.wavelengths[min(len(q.wavelengths) - 1, len(q.wavelengths) // 2)]
        q.analysis['conjugate'] = self.conjugate.currentData()
        stop = self.stop.currentData()
        q.stop_uid = stop or None
        try:
            distances = self._numbers(self.distances.text(), allow_infinity=True)
        except ValueError:
            raise ValueError('Distances must be numbers in mm or "infinity"')
        try:
            zooms = self._numbers(self.zooms.text())
        except ValueError:
            raise ValueError('Zoom factors must be numbers from 0 to 1')
        if any(not 0 <= z <= 1 for z in zooms):
            raise ValueError('Zoom factors must be from 0 to 1')
        q.optimization.update(distances=distances, zooms=zooms)
        q.validate()
        return q

    def commit(self):
        if self.window.loading:
            return
        try:
            q = self.project()
        except ValueError as error:
            self.show_message(str(error))
            return
        self.show_message('')
        self.window.guard(lambda: self.window.commit(q, ('analysis', 'conditions')))

    def sync(self, p):
        fields = p.analysis.get('fields') or [{'x': f, 'y': 0., 'weight': 1.} for f in p.fields]
        self.fields.set_rows([[f['x'], f.get('y', 0.), f.get('weight', 1.)] for f in fields])
        weights = p.analysis.get('wavelength_weights') or [1.] * len(p.wavelengths)
        self.wavelengths.set_rows([[w, weights[i] if i < len(weights) else 1.] for i, w in enumerate(p.wavelengths)])
        for combo, items, current in [
                (self.reference, [(f'{w:.6g} µm', w) for w in p.wavelengths], p.analysis.get('reference_wavelength', .5875618)),
                (self.stop, [('Automatic', '')] + [(f'Surface {i + 1}', s.uid) for i, s in enumerate(p.surfaces)], p.stop_uid or ''),
                (self.conjugate, None, p.analysis.get('conjugate', 'finite')),
                (self.backend, None, p.analysis.get('backend', 'auto'))]:
            combo.blockSignals(True)
            if items is not None:
                combo.clear()
                for label, value in items:
                    combo.addItem(label, value)
            index = combo.findData(current)
            combo.setCurrentIndex(max(0, index))
            combo.blockSignals(False)
        for spin, value in [(self.pupil, p.analysis.get('pupil_grid', 25)), (self.pixels, p.analysis.get('wave_pixels', 65))]:
            spin.blockSignals(True)
            spin.setValue(int(value))
            spin.blockSignals(False)
        self.distances.setText(', '.join(str(d) for d in p.optimization.get('distances', [])))
        self.zooms.setText(', '.join(f'{z:g}' for z in p.optimization.get('zooms', [])))
