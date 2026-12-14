"""Tabular spectral samples, explicit CSV units and an inspectable range plot."""

from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QTableWidget,
    QTableWidgetItem,
    QPushButton,
    QFileDialog,
    QComboBox,
    QLabel,
)
import numpy as np
from .controls import configure_table, NUMBER
from .diagnostics import NumericalPlot
from ..spectral_data import validate, import_csv

# Visible column captions; the storage keys remain the CSV headers.
CAPTIONS = {"wavelength_um": "Wavelength (µm)", "coefficient_per_mm": "Absorption coefficient (1/mm)", "radiance_W_m2_sr_um": "Spectral radiance (W/m²/sr/µm)", "efficiency": "Efficiency"}


class SpectrumEditor(QWidget):
    def __init__(self, headers, rows=(), *, maximum=None):
        super().__init__()
        self.headers = headers
        self.maximum = maximum
        self.source = None
        self.generation = 0
        self.import_jobs = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.table = QTableWidget(0, len(headers))
        self.table.setHorizontalHeaderLabels([CAPTIONS.get(h, h) for h in headers])
        configure_table(self.table, {i: NUMBER for i in range(len(headers))})
        layout.addWidget(self.table)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        for text, fn in [
            ("Add sample", self.add),
            ("Remove selected", self.remove),
            ("Import CSV", self.import_csv),
            ("Plot range", self.plot),
        ]:
            button = QPushButton(text)
            button.clicked.connect(fn)
            bar.addWidget(button)
        self.unit = QComboBox()
        self.unit.addItem("µm", "um")
        self.unit.addItem("nm", "nm")
        bar.addWidget(self.unit)
        self.message = QLabel(
            "Wavelengths in µm; increasing samples. CSV units must match the selected unit."
        )
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.chart = NumericalPlot(
            "Spectral validity", x_label="Wavelength · µm", y_label=", ".join(CAPTIONS.get(h, h) for h in headers[1:])
        )
        self.chart.setMinimumHeight(150)
        layout.addWidget(self.chart)
        self.set_rows(rows)

    def set_rows(self, rows):
        self.generation += 1
        self.source = None
        if self.import_jobs:
            self.import_jobs.cancel()
        self.table.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                self.table.setItem(
                    i, j, QTableWidgetItem(repr(value) if isinstance(value, float) else str(value))
                )

    def rows(self):
        return validate(
            [
                [
                    self.table.item(i, j).text() if self.table.item(i, j) else ""
                    for j in range(len(self.headers))
                ]
                for i in range(self.table.rowCount())
            ],
            len(self.headers),
            maximum=self.maximum,
        )

    def add(self):
        self.table.insertRow(self.table.rowCount())

    def remove(self):
        for index in sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(index)

    def import_csv(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import validated spectral samples", "", "CSV (*.csv)")
        if not path:
            return
        if self.import_jobs is None:
            from ..jobs import Jobs

            self.import_jobs = Jobs(self.imported, lambda revision, kind, error: self.message.setText(error))
            self.import_jobs.pool.setMaxThreadCount(1)
            ancestor = self
            while ancestor is not None:
                if hasattr(ancestor, "aux_jobs"):
                    ancestor.aux_jobs.append(self.import_jobs)
                    break
                ancestor = ancestor.parent()
            dialog = self.window()
            if hasattr(dialog, "finished"):
                dialog.finished.connect(self.import_jobs.cancel)
        headers = list(self.headers)
        unit = self.unit.currentData()
        maximum = self.maximum
        self.generation += 1
        self.import_jobs.submit(
            self.generation,
            "spectral-csv",
            lambda cancel: import_csv(path, headers, unit=unit, maximum=maximum, cancel=cancel),
        )
        self.message.setText("Reading and validating " + path + "…")

    def imported(self, revision, kind, result):
        if revision != self.generation:
            return
        rows, source = result
        self.set_rows(rows)
        self.source = source
        self.plot()
        self.message.setText(
            f"Imported {source['sample_count']} samples in µm · source SHA-256 {source['sha256'][:12]}"
        )

    def plot(self):
        try:
            rows = np.asarray(self.rows())
            self.chart.curves = (
                []
                if not len(rows)
                else [(CAPTIONS.get(name, name), rows[:, [0, i]]) for i, name in enumerate(self.headers[1:], 1)]
            )
            self.chart.update()
        except ValueError as error:
            self.message.setText(str(error))
