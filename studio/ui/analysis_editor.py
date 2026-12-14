"""Analysis editor: one analysis per area, with consistent result states.

Results come from three sources: the ray analysis that follows every optical
change (live types), the monochromatic wave calculation, and imaging reports
calculated on request (slow types). The hub keeps the latest result of each
source for the current document and tells every Analysis area when it changes,
so several areas of the same type share one calculation.
"""
import time
from PySide6.QtCore import QObject, Signal, Qt
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QToolButton, QMenu, QComboBox,
    QFileDialog, QCheckBox, QStackedWidget, QScrollArea)
from .areas.registry import Bundle
from .kit import EmptyState
from .theme import scaled

# key: (title, source, report page title or None, description)
TYPES = {
    'spots': ('Spot diagram', 'analysis', None, 'Geometric spot of every field and wavelength on one scale'),
    'distortion': ('Distortion', 'analysis', None, 'Image height error across the field'),
    'field_curvature': ('Field curvature', 'analysis', None, 'Tangential and sagittal focus across the field'),
    'lateral_color': ('Lateral color', 'analysis', None, 'Chromatic shift across the field, relative to the reference wavelength'),
    'transmission': ('Transmission', 'analysis', None, 'Geometric transmitted fraction across the field'),
    'pupil_map': ('Pupil map', 'analysis', None, 'Launch pupil samples, transmitted and clipped'),
    'ray_table': ('Ray numbers', 'analysis', None, 'Every traced field and wavelength as numbers'),
    'mtf': ('MTF', 'polychromatic_wave', 'MTF', 'See how much contrast the lens preserves as details get finer'),
    'psf': ('PSF', 'polychromatic_wave', 'PSF', 'Polychromatic point spread function'),
    'encircled_energy': ('Encircled energy', 'polychromatic_wave', 'Encircled energy', 'Energy within a radius of the image point'),
    'wavefront': ('Wavefront', 'polychromatic_wave', 'Wavefront', 'Optical path difference over the pupil'),
    'wave': ('Wave optics at one field', 'wave', None, 'Monochromatic PSF and MTF images at the field and wavelength in Properties > Analysis'),
    'ray_fans': ('Ray fan', 'ray_fans', None, 'Intercept error across the pupil'),
    'through_focus': ('Through focus', 'through_focus', None, 'RMS spot through a range of sensor positions'),
    'relative_illumination': ('Relative illumination', 'relative_illumination', None, 'Sensor brightness relative to the center'),
    'polychromatic_spots': ('Polychromatic spots', 'polychromatic_spots', None, 'Spot diagrams weighted across the spectrum'),
    'system_report': ('System data', 'system_report', None, 'Cardinal points, pupils and first-order properties'),
    'constraints': ('Manufacturing checks', 'constraints', None, 'Edge thickness, clearances and slopes'),
    'radiometry': ('Radiometry', 'radiometry', None, 'Calibrated sensor irradiance'),
    'monte_carlo': ('Tolerance yield', 'monte_carlo', None, 'Monte Carlo yield from the last tolerance run'),
    'sensitivity': ('Tolerance sensitivity', 'sensitivity', None, 'Score change for each tolerance at its limits'),
}
MENU = [
    ('Image quality', ('spots', 'polychromatic_spots', 'mtf', 'psf', 'encircled_energy', 'wavefront', 'ray_fans', 'through_focus', 'wave')),
    ('Field', ('distortion', 'field_curvature', 'lateral_color', 'relative_illumination', 'transmission')),
    ('System', ('system_report', 'pupil_map', 'ray_table', 'constraints', 'radiometry')),
    ('Tolerance', ('monte_carlo', 'sensitivity')),
]
LIVE_SOURCES = ('analysis',)


def lower_name(title):
    """Sentence-case a title inside a sentence, keeping acronyms such as MTF and PSF."""
    words = title.split()
    return ' '.join(word if word.isupper() else word.lower() for word in words)


class AnalysisHub(QObject):
    """Latest results per source for the current document."""
    changed = Signal(str)

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.states = {}       # source -> (state, note): state is '', 'updating', 'stale' or 'failed'
        self.reports = {}      # source -> {'data', 'revision', 'fingerprint', 'time'}
        self.durations = {}    # source -> seconds of the last calculation
        self.started = {}
        self.started_for = {}  # source -> optical fingerprint of the running calculation
        self.origins = {}      # live sources -> {'revision', 'fingerprint'} of the shown result
        self.pending = set()   # automatic sources to calculate again when their current run ends
        self.field_index = 0

    def set_state(self, source, state='', note=''):
        self.states[source] = (state, note)
        self.changed.emit(source)

    def state(self, source):
        state, note = self.states.get(source, ('', ''))
        if source not in LIVE_SOURCES and source != 'wave':
            entry = self.reports.get(source)
            if entry is not None and entry['fingerprint'] != self.window.session.optical_fingerprint and state != 'updating':
                return 'stale', 'The design changed after this result was calculated.'
        return state, note

    def started_report(self, source):
        self.started[source] = time.monotonic()
        self.started_for[source] = self.window.session.optical_fingerprint
        self.set_state(source, 'updating', 'Calculating')

    def record_origin(self, source, revision, fingerprint):
        """The design a live result (ray analysis, wave optics) was calculated for."""
        self.origins[source] = {'revision': revision, 'fingerprint': fingerprint}

    def origin(self, source):
        """Revision and fingerprint of the result shown for a source, or None."""
        entry = self.reports.get(source) or self.origins.get(source)
        return None if entry is None else {'revision': entry['revision'], 'fingerprint': entry['fingerprint']}

    def report(self, source, data, revision=None, fingerprint=None):
        """A result for the design it was calculated from (default: the current design)."""
        w = self.window
        if source in self.started:
            self.durations[source] = time.monotonic() - self.started.pop(source)
        if revision is None:
            revision, fingerprint = w.revision, w.session.optical_fingerprint
        self.reports[source] = {'data': data, 'revision': revision, 'fingerprint': fingerprint, 'time': time.time()}
        self.states[source] = ('', '')
        self.changed.emit(source)

    def failed(self, source, error):
        self.started.pop(source, None)
        self.set_state(source, 'failed', error)

    def clear(self):
        """A different document: results belong to the previous one."""
        self.reports.clear()
        self.origins.clear()
        self.started_for.clear()
        self.states.clear()
        self.pending.clear()
        self.started.clear()
        for source in ['analysis', 'wave', *{t[1] for t in TYPES.values()}]:
            self.changed.emit(source)
        # Field overlays follow the new document's results.
        self.changed.emit('field')

    def select_field(self, index):
        if index != self.field_index:
            self.field_index = index
            self.changed.emit('field')

    def shown_sources(self):
        """Report sources shown in an area of the current workspace."""
        manager = getattr(self.window, 'workspaces', None)
        if manager is None:
            return set()
        sources = set()
        for widget in manager.all_areas().values():
            if widget.leaf.editor == 'analysis':
                kind = widget.leaf.state.get('type', 'spots')
                if kind in TYPES:
                    sources.add(TYPES[kind][1])
        return sources

    def auto_sources(self):
        manager = getattr(self.window, 'workspaces', None)
        sources = set()
        for widget in (manager.all_areas().values() if manager else ()):
            if widget.leaf.editor == 'analysis' and widget.leaf.state.get('auto'):
                kind = widget.leaf.state.get('type', 'spots')
                if kind in TYPES and TYPES[kind][1] not in LIVE_SOURCES + ('wave',):
                    sources.add(TYPES[kind][1])
        return sources


def run_source(window, source):
    """Calculate a report source for the Analysis areas that show it."""
    if source in LIVE_SOURCES:
        window.analyze()
    elif source == 'wave':
        window.wave()
    else:
        window.analysis_hub.started_report(source)
        window.imaging_job(source)


class AnalysisBundle(Bundle):
    def __init__(self, window, state):
        super().__init__()
        self.window = window
        self.kind = state.get('type', 'spots') if state.get('type') in TYPES else 'spots'
        if 'auto' in state:
            self.auto = bool(state['auto'])
        else:
            from ..runtime import app_settings
            self.auto = app_settings('Analysis').value('auto_default', False, type=bool)
        self.rendered = None
        header = self.header.layout()
        self.type_button = QToolButton()
        self.type_button.setPopupMode(QToolButton.InstantPopup)
        self.type_button.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self.type_button.setToolTip('Analysis type')
        self.type_button.setAccessibleName('Analysis type')
        menu = QMenu(self.type_button)
        for group, kinds in MENU:
            menu.addSection(group)
            for kind in kinds:
                action = menu.addAction(TYPES[kind][0])
                action.setToolTip(TYPES[kind][3])
                action.triggered.connect(lambda checked=False, k=kind: self.set_kind(k))
        self.type_button.setMenu(menu)
        header.addWidget(self.type_button)
        from .kit import ElidedLabel
        self.conditions = ElidedLabel()
        self.conditions.setObjectName('caption')
        header.addWidget(self.conditions, 1)
        self.update_button = QToolButton()
        self.update_button.setText('Update')
        self.update_button.setToolTip('Calculate this analysis for the current design (F5)')
        self.update_button.clicked.connect(self.run)
        header.addWidget(self.update_button)
        self.auto_box = QCheckBox('Automatic')
        self.auto_box.setToolTip('Update this analysis after each design change')
        self.auto_box.setChecked(self.auto)
        self.auto_box.toggled.connect(self.set_auto)
        header.addWidget(self.auto_box)
        self.export_button = QToolButton()
        self.export_button.setText('Export')
        self.export_button.setToolTip('Save the numbers shown as JSON')
        self.export_button.clicked.connect(self.export)
        header.addWidget(self.export_button)
        layout = self.body.layout()
        self.stack = QStackedWidget()
        layout.addWidget(self.stack, 1)
        self.note = QLabel()
        self.note.setObjectName('caption')
        self.note.setWordWrap(True)
        self.note.setContentsMargins(scaled(8), scaled(4), scaled(8), scaled(4))
        self.note.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.note)
        self.content = None
        self.empty = EmptyState('No result yet', '', 'Update', self.run, 'chart')
        self.empty.button.setObjectName('analysis_update')
        self.stack.addWidget(self.empty)
        window.analysis_hub.changed.connect(self.source_changed)
        self.build()

    # Type ----------------------------------------------------------------------------
    @property
    def source(self):
        return TYPES[self.kind][1]

    def set_kind(self, kind):
        if kind == self.kind:
            return
        self.kind = kind
        if self.area is not None:
            self.area.leaf.state['type'] = kind
            self.window.workspaces.schedule_save()
        self.build()
        if self.result() is None and self.source in LIVE_SOURCES:
            run_source(self.window, self.source)

    def set_auto(self, value):
        self.auto = bool(value)
        if self.area is not None:
            self.area.leaf.state['auto'] = self.auto
            self.window.workspaces.schedule_save()
        if self.auto and self.hub_state()[0] == 'stale':
            self.run()

    def save_state(self):
        return {'type': self.kind, 'auto': self.auto}

    def restore_state(self, state):
        kind = state.get('type', self.kind)
        if kind in TYPES and kind != self.kind:
            self.kind = kind
            self.build()
        self.auto = bool(state.get('auto', self.auto))
        self.auto_box.blockSignals(True)
        self.auto_box.setChecked(self.auto)
        self.auto_box.blockSignals(False)

    def shown(self, area):
        super().shown(area)
        self.refresh()

    # Results -------------------------------------------------------------------------
    def hub_state(self):
        return self.window.analysis_hub.state(self.source)

    def result(self):
        w = self.window
        if self.source == 'analysis':
            return w.analysis_result
        if self.source == 'wave':
            return w.wave_result
        entry = w.analysis_hub.reports.get(self.source)
        return entry['data'] if entry else None

    def status(self):
        state, note = self.hub_state()
        if state == 'updating':
            return 'Updating', 'updating'
        if state == 'failed':
            return 'Failed', 'failed'
        if state == 'stale' and self.result() is not None:
            return 'Stale', 'stale'
        return '', ''

    def source_changed(self, source):
        if source in (self.source, 'field'):
            self.refresh()

    def run(self):
        run_source(self.window, self.source)

    def build(self):
        """Rebuild the content widgets for the analysis type."""
        title = TYPES[self.kind][0]
        self.type_button.setText(title)
        if self.content is not None:
            self.stack.removeWidget(self.content)
            self.content.deleteLater()
            self.content = None
        self.rendered = None
        live = self.source in LIVE_SOURCES
        self.auto_box.setVisible(not live and self.source != 'wave')
        self.update_button.setToolTip(('Recalculate ray analysis (F5)' if live else 'Calculate ' + lower_name(title) + ' for the current design'))
        self.refresh()

    def refresh(self):
        result = self.result()
        state, note = self.hub_state()
        self.conditions.setText(self.condition_text())
        self.export_button.setEnabled(result is not None)
        if result is None:
            name = lower_name(TYPES[self.kind][0])
            self.empty.button.setVisible(state != 'updating')
            if state == 'updating':
                self.empty.set_text('Calculating ' + name, note or 'The result appears here when it is ready.')
            elif state == 'failed':
                self.empty.set_text(TYPES[self.kind][0] + ' could not be calculated', note)
            elif self.source == 'monte_carlo':
                self.empty.set_text('No tolerance yield yet', 'Run Monte Carlo trials in the Tolerance editor. The yield appears here when they finish.')
            else:
                self.empty.set_text('No ' + name + ' yet',
                                    TYPES[self.kind][3] + '. ' + ('It updates after each design change.' if self.source in LIVE_SOURCES else 'Update calculates it for the current design.'))
            self.stack.setCurrentWidget(self.empty)
            self.note.setText('')
            self.note.setVisible(False)
        else:
            if self.rendered is not result:
                self.render(result)
                self.rendered = result
            else:
                self.sync_field()
            self.stack.setCurrentWidget(self.content)
            self.note.setVisible(bool(self.note.text()))
        self.content_dim(state == 'stale' or state == 'updating')
        if self.area is not None:
            self.area.refresh_status()

    def content_dim(self, dim):
        if self.content is None:
            return
        effect = self.content.graphicsEffect()
        if dim and effect is None:
            from PySide6.QtWidgets import QGraphicsOpacityEffect
            effect = QGraphicsOpacityEffect(self.content)
            effect.setOpacity(.6)
            self.content.setGraphicsEffect(effect)
        elif not dim and effect is not None:
            self.content.setGraphicsEffect(None)

    def condition_text(self):
        p = self.window.p
        from ..optics import field_specs
        try:
            fields = len(field_specs(p))
        except Exception:
            fields = len(p.analysis.get('fields', []))
        waves = len(p.wavelengths)
        distance = p.preview.get('distance', 0)
        conjugate = 'infinity' if p.analysis.get('conjugate') == 'infinity' else (f'{distance/1000:.3g} m' if distance >= 1000 else f'{distance:.4g} mm')
        return f'{fields} field{"s" if fields != 1 else ""} · {waves} wavelength{"s" if waves != 1 else ""} · {conjugate}'

    def set_content(self, widget):
        if self.content is not None:
            self.stack.removeWidget(self.content)
            self.content.deleteLater()
        self.content = widget
        self.stack.addWidget(widget)

    def render(self, result):
        w = self.window
        kind = self.kind
        self.note.setText('')
        if self.source == 'analysis':
            from ..app import SpotView, display_value
            from .diagnostics import DiagnosticCharts, PupilMap, pupil_text
            if kind == 'spots':
                view = SpotView()
                view.result = result
                # Keep points, units and RMS captions separate when the area is small.
                # Scroll the grid locally so the inspector and other analyses stay visible.
                if result.get('spots'):
                    _, cols, rows = view.layout_grid()
                    view.setMinimumSize(scaled(138) * cols, scaled(122) * rows)
                scroll = QScrollArea()
                scroll.setAccessibleName('Spot diagrams by field and wavelength')
                scroll.setWidgetResizable(True)
                scroll.setWidget(view)
                view.conditionSelected.connect(w.analysis_hub.select_field)
                self.views = [view]
                self.set_content(scroll)
            elif kind in DiagnosticCharts.CHARTS:
                view = DiagnosticCharts(kind)
                view.result = result
                view.reference = w.p.analysis.get('reference_wavelength')
                view.conditionSelected.connect(w.analysis_hub.select_field)
                self.views = [view]
                self.set_content(view)
            elif kind == 'pupil_map':
                box = QWidget()
                layout = QVBoxLayout(box)
                layout.setContentsMargins(scaled(8), scaled(4), scaled(8), scaled(4))
                selector = QComboBox()
                selector.setAccessibleName('Field and wavelength')
                selector.addItems([(f'{r["field_deg"]:g}°' if not r.get('field_y_deg') else f'{r["field_deg"]:g}°, {r["field_y_deg"]:g}°') + f' / {r["wavelength_um"]:.4g} µm' for r in result['rows']])
                selector.currentIndexChanged.connect(w.analysis_hub.select_field)
                layout.addWidget(selector)
                view = PupilMap()
                view.result = result
                view.conditionSelected.connect(w.analysis_hub.select_field)
                layout.addWidget(view, 1)
                self.selector = selector
                self.views = [view]
                self.note.setText(pupil_text(result.get('pupil_info', {})))
                self.set_content(box)
            elif kind == 'ray_table':
                from .data_table import DataTable
                from .controls import configure_table
                from .labels import column_label
                table = DataTable()
                configure_table(table, readonly=True)
                rows = result['rows']
                keys = list(rows[0]) if rows else []
                table.set_records([column_label(k) for k in keys], [[display_value(k, row[k]) for k in keys] for row in rows])
                table.resizeColumnsToContents()
                table.selectionModel().currentRowChanged.connect(lambda index, previous: w.analysis_hub.select_field(index.row()) if index.isValid() else None)
                self.views = [table]
                import math
                distance = result['distance_mm']
                # An object at infinity has no distance to show.
                subject = 'object at infinity' if not math.isfinite(distance) else f'object {result["conjugate"]}, {distance:g} mm'
                self.note.setText(f'EFL X {result["efl_x_mm"]:.4f} mm / Y {result["efl_y_mm"]:.4f} mm · {subject}\n' + result.get('pupil_note', ''))
                self.set_content(table)
            self.sync_field()
            return
        if self.source == 'wave':
            from .image_view import ImageView
            box = QWidget()
            row = QHBoxLayout(box)
            row.setContentsMargins(scaled(8), scaled(4), scaled(8), scaled(4))
            for title, key in (('PSF · ±%.4g µm' % (max(abs(result['coordinates_mm'])) * 1000), 'psf'),
                               ('MTF · ±%.4g cycles/mm' % max(abs(result['frequencies_cycles_mm'])), 'mtf')):
                column = QVBoxLayout()
                caption = QLabel(title)
                caption.setObjectName('caption')
                column.addWidget(caption)
                image = ImageView()
                image.setMinimumSize(scaled(120), scaled(100))
                image.show_array(result[key], True)
                column.addWidget(image, 1)
                row.addLayout(column, 1)
            delta = result.get('convergence_l1', float('nan'))
            self.note.setText(f'RMS wavefront {result["rms_waves"]:.4g} waves · valid pupil {result["valid_fraction"]:.1%} · PSF sampling difference {delta:.4g} '
                              + ('(increase sampling)' if delta > .05 else '(within the 0.05 check)'))
            self.views = []
            self.set_content(box)
            return
        from .reports import report_pages, record_text
        source = self.source
        pages, warnings = report_pages(source, result, w.p.analysis.get('reference_wavelength'), w.p)
        page = TYPES[kind][2]
        chosen = next((widget for title, widget in pages if title == page), None) if page else (pages[0][1] if pages else None)
        if chosen is None:
            from PySide6.QtWidgets import QPlainTextEdit
            chosen = QPlainTextEdit(record_text(result))
            chosen.setReadOnly(True)
        if len(pages) > 1 and page is None:
            from PySide6.QtWidgets import QTabWidget
            tabs = QTabWidget()
            tabs.setDocumentMode(True)
            for title, widget in pages:
                tabs.addTab(widget, title)
            chosen = tabs
        self.note.setText(' '.join(warnings))
        self.views = []
        self.set_content(chosen)

    def sync_field(self):
        index = self.window.analysis_hub.field_index
        for view in getattr(self, 'views', []):
            if hasattr(view, 'index') and not callable(view.index):
                view.index = index
                view.update()
                if self.kind == 'spots' and isinstance(self.content, QScrollArea) and 0 <= index < len(view.cells):
                    rect = view.cells[index][0]
                    self.content.ensureVisible(round(rect.center().x()), round(rect.center().y()),
                                               round(rect.width()/2), round(rect.height()/2))
        selector = getattr(self, 'selector', None)
        if selector is not None:
            try:
                if selector.currentIndex() != index and index < selector.count():
                    selector.blockSignals(True)
                    selector.setCurrentIndex(index)
                    selector.blockSignals(False)
            except RuntimeError:
                pass

    def export(self):
        result = self.result()
        if result is None:
            return
        w = self.window
        # The numbers and the design they were calculated for are taken together, before the
        # dialog: a calculation finishing meanwhile cannot relabel them.
        origin = w.analysis_hub.origin(self.source)
        was_stale = self.hub_state()[0] in ('stale', 'updating')
        path, _ = QFileDialog.getSaveFileName(self.body, 'Export analysis', self.kind + '.json', 'JSON (*.json)')
        if not path:
            return
        from ..imaging import jsonable
        from ..analysis_runs import serial
        from ..storage import atomic_json
        revision = origin['revision'] if origin else w.revision
        if origin is not None and origin['fingerprint'] is not None:
            stale = origin['fingerprint'] != w.session.optical_fingerprint
        else:
            stale = was_stale
        record = {'analysis': self.kind, 'source': self.source, 'revision': revision, 'current': not stale,
                  'result': serial(jsonable(result))}
        w.jobs.submit(-1, 'report-export', lambda cancel: (atomic_json(path, record, cancel=cancel, indent=2), path)[1], exclusive=False)

    def release(self):
        try:
            self.window.analysis_hub.changed.disconnect(self.source_changed)
        except (RuntimeError, TypeError):
            pass


def build(window, state):
    return AnalysisBundle(window, state)
