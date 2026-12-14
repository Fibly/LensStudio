"""Modeless sweep, queue, storage, material and dependency workspaces."""

from ..runtime import app_settings
import copy
import json
from pathlib import Path
import uuid
import numpy as np
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QComboBox,
    QPushButton,
    QLabel,
    QLineEdit,
    QSpinBox,
    QCheckBox,
    QFileDialog,
    QPlainTextEdit,
    QAbstractItemView,
    QTabWidget,
    QScrollArea,
    QWidget,
)
from ..jobs import Jobs
from ..parameter_catalog import parameters
from ..analysis_runs import leaves
from .controls import numeric
from .data_table import DataTable
from .diagnostics import NumericalPlot


class ToolWindow(QDialog):
    def __init__(self, window, title):
        super().__init__(window)
        self.document_window = window
        self.setWindowTitle(title)
        self.resize(1000, 740)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget()
        self.layout_box = QVBoxLayout(content)
        scroll.setWidget(content)
        outer.addWidget(scroll)
        self.setMinimumSize(520, 360)
        self.jobs = Jobs(self.job_finished, self.failed, self.progress, finished=self.job_ended)
        self.finished.connect(lambda _code: self.jobs.cancel())
        self.jobs.pool.setMaxThreadCount(1)
        window.aux_jobs.append(self.jobs)
        # Cancel buttons are available only while this window has work running.
        self.cancel_buttons = []
        self.generation = 0
        self.document_session = window.session
        self.status = QLabel()
        self.status.setWordWrap(True)

    def progress(self, revision, kind, message):
        self.status.setText(message)

    def failed(self, revision, kind, error):
        from .activity import kind_label
        self.status.setText(kind_label(kind) + " failed: " + error)

    def job_finished(self, revision, kind, result):
        from .messages import describe_result
        self.status.setText(describe_result(result))

    def job_ended(self, identity, revision, kind, status):
        self.sync_cancel()

    def sync_cancel(self):
        for button in self.cancel_buttons:
            button.setEnabled(bool(self.jobs.pending))

    def closeEvent(self, event):
        self.jobs.cancel()
        event.accept()

    def button(self, text, fn, layout=None):
        button = QPushButton(text)
        button.clicked.connect(fn)
        (layout or self.layout_box).addWidget(button)
        return button


class SweepBuilder(ToolWindow):
    def __init__(self, window):
        super().__init__(window, "Parameter sweep builder")
        self.axes = []
        form = QFormLayout()
        self.layout_box.addLayout(form)
        for i in range(2):
            row = QHBoxLayout()
            picker = QComboBox()
            picker.addItem("No second axis", None) if i else None
            for entry in parameters(window.p):
                if entry["independent"]:
                    picker.addItem(entry["label"], entry["reference"])
            lo = numeric(-1e9, 1e9, "")
            hi = numeric(-1e9, 1e9, "")
            count = QSpinBox()
            count.setRange(2, 1000)
            count.setValue(5)
            # The parameter has its own row; its range follows, each value named beside its field.
            picker.setAccessibleName(f'Axis {i + 1} parameter')
            for widget, label in ((lo, 'from'), (hi, 'to'), (count, 'samples')):
                widget.setAccessibleName(f'Axis {i + 1} {label}')
                if label != 'from':
                    caption = QLabel(label)
                    caption.setObjectName('caption')
                    row.addWidget(caption)
                row.addWidget(widget, 1)
            form.addRow("Axis " + str(i + 1), picker)
            form.addRow("Range", row)
            self.axes.append((picker, lo, hi, count))
            if i:
                # The second range applies only once a second parameter is chosen.
                def follow(_index, picker=picker, fields=(lo, hi, count)):
                    for field in fields:
                        field.setEnabled(picker.currentData() is not None)
                picker.currentIndexChanged.connect(follow)
                follow(0)
            if i == 0:
                picker.setCurrentIndex(
                    next(
                        (j for j in range(picker.count()) if picker.itemData(j).get("property") == "radius"),
                        0,
                    )
                )
                lo.setValue(window.p.surfaces[0].radius * 0.9)
                hi.setValue(window.p.surfaces[0].radius * 1.1)
        self.kind = QComboBox()
        for label, value in (("Spot diagrams", "spots"), ("System report", "system"), ("Wave optics", "wave"),
                             ("Manufacturing constraints", "constraints"), ("Radiometry", "radiometry")):
            self.kind.addItem(label, value)
        form.addRow("Reference calculation", self.kind)
        self.backend = QComboBox()
        for label, value in (("Automatic", "auto"), ("CPU", "cpu"), ("CUDA", "cuda")):
            self.backend.addItem(label, value)
        form.addRow("Backend", self.backend)
        self.grid = QSpinBox()
        self.grid.setRange(5, 97)
        self.grid.setValue(17)
        form.addRow("Pupil grid", self.grid)
        self.metric_picker = QComboBox()
        self.metric_picker.setEditable(True)
        # Readable names for common metrics; a result path can also be typed.
        for label, path in (("Focal length X (mm)", "efl_x_mm"), ("RMS spot, first field (mm)", "rows[0].rms_mm"),
                            ("Paraxial focal length X (mm)", "paraxial.efl_xy_mm[0]")):
            self.metric_picker.addItem(label, path)
        self.metric_picker.setToolTip("Choose a metric, or type a result path such as rows[0].rms_mm")
        form.addRow("Metric", self.metric_picker)
        self.metric_picker.currentTextChanged.connect(self.draw)
        bar = QHBoxLayout()
        self.layout_box.addLayout(bar)
        for title, fn in [
            ("Run sweep", self.start),
            ("Cancel", self.jobs.cancel),
            ("Resume checkpoint…", self.resume),
            ("Save manifest…", self.save_manifest),
        ]:
            button = self.button(title, fn, bar)
            if title == "Cancel":
                self.cancel_buttons.append(button)
        self.sync_cancel()
        self.plot = NumericalPlot("Sweep", x_label="Axis 1 · native units", y_label="Selected metric")
        self.layout_box.addWidget(self.plot)
        self.table = DataTable(["Values", "Status", "Checks", "Result"])
        self.layout_box.addWidget(self.table)
        self.layout_box.addWidget(self.status)
        self.sweep_result = None
        self.snapshot = None
        self.checkpoint = None

    def specification(self):
        axes = []
        for picker, lo, hi, count in self.axes:
            if picker.currentData() is not None:
                if lo.value() >= hi.value():
                    raise ValueError("Each sweep range needs increasing bounds")
                axes.append(
                    {
                        "reference": picker.currentData(),
                        "values": np.linspace(lo.value(), hi.value(), count.value()).tolist(),
                    }
                )
        if len(axes) == 2 and axes[0]["reference"] == axes[1]["reference"]:
            raise ValueError("Choose two different parameters")
        return {
            "schema": 1,
            "axes": axes,
            "kind": self.kind.currentData(),
            "settings": {"backend": self.backend.currentData(), "grid": self.grid.value()},
        }

    def start(self, resume=False):
        try:
            if self.document_window.session is not self.document_session:
                raise ValueError("Activate the document this sweep belongs to before running it.")
            specification = self.specification()
            snapshot = self.document_window.session.snapshot()
            from ..runtime import user_directory

            root = user_directory() / "analysis-runs"
            checkpoint = (
                self.checkpoint if resume else user_directory() / "sweeps" / (uuid.uuid4().hex + ".json")
            )
            self.checkpoint = checkpoint
            self.snapshot = snapshot
            from ..services.sweeps import run

            progress = self.jobs.progress_callback(snapshot.revision, "sweep")
            self.jobs.submit(
                snapshot.revision,
                "sweep",
                lambda cancel: run(
                    snapshot,
                    specification,
                    root,
                    cancel,
                    checkpoint=checkpoint,
                    resume=resume,
                    progress=progress,
                ),
            )
            self.sync_cancel()
            self.status.setText("Running sweep…")
        except (ValueError, KeyError) as error:
            self.status.setText(str(error))

    def resume(self):
        path, _ = QFileDialog.getOpenFileName(self, "Resume parameter sweep", "", "JSON (*.json)")
        if path:
            try:
                specification = json.loads(Path(path).read_text(encoding='utf-8'))["specification"]
                self.axes[1][0].setCurrentIndex(0)
                for axis, widgets in zip(specification["axes"], self.axes):
                    picker, lo, hi, count = widgets
                    picker.setCurrentIndex(
                        next(i for i in range(picker.count()) if picker.itemData(i) == axis["reference"])
                    )
                    lo.setValue(axis["values"][0])
                    hi.setValue(axis["values"][-1])
                    count.setValue(len(axis["values"]))
                self.kind.setCurrentIndex(max(0, self.kind.findData(specification["kind"])))
                self.backend.setCurrentIndex(max(0, self.backend.findData(specification["settings"].get("backend", "auto"))))
                self.grid.setValue(specification["settings"].get("grid", 17))
                self.checkpoint = Path(path)
                self.start(True)
            except (ValueError, OSError, KeyError, StopIteration) as error:
                self.status.setText(str(error))

    def job_finished(self, revision, kind, result):
        if kind == "manifest":
            self.status.setText("Saved " + str(result))
            return
        self.sweep_result = result
        self.draw()
        self.status.setText(
            f"{len(result['rows'])} completed conditions; failures retain coordinates. Checkpoint: {self.checkpoint}"
        )

    def metric_path(self):
        """The result path of the chosen metric, or the path typed into the field."""
        text = self.metric_picker.currentText()
        index = self.metric_picker.findText(text)
        return self.metric_picker.itemData(index) if index >= 0 and self.metric_picker.itemData(index) else text

    def draw(self, *args):
        if not self.sweep_result:
            return
        metric = self.metric_path()
        rows = []
        points = []
        values = []
        failed = []
        two = len(self.sweep_result["specification"]["axes"]) == 2
        for row in self.sweep_result["rows"]:
            value = dict(leaves(row.get("result", {}))).get(metric)
            usable = row["success"] and type(value) in (int, float) and np.isfinite(value)
            rows.append(
                [
                    str(row["coordinates"]),
                    "Complete" if row["completed"] else "Failed",
                    "Passed" if row["qualified"] is True else "Not passed" if row["qualified"] is False else "Not run",
                    str(value) if usable else row.get("error", "Metric unavailable"),
                ]
            )
            if usable:
                points.append(row["coordinates"] if two else [row["coordinates"][0], value])
                values.append(value)
            elif two:
                failed.append(row["coordinates"])
        self.table.set_records(["Values", "Status", "Checks", "Result"], rows)
        self.plot.curves = [(metric, points)] if not two else []
        self.plot.scatter = (
            (np.asarray(points).reshape(-1, 2), np.asarray(values)) if two and points else None
        )
        self.plot.failed_points = failed
        self.plot.update()

    def save_manifest(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save graphical sweep manifest", "sweep.json", "JSON (*.json)"
        )
        if path:
            from ..storage import atomic_json

            try:
                specification = self.specification()
            except ValueError as error:
                self.status.setText(str(error))
                return
            specification["project"] = json.loads(self.document_window.session.snapshot().document)
            self.jobs.submit(
                0,
                "manifest",
                lambda cancel: (atomic_json(path, specification, cancel=cancel, indent=2), path)[1],
            )


class ExportQueue(ToolWindow):
    document_bound = False

    def __init__(self, window):
        super().__init__(window, "Render and export queue")
        self.entries = []
        self.running = None
        self.cancelled = False
        self.settings = app_settings("ExportPresets")
        form = QFormLayout()
        self.layout_box.addLayout(form)
        self.presets = QComboBox()
        self.presets.addItem("Custom preset")
        self.saved = json.loads(self.settings.value("presets", "{}"))
        self.presets.addItems(self.saved)
        self.presets.currentTextChanged.connect(self.load_preset)
        form.addRow("Preset", self.presets)
        self.mode = QComboBox()
        self.mode.addItem('Final', 'reference')
        self.mode.addItem('Fast', 'fast')
        form.addRow("Mode", self.mode)
        self.backend = QComboBox()
        for label, value in (("Automatic", "auto"), ("CPU", "cpu"), ("CUDA", "cuda")):
            self.backend.addItem(label, value)
        form.addRow("Backend", self.backend)
        self.width_input = QSpinBox()
        self.width_input.setRange(16, 8192)
        from ..render_settings import output_dimensions, reference_samples
        width, height = output_dimensions(window.p)
        self.width_input.setValue(width)
        self.height_input = QSpinBox()
        self.height_input.setRange(16, 8192)
        self.height_input.setValue(height)
        form.addRow("Width (px)", self.width_input)
        form.addRow("Height (px)", self.height_input)
        self._updating_dimensions = False
        self.legacy_preset = False
        self.width_input.valueChanged.connect(lambda value:self.link_dimensions(value, 'width'))
        self.height_input.valueChanged.connect(lambda value:self.link_dimensions(value, 'height'))
        self.samples = QSpinBox()
        self.samples.setRange(1, 100000)
        flare = window.p.preview['scene'] == 'Flare bench'
        self.samples.setValue(int(window.p.preview.get('flare_passes',16)) if flare else reference_samples(window.p))
        self.sample_label = QLabel('Flare passes' if flare else 'Final samples')
        self.sample_kind = flare
        form.addRow(self.sample_label, self.samples)
        self.frame_note = QLabel('One complete frame is rendered for this subject. Fast and Final use different integration tolerances.')
        self.frame_note.setWordWrap(True)
        form.addRow(self.frame_note)
        self.quality = QCheckBox("Stop export on numerical or model warnings")
        self.quality.setChecked(True)
        form.addRow(self.quality)
        self.desqueeze = numeric(1, 4, ' ×', display=True, step=.05, default=1.)
        self.desqueeze.setValue(window.p.preview.get('desqueeze', 1.) if window.export_desqueezed.isChecked() else 1.)
        self.desqueeze.setToolTip('Horizontal export scale. Use 1× for sensor pixels.')
        form.addRow('Export desqueeze', self.desqueeze)
        self.name = QLineEdit()
        self.name.setPlaceholderText("Preset name")
        form.addRow("Save reusable preset", self.name)
        self.button("Save preset", self.save_preset)
        bar = QHBoxLayout()
        self.layout_box.addLayout(bar)
        for text, fn in [
            ("Add current document…", self.add),
            ("Start queue", self.start),
            ("Cancel queue", self.cancel),
        ]:
            self.button(text, fn, bar)
        self.table = DataTable(["Document / revision", "Destination", "Mode / budget", "State"])
        from PySide6.QtWidgets import QHeaderView
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.layout_box.addWidget(self.table)
        self.layout_box.addWidget(self.status)
        self.status.setText(
            "Each entry keeps the project and settings captured when it is added."
        )
        self.sync_work_kind()

    def sync_work_kind(self):
        from ..render_settings import complete_frame_scene
        frame = complete_frame_scene(self.document_window.p)
        self.samples.setVisible(not frame)
        self.sample_label.setVisible(not frame)
        self.frame_note.setVisible(frame)
        self.quality.setText('Stop export on unresolved transport or model warnings' if frame
                             else 'Stop export on numerical or model warnings')

    def preset(self):
        from ..render_settings import validate_dimensions, complete_frame_scene
        validate_dimensions(self.width_input.value(),self.height_input.value())
        preset = {
            "mode": self.mode.currentData(),
            "backend": self.backend.currentData(),
            "width": self.width_input.value(),
            "height": self.height_input.value(),
            "desqueeze": self.desqueeze.value(),
        }
        if complete_frame_scene(self.document_window.p):
            preset.update(work='complete_frame', frames=1, require_resolved=self.quality.isChecked())
        else:
            preset.update(samples=self.samples.value(), require_qualified=self.quality.isChecked(),
                          minimum_samples=self.samples.value(), balance_wavelengths=not self.legacy_preset)
        return preset

    def link_dimensions(self, value, axis):
        if self._updating_dimensions:
            return
        from ..render_settings import sensor_dimensions
        project = self.document_window.p
        size = project.sensor_width if axis == 'width' else project.sensor_height
        width, height = sensor_dimensions(project, round(value * max(project.sensor_width, project.sensor_height) / size))
        self._updating_dimensions = True
        try:
            self.width_input.setValue(width)
            self.height_input.setValue(height)
            self.legacy_preset = False
        finally:
            self._updating_dimensions = False

    def showEvent(self, event):
        super().showEvent(event)
        flare = self.document_window.p.preview['scene'] == 'Flare bench'
        if flare != self.sample_kind and self.presets.currentText() not in self.saved:
            from ..render_settings import reference_samples
            self.samples.setValue(int(self.document_window.p.preview.get('flare_passes',16)) if flare else reference_samples(self.document_window.p))
        self.sample_label.setText('Flare passes' if flare else 'Reference samples')
        self.sample_kind = flare
        self.sync_work_kind()

    def load_preset(self, name):
        if name not in self.saved:
            return
        p = self.saved[name]
        self.mode.setCurrentIndex(max(0,self.mode.findData(p['mode'])))
        self.backend.setCurrentIndex(max(0, self.backend.findData(p["backend"])))
        self._updating_dimensions = True
        try:
            for key in ("width", "height", "samples"):
                if key in p:
                    getattr(self, key + "_input" if key in ("width", "height") else key).setValue(p[key])
        finally:
            self._updating_dimensions = False
        self.legacy_preset = not p.get('balance_wavelengths',False)
        self.quality.setChecked(p.get('require_resolved', p.get("require_qualified", False)))
        self.sync_work_kind()
        self.desqueeze.setValue(p.get('desqueeze', 1.))

    def save_preset(self):
        name = self.name.text().strip()
        if not name:
            self.status.setText("Enter a preset name.")
            return
        try:self.saved[name] = self.preset()
        except ValueError as error:
            self.status.setText(str(error));return
        self.settings.setValue("presets", json.dumps(self.saved))
        if self.presets.findText(name) < 0:
            self.presets.addItem(name)
        self.status.setText("Preset saved: " + name)

    def add(self):
        try:preset = self.preset()
        except ValueError as error:
            self.status.setText(str(error));return
        path, _ = QFileDialog.getSaveFileName(
            self, "Queued output", self.document_window.p.name + ".exr", "Linear EXR (*.exr);;PNG (*.png)"
        )
        if path:
            self.entries.append(
                {
                    "snapshot": self.document_window.session.snapshot(),
                    "name": self.document_window.p.name,
                    "path": path,
                    "preset": preset,
                    "state": "queued",
                }
            )
            self.refresh()

    def refresh(self):
        self.table.set_records(
            ["Document / revision", "Destination", "Mode / budget", "State"],
            [
                [
                    f"{e['name']} · r{e['snapshot'].revision}",
                    e["path"],
                    e["preset"]["mode"] + ' / ' + ('one frame' if e['preset'].get('work') == 'complete_frame'
                                                         else str(e['preset'].get('samples', 1)) + ' samples'),
                    e["state"],
                ]
                for e in self.entries
            ],
        )

    def start(self):
        if self.running is not None:
            return
        self.cancelled = False
        self.next()

    def next(self):
        if self.cancelled:
            return
        index = next((i for i, e in enumerate(self.entries) if e["state"] == "queued"), None)
        if index is None:
            self.status.setText("Queue finished.")
            return
        self.running = index
        entry = self.entries[index]
        entry["state"] = "running"
        self.refresh()
        from ..services.export_queue import render_export

        snapshot, path, preset = entry["snapshot"], entry["path"], entry["preset"]
        progress = self.jobs.progress_callback(index, 'export',
            (lambda done, total: f'{done}/{total} complete frames') if preset.get('work') == 'complete_frame' else None)
        self.jobs.submit(
            index, "export", lambda cancel: render_export(snapshot, path, preset, cancel, progress)
        )

    def job_finished(self, revision, kind, result):
        self.entries[revision]["state"] = "done"
        self.running = None
        self.refresh()
        self.next()

    def failed(self, revision, kind, error):
        self.entries[revision]["state"] = "failed: " + error
        self.running = None
        self.refresh()
        self.next()

    def cancel(self):
        self.cancelled = True
        self.jobs.cancel()
        if self.running is not None:
            self.entries[self.running]["state"] = "cancelled"
            self.running = None
        self.refresh()
        self.status.setText("Queue cancelled; completed files are preserved.")

    def closeEvent(self, event):
        self.cancel()
        event.accept()


class StorageManager(ToolWindow):
    document_bound = False

    def __init__(self, window):
        super().__init__(window, "Analysis storage and retention")
        from ..runtime import user_directory

        self.root = user_directory() / "analysis-runs"
        self.records = []
        self.receipt = None
        self.table = DataTable(["Run", "Size · MiB", "Files", "Prescription bundle"])
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.layout_box.addWidget(self.table)
        bar = QHBoxLayout()
        self.layout_box.addLayout(bar)
        for title, fn in [
            ("Refresh usage", self.refresh),
            ("Archive selected runs", self.archive),
            ("Restore archived runs", self.restore),
            ("Load retention receipt…", self.load_receipt),
        ]:
            self.button(title, fn, bar)
        self.layout_box.addWidget(self.status)
        self.status.setText(
            "Retention moves selected directories to recoverable managed storage. No automatic deletion."
        )
        self.refresh()

    def refresh(self):
        from ..services.retention import inventory

        root = self.root
        self.jobs.submit(0, "inventory", lambda cancel: inventory(root, cancel))

    def archive(self):
        ids = [self.records[i.row()]["id"] for i in self.table.selectionModel().selectedRows()]
        if not ids:
            self.status.setText("Select saved runs to retain.")
            return
        from ..services.retention import archive

        root = self.root
        self.jobs.submit(0, "archive", lambda cancel: archive(root, ids, cancel))

    def restore(self):
        if not self.receipt:
            return
        from ..services.retention import restore

        root, receipt = self.root, copy.deepcopy(self.receipt)
        self.jobs.submit(0, "restore", lambda cancel: restore(root, receipt, cancel))

    def load_receipt(self):
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Restore archived runs",
            str(self.root / ".retained"),
            "Retention receipt (receipt.json)",
        )
        if path:
            try:
                candidate = Path(path).resolve()
                if (
                    candidate.parent.parent != self.root.resolve() / ".retained"
                    or candidate.name != "receipt.json"
                ):
                    raise ValueError("Choose a receipt in this managed storage location.")
                self.receipt = json.loads(candidate.read_text(encoding="utf8"))
                self.restore()
            except (OSError, ValueError) as error:
                self.status.setText(str(error))

    def job_finished(self, revision, kind, result):
        if kind == "inventory":
            self.records = result
            self.table.set_records(
                ["Run", "Size · MiB", "Files", "Prescription bundle"],
                [[r["id"], f"{r['bytes'] / 1048576:.2f}", r["files"], "Yes" if r["bundle"] else "No"] for r in result],
            )
            self.status.setText(
                f"{sum(r['bytes'] for r in result) / 1048576:.2f} MiB in use by {len(result)} saved run{'s' if len(result) != 1 else ''}. Archived runs can be restored."
            )
            return
        if kind == "archive":
            self.receipt = result
        self.refresh()


class GlassComparison(ToolWindow):
    def __init__(self, window):
        super().__init__(window, "Glass catalog")
        self.project = window.p.clone()
        bar = QHBoxLayout()
        self.filter = QLineEdit()
        self.filter.setPlaceholderText("Search glass name, catalog or provenance")
        bar.addWidget(self.filter, 1)
        edit = QPushButton("Edit catalog…")
        edit.setToolTip("Add, change or remove glasses in this design")
        edit.clicked.connect(self.edit_catalog)
        bar.addWidget(edit)
        self.layout_box.addLayout(bar)
        self.table = DataTable(["Glass", "Model", "Index at 0.55 µm", "Published range · µm", "Source"])
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setMinimumHeight(200)
        self.layout_box.addWidget(self.table, 2)
        self.plot = NumericalPlot("Dispersion", x_label="Wavelength · µm", y_label="Refractive index")
        self.layout_box.addWidget(self.plot)
        self.source = QPlainTextEdit()
        self.source.setReadOnly(True)
        self.layout_box.addWidget(self.source)
        self.layout_box.addWidget(self.status)
        self.filter.textChanged.connect(self.refresh)
        self.table.selectionModel().selectionChanged.connect(self.compare)
        # The catalog editor applies later; the list follows the document when it does.
        window.ui_events.preview_changed.connect(self.document_changed)
        self.refresh()

    def edit_catalog(self):
        self.document_window.materials()

    def document_changed(self):
        window = self.document_window
        if window.session is not self.document_session or window.p.materials == self.project.materials:
            return
        self.project = window.p.clone()
        self.refresh()

    def refresh(self, *args):
        term = self.filter.text().casefold()
        self.names = []
        rows = []
        for name, material in self.project.materials.items():
            data = (
                material.to_dict()
                if hasattr(material, "to_dict")
                else __import__("dataclasses").asdict(material)
            )
            if term and term not in (name + " " + json.dumps(data.get("metadata", {}))).casefold():
                continue
            self.names.append(name)
            try:
                index = material.index(0.55)
            except ValueError:
                index = "out of range"
            rows.append(
                [
                    name,
                    material.formula[:1].upper() + material.formula[1:],
                    str(index),
                    str(data.get("wavelength_range", data.get("wavelength_range_um", "Unspecified"))),
                    json.dumps(data["metadata"])[:160] if data.get("metadata") else "No source specified",
                ]
            )
        self.table.set_records(["Glass", "Model", "Index at 0.55 µm", "Published range · µm", "Source"], rows)
        self.plot.curves = []
        self.plot.update()
        self.source.clear()
        self.status.setText('Select a glass to plot its refractive index. Ctrl-click another to compare.'
                            if rows else 'No matching glass. Clear the search or try a different name.')

    def compare(self, *args):
        names = [self.names[i.row()] for i in self.table.selectionModel().selectedRows()]
        curves = []
        sources = []
        for name in names:
            material = self.project.materials[name]
            values = []
            for wave in np.linspace(0.365, 1.014, 200):
                try:
                    values.append([wave, material.index(wave)])
                except ValueError:
                    values.append([wave, float("nan")])
            curves.append((name, values))
            sources.append(__import__("dataclasses").asdict(material))
        self.plot.curves = curves
        self.plot.update()
        self.source.setPlainText(json.dumps(sources, indent=2))
        self.status.setText(
            "Published ranges constrain samples; missing material validity is shown as unspecified."
        )


class Dependencies(ToolWindow):
    def __init__(self, window):
        super().__init__(window, "Dependencies and constraint checks")
        self.project = window.p.clone()
        tabs = QTabWidget()
        self.layout_box.addWidget(tabs)
        from .dependency_graph import DependencyGraph

        self.graph = DependencyGraph(self.project)
        tabs.addTab(self.graph, "Dependency graph")
        rows = []
        for link in self.project.links:
            inputs = link.get("inputs", {})
            rows.append({"target": link["target"], "expression": link["expression"], "inputs": inputs})
        relationships = DataTable(["Target", "Expression", "Named inputs"])
        relationships.set_records(
            ["Target", "Expression", "Named inputs"],
            [[json.dumps(r["target"]), r["expression"], json.dumps(r["inputs"])] for r in rows],
        )
        tabs.addTab(relationships, "Relationships")
        self.constraints = DataTable(
            ["Condition", "Surface / control", "Quantity", "Measured", "Limit", "Met"]
        )
        tabs.addTab(self.constraints, "Constraint checks")
        margin_page = __import__("PySide6.QtWidgets", fromlist=["QWidget"]).QWidget()
        margin_layout = QVBoxLayout(margin_page)
        self.quantity = QComboBox()
        self.quantity.currentTextChanged.connect(self.draw_margins)
        margin_layout.addWidget(self.quantity)
        self.witness_plot = NumericalPlot("Constraint margins", x_label="Witness", y_label="Signed margin")
        margin_layout.addWidget(self.witness_plot)
        tabs.addTab(margin_page, "Margins")
        self.margin_rows = []
        from ..schematic import LensView

        self.geometry_view = LensView()
        self.geometry_view.read_only = True
        self.geometry_view.set_project(self.project)
        tabs.addTab(self.geometry_view, "Physical witness")
        self.witnesses = []
        self.constraints.selectionModel().currentRowChanged.connect(
            lambda index, previous: self.inspect_witness(index.row()) if index.isValid() else None
        )
        self.button("Calculate constraint checks", self.calculate)
        self.layout_box.addWidget(self.status)

    def calculate(self):
        from ..engineering import constraint_report

        snapshot = self.document_session.snapshot()
        self.project = snapshot.project()
        self.graph.set_project(self.project)
        self.jobs.submit(
            snapshot.revision,
            "constraints",
            lambda cancel: constraint_report(snapshot.project(), cancel=cancel),
        )

    def job_finished(self, revision, kind, result):
        rows = []
        self.margin_rows = []
        self.witnesses = []
        for condition in result.get("conditions", []):
            if condition.get("error"):
                rows.append(
                    [str(condition.get("zoom")), "", "Unresolved condition", condition["error"], "", False]
                )
                self.witnesses.append((condition, {}))
            for witness in condition.get("checks", []):
                value = witness.get("sampled_max", witness.get("minimum_mm", witness.get("sampled_min")))
                limit = witness.get("limit")
                rows.append(
                    [
                        str(condition.get("zoom")),
                        witness.get("surface_uid", witness.get("control", "")),
                        witness.get("quantity", ""),
                        str(value),
                        str(limit),
                        witness.get("met"),
                    ]
                )
                self.witnesses.append((condition, witness))
                if isinstance(value, (int, float)) and isinstance(limit, (int, float)):
                    self.margin_rows.append(
                        (
                            witness["quantity"],
                            len(rows),
                            value - limit
                            if "sampled_min" in witness or "minimum_mm" in witness
                            else limit - value,
                        )
                    )
        self.constraints.set_records(
            ["Condition", "Surface / control", "Quantity", "Measured", "Limit", "Met"], rows
        )
        previous = self.quantity.currentText()
        self.quantity.clear()
        self.quantity.addItems(sorted({quantity for quantity, _, _ in self.margin_rows}))
        self.quantity.setCurrentText(
            previous
            if previous in [self.quantity.itemText(i) for i in range(self.quantity.count())]
            else "glass_thickness_mm"
        )
        self.draw_margins()
        self.status.setText(result.get("method", "Sampled witnesses; unsampled geometry is not certified."))

    def draw_margins(self, *args):
        quantity = self.quantity.currentText()
        self.witness_plot.y_label = "Signed margin · " + (
            "mm" if quantity.endswith("_mm") else "dimensionless slope"
        )
        self.witness_plot.curves = [
            (
                "Positive means within limit",
                [[index, value] for name, index, value in self.margin_rows if name == quantity],
            )
        ]
        self.witness_plot.update()

    def inspect_witness(self, index):
        if not 0 <= index < len(self.witnesses):
            return
        condition, witness = self.witnesses[index]
        project = self.project.clone()
        project.zoom = condition["zoom"]
        if np.isfinite(condition["distance_mm"]):
            project.preview["distance"] = condition["distance_mm"]
        self.geometry_view.set_project(project)
        self.geometry_view.selection = [
            i
            for i, s in enumerate(project.surfaces)
            if s.uid in (witness.get("surface_uid"), witness.get("next_surface_uid"))
        ] or [0]
        points = witness.get("sampled_min_points_mm") or (
            [witness["sampled_max_point_mm"]] * 2 if "sampled_max_point_mm" in witness else []
        )
        self.geometry_view.inspected_paths = [points] if points else []
        self.geometry_view.fit_view()
        self.geometry_view.update()
        parts = []
        for key in ('constraint', 'surface_uid', 'sampled_min_mm', 'sampled_max_mm', 'limit_mm', 'passed'):
            if key in witness:
                parts.append(f"{key.replace('_', ' ')}: {witness[key]}")
        self.status.setText(' · '.join(parts) or 'Witness selected')


def show(window, kind):
    classes = {
        "sweeps": SweepBuilder,
        "queue": ExportQueue,
        "storage": StorageManager,
        "glass_compare": GlassComparison,
        "dependencies": Dependencies,
    }
    attribute = kind + "_window"
    if (
        not hasattr(window, attribute)
        or kind not in ("queue", "storage")
        and getattr(window, attribute).document_session is not window.session
    ):
        setattr(window, attribute, classes[kind](window))
    dialog = getattr(window, attribute)
    dialog.show()
    dialog.raise_()
