"""Modeless, snapshot-owned optimization and manufacturing studies."""

import json
import re
import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QComboBox,
    QTableWidget,
    QTableWidgetItem,
    QPushButton,
    QLabel,
    QPlainTextEdit,
    QSpinBox,
    QProgressBar,
    QTabWidget,
    QFileDialog,
)
from ..jobs import Jobs
from ..parameter_catalog import parameters
from ..parameters import reference_key
from .controls import EngineeringDelegate, configure_table, NUMBER, numeric
from .diagnostics import NumericalPlot


class BoundsDelegate(EngineeringDelegate):
    """Fit the display to narrow columns while retaining full-precision edits."""
    def initStyleOption(self, option, index):
        super().initStyleOption(option, index)
        room = self.parent().columnWidth(index.column()) - 20
        if option.fontMetrics.horizontalAdvance(option.text) <= room:
            return
        if index.column() == 0:
            option.text = re.sub(r"^Surface (\d+) · ", r"S\1 ", option.text)
        else:
            try:
                number = float(index.data())
            except (TypeError, ValueError):
                return
            for digits in range(8, 2, -1):
                option.text = format(number, f".{digits}g")
                if option.fontMetrics.horizontalAdvance(option.text) <= room:
                    break


class StudyWorkbench(QDialog):
    def __init__(self, window, tolerance=False):
        super().__init__(window)
        self.document_window = window
        self.tolerance = tolerance
        self.project = window.p.clone()
        self.snapshot = None
        self.candidate = None
        self.history = []
        self.report = None
        self.document_id = window.session.identity
        self.setWindowTitle("Tolerance workbench" if tolerance else "Optimization workbench")
        self.resize(940, 800)
        self.jobs = Jobs(self.job_finished, self.failed, self.progress, finished=self.job_ended)
        self.finished.connect(lambda _code: self.jobs.cancel())
        self.jobs.pool.setMaxThreadCount(1)
        window.aux_jobs.append(self.jobs)
        from PySide6.QtWidgets import QScrollArea, QWidget

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = self.scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        content = QWidget()
        layout = QVBoxLayout(content)
        scroll.setWidget(content)
        outer.addWidget(scroll)
        self.setMinimumSize(520, 360)
        from .kit import flow_row, labelled
        from .panels import link_button
        if tolerance:
            # The links continue on the next line in a narrow area.
            links = [link_button(window, key, text) for key, text in [
                ("tolerance_editor", "Manufacturing tolerances"), ("tolerance_correlation", "Correlations"),
                ("tolerance_run_settings", "Trials and compensators"), ("alignment", "Alignment")]]
            layout.addWidget(flow_row(QLabel("Definitions"), *links))
        else:
            self.goal_summary = QLabel()
            self.goal_summary.setWordWrap(True)
            self.goal_summary.setObjectName("panel_title")
            layout.addWidget(self.goal_summary)
            self.goal_link = link_button(window, "merit_editor", "Edit goals and weights")
            self.goal_link.clicked.connect(self.sync_from_document)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.picker = QComboBox()
        self.refresh_parameters()
        bar.addWidget(self.picker, 1)
        self.picker.setAccessibleName("Parameter to add")
        add = QPushButton("Add variable")
        add.clicked.connect(self.add_variable)
        bar.addWidget(add)
        remove = self.remove_button = QPushButton("Remove selected")
        remove.setEnabled(False)
        remove.clicked.connect(self.remove_variable)
        bar.addWidget(remove)
        self.variables = QTableWidget(0, 4 if tolerance else 5)
        # Allow a short workbench to give more space to the controls below the table.
        from PySide6.QtWidgets import QSizePolicy
        self.variables.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self.variables.setMinimumHeight(115)
        self.variables.setAccessibleName("Manufacturing deviations" if tolerance else "Optimization bounds")
        self.variables.itemSelectionChanged.connect(
            lambda: remove.setEnabled(bool(self.variables.selectedIndexes())))
        self.variables.setHorizontalHeaderLabels(
            [
                "Parameter",
                "Lower deviation" if tolerance else "Lower bound",
                "Upper deviation" if tolerance else "Upper bound",
                "Distribution" if tolerance else "Scale",
            ] + ([] if tolerance else ["Current"])
        )
        configure_table(self.variables, {1: NUMBER, 2: NUMBER} if tolerance else None)
        self.variables.setSelectionBehavior(QTableWidget.SelectItems)
        # The parameter name takes the spare width, so the table fills its area.
        from PySide6.QtWidgets import QHeaderView
        header = self.variables.horizontalHeader()
        if tolerance:
            header.setSectionResizeMode(0, QHeaderView.Stretch)
        else:
            self.variables.setItemDelegate(BoundsDelegate(self.variables, {c: NUMBER for c in range(1, 5)}))
            header.moveSection(4, 1)
            self.variables.verticalHeader().hide()
            self.variables.setHorizontalScrollMode(QTableWidget.ScrollPerPixel)
            self.variables.horizontalHeaderItem(3).setToolTip("Typical change in this parameter, used to scale the solver steps.")
            self.radii_button = QPushButton("Add all radii")
            self.radii_button.setToolTip("Add independent curved surfaces with ±10% bounds. Existing rows keep their bounds.")
            self.radii_button.clicked.connect(self.add_radii)
            bar.removeWidget(remove)
            layout.addWidget(flow_row(self.radii_button, remove, self.goal_link))
        layout.addWidget(self.variables, 1)
        self.references = []
        self.load_variables()
        settings = self.settings(self.project)
        form = QFormLayout()
        layout.addLayout(form)
        self.count = QSpinBox()
        self.count.setRange(1, 100000 if tolerance else 10000)
        self.count.setValue(settings.get("trials" if tolerance else "evaluation_budget", 100))
        self.seed = QSpinBox()
        self.seed.setRange(0, 2147483647)
        self.seed.setValue(settings.get("seed", 42))
        # Signed: a diverging design has a negative focal length.
        self.target = numeric(-1e6, 1e6, " mm")
        self.target.setValue(self.focal_target())
        self.mode = QComboBox()
        self.mode.addItems(["Monte Carlo", "Sensitivity"] if tolerance else ["Optimization"])
        if tolerance:
            form.addRow("Seeded trials", self.count)
            form.addRow("Seed", self.seed)
            form.addRow("Focal target", self.target)
            form.addRow("Calculation", self.mode)
            self.plot = NumericalPlot("Live residual / merit", x_label="Evaluation or trial", y_label="Residual norm")
        else:
            self.starts = QSpinBox()
            self.starts.setRange(1, 10000)
            self.starts.setValue(settings.get("multistart", 1))
            self.starts.setToolTip("Split the search budget across starting points. The first uses the current design.")
            self.count.setToolTip("Maximum search evaluations, including solver steps. Final checks are separate.")
            self.seed.setToolTip("Repeat the random starting points with the same seed.")
            self.target_row = labelled("Focal target", self.target)
            self.seed_row = labelled("Seed", self.seed)
            self.seed_row.setVisible(self.starts.value() > 1)
            self.starts.valueChanged.connect(lambda n: self.seed_row.setVisible(n > 1))
            for widget, name in [(self.count, "Evaluation budget"), (self.starts, "Starts"),
                                 (self.seed, "Seed"), (self.target, "Focal target")]:
                widget.setAccessibleName(name)
            layout.addWidget(flow_row(self.target_row, labelled("Evaluations", self.count),
                                      labelled("Starts", self.starts), self.seed_row))
            self.show_goals()
            self.plot = NumericalPlot("Best search cost", x_label="Evaluation", y_label="Cost")
        self.plot.setMinimumSize(260, 180)
        self.plot.empty_text = "Run to plot the trials" if tolerance else "Waiting for the first measurement…"
        self.details = QPlainTextEdit()
        self.details.setReadOnly(True)
        self.details.setPlaceholderText("The report of the last run appears here.")
        self.details.setMaximumHeight(180)
        if tolerance:
            layout.addWidget(self.plot)
            layout.addWidget(self.details)
        else:
            self.run_tabs = QTabWidget()
            self.run_tabs.setDocumentMode(True)
            self.run_tabs.addTab(self.plot, "Search")
            self.outcomes = QTableWidget(0, 4)
            self.outcomes.setHorizontalHeaderLabels(["Goal", "Start", "Result", "Tolerance"])
            configure_table(self.outcomes, readonly=True)
            self.outcomes.verticalHeader().hide()
            self.outcomes.setAccessibleName("Measured goals before and after optimization")
            self.outcomes.setHorizontalScrollMode(QTableWidget.ScrollPerPixel)
            self.run_tabs.addTab(self.outcomes, "Goals")
            self.changes = QTableWidget(0, 3)
            self.changes.setHorizontalHeaderLabels(["Parameter", "Start", "Result"])
            configure_table(self.changes, readonly=True)
            self.changes.verticalHeader().hide()
            self.changes.setAccessibleName("Parameter changes")
            self.run_tabs.addTab(self.changes, "Changes")
            self.run_tabs.addTab(self.details, "Run details")
            layout.addWidget(self.run_tabs, 2)
            self.run_tabs.hide()
            self.progress_bar = QProgressBar()
            self.progress_bar.setFormat("%v / %m search evaluations")
            self.progress_bar.hide()
        self.status = QLabel(self.setup_hint())
        self.status.setWordWrap(True)
        # Status and actions stay below the scrolling settings, always in view.
        bottom = QWidget()
        bottom.setObjectName('study_footer')
        bottom.setAttribute(Qt.WA_StyledBackground, True)
        footer = QVBoxLayout(bottom)
        footer.setContentsMargins(10, 7, 10, 9)
        outer.setSpacing(0)
        outer.addWidget(bottom)
        if not tolerance:
            footer.addWidget(self.progress_bar)
        footer.addWidget(self.status)
        actions = QHBoxLayout()
        footer.addLayout(actions)
        for label, fn in [
            ("Run", self.start),
            ("Cancel", lambda: self.jobs.cancel("study")),
            ("Resume…", self.resume),
            ("Save report…", self.export),
            ("Compare candidate", self.compare),
            ("Accept candidate", self.accept_candidate),
        ]:
            button = QPushButton(label)
            button.setAutoDefault(False)
            if label == "Run":
                self.run_button = button
                button.setObjectName('primary')
            if label == "Save report…":
                self.save_button = button
                button.setEnabled(False)
            if label == "Compare candidate":
                self.compare_button = button
                button.setEnabled(False)
            if label == "Resume…":
                self.resume_button = button
            # clicked passes a checked flag that must not reach start(resume).
            button.clicked.connect(lambda _checked=False, fn=fn: fn())
            actions.addWidget(button)
            if label == "Cancel":
                # Cancel is available only while a study runs.
                self.cancel_button = button
                button.setEnabled(False)
            if label == "Accept candidate":
                self.accept_button = button
                button.setEnabled(False)
            if label in ("Resume…",) and not tolerance:
                button.hide()
            if tolerance and label in ("Compare candidate", "Accept candidate"):
                button.hide()

        if not tolerance:
            self.run_settings = None
            for widget in (self.count, self.seed, self.starts, self.target):
                widget.valueChanged.connect(self.update_candidate)
            self.variables.itemChanged.connect(self.update_candidate)
            window.ui_events.preview_changed.connect(self.design_changed)
        else:
            window.ui_events.preview_changed.connect(self.update_candidate)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.tolerance:
            # Keep the parameter readable when a larger font widens the other headers.
            from .controls import fit_header_text
            fit_header_text(self.variables)
            header = self.variables.horizontalHeader()
            header.setMinimumSectionSize(header.fontMetrics().horizontalAdvance('Parameter') + 18)
            self.variables.verticalHeader().setDefaultSectionSize(max(28, self.variables.fontMetrics().height() + 8))
        else:
            width = self.variables.viewport().width()
            header = self.variables.horizontalHeader()
            header.setMinimumSectionSize(48)
            for col, title in enumerate(("Parameter", "Lower bound", "Upper bound", "Scale", "Current")):
                short = title.replace(" bound", "") if width < 470 else title
                self.variables.horizontalHeaderItem(col).setText(short)
                minimum = self.variables.fontMetrics().horizontalAdvance(short) + 18
                share = (.30,.18,.18,.15,.19)[col]
                self.variables.setColumnWidth(col, max(minimum, int(width * share)))

    def refresh_parameters(self):
        previous = self.picker.currentData()
        self.picker.clear()
        self.catalog = {reference_key(e["reference"]): e for e in parameters(self.project)}
        for entry in self.catalog.values():
            if entry["independent"]:
                self.picker.addItem(entry["label"] + " · " + entry["dimension"], entry)
                if previous and previous["reference"] == entry["reference"]:
                    self.picker.setCurrentIndex(self.picker.count() - 1)

    def show_goals(self):
        from ..imaging_editors import OPERANDS
        ops = self.project.optimization.get("operands")
        self.target_row.setVisible(not ops)
        self.goal_summary.setText(
            "Custom goals · " + ", ".join(OPERANDS.get(op["type"], op["type"]) for op in ops)
            if ops else "Focal length, squeeze, RMS spot radius and transmission"
        )

    def design_changed(self):
        if self.document_id == self.document_window.session.identity:
            self.sync_from_document()
            if self.document_window.session.revision != getattr(self, "catalog_revision", None):
                self.catalog_revision = self.document_window.session.revision
                self.project = self.document_window.p.clone()
                self.refresh_parameters()
                self.show_goals()
                from PySide6.QtCore import QSignalBlocker
                with QSignalBlocker(self.variables):
                    for row, ref in enumerate(self.references):
                        self.show_current(row, ref)
        self.update_candidate()

    def show_current(self, row, ref):
        entry = self.catalog.get(reference_key(ref))
        item = QTableWidgetItem(str(entry["value"]) if entry else "Unavailable")
        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
        if entry:
            self.variables.item(row, 0).setText(entry["label"])
            item.setToolTip(f'{entry["value"]} {entry["dimension"]}')
        self.variables.setItem(row, 4, item)

    def draft(self):
        rows = tuple((reference_key(ref), *(self.variables.item(i, c).text() if self.variables.item(i, c) else ""
                                            for c in (1, 2, 3))) for i, ref in enumerate(self.references))
        return rows, self.count.value(), self.starts.value(), self.seed.value(), self.target.value()

    def setup_hint(self):
        if not self.references:
            return "Choose a parameter above and select Add variable." if self.tolerance else "Add a variable or all radii, then check the bounds and select Run."
        if self.tolerance:
            return "Enter lower and upper deviations that include zero, then select Run."
        return "Bounds must include the current value. Run searches on a copy of the design."

    def update_candidate(self):
        available = self.candidate is not None and self.current()
        if self.candidate is not None and not self.tolerance:
            if not available:
                self.status.setText("The design or settings changed. Run again before accepting this candidate.")
            elif self.report:
                self.status.setText(self.result_message)
        self.compare_button.setEnabled(available)
        self.accept_button.setEnabled(available)
        if not available and getattr(self, "offered", None) is not None:
            if self.document_window.candidate is self.offered:
                self.document_window.candidate = None
            self.offered = None

    def settings(self, project):
        return project.tolerancing if self.tolerance else project.optimization

    def focal_target(self):
        """The saved target, or the current focal length while the factory 50 mm
        default has never been configured for this design."""
        settings = self.project.optimization
        target = float(settings.get("focal_target", 50.))
        if target == 50. and not settings.get("variables"):
            try:
                from ..optics import focal_lengths
                efl = float(focal_lengths(self.project)[0])
                if 0.001 <= abs(efl) <= 1e6:
                    return round(efl, 3)
            except (ValueError, ArithmeticError):
                pass
        return target

    def load_variables(self):
        from ..optimize import get_parameter

        self.variables.setRowCount(0)
        self.references = []
        for variable in self.settings(self.project).get("variables", []):
            ref = {
                k: v
                for k, v in variable.items()
                if k not in ("lower", "upper", "scale", "step", "distribution")
            }
            if "surface" in ref:
                surface = ref.pop("surface")
                if surface >= 0:
                    ref["surface_uid"] = self.project.surfaces[surface].uid
            self.append_variable(
                ref,
                variable.get("lower", ""),
                variable.get("upper", ""),
                variable.get("distribution", "uniform")
                if self.tolerance
                else variable.get("scale", max(abs(get_parameter(self.project, variable)), 1e-4)),
            )
        self.synced = self.settings_key(self.project)

    def settings_key(self, project):
        """The document settings the workbench edits, one entry per control."""
        settings = self.settings(project)
        count = "trials" if self.tolerance else "evaluation_budget"
        keys = {key: json.dumps(settings.get(key), sort_keys=True, default=str) for key in ("variables", count, "seed")}
        keys["focal_target"] = json.dumps(project.optimization.get("focal_target"))
        if not self.tolerance:
            keys["multistart"] = settings.get("multistart", 1)
            keys["operands"] = json.dumps(settings.get("operands"), sort_keys=True)
        return keys

    def sync_from_document(self):
        """A setting committed by a linked editor replaces the workbench's copy
        of that setting; the workbench's other unsaved edits stay."""
        if self.document_id != self.document_window.session.identity:
            return
        current = self.settings_key(self.document_window.p)
        synced = getattr(self, "synced", None) or {}
        changed = [key for key, value in current.items() if synced.get(key) != value]
        if not changed:
            return
        settings = self.settings(self.document_window.p)
        if "multistart" in changed:
            self.starts.setValue(current["multistart"])
        if "operands" in changed:
            self.project = self.document_window.p.clone()
            self.show_goals()
        if "variables" in changed:
            self.project = self.document_window.p.clone()
            self.refresh_parameters()
            self.load_variables()
        count = "trials" if self.tolerance else "evaluation_budget"
        if count in changed and settings.get(count) is not None:
            self.count.setValue(settings[count])
        if "seed" in changed and settings.get("seed") is not None:
            self.seed.setValue(settings["seed"])
        target = self.document_window.p.optimization.get("focal_target")
        if "focal_target" in changed and target is not None:
            self.target.setValue(target)
        self.synced = current

    def changeEvent(self, event):
        from PySide6.QtCore import QEvent

        if event.type() == QEvent.ActivationChange and self.isActiveWindow() and hasattr(self, "seed"):
            self.sync_from_document()
        super().changeEvent(event)

    def append_variable(self, ref, lo, hi, last):
        row = self.variables.rowCount()
        self.variables.insertRow(row)
        self.references.append(ref)
        label = self.catalog.get(reference_key(ref), {}).get("label", json.dumps(ref))
        for column, value in enumerate((label, lo, hi, last)):
            self.variables.setItem(row, column, QTableWidgetItem(str(value)))
        item = self.variables.item(row, 0)
        item.setFlags(item.flags() & ~Qt.ItemIsEditable)
        item.setToolTip(label)
        if not self.tolerance:
            self.show_current(row, ref)

    def add_radii(self):
        existing = {reference_key(ref) for ref in self.references}
        first = len(self.references)
        curved = {s.uid for s in self.project.surfaces if s.kind not in ("plane", "stop")}
        for key, entry in self.catalog.items():
            ref = entry["reference"]
            if key in existing or not entry["independent"] or ref["property"] != "radius":
                continue
            value = entry["value"]
            if ref.get("surface_uid") not in curved or not value or not np.isfinite(value):
                continue
            span = abs(value) * .1
            self.append_variable(ref, value - span, value + span, span)
        if len(self.references) > first:
            self.select_cell(first, 1)
            self.status.setText(f"Added {len(self.references) - first} radii with ±10% bounds. Review them before running.")
        else:
            self.status.setText("There are no more independent curved surfaces to add.")

    def add_variable(self):
        entry = self.picker.currentData()
        if not entry:
            return
        for row, ref in enumerate(self.references):
            if reference_key(ref) == reference_key(entry["reference"]):
                self.select_cell(row, 1)
                self.status.setText("This variable is already in the table. Edit its values in the selected row.")
                return
        value = entry["value"]
        span = max(abs(value) * 0.1, 1e-4)
        if self.tolerance:
            self.append_variable(entry["reference"], "", "", "uniform")
        else:
            self.append_variable(entry["reference"], value - span, value + span, span)
        self.select_cell(len(self.references) - 1, 1)
        self.status.setText(self.setup_hint())

    def select_cell(self, row, column):
        self.variables.setCurrentCell(row, column)
        self.variables.scrollToItem(self.variables.item(row, column))
        self.variables.setFocus()
        self.scroll.ensureWidgetVisible(self.variables)

    def number(self, row, column):
        item = self.variables.item(row, column)
        try:
            value = float(item.text() if item else '')
            if np.isfinite(value):
                return value
        except ValueError:
            pass
        self.select_cell(row, column)
        field = self.variables.horizontalHeaderItem(column).text().lower()
        raise ValueError(f"Enter a finite number for the {field} in row {row + 1}")

    def remove_variable(self):
        rows = {index.row() for index in self.variables.selectedIndexes()} or {self.variables.currentRow()}
        for row in sorted(rows, reverse=True):
            if row >= 0:
                self.references.pop(row)
                self.variables.removeRow(row)
        self.update_candidate()
        self.status.setText(self.setup_hint())

    def definition(self):
        project = self.project.clone()
        variables = []
        for row, reference in enumerate(self.references):
            lo = self.number(row, 1)
            hi = self.number(row, 2)
            if lo >= hi:
                self.select_cell(row, 2)
                raise ValueError(f"The upper value in row {row + 1} must exceed the lower value")
            if self.tolerance and not lo <= 0 <= hi:
                self.select_cell(row, 1 if lo > 0 else 2)
                raise ValueError(f"The deviations in row {row + 1} must include zero")
            if not self.tolerance:
                from ..optimize import get_parameter
                value = get_parameter(project, reference)
                if not lo <= value <= hi:
                    self.select_cell(row, 1 if value < lo else 2)
                    raise ValueError(f"Bounds in row {row + 1} must include the current value ({value:.9g}).")
            extra = (
                {"distribution": self.variables.item(row, 3).text()}
                if self.tolerance
                else {"scale": self.number(row, 3)}
            )
            if self.tolerance and extra["distribution"] not in ("uniform", "normal"):
                self.select_cell(row, 3)
                raise ValueError("Distribution must be uniform or normal")
            if not self.tolerance and (not np.isfinite(extra["scale"]) or extra["scale"] <= 0):
                self.select_cell(row, 3)
                raise ValueError("Variable scale must be positive and finite")
            variables.append({**reference, "lower": lo, "upper": hi, **extra})
        if not variables:
            self.picker.setFocus()
            raise ValueError(self.setup_hint())
        settings = project.tolerancing if self.tolerance else project.optimization
        settings.update(
            variables=variables,
            seed=self.seed.value(),
            **{"trials" if self.tolerance else "evaluation_budget": self.count.value()},
        )
        if not self.tolerance:
            settings["multistart"] = self.starts.value()
        if self.tolerance or not settings.get("operands"):
            if abs(self.target.value()) < 0.001:
                self.target.setFocus()
                raise ValueError("Set a focal target other than zero")
            project.optimization["focal_target"] = self.target.value()
        project.validate()
        return project

    def start(self, resume=None):
        try:
            if self.document_id != self.document_window.session.identity:
                raise ValueError("Activate the document this workbench belongs to before running it.")
            # Newer settings from a linked editor come first; then the optical data
            # is refreshed while the authored settings are retained.
            self.sync_from_document()
            self.project = self.document_window.p.clone()
            project = self.definition()
            self.candidate = None
            self.document_window.commit(project)
            self.synced = self.settings_key(project)
            self.snapshot = self.document_window.session.snapshot()
            self.update_candidate()
            self.report = None
            self.save_button.setEnabled(False)
            self.details.clear()
            self.plot.curves = []
            self.plot.update()
            self.history = []
            self.status.setText("Running revision " + str(self.snapshot.revision))
            if not self.tolerance:
                self.run_settings = self.draft()
                self.run_tabs.show()
                self.run_tabs.setCurrentIndex(0)
                self.outcomes.setRowCount(0)
                self.changes.setRowCount(0)
                self.run_catalog = self.catalog
                self.progress_bar.setRange(0, self.count.value())
                self.progress_bar.setValue(0)
                self.progress_bar.show()
                self.status.setText("Measuring the starting design…")
            snapshot = self.snapshot
            tolerance = self.tolerance
            mode = self.mode.currentText()
            progress = self.jobs.progress_callback(snapshot.revision, "study")
            if not tolerance:
                emit = self.jobs.signals.progress.emit
                progress.checking = lambda count, grid: emit(
                    snapshot.revision, "study", f"Checking results on CPU at pupil grid {grid} after {count} evaluations…"
                )
            from ..runtime import user_directory

            checkpoint = user_directory() / "tolerance-checkpoints" / (snapshot.session_id + ".json")

            def work(cancel):
                p = snapshot.project()
                if tolerance:
                    from ..tolerancing import monte_carlo, sensitivity

                    report = (
                        monte_carlo(p, cancel, progress, resume=resume, checkpoint=checkpoint)
                        if mode == "Monte Carlo"
                        else sensitivity(p, cancel, progress)
                    )
                    candidate = None
                else:
                    from ..optimize import solve

                    candidate, report = solve(
                        p, p.optimization["variables"], p.optimization["focal_target"], cancel, progress
                    )
                from ..analysis_runs import save_run

                kind = (
                    ("tolerances" if mode == "Monte Carlo" else "sensitivity")
                    if tolerance
                    else "optimization"
                )
                path = save_run(
                    p, kind, p.tolerancing if tolerance else p.optimization, report, cancel=cancel
                )
                return candidate, report, path

            self.jobs.submit(snapshot.revision, "study", work)
            self.cancel_button.setEnabled(True)
            self.run_button.setEnabled(False)
            self.resume_button.setEnabled(False)
        except (ValueError, KeyError, TypeError) as error:
            from .messages import describe_error
            self.status.setText(describe_error(error))

    def resume(self):
        path, _ = QFileDialog.getOpenFileName(self, "Resume matching seeded trials", "", "JSON (*.json)")
        if path:
            self.start(path)

    def progress(self, revision, kind, message):
        self.status.setText(message)
        values = re.findall(r"Evaluation (\d+); (?:search )?merit ([-+0-9.eEinfa]+)", message)
        if values:
            count, value = values[-1]
            try:
                number = float(value)
            except ValueError:
                return
            self.history.append([int(count), number])
            label = "Residual norm"
            if hasattr(self, "progress_bar"):
                label = "Best search cost"
                self.progress_bar.setValue(int(count))
                self.status.setText(f"{count} / {self.progress_bar.maximum()} evaluations · Best search cost {number:.6g}")
            self.plot.curves = [(label, self.history)]
            self.plot.update()

    def show_result(self, path):
        from ..imaging_editors import OPERANDS
        report = self.report
        if not report["improved"]:
            self.candidate = None
        self.progress_bar.setValue(report["evaluations"])
        self.plot.curves = [("Best search cost", [[r["evaluation"], r["best_cost"]] for r in report["history"]])]
        self.plot.update()
        self.outcomes.setRowCount(len(report["targets"]))
        multiple_distances = len({v["distance_mm"] for v in report["targets"]}) > 1
        from ..optimize import operands_for
        ops = operands_for(self.snapshot.project())
        for row, (old, new) in enumerate(zip(report["initial_targets"], report["targets"])):
            op = ops[new["operand"]]
            goal = OPERANDS.get(new["type"], new["type"])
            if new["zoom"] is not None:
                goal += f' · Z {new["zoom"]:g}'
                if multiple_distances:
                    goal += f' · {new["distance_mm"]:g} mm'
            else:
                goal += " · " + new["reduction"]
            for col, value in enumerate((goal, f'{old["value"]:.7g}', f'{new["value"]:.7g}',
                                         "Met" if new["met"] else "Missed")):
                item = QTableWidgetItem(value)
                item.setToolTip(f'{goal}\nTarget {new["limits"] or new["target"]} · Error {new["error"]:.8g}'
                                f' · Tolerance {op.get("tolerance", 1):g}')
                self.outcomes.setItem(row, col, item)
        self.outcomes.resizeColumnsToContents()
        self.outcomes.horizontalHeader().setStretchLastSection(True)
        self.changes.setRowCount(len(report["parameters"]))
        for row, param in enumerate(report["parameters"]):
            variable = param["variable"]
            entry = self.run_catalog.get(reference_key(variable))
            label = entry["label"] + " · " + entry["dimension"] if entry else variable["property"]
            for col, value in enumerate((label, param["start"], param["result"])):
                item = QTableWidgetItem(format(value, ".9g") if col else label)
                item.setToolTip(str(value))
                self.changes.setItem(row, col, item)
        self.changes.resizeColumnsToContents()
        self.changes.horizontalHeader().setStretchLastSection(True)
        self.run_tabs.setCurrentIndex(1)
        met = sum(r["met"] for r in report["targets"])
        scores = f'Cost {report["initial_cost"]:.6g} → {report["cost"]:.6g}'
        result = "Compare before accepting." if report["improved"] else "No improvement. Starting design kept."
        self.result_message = (f'{scores} · {met}/{len(report["targets"])} within tolerance · '
                               f'{report["elapsed_seconds"]:.2f} s. {result}')
        self.status.setText(self.result_message)
        self.details.setPlainText(
            f'{report["message"]}\n{report["evaluations"]} search evaluations · {report["rejected"]} rejected\n'
            f'Search grid {report["search_grid"]} · Best cost {report["search_cost"]:.8g}\n'
            f'{report["check_evaluations"]} additional CPU checks · Result grid {report["check_grid"]}\n'
            f'{scores}\n{met} of {len(report["targets"])} within tolerance\nSaved to {path}'
        )
        self.scroll.ensureWidgetVisible(self.run_tabs)

    def job_finished(self, revision, kind, result):
        if kind.split('#')[0] == "report-export":
            self.status.setText("Exported " + str(result))
            return
        from .activity import notify_finished
        notify_finished(self, ("Tolerance analysis" if self.tolerance else "Optimization") + " finished")
        self.candidate, self.report, path = result
        self.save_button.setEnabled(True)
        from ..analysis_runs import serial

        # The summary leads; per-trial records follow and may be shortened for
        # display. Save report keeps every trial.
        shown = {k: v for k, v in self.report.items() if k != "trials"}
        text = json.dumps(serial(shown), indent=2) if self.tolerance else ""
        if "trials" in self.report:
            trials = json.dumps(serial(self.report["trials"]), indent=2)
            text += "\n\nTrials\n" + (
                trials if len(trials) <= 100000 else trials[:100000] + "\nShortened for display; Save report keeps every trial."
            )
        self.details.setPlainText(text)
        if self.document_id != self.document_window.session.identity:
            pass  # another document is shown: the report stays in this page
        elif not self.tolerance:
            self.document_window.optimization_report = self.report
        elif self.document_id == self.document_window.session.identity and hasattr(self.document_window, 'analysis_hub'):
            # Tolerance results also show in Analysis areas of the matching type.
            source = 'monte_carlo' if 'summary' in self.report else 'sensitivity'
            # The result describes the snapshot the run started from; later edits make it stale.
            snapshot = self.snapshot
            self.document_window.analysis_hub.report(source, self.report, snapshot.revision if snapshot else None,
                                                     snapshot.optical_fingerprint if snapshot else None)
        if not self.tolerance and "initial_targets" in self.report:
            self.show_result(path)
            self.update_candidate()
            if self.compare_button.isEnabled():
                self.document_window.candidate = self.offered = (self.candidate, self.report)
            return
        history = self.report.get("history", [])
        if history:
            self.plot.curves = [("Best cost", [[r["evaluation"], r["best_cost"]] for r in history])]
            self.plot.update()
        self.status.setText(
            "Completed · saved "
            + str(path)
            + " · qualification and target satisfaction are reported separately."
        )
        self.update_candidate()

    def current(self):
        return (
            self.snapshot is not None
            and self.snapshot.session_id == self.document_window.session.identity
            and self.snapshot.revision == self.document_window.session.revision
            and (self.tolerance or self.run_settings is None or self.run_settings == self.draft())
        )

    def accept_candidate(self):
        if not self.current():
            self.accept_button.setEnabled(False)
            self.status.setText("The design changed. Recalculate before accepting this candidate.")
            return
        if self.candidate is not None:
            self.document_window.commit(self.candidate)
            self.candidate = None
            self.update_candidate()
            self.status.setText("Candidate accepted. Undo restores the prior design.")

    def compare(self):
        if self.candidate is None:
            return
        if not self.current():
            self.status.setText("The document changed. Recalculate before comparing this candidate.")
            return
        self.document_window.candidate = self.offered = (self.candidate, self.report)
        self.document_window.compare_designs()

    def failed(self, revision, kind, error):
        self.status.setText("Calculation failed. " + str(error))
        from .activity import notify_finished
        notify_finished(self, ("Tolerance analysis" if self.tolerance else "Optimization") + " failed")

    def export(self):
        if self.report is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save study report", "study.json", "JSON (*.json)")
        if path:
            from ..storage import atomic_json
            from ..analysis_runs import serial

            report = serial(self.report)
            self.jobs.submit(
                -1,
                "report-export",
                lambda cancel: (atomic_json(path, report, cancel=cancel, indent=2), path)[1],
                exclusive=False,
            )

    def job_ended(self, identity, revision, kind, status):
        busy = any(job.kind == "study" for job in self.jobs.pending.values())
        self.cancel_button.setEnabled(busy)
        self.run_button.setEnabled(not busy)
        self.resume_button.setEnabled(not busy)
        if kind == 'study' and status == 'cancelled' and not busy:
            self.status.setText('Run cancelled. Adjust the settings or select Run to try again.')
        if kind == "study" and status != "done" and not self.tolerance and not busy:
            self.progress_bar.hide()
            self.run_tabs.hide()

    def closeEvent(self, event):
        self.jobs.cancel()
        event.accept()


def tolerances(window, mode=None):
    # The Tolerance editor of the current workspace, or the Tolerance workspace.
    if hasattr(window, "workspaces") and window.reveal_editor("tolerance") is not None:
        from .editors import tolerance_page
        page = tolerance_page(window)
        if mode is not None:
            page.mode.setCurrentText(mode)
        return page
    if (
        not hasattr(window, "tolerance_workbench")
        or window.tolerance_workbench.document_id != window.session.identity
    ):
        window.tolerance_workbench = StudyWorkbench(window, True)
    if mode is not None:
        window.tolerance_workbench.mode.setCurrentText(mode)
    window.tolerance_workbench.show()
    window.tolerance_workbench.raise_()
