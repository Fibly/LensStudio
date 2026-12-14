"""Structured physical-model editors; published values and metadata are preserved."""

import copy
import math
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QComboBox,
    QTableWidget,
    QTableWidgetItem,
    QPushButton,
    QInputDialog,
    QDialog,
    QDialogButtonBox,
    QLineEdit,
    QLabel,
    QCheckBox,
)
from .controls import configure_table, NUMBER, numeric
from .spectrum_editor import SpectrumEditor


class CoatingEditor(QWidget):
    def __init__(self, project):
        super().__init__()
        self.project = project
        self.stacks = copy.deepcopy(project.coatings)
        self.current = None
        self.layer_extra = []
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.choice = QComboBox()
        self.choice.addItems(list(self.stacks))
        bar.addWidget(self.choice, 1)
        add = QPushButton("New stack")
        add.clicked.connect(self.add_stack)
        bar.addWidget(add)
        self.layers = QTableWidget(0, 3)
        self.layers.setHorizontalHeaderLabels(["Thickness · µm", "Index n", "Absorption k"])
        configure_table(self.layers, {i: NUMBER for i in range(3)})
        layout.addWidget(self.layers)
        row = QHBoxLayout()
        layout.addLayout(row)
        for title, fn in [
            ("Add layer", self.add_layer),
            ("Remove layer", self.remove_layer),
            ("Tabulated n / k", self.spectrum),
        ]:
            button = QPushButton(title)
            button.clicked.connect(fn)
            row.addWidget(button)
        self.assignments = QTableWidget(len(project.surfaces), 2)
        self.assignments.setHorizontalHeaderLabels(["Surface", "Stack"])
        layout.addWidget(self.assignments)
        for i, surface in enumerate(project.surfaces):
            item = QTableWidgetItem(f"{i + 1} · {surface.kind}")
            item.setFlags(Qt.ItemIsEnabled)
            self.assignments.setItem(i, 0, item)
            choice = QComboBox()
            choice.addItems(["", *self.stacks])
            choice.setCurrentText(surface.coating or "")
            self.assignments.setCellWidget(i, 1, choice)
        self.note = QLabel(
            "Layers follow forward travel order. Enter passive published indices or import increasing n/k samples. No coating parameters are assumed."
        )
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.choice.currentTextChanged.connect(self.choose)
        self.choose(self.choice.currentText())

    def store(self):
        if not self.current:
            return
        layers = []
        for i in range(self.layers.rowCount()):
            extra = copy.deepcopy(self.layer_extra[i])

            def value(column):
                item = self.layers.item(i, column)
                if not item or not item.text().strip():
                    raise ValueError(f"Coating layer {i + 1}: enter thickness and index")
                return float(item.text())

            extra["thickness_um"] = value(0)
            if not extra.get("nk"):
                extra["n"] = value(1)
                extra["k"] = value(2)
            if (
                not math.isfinite(extra["thickness_um"])
                or extra["thickness_um"] < 0
                or not extra.get("nk")
                and (
                    not all(math.isfinite(extra[k]) for k in ("n", "k")) or extra["n"] <= 0 or extra["k"] < 0
                )
            ):
                raise ValueError("Coating layers require finite passive n>0, k>=0 and nonnegative thickness")
            layers.append(extra)
        self.stacks[self.current]["layers"] = layers

    def choose(self, name):
        try:
            self.store()
        except ValueError as error:
            self.note.setText(str(error))
            self.choice.blockSignals(True)
            self.choice.setCurrentText(self.current)
            self.choice.blockSignals(False)
            return
        self.current = name or None
        layers = self.stacks.get(name, {}).get("layers", [])
        self.layer_extra = copy.deepcopy(layers)
        self.layers.setRowCount(len(layers))
        for i, layer in enumerate(layers):
            for j, key in enumerate(("thickness_um", "n", "k")):
                item = QTableWidgetItem(str(layer.get(key, "" if key == "n" else 0.0)))
                if layer.get("nk") and j > 0:
                    item.setText("tabulated")
                    item.setFlags(Qt.ItemIsEnabled)
                self.layers.setItem(i, j, item)

    def add_stack(self):
        name, ok = QInputDialog.getText(self, "New coating stack", "Name")
        if ok and name and name not in self.stacks:
            self.stacks[name] = {"layers": []}
            self.choice.addItem(name)
            for i in range(self.assignments.rowCount()):
                self.assignments.cellWidget(i, 1).addItem(name)
            self.choice.setCurrentText(name)

    def add_layer(self):
        if not self.current:
            self.note.setText("Create a named stack first.")
            return
        row = self.layers.rowCount()
        self.layers.insertRow(row)
        self.layer_extra.append({})
        for column, value in enumerate(("", "", "0")):
            self.layers.setItem(row, column, QTableWidgetItem(value))

    def remove_layer(self):
        row = self.layers.currentRow()
        if row >= 0:
            self.layers.removeRow(row)
            self.layer_extra.pop(row)

    def spectrum(self):
        row = self.layers.currentRow()
        if row < 0:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Layer spectral n / k")
        layout = QVBoxLayout(dialog)
        editor = SpectrumEditor(["wavelength_um", "n", "k"], self.layer_extra[row].get("nk", []))
        layout.addWidget(editor)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        layout.addWidget(buttons)
        buttons.rejected.connect(dialog.reject)

        def accept():
            try:
                values = editor.rows()
                if not values or any(r[1] <= 0 for r in values):
                    raise ValueError("Provide at least two passive n/k samples with n>0")
                self.layer_extra[row]["nk"] = values
                if editor.source:
                    self.layer_extra[row]["spectral_source"] = copy.deepcopy(editor.source)
                for j in (1, 2):
                    item = QTableWidgetItem("tabulated")
                    item.setFlags(Qt.ItemIsEnabled)
                    self.layers.setItem(row, j, item)
                dialog.accept()
            except ValueError as error:
                editor.message.setText(str(error))

        buttons.accepted.connect(accept)
        try:
            dialog.exec()
        finally:
            from .dialogs import delete_dialog
            delete_dialog(dialog)

    def data(self):
        self.store()
        return {
            "stacks": copy.deepcopy(self.stacks),
            "surface_stacks": {
                str(i + 1): self.assignments.cellWidget(i, 1).currentText()
                for i in range(self.assignments.rowCount())
            },
        }


class GlassPhysicsEditor(QWidget):
    def __init__(self, project):
        super().__init__()
        self.data_store = {
            name: {"absorption": copy.deepcopy(m.absorption), "thermooptic": copy.deepcopy(m.thermooptic)}
            for name, m in project.materials.items()
            if name != "Air"
        }
        self.current = None
        layout = QVBoxLayout(self)
        self.choice = QComboBox()
        self.choice.addItems(list(self.data_store))
        layout.addWidget(self.choice)
        self.absorption = SpectrumEditor(["wavelength_um", "coefficient_per_mm"])
        layout.addWidget(self.absorption, 1)
        form = QFormLayout()
        layout.addLayout(form)
        self.formula = QComboBox()
        # Captions are shown; the serialized formula and convention names are the item data.
        for caption, value in (("No data", ""), ("Schott", "schott"), ("Linear absolute", "linear_absolute")):
            self.formula.addItem(caption, value)
        form.addRow("Thermo-optic formula", self.formula)
        self.convention = QComboBox()
        self.convention.addItem("Relative to air", "relative_air")
        self.convention.addItem("Absolute", "absolute")
        form.addRow("Index convention", self.convention)
        self.fields = {}
        self.labels = {
            "D0": "D0",
            "D1": "D1",
            "D2": "D2",
            "E0": "E0",
            "E1": "E1",
            "lambda_TK_um": "λTK (µm)",
            "dn_absolute_dT": "Absolute dn/dT (1/K)",
            "reference_temperature_C": "Reference temperature (°C)",
            "cte_per_K": "Thermal expansion (1/K)",
            "temperature_range_C": "Temperature range (°C)",
            "wavelength_range_um": "Wavelength range (µm)",
            "cte_temperature_range_C": "Expansion temperature range (°C)",
        }
        for key, label in self.labels.items():
            field = QLineEdit()
            field.setPlaceholderText("No data" if "range" not in key else "lower, upper")
            form.addRow(label, field)
            self.fields[key] = field
        self.note = QLabel(
            "Enter published coefficients and validity ranges. Empty values remain missing; enabling thermal analysis requires complete model data."
        )
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        self.choice.currentTextChanged.connect(self.choose)
        self.choose(self.choice.currentText())

    def store(self):
        if not self.current:
            return
        data = copy.deepcopy(self.data_store[self.current]["thermooptic"])
        formula = self.formula.currentData()
        if not formula:
            data = {}
        else:
            data["formula"] = formula
            data["index_convention"] = self.convention.currentData()
            for key, field in self.fields.items():
                text = field.text().strip()
                if not text:
                    data.pop(key, None)
                    continue
                data[key] = [float(v.strip()) for v in text.split(",")] if "range" in key else float(text)
                if not all(
                    math.isfinite(v) for v in (data[key] if isinstance(data[key], list) else [data[key]])
                ):
                    raise ValueError(self.labels[key] + ": enter finite published values")
                if "range" in key and (len(data[key]) != 2 or data[key][0] >= data[key][1]):
                    raise ValueError(self.labels[key] + ": enter ordered lower, upper values")
        source = self.absorption.source or self.data_store[self.current].get("spectral_source")
        self.data_store[self.current] = {
            "absorption": self.absorption.rows(),
            "thermooptic": data,
            **({"spectral_source": source} if source else {}),
        }

    def choose(self, name):
        try:
            self.store()
        except ValueError as error:
            self.note.setText(str(error))
            self.choice.blockSignals(True)
            self.choice.setCurrentText(self.current)
            self.choice.blockSignals(False)
            return
        self.current = name or None
        data = self.data_store.get(name, {})
        self.absorption.set_rows(data.get("absorption", []))
        thermal = data.get("thermooptic", {})
        self.formula.setCurrentIndex(max(self.formula.findData(thermal.get("formula", "schott" if thermal else "")), 0))
        self.convention.setCurrentIndex(max(self.convention.findData(thermal.get("index_convention", "relative_air")), 0))
        for key, field in self.fields.items():
            value = thermal.get(key, "")
            field.setText(", ".join(map(str, value)) if isinstance(value, list) else str(value))

    def data(self):
        self.store()
        return copy.deepcopy(self.data_store)


class SourceEditor(QWidget):
    def __init__(self, project):
        super().__init__()
        self.original = copy.deepcopy(project.physics.get("radiometric_source", {}))
        self.original_stokes = project.physics.get("source_stokes")
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.stokes = []
        shown = self.original_stokes or [1, 0, 0, 0]
        for index, label in enumerate(("I", "Q", "U", "V")):
            # A loaded value outside the editing range widens it instead of being clamped.
            loaded = float(shown[index])
            value = numeric(min(-1e12, loaded), max(1e12, loaded), "")
            value.setValue(loaded)
            form.addRow("Stokes " + label, value)
            self.stokes.append(value)
        self.spectrum = SpectrumEditor(
            ["wavelength_um", "radiance_W_m2_sr_um"], self.original.get("spectrum", [])
        )
        layout.addWidget(self.spectrum)

    def data(self, changed_only=True):
        rows = self.spectrum.rows()
        source = (
            {**self.original, "type": self.original.get("type", "uniform_radiance"), "spectrum": rows}
            if rows or self.original
            else {}
        )
        if self.spectrum.source:
            source["spectral_source"] = copy.deepcopy(self.spectrum.source)
        stokes = [value.value() for value in self.stokes]
        if not changed_only:
            return {"source_stokes": stokes, "radiometric_source": source}
        # Apply without edits leaves the project as it was: only changed data is returned.
        result = {}
        if stokes != list(self.original_stokes if self.original_stokes is not None else [1, 0, 0, 0]):
            result["source_stokes"] = stokes
        if source != self.original:
            result["radiometric_source"] = source
        return result


class SensorEditor(QWidget):
    def __init__(self, project):
        super().__init__()
        self.original = copy.deepcopy(project.sensor_response)
        layout = QVBoxLayout(self)
        self.enabled = QCheckBox("Use calibrated sensor response")
        self.enabled.setChecked(bool(self.original))
        layout.addWidget(self.enabled)
        form = QFormLayout()
        layout.addLayout(form)
        self.fields = {}
        for key, unit, label in [
            ("pixel_width_um", " µm", "Pixel width"),
            ("pixel_height_um", " µm", "Pixel height"),
            ("exposure_s", " s", "Exposure"),
            ("read_noise_electrons", " e−", "Read noise"),
        ]:
            value = numeric(0, 1e12, unit)
            value.setValue(self.original.get(key, 0))
            form.addRow(label, value)
            self.fields[key] = value
        self.qe = SpectrumEditor(
            ["wavelength_um", "efficiency"], self.original.get("quantum_efficiency", []), maximum=1
        )
        layout.addWidget(self.qe)
        self.noise = {}
        for key in ("shot_noise", "sample_noise"):
            check = QCheckBox(key.replace("_", " ").capitalize())
            check.setChecked(self.original.get(key, False))
            layout.addWidget(check)
            self.noise[key] = check
        from PySide6.QtWidgets import QSpinBox

        self.seed = QSpinBox()
        self.seed.setRange(0, 2147483647)
        self.seed.setValue(self.original.get("seed", 0))
        form.addRow("Noise seed", self.seed)

    def data(self):
        if not self.enabled.isChecked():
            return {}
        return {
            **self.original,
            **{key: field.value() for key, field in self.fields.items()},
            "quantum_efficiency": self.qe.rows(),
            **{key: check.isChecked() for key, check in self.noise.items()},
            "seed": self.seed.value(),
            **({"spectral_source": copy.deepcopy(self.qe.source)} if self.qe.source else {}),
        }
