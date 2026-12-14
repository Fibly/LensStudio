"""Pinned metrics and explicit targets compared only at matching saved conditions."""

import json
import math
from PySide6.QtWidgets import QHBoxLayout, QComboBox, QLineEdit, QLabel, QFileDialog
from .productivity import ToolWindow
from .data_table import DataTable
from ..analysis_runs import leaves, read_run, compare
from .reports import report_title



def qualification_text(value):
    return "passed" if value is True else "not passed" if value is False else "not reported"


def metric_label(path):
    """A metric path such as rows[2].rms_mm as words: Rows 3 · RMS (mm).
    Keys such as a wavelength (0.486327) keep their decimal point."""
    import re
    units = {"mm": "mm", "um": "µm", "deg": "°", "percent": "%"}
    words = []
    for part in re.split(r"(?<=[A-Za-z_\]])\.|\.(?=[A-Za-z_])", path):
        index = re.findall(r"\[(\d+)\]", part)
        part = re.sub(r"\[\d+\]", "", part)
        unit = re.search(r"_(mm|um|deg|percent)$", part)
        if unit:
            part = part[:unit.start()]
        text = " ".join(w.upper() if w in ("rms", "efl", "psf", "mtf", "opd", "na") else w for w in part.split("_")) + "".join(" " + str(int(i) + 1) for i in index)
        words.append(text + (f" ({units[unit.group(1)]})" if unit else ""))
    text = " · ".join(words)
    return text[:1].upper() + text[1:]

class Dashboard(ToolWindow):
    def __init__(self, window):
        super().__init__(window, "Pinned analysis dashboard")
        self.record = None
        self.reference = None
        self.pins = window.session.view_state.setdefault("dashboard_pins", [])
        from PySide6.QtWidgets import QFormLayout, QPushButton
        from .kit import flow_row
        form = QFormLayout()
        self.layout_box.addLayout(form)
        self.metric_picker = QComboBox()
        self.metric_picker.setEditable(True)
        self.metric_picker.setAccessibleName("Metric to pin")
        form.addRow("Metric", self.metric_picker)
        self.target = QLineEdit()
        self.target.setPlaceholderText("Optional")
        self.relation = QComboBox()
        for label, value in (("At most", "max"), ("At least", "min"), ("Equal to", "equal")):
            self.relation.addItem(label, value)
        self.relation.setAccessibleName("Target relation")
        self.target.setAccessibleName("Target value")
        target = QHBoxLayout()
        target.addWidget(self.relation)
        target.addWidget(self.target, 1)
        form.addRow("Target", target)

        def buttons(entries):
            made = []
            for title, fn in entries:
                button = QPushButton(title)
                button.clicked.connect(fn)
                made.append(button)
            return flow_row(*made)
        # Pinning acts on the fields above; loading and saving act on the whole dashboard.
        self.layout_box.addWidget(buttons([("Pin metric", self.pin), ("Remove selected", self.remove)]))
        self.layout_box.addWidget(buttons([
            ("Use current analysis", self.current),
            ("Load analysis…", self.load),
            ("Compare with reference…", lambda: self.load(True)),
            ("Save dashboard…", self.export),
            ("Load dashboard…", self.import_dashboard),
        ]))
        self.table = DataTable(["Metric", "Value", "Target", "Reference and change", "Meets target"])
        self.layout_box.addWidget(self.table)
        self.layout_box.addWidget(self.status)
        self.layout_box.addWidget(
            QLabel(
                "Comparisons need matching analysis types, units, conditions and settings. Meeting a target does not qualify a design."
            )
        )
        self.current()

    def current(self):
        path = (self.document_session.results.get("analysis") or {}).get("run_path")
        if not path:
            self.status.setText("Calculate or load a saved analysis first.")
            return
        self.jobs.submit(0, "current", lambda cancel: read_run(path))

    def load(self, reference=False):
        path, _ = QFileDialog.getOpenFileName(self, "Saved analysis", "", "JSON (*.json)")
        if path:
            self.jobs.submit(0, "reference" if reference else "current", lambda cancel: read_run(path))

    def pin(self):
        index = self.metric_picker.currentIndex()
        text = self.metric_picker.currentText()
        data = self.metric_picker.itemData(index) if index >= 0 and self.metric_picker.itemText(index) == text else None
        metric = data or text  # a typed path has no item data
        target = self.target.text().strip()
        try:
            target = float(target) if target else None
        except ValueError:
            self.status.setText("Target must be a numerical value in the selected metric units.")
            return
        if target is not None and not math.isfinite(target):
            self.status.setText("Target must be finite.")
            return
        if metric and not any(p["metric"] == metric for p in self.pins):
            self.pins.append({"metric": metric, "target": target, "relation": self.relation.currentData()})
            self.refresh()

    def remove(self):
        rows = self.table.selectionModel().selectedRows()
        for index in sorted((i.row() for i in rows), reverse=True):
            self.pins.pop(index)
        self.refresh()

    def job_finished(self, revision, kind, result):
        if kind == "export":
            self.status.setText("Saved dashboard " + str(result))
            return
        if kind == "dashboard":
            self.pins[:] = result["pins"]
            self.record = result.get("run")
            self.reference = result.get("reference")
            self.refresh()
            self.status.setText("Dashboard loaded. Saved analyses are unchanged.")
            return
        if kind == "reference":
            if self.record is None:
                self.status.setText("Load the current analysis first.")
                return
            try:
                comparison = compare(self.record, result)
            except ValueError as error:
                self.status.setText(str(error))
                return
            if not comparison["settings_match"]:
                self.status.setText("Reference conditions/settings differ; comparison was not applied.")
                return
            self.reference = result
        else:
            self.record = result
            self.reference = None
            values = dict(leaves(result["result"]))
            self.metric_picker.clear()
            # Readable labels; the canonical path stays as the item data.
            for k, v in values.items():
                if type(v) in (int, float) and not k.startswith(("spots[", "pupils[", "psf[", "mtf[")):
                    self.metric_picker.addItem(metric_label(k), k)
        self.refresh()
        self.status.setText(
            f"{report_title(self.record['kind'])} · {self.record.get('completion', 'done').capitalize()} · checks {qualification_text(self.record.get('qualified'))}"
        )

    def refresh(self):
        values = dict(leaves(self.record["result"])) if self.record else {}
        baseline = dict(leaves(self.reference["result"])) if self.reference else {}
        rows = []
        for pin in self.pins:
            value = values.get(pin["metric"])
            other = baseline.get(pin["metric"])
            target = pin["target"]
            met = ""
            if target is not None and type(value) in (int, float):
                met = (
                    value <= target
                    if pin["relation"] == "max"
                    else value >= target
                    if pin["relation"] == "min"
                    else math.isclose(value, target, rel_tol=1e-9, abs_tol=1e-12)
                )
            delta = (
                f"{other} / Δ {value - other:.12g}"
                if type(value) in (int, float) and type(other) in (int, float)
                else ""
            )
            rows.append(
                [
                    pin["metric"],
                    str(value) if value is not None else "unavailable",
                    str(target) if target is not None else "",
                    delta,
                    str(met),
                ]
            )
        self.table.set_records(["Metric", "Value", "Target", "Reference and change", "Meets target"], rows)

    def export(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Save pinned metrics and targets", "dashboard.json", "JSON (*.json)"
        )
        if path:
            from ..storage import atomic_json

            data = {
                "schema": 1,
                "pins": json.loads(json.dumps(self.pins)),
                "run": self.record,
                "reference": self.reference,
            }
            self.jobs.submit(
                0, "export", lambda cancel: (atomic_json(path, data, cancel=cancel, indent=2), path)[1]
            )

    def import_dashboard(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load reusable dashboard", "", "JSON (*.json)")
        if path:

            def read(cancel):
                from ..validation import validate_run

                data = json.loads(__import__("pathlib").Path(path).read_text(encoding="utf8"))
                if data.get("schema") != 1 or not isinstance(data.get("pins"), list):
                    raise ValueError("Unsupported dashboard")
                for pin in data["pins"]:
                    if (
                        not isinstance(pin.get("metric"), str)
                        or pin.get("relation") not in ("min", "max", "equal")
                        or pin.get("target") is not None
                        and (type(pin["target"]) not in (int, float) or not math.isfinite(pin["target"]))
                    ):
                        raise ValueError("Invalid metric target")
                for key in ("run", "reference"):
                    if data.get(key) is not None:
                        validate_run(data[key])
                if data.get("reference") and (
                    not data.get("run") or not compare(data["run"], data["reference"])["settings_match"]
                ):
                    raise ValueError("Dashboard reference conditions differ")
                if cancel.is_set():
                    raise InterruptedError("Dashboard load cancelled")
                return data

            self.jobs.submit(0, "dashboard", read)


def show(window):
    # A dashboard belongs to its document; independent document pins are retained.
    identity = window.session.identity
    dashboards = getattr(window, "dashboards", {})
    window.dashboards = dashboards
    if identity not in dashboards:
        dashboards[identity] = Dashboard(window)
    dashboards[identity].show()
    dashboards[identity].raise_()
