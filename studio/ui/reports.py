"""Report windows for imaging and engineering calculations: plots, maps and
tables for each report, with the numerical record kept as the last tab."""
import json
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPen
from PySide6.QtWidgets import (QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QScrollArea,
                               QTabWidget, QVBoxLayout, QWidget)

from .diagnostics import NumericalPlot, pupil_text
from .plots import nice_ticks, safe_paint, tick_label
from .theme import COLORS, SERIES

# Perceptually ordered maps sampled at even steps (viridis, and a blue to
# neutral to red diverging map for signed quantities such as OPD).
SEQUENTIAL = np.array([[68, 1, 84], [72, 40, 120], [62, 74, 137], [49, 104, 142], [38, 130, 142], [31, 158, 137],
                       [53, 183, 121], [109, 205, 89], [180, 222, 44], [253, 231, 37]], float) / 255
DIVERGING = np.array([[49, 92, 165], [90, 140, 200], [160, 190, 222], [222, 226, 232], [236, 180, 150],
                      [214, 120, 90], [178, 48, 52]], float) / 255


def colormap(values, stops):
    """values in [0, 1] (NaN transparent) to RGBA bytes."""
    values = np.asarray(values, float)
    finite = np.isfinite(values)
    position = np.clip(np.where(finite, values, 0), 0, 1) * (len(stops) - 1)
    low = np.floor(position).astype(int).clip(0, len(stops) - 2)
    fraction = (position - low)[..., None]
    rgb = stops[low] * (1 - fraction) + stops[low + 1] * fraction
    rgba = np.zeros(values.shape + (4,), np.uint8)
    rgba[..., :3] = np.round(rgb * 255)
    rgba[..., 3] = np.where(finite, 255, 0)
    return rgba


class HeatMap(QWidget):
    """A 2-D map with physical axes and a colour scale."""

    def __init__(self, title, data, x_range, y_range, x_label, y_label, value_label, *, diverging=False, log=False):
        super().__init__()
        self.title, self.data = title, np.asarray(data, float)
        self.x_range, self.y_range = tuple(map(float, x_range)), tuple(map(float, y_range))
        self.x_label, self.y_label, self.value_label = x_label, y_label, value_label
        self.diverging, self.log = diverging, log
        self.note = ''
        self.setMinimumSize(320, 300)
        self.setMouseTracking(True)
        self.setAccessibleName(title)
        self._image_rect = None

    def set_log(self, log):
        self.log = bool(log)
        self.update()

    def scaled(self):
        data = self.data
        finite = np.isfinite(data)
        if not finite.any():
            return np.full(data.shape, np.nan), (0., 1.)
        if self.diverging:
            span = max(float(np.max(abs(data[finite]))), 1e-30)
            return (data / span + 1) / 2, (-span, span)
        if self.log:
            peak = max(float(np.max(data[finite])), 1e-300)
            floor = peak * 1e-5
            values = np.log10(np.maximum(data, floor) / peak)
            return (values + 5) / 5, (-5., 0.)
        low, high = float(np.min(data[finite])), float(np.max(data[finite]))
        return (data - low) / max(high - low, 1e-300), (low, high)

    def mouseMoveEvent(self, event):
        rect = self._image_rect
        if rect is None or not rect.contains(event.position()):
            self.setToolTip('')
            return
        ny, nx = self.data.shape
        col = int((event.position().x() - rect.left()) / rect.width() * nx)
        row = int((rect.bottom() - event.position().y()) / rect.height() * ny)
        col, row = min(max(col, 0), nx - 1), min(max(row, 0), ny - 1)
        x = self.x_range[0] + (col + .5) / nx * (self.x_range[1] - self.x_range[0])
        y = self.y_range[0] + (row + .5) / ny * (self.y_range[1] - self.y_range[0])
        value = self.data[row, col]
        self.setToolTip(f'{x:.4g}, {y:.4g} · {value:.6g}' if np.isfinite(value) else f'{x:.4g}, {y:.4g} · outside the pupil')

    @safe_paint
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(COLORS['surface.canvas']))
        fm = p.fontMetrics()
        p.setPen(QColor(COLORS['text.primary']))
        p.drawText(QRectF(12, 8, self.width() - 24, 22), Qt.AlignLeft | Qt.AlignVCenter, self.title)
        if self.note:
            p.setPen(QColor(COLORS['text.secondary']))
            p.drawText(QRectF(12, 30, self.width() - 24, 18), Qt.AlignLeft | Qt.AlignVCenter, self.note)
        top = 56 if self.note else 40
        bar_width = 14 + 12 + max(fm.horizontalAdvance('-0.000e+00'), 60)
        area = QRectF(70, top, max(60, self.width() - 70 - bar_width - 24), max(60, self.height() - top - 52))
        # Equal physical scale on both axes.
        width = self.x_range[1] - self.x_range[0]
        height = self.y_range[1] - self.y_range[0]
        aspect = width / height if height else 1.
        side_w = min(area.width(), area.height() * aspect)
        side_h = side_w / aspect if aspect else area.height()
        rect = QRectF(area.left() + (area.width() - side_w) / 2, area.top() + (area.height() - side_h) / 2, side_w, side_h)
        self._image_rect = rect
        values, (low, high) = self.scaled()
        rgba = colormap(values[::-1], DIVERGING if self.diverging else SEQUENTIAL)
        image = QImage(rgba.tobytes(), rgba.shape[1], rgba.shape[0], rgba.shape[1] * 4, QImage.Format_RGBA8888).copy()
        p.drawImage(rect, image)
        p.setPen(QPen(QColor(COLORS['border.default']), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRect(rect)
        for axis, (lo, hi) in enumerate((self.x_range, self.y_range)):
            ticks = nice_ticks(lo, hi, 4)
            ticks = ticks[(ticks >= lo - 1e-12 * abs(hi - lo)) & (ticks <= hi + 1e-12 * abs(hi - lo))]
            step = ticks[1] - ticks[0] if len(ticks) > 1 else 1.
            for value in ticks:
                fraction = (value - lo) / (hi - lo) if hi > lo else .5
                p.setPen(QColor(COLORS['text.secondary']))
                if axis == 0:
                    x = rect.left() + fraction * rect.width()
                    p.drawLine(QPointF(x, rect.bottom()), QPointF(x, rect.bottom() + 4))
                    p.drawText(QRectF(x - 40, rect.bottom() + 6, 80, 16), Qt.AlignCenter, tick_label(float(value), step))
                else:
                    y = rect.bottom() - fraction * rect.height()
                    p.drawLine(QPointF(rect.left() - 4, y), QPointF(rect.left(), y))
                    p.drawText(QRectF(rect.left() - 66, y - 8, 60, 16), Qt.AlignRight | Qt.AlignVCenter, tick_label(float(value), step))
        p.setPen(QColor(COLORS['text.secondary']))
        p.drawText(QRectF(rect.left(), rect.bottom() + 24, rect.width(), 18), Qt.AlignCenter, self.x_label)
        p.save()
        p.translate(14, rect.center().y())
        p.rotate(-90)
        p.drawText(QRectF(-rect.height() / 2, -9, rect.height(), 18), Qt.AlignCenter, self.y_label)
        p.restore()
        # Colour scale.
        bar = QRectF(rect.right() + 24, rect.top(), 14, rect.height())
        ramp = colormap(np.linspace(1, 0, 256)[:, None], DIVERGING if self.diverging else SEQUENTIAL)
        p.drawImage(bar, QImage(ramp.tobytes(), 1, 256, 4, QImage.Format_RGBA8888).copy())
        p.setPen(QPen(QColor(COLORS['border.default']), 1))
        p.drawRect(bar)
        ticks = nice_ticks(low, high, 4) if high > low else np.array([low])
        ticks = ticks[(ticks >= low - 1e-12 * abs(high - low)) & (ticks <= high + 1e-12 * abs(high - low))]
        step = ticks[1] - ticks[0] if len(ticks) > 1 else 1.
        p.setPen(QColor(COLORS['text.secondary']))
        for value in ticks:
            y = bar.bottom() - (value - low) / (high - low) * bar.height() if high > low else bar.center().y()
            text = tick_label(float(value), step) if not (self.log and not self.diverging) else f'1e{value:.0f}'
            p.drawText(QRectF(bar.right() + 6, y - 8, 90, 16), Qt.AlignLeft | Qt.AlignVCenter, text)
        p.save()
        p.translate(self.width() - 8, bar.center().y())
        p.rotate(-90)
        p.drawText(QRectF(-bar.height() / 2, -16, bar.height(), 16), Qt.AlignCenter, self.value_label + (' · log scale' if self.log and not self.diverging else ''))
        p.restore()


def gridded(xy, values):
    """Scattered samples on a regular grid as an image, or None when the
    samples are not on one."""
    xy = np.asarray(xy, float)
    if len(xy) < 4:
        return None
    spacing = []
    for axis in (0, 1):
        unique = np.unique(np.round(xy[:, axis], 9))
        steps = np.diff(unique)
        if not len(steps) or steps.min() <= 0 or steps.max() > steps.min() * 1.01:
            return None
        spacing.append((unique[0], steps.min(), len(unique)))
    (x0, dx, nx), (y0, dy, ny) = spacing
    if nx * ny > 400 * 400:
        return None
    image = np.full((ny, nx), np.nan)
    col = np.round((xy[:, 0] - x0) / dx).astype(int)
    row = np.round((xy[:, 1] - y0) / dy).astype(int)
    image[row, col] = values
    return image, (x0 - dx / 2, x0 + dx * (nx - .5)), (y0 - dy / 2, y0 + dy * (ny - .5))


class SpotGrid(QWidget):
    """Polychromatic spot diagrams, one cell per field, all at one scale."""

    def __init__(self, result):
        super().__init__()
        self.result = result
        rows = result['rows']
        self.waves = list(dict.fromkeys(r['wavelength_um'] for r in rows))
        self.fields = list(dict.fromkeys((r['field_deg'], r.get('field_y_deg', 0.)) for r in rows))
        self.setMinimumHeight(260 * ((len(self.fields) + 2) // 3))
        self.setAccessibleName('Polychromatic spot diagrams')

    @safe_paint
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(COLORS['surface.canvas']))
        result, rows = self.result, self.result['rows']
        spots = result['spots']
        cols = min(3, max(1, len(self.fields)))
        lines = (len(self.fields) + cols - 1) // cols
        w, h = self.width() / cols, (self.height() - 30) / max(lines, 1)
        centers = {}
        for entry in result.get('polychromatic_spots', []):
            centers[(entry['field_x_deg'], entry['field_y_deg'])] = (np.asarray(entry['centroid_mm']), entry['rms_mm'])
        extent = 1e-6
        for i, row in enumerate(rows):
            center = centers.get((row['field_deg'], row.get('field_y_deg', 0.)), (None,))[0]
            if len(spots[i]) and center is not None:
                extent = max(extent, float(np.max(np.hypot(*(spots[i] - center).T))))
        radius = max(min(w, h) * .5 - 34, 12.)
        scale = radius / extent
        ticks = nice_ticks(0, extent, 2)
        bar = float(ticks[1]) if len(ticks) > 1 else extent * .5
        for f, field in enumerate(self.fields):
            cell = QRectF((f % cols) * w, (f // cols) * h, w, h).adjusted(4, 4, -4, -4)
            center_mm, rms = centers.get(field, (None, None))
            p.setPen(QPen(QColor(COLORS['grid']), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRect(cell)
            middle = QPointF(cell.center().x(), cell.top() + 24 + (cell.height() - 50) / 2)
            p.drawLine(QPointF(middle.x() - radius, middle.y()), QPointF(middle.x() + radius, middle.y()))
            p.drawLine(QPointF(middle.x(), middle.y() - radius), QPointF(middle.x(), middle.y() + radius))
            for i, row in enumerate(rows):
                if (row['field_deg'], row.get('field_y_deg', 0.)) != field or center_mm is None or not len(spots[i]):
                    continue
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(SERIES[self.waves.index(row['wavelength_um']) % len(SERIES)]))
                for x, y in spots[i] - center_mm:
                    p.drawEllipse(QPointF(middle.x() + x * scale, middle.y() - y * scale), 1.1, 1.1)
            p.setPen(QColor(COLORS['text.primary']))
            label = f'{field[0]:g}°' if not field[1] else f'{field[0]:g}°, {field[1]:g}°'
            p.drawText(QRectF(cell.left() + 8, cell.top() + 4, cell.width() - 16, 18), Qt.AlignLeft | Qt.AlignVCenter, 'Field ' + label)
            p.setPen(QColor(COLORS['text.secondary']))
            if rms is not None:
                p.drawText(QRectF(cell.left() + 8, cell.bottom() - 22, cell.width() - 16, 18), Qt.AlignLeft | Qt.AlignVCenter, f'Polychromatic RMS {rms * 1000:.4g} µm')
            length = bar * scale
            x1, y = cell.right() - 10, cell.bottom() - 13
            p.setPen(QPen(QColor(COLORS['scale_bar']), 1.5))
            p.drawLine(QPointF(x1 - length, y), QPointF(x1, y))
            p.setPen(QColor(COLORS['text.secondary']))
            p.drawText(QRectF(x1 - length - 60, y - 20, length + 60, 14), Qt.AlignRight | Qt.AlignVCenter, f'{bar * 1000:g} µm')
        x = 12.
        fm = p.fontMetrics()
        for i, wave in enumerate(self.waves):
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(SERIES[i % len(SERIES)]))
            p.drawEllipse(QPointF(x + 4, self.height() - 14), 4, 4)
            p.setPen(QColor(COLORS['text.secondary']))
            text = f'{wave:.4g} µm'
            p.drawText(QPointF(x + 12, self.height() - 9), text)
            x += fm.horizontalAdvance(text) + 30


class Histogram(QWidget):
    """Distribution of trial scores for each stage, on shared bins."""

    def __init__(self, title, series, x_label, marker=None):
        super().__init__()
        self.title, self.series, self.x_label, self.marker = title, series, x_label, marker
        self.setMinimumSize(320, 260)
        self.setAccessibleName(title)
        self.setMouseTracking(True)
        self.bins = None

    def mouseMoveEvent(self, event):
        # Hover readout: the bin under the pointer and each stage's count in it.
        if self.bins is None:
            return
        edges, counts, plot = self.bins
        x = event.position().x()
        if not plot.left() <= x <= plot.right():
            self.setToolTip('')
            return
        index = min(len(edges) - 2, max(0, int((x - plot.left()) / plot.width() * (len(edges) - 1))))
        lines = [f'{self.x_label} {edges[index]:.4g} to {edges[index + 1]:.4g}']
        lines += [f'{name}: {int(count[index])} trials' for (name, _), count in zip(self.series, counts)]
        self.setToolTip('\n'.join(lines))

    @safe_paint
    def paintEvent(self, event):
        from .plots import axes
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        values = np.concatenate([np.asarray(v, float) for _, v in self.series if len(v)] or [np.zeros(0)])
        values = values[np.isfinite(values)]
        if not len(values):
            p.fillRect(self.rect(), QColor(COLORS['surface.canvas']))
            p.setPen(QColor(COLORS['text.secondary']))
            p.drawText(self.rect(), Qt.AlignCenter, 'No measured trials')
            self.bins = None
            return
        low, high = float(values.min()), float(values.max())
        if high <= low:
            low, high = low - .5 * max(abs(low), 1e-9), high + .5 * max(abs(high), 1e-9)
        edges = np.linspace(low, high, min(40, max(8, int(np.sqrt(len(values))) * 2)) + 1)
        counts = [np.histogram(np.asarray(v, float), edges)[0] for _, v in self.series]
        top = max(int(max(c.max() for c in counts)), 1)
        plot, point = axes(p, QRectF(self.rect()), [edges[0], 0], [edges[-1], top], self.title, self.x_label, 'Trials',
                           [name for name, _ in self.series], ylim=(0, top * 1.1))
        self.bins = (edges, counts, plot)
        width = (edges[1] - edges[0])
        for i, count in enumerate(counts):
            color = QColor(SERIES[i % len(SERIES)])
            color.setAlphaF(.55)
            p.setPen(QPen(QColor(SERIES[i % len(SERIES)]), 1))
            p.setBrush(color)
            share = width / len(counts)
            for left, value in zip(edges[:-1], count):
                if value:
                    a, b = point((left + i * share, 0)), point((left + (i + 1) * share, value))
                    p.drawRect(QRectF(a, b).normalized())
        if self.marker is not None and np.isfinite(self.marker[1]):
            name, value = self.marker
            x = point((value, 0)).x()
            if plot.left() <= x <= plot.right():
                p.setPen(QPen(QColor(COLORS['text.primary']), 1, Qt.DashLine))
                p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
                p.drawText(QPointF(min(x + 4, plot.right() - 80), plot.top() + 14), name)


def table(headers, rows, *, limit=12):
    from PySide6.QtWidgets import QHeaderView
    from .data_table import DataTable
    view = DataTable()
    view.set_records(headers, rows)
    view.verticalHeader().hide()
    header = view.horizontalHeader()
    header.setStretchLastSection(False)
    header.setSectionResizeMode(QHeaderView.ResizeToContents)
    view.resizeRowsToContents()
    shown = min(len(rows), limit)
    height = header.sizeHint().height() + sum(view.rowHeight(i) for i in range(shown)) + 2 * view.frameWidth() + (0 if len(rows) <= limit else 4)
    view.setFixedHeight(max(height, header.sizeHint().height() + 30))
    return view


def number(value, digits=6):
    if value is None:
        return 'Not resolved'
    if isinstance(value, (bool, np.bool_)):
        return 'Yes' if value else 'No'
    try:
        value = float(value)
    except (TypeError, ValueError):
        return str(value)
    return format(value, f'.{digits}g') if np.isfinite(value) else 'Not finite'


def page(*widgets, stretch_last=False):
    content = QWidget()
    layout = QVBoxLayout(content)
    layout.setContentsMargins(12, 10, 12, 10)
    layout.setSpacing(10)
    for widget in widgets:
        if isinstance(widget, str):
            label = QLabel(widget)
            label.setObjectName('section_heading')
            layout.addWidget(label)
        else:
            layout.addWidget(widget, 1 if stretch_last and isinstance(widget, (HeatMap, NumericalPlot, SpotGrid, Histogram)) else 0)
    if not stretch_last:
        layout.addStretch(1)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(content)
    return scroll


def note(text):
    label = QLabel(text)
    label.setObjectName('section_note')
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextSelectableByMouse)
    return label


def plot(title, curves, x_label, y_label, *, xlim=None, ylim=None, styles=None, colors=None, text=''):
    view = NumericalPlot(title, curves, x_label=x_label, y_label=y_label)
    view.xlim, view.ylim = xlim, ylim
    view.styles, view.colors = styles or {}, colors or {}
    view.note = text
    view.setMinimumHeight(320)
    return view


# Report pages -------------------------------------------------------------

def diffraction_mtf(frequency, cutoff):
    s = np.clip(np.asarray(frequency, float) / cutoff, 0, 1)
    return 2 / np.pi * (np.arccos(s) - s * np.sqrt(1 - s * s))


def wave_pages(result):
    pages, warnings = [], []
    coords = np.asarray(result['coordinates_mm'], float) * 1000
    spectral = result.get('spectral_results', [])
    reference = result.get('reference_wavelength_um')
    if not result.get('sampling_sufficient', True):
        reasons = []
        phase = max([r.get('max_neighbor_phase_radians', 0) for r in spectral] or [0])
        edge = max([r.get('edge_energy_fraction', 0) for r in spectral] or [0])
        if phase >= np.pi:
            reasons.append(f'the pupil phase changes by up to {phase:.3g} rad between neighbouring samples (limit π)')
        if edge >= .01:
            reasons.append(f'up to {edge:.1%} of the energy reaches the window edge (limit 1%)')
        if any(r.get('image_sample_pitch_mm', 0) > r.get('intensity_nyquist_pitch_mm', np.inf) for r in spectral):
            reasons.append('the image sampling is coarser than the intensity Nyquist pitch')
        warnings.append('Sampling is not sufficient: ' + ', and '.join(reasons or ['see the numerical record']) +
                        '. Increase the pupil grid or wave pixels, or refocus, before relying on these results.')
    psf = np.asarray(result['psf'], float)
    peak = max(float(psf.max()), 1e-300)
    psf_map = HeatMap('Point spread function · polychromatic', psf / peak, (coords[0], coords[-1]), (coords[0], coords[-1]),
                      'Image X · µm', 'Image Y · µm', 'Relative intensity')
    scale = QComboBox()
    scale.addItems(['Linear', 'Logarithmic'])
    scale.currentIndexChanged.connect(lambda index: psf_map.set_log(index == 1))
    controls = QWidget()
    row = QHBoxLayout(controls)
    row.setContentsMargins(0, 0, 0, 0)
    row.addWidget(QLabel('Intensity scale'))
    row.addWidget(scale)
    row.addStretch(1)
    pages.append(('PSF', page(controls, psf_map, note('Normalized to the peak. Image coordinates are relative to the reference-wavelength chief ray.'), stretch_last=True)))
    curves = result['mtf_curves']
    frequency = np.asarray(curves['frequency_cycles_mm'], float)
    series = [('Tangential', np.column_stack([frequency, curves['tangential']])), ('Sagittal', np.column_stack([frequency, curves['sagittal']]))]
    styles = {'Sagittal': Qt.DashLine}
    colors = {'Tangential': SERIES[0], 'Sagittal': SERIES[0]}
    limit = frequency[-1]
    field = result.get('field_deg', [0., 0.])
    text = ''
    if spectral and not np.any(field):
        # Diffraction limit for the axial image-space NA of each wavelength,
        # combined with the spectral weights like the PSF itself.
        # The same effective weights as the PSF: spectral weight times each
        # band's transmitted share.
        weights = np.asarray(result.get('wavelength_weights') or [1.] * len(spectral), float)
        weights = weights * np.asarray(result.get('band_throughput') or [1.] * len(spectral), float)
        weights = weights / weights.sum() if weights.sum() > 0 else np.full(len(spectral), 1. / len(spectral))
        cutoffs = []
        for r in spectral:
            slope = r.get('max_ray_slope', 0)
            na = r.get('exit_refractive_index', 1.) * slope / np.sqrt(1 + slope * slope)
            wave = r.get('wavelength_um')
            if wave and na > 0:
                cutoffs.append(2 * na / (wave * 1e-3))
        if len(cutoffs) == len(spectral):
            reference_curve = sum(w * diffraction_mtf(frequency, c) for w, c in zip(weights, cutoffs))
            series.append(('Diffraction limit', np.column_stack([frequency, reference_curve])))
            styles['Diffraction limit'] = Qt.DotLine
            colors['Diffraction limit'] = COLORS['text.secondary']
            limit = min(limit, max(cutoffs))
            text = f'Cutoff {max(cutoffs):.4g} cycles/mm'
    pages.append(('MTF', page(plot('Modulation transfer function · polychromatic', series, 'Spatial frequency · cycles/mm', 'Modulus',
                                   xlim=(0, limit), ylim=(0, 1), styles=styles, colors=colors, text=text),
                              note('Tangential frequencies lie along the field direction. The diffraction limit assumes a uniform circular pupil at the axial image-space NA.'), stretch_last=True)))
    energy = result['encircled_energy']
    radius = np.asarray(energy['radius_mm'], float) * 1000
    fraction = np.asarray(energy['fraction'], float)
    radii = []
    for level in (.5, .8):
        index = np.searchsorted(fraction, level)
        if index < len(fraction):
            radii.append(f'{level:.0%} within {np.interp(level, fraction[max(index-1,0):index+1], radius[max(index-1,0):index+1]):.4g} µm')
    pages.append(('Encircled energy', page(plot('Encircled energy · polychromatic', [('Enclosed fraction', np.column_stack([radius, fraction]))],
                                                'Radius · µm', 'Fraction of window energy', xlim=(0, radius[-1]), ylim=(0, 1), text=', '.join(radii)),
                                           note('Centered on the reference-wavelength chief ray. Fractions are of the energy inside the sampled window.'), stretch_last=True)))
    if spectral:
        chosen = next((r for r in spectral if reference is not None and r.get('wavelength_um') == reference), spectral[len(spectral) // 2])
        wave = chosen.get('wavelength_um')
        opd = np.asarray(chosen['opd_um'], float) / wave if wave else np.asarray(chosen['opd_um'], float)
        unit = 'OPD · waves' if wave else 'OPD · µm'
        xy = np.asarray(chosen.get('stop_xy_normalized', chosen['xy']), float)
        grid = gridded(xy, opd)
        title = 'Wavefront error' + (f' · {wave:.4g} µm' if wave else '')
        finite = opd[np.isfinite(opd)]
        summary = f'RMS {chosen.get("rms_waves", float(np.std(finite))):.4g} waves, peak to valley {np.ptp(finite):.4g} waves' if wave and len(finite) else ''
        if grid is not None:
            image, xr, yr = grid
            view = HeatMap(title, image, xr, yr, 'Normalized pupil X', 'Normalized pupil Y', unit, diverging=True)
            view.note = summary
        else:
            view = NumericalPlot(title, scatter=(xy, opd), x_label='Normalized pupil X', y_label='Normalized pupil Y')
            view.value_label = unit
        pages.append(('Wavefront', page(view, note('Optical path difference from the reference sphere centered on the chief-ray image point, mean removed.'), stretch_last=True)))
    return pages, warnings


def fan_pages(result):
    if 'fans' not in result:
        # Saved runs from earlier versions: one field, one wavelength.
        pages = []
        for key, name in (('y_fan', 'Y fan'), ('x_fan', 'X fan')):
            fan = result[key]
            values = np.asarray(fan['intercept_error_mm'], float).copy() * 1000
            values[~np.asarray(fan['valid'])] = np.nan
            pupil = np.asarray(fan['pupil_mm'], float)
            pages.append((name, page(plot(f'Ray fan · {name}', [(axis, np.column_stack([pupil, values[:, i]])) for i, axis in enumerate(('X error', 'Y error'))],
                                          'Pupil coordinate · mm', 'Intercept error · µm'), stretch_last=True)))
        return pages, []
    waves = result['wavelengths_um']
    pupil = np.asarray(result['pupil_normalized'], float)
    span = 0.
    for entry in result['fans']:
        for name in ('tangential', 'sagittal'):
            values = np.asarray(entry[name]['error_mm'], float)
            if np.isfinite(values).any():
                span = max(span, float(np.nanmax(abs(values))) * 1000)
    span = span or 1.
    content = QWidget()
    grid = QGridLayout(content)
    grid.setContentsMargins(12, 10, 12, 10)
    grid.setSpacing(10)
    labels = [f'{w:.4g} µm' for w in waves]
    colors = {label: SERIES[i % len(SERIES)] for i, label in enumerate(labels)}
    for row, entry in enumerate(result['fans']):
        fx, fy = entry['field_deg']
        field = f'{fx:g}°' if not fy else f'{fx:g}°, {fy:g}°'
        for col, name in enumerate(('tangential', 'sagittal')):
            values = np.asarray(entry[name]['error_mm'], float) * 1000
            curves = [(labels[i], np.column_stack([pupil, values[i]])) for i in range(len(waves))]
            view = plot(f'{name.capitalize()} fan · field {field}', curves, 'Normalized pupil coordinate', 'Error · µm',
                        xlim=(-1, 1), ylim=(-span * 1.05, span * 1.05), colors=colors)
            view.setMinimumHeight(260)
            grid.addWidget(view, row, col)
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(content)
    pages = [('Ray fans', scroll)]
    return pages, []


def spot_pages(result):
    return [('Spot diagrams', page(SpotGrid(result), note('Points are centered on each field\'s polychromatic centroid; every diagram uses the same scale.'), stretch_last=True))], []


def through_focus_pages(result, reference=None):
    if not result:
        return [], []
    rows = result[0]['rows']
    waves = sorted({r['wavelength_um'] for r in rows})
    wave = min(waves, key=lambda w: abs(w - reference)) if reference is not None else waves[len(waves) // 2]
    fields = list(dict.fromkeys((r['field_deg'], r.get('field_y_deg', 0.)) for r in rows))
    curves = []
    for field in fields:
        points = []
        for step in result:
            match = next((r for r in step['rows'] if (r['field_deg'], r.get('field_y_deg', 0.)) == field and r['wavelength_um'] == wave), None)
            points.append((step['sensor_shift_mm'], match['rms_mm'] * 1000 if match and np.isfinite(match['rms_mm']) else np.nan))
        label = f'{field[0]:g}°' if not field[1] else f'{field[0]:g}°, {field[1]:g}°'
        curves.append(('Field ' + label, np.asarray(points, float)))
    best = []
    for name, values in curves:
        finite = values[np.isfinite(values[:, 1])]
        if len(finite):
            best.append(f'{name} {finite[np.argmin(finite[:, 1]), 0]:+.3g} mm')
    shifts = [step['sensor_shift_mm'] for step in result]
    view = plot(f'RMS spot radius through focus · {wave:.4g} µm', curves, 'Sensor shift · mm', 'RMS radius · µm', xlim=(min(shifts), max(shifts)))
    highest = np.nanmax([np.nanmax(v[:, 1]) for _, v in curves]) if curves else 1
    view.ylim = (0, highest * 1.05) if np.isfinite(highest) and highest > 0 else None
    return [('Through focus', page(view, note('Smallest RMS radius in the sampled range: ' + '; '.join(best) + '. A minimum at either end of the range means best focus lies outside it.' if best else ''), stretch_last=True))], []


def illumination_pages(result):
    rows = result['rows']
    fields = np.array([[r['field']['x'], r['field']['y']] for r in rows], float).reshape(-1, 2)
    # Polar field angle of the launch direction (tan fx, tan fy, 1).
    norms = np.rad2deg(np.arctan(np.hypot(*np.tan(np.deg2rad(fields)).T)))
    values = [r['relative_illumination'] for r in rows]
    points = sorted([(0., 1.)] + list(zip(norms, values)))
    top = max([1.] + values)
    view = plot('Relative illumination', [('Relative illumination', np.asarray(points, float))], 'Field angle · °', 'Relative to the axial field',
                ylim=(0, top * 1.05))
    data = table(['Field X · °', 'Field Y · °', 'Projected solid angle · sr', 'Relative illumination'],
                 [[number(r['field']['x']), number(r['field']['y']), number(r['projected_solid_angle_sr']), number(r['relative_illumination'])] for r in rows])
    warnings = []
    if result.get('sampling_sufficient') is False:
        warnings.append(result.get('sampling_note', 'Illumination integration convergence has not been checked.'))
    if any(q.get('unresolved') for q in result.get('aiming_qualification', [])):
        warnings.append('Some pupil aims are unresolved; illumination is not qualified.')
    return [('Relative illumination', page(view, data, note(result.get('model', ''))))], warnings


def system_pages(result):
    paraxial, measured = result['paraxial'], result['measured_rays']
    cardinal = paraxial['principal_cardinal_points']
    headers = ['Quantity'] + [f'Axis ({c["axis_xy"][0]:.3g}, {c["axis_xy"][1]:.3g})' for c in cardinal]
    keys = [('efl_mm', 'Effective focal length · mm'), ('object_efl_mm', 'Object-space focal length · mm'),
            ('front_focal_z_mm', 'Front focal point z · mm'), ('back_focal_z_mm', 'Back focal point z · mm'),
            ('front_principal_z_mm', 'Front principal plane z · mm'), ('rear_principal_z_mm', 'Rear principal plane z · mm')]
    first = table(headers, [[label] + [number(c[key]) for c in cardinal] for key, label in keys])
    na = measured.get('axial_image_na')
    image = [['Image-space NA', number(na)], ['Image-space f-number from NA', number(measured.get('image_f_number_from_na'))],
             ['Chief-ray telecentricity error · °', number(measured.get('image_telecentric_error_deg'))]]
    efl = paraxial.get('efl_xy_mm')
    if efl is not None:
        image.insert(0, ['EFL X / Y · mm', f'{number(efl[0])} / {number(efl[1])}'])
    mapping_key = 'magnification_matrix' if 'magnification_matrix' in paraxial else 'angular_mapping_mm_per_rad'
    matrix = np.asarray(paraxial[mapping_key], float)
    mapping = table(['', 'X', 'Y'], [[name] + [number(v) for v in matrix[i]] for i, name in enumerate(('X', 'Y'))])
    transfer = np.asarray(paraxial['ray_transfer_matrix'], float)
    abcd = table(['', 'x', 'y', 'u', 'v'], [[name] + [number(v) for v in transfer[i]] for i, name in enumerate(('x', 'y', 'u', 'v'))])
    widgets = ['First-order properties', first, 'Image space', table(['Quantity', 'Value'], image),
               'Pupils', note(pupil_text(measured.get('pupils', {}))),
               'Magnification' if mapping_key == 'magnification_matrix' else 'Angular mapping · mm per radian', mapping,
               'Ray transfer matrix', abcd,
               note('Reference planes z ' + ', '.join(number(v, 5) for v in paraxial['reference_planes_z_mm']) + ' mm. ' + ' '.join(result.get('notes', [])))]
    return [('Summary', page(*widgets))], []


def surface_name(project, uid):
    if project is not None:
        for i, s in enumerate(project.surfaces):
            if s.uid == uid:
                return str(i + 1)
    return str(uid)[:8]


def constraint_pages(result, project=None):
    if not result.get('enabled'):
        return [('Summary', page(note('Manufacturing constraints are disabled for this design. Enable them in Manufacturing limits to check edge thickness, clearances, slopes and asphere departure.')))], []
    rows = []
    for condition in result['conditions']:
        where = f'Zoom {number(condition["zoom"], 4)}, ' + ('object at infinity' if np.isinf(condition['distance_mm']) else f'object {number(condition["distance_mm"], 6)} mm')
        if condition.get('error'):
            rows.append([where, '', 'Evaluation failed', condition['error'], '', 'No'])
            continue
        for check in condition['checks']:
            value = check.get('sampled_min', check.get('sampled_max'))
            if check.get('limit') is None and not value:
                continue  # no limit and nothing to report, such as a sphere's asphere departure
            surface = surface_name(project, check['surface_uid'])
            if check.get('next_surface_uid'):
                surface += ' to ' + surface_name(project, check['next_surface_uid'])
            rows.append([where, surface, check['quantity'].replace('_mm', ' · mm').replace('_', ' ').capitalize(),
                         number(value, 9), number(check.get('limit')) if check.get('limit') is not None else 'No limit', 'Yes' if check['met'] else 'No'])
    rows.sort(key=lambda row: row[-1] == 'Yes')  # unmet checks first
    widgets = [note(('All constraints are met.' if result['met'] else 'Some constraints are not met.') + (' Every sampled overlap was resolved.' if result.get('qualified') else ' Some overlaps were not resolved; those checks are unqualified.')),
               'Surface checks', table(['Condition', 'Surfaces', 'Quantity', 'Sampled value', 'Limit', 'Met'], rows, limit=16)]
    if result.get('motion_checks'):
        widgets += ['Motion limits', table(['Control', 'Type', 'Minimum', 'Maximum', 'Units', 'Limits', 'Met'],
                                           [[m['control'], m['type'], number(m['minimum']), number(m['maximum']), m['units'],
                                             f'{number(m["limits"][0])} to {number(m["limits"][1])}', 'Yes' if m['met'] else 'No'] for m in result['motion_checks']])]
    widgets.append(note(result.get('method', '')))
    return [('Summary', page(*widgets))], []


def radiometry_pages(result):
    rows = [[f'{r["sensor_xy_mm"][0]:g}, {r["sensor_xy_mm"][1]:g}', number(r['irradiance_W_m2']), f'{r["refinement_relative_change"]:.2%}',
             number(r.get('expected_electrons')), number(r.get('noise_std_electrons'))] for r in result['rows']]
    widgets = [table(['Sensor X, Y · mm', 'Irradiance · W/m²', 'Refinement change', 'Expected electrons', 'Noise · electrons'], rows)]
    if result['rows']:
        last = result['rows'][0]['quadrature'][-1]
        widgets.insert(0, plot('Spectral irradiance at the first sensor point', [('Irradiance', np.column_stack([result['wavelength_um'], last['spectral_irradiance_W_m2_um']]))],
                               'Wavelength · µm', 'Spectral irradiance · W/m²/µm'))
    widgets.append(note(result.get('method', '')))
    return [('Summary', page(*widgets))], []


def sensitivity_pages(result, project=None):
    rows = []
    nominal = result['nominal']['score']
    for entry in result['sensitivities']:
        v = entry['variable']
        derivative = entry.get('score_derivative')
        step = float(entry['step'])
        changes = [entry[side]['score'] - nominal for side in ('minus', 'plus') if entry[side].get('valid', True) and 'score' in entry[side]]
        # A merit norm is not differentiable at its minimum, where the central
        # derivative vanishes; one-sided changes, extrapolated linearly to the
        # larger deviation, rank parameters there too.
        reach = max(abs(float(v['lower'])), abs(float(v['upper'])))
        impact = max(abs(c) for c in changes) * reach / step if len(changes) == 2 and step > 0 else None
        rows.append((impact if impact is not None else -1, [variable_name(v, project), number(v['lower']), number(v['upper']), number(step),
                                                            number(entry['minus'].get('score')), number(entry['plus'].get('score')), number(derivative), number(impact)]))
    rows.sort(key=lambda pair: -pair[0])
    widgets = [note(f'Nominal score {number(nominal)}. Rows are ordered by the estimated score change at the larger tolerance deviation, extrapolated linearly from the larger one-sided change.'),
               table(['Parameter', 'Lower', 'Upper', 'Step', 'Score at −step', 'Score at +step', 'Central derivative', 'Estimated change at limit'], [r for _, r in rows], limit=20),
               note('Central differences per parameter unit.')]
    return [('Summary', page(*widgets))], []


PROPERTY_NAMES = {'sensor_distance': 'Sensor gap', 'group_position': 'Group position', 'focus_factor': 'Focus factor'}


def variable_name(v, project=None):
    name = PROPERTY_NAMES.get(v['property'], v['property'].replace('_', ' ').capitalize())
    if v.get('property') in ('decenter', 'tilt'):
        name += ' ' + 'XYZ'[int(v.get('axis', 0))]
    if v.get('surface_uid'):
        return name + ' · surface ' + surface_name(project, v['surface_uid'])
    where = v.get('material') or v.get('assembly') or v.get('control')
    return name + (' · ' + where if where else '')


def monte_carlo_pages(result):
    summary = result['summary']
    rows = []
    for stage in ('uncompensated', 'compensated'):
        s = summary[stage]
        interval = s['yield_95pct_wilson_interval']
        pct = s.get('percentiles', {})
        rows.append([stage.capitalize(), str(s.get('measured_count', '')), f'{s["pass_fraction"]:.1%}', f'{interval[0]:.1%} to {interval[1]:.1%}',
                     number(pct.get('p5')), number(pct.get('p50')), number(pct.get('p95'))])
    scores = [(stage.capitalize(), [t[stage]['score'] for t in result['trials'] if stage in t]) for stage in ('uncompensated', 'compensated')]
    scores = [entry for entry in scores if entry[1]]
    nominal = result.get('nominal_compensated', result['nominal'])['score']
    widgets = [note(f'{result["trial_count"]} trials, seed {result["seed"]}; {result["invalid_count"]} could not be completed. Yields count every attempted trial.'),
               table(['Stage', 'Measured', 'Yield', 'Yield 95% interval', 'Score p5', 'Score p50', 'Score p95'], rows),
               Histogram('Score distribution', scores, 'Merit score', ('Nominal', nominal))]
    if result.get('invalid_reasons'):
        widgets += ['Incomplete trials', table(['Reason', 'Trials'], [[k, str(v)] for k, v in result['invalid_reasons'].items()])]
    widgets.append(note(result.get('accounting', '')))
    return [('Summary', page(*widgets))], []


def report_pages(kind, result, reference=None, project=None):
    """(pages, warnings) for a report; pages are (tab title, widget)."""
    if not isinstance(result, dict) and kind != 'through_focus':
        return [], []
    try:
        if kind == 'polychromatic_wave' and 'mtf_curves' in result:
            return wave_pages(result)
        if kind == 'ray_fans' and ('fans' in result or 'x_fan' in result):
            return fan_pages(result)
        if kind == 'polychromatic_spots' and 'spots' in result:
            return spot_pages(result)
        if kind == 'through_focus':
            return through_focus_pages(result, reference)
        if kind == 'relative_illumination' and 'rows' in result:
            return illumination_pages(result)
        if kind == 'system_report' and 'paraxial' in result:
            return system_pages(result)
        if kind == 'constraints' and 'enabled' in result:
            return constraint_pages(result, project)
        if kind == 'radiometry' and 'rows' in result:
            return radiometry_pages(result)
        if kind == 'sensitivity' and 'sensitivities' in result:
            return sensitivity_pages(result, project)
        if kind in ('monte_carlo', 'tolerances') and 'summary' in result:
            return monte_carlo_pages(result)
    except (KeyError, TypeError, ValueError, IndexError) as error:
        # A record from another version still opens with its numerical record.
        return [], [f'This record could not be charted ({error}); the numerical record is complete.']
    return [], []


TITLES = {'polychromatic_wave': 'Polychromatic PSF, MTF and encircled energy', 'ray_fans': 'Ray fans', 'polychromatic_spots': 'Polychromatic spots',
          'through_focus': 'Through focus', 'relative_illumination': 'Relative illumination', 'system_report': 'System cardinal and coupled-axis report',
          'constraints': 'Manufacturing constraints', 'radiometry': 'Calibrated radiometry', 'sensitivity': 'Tolerance sensitivity',
          'monte_carlo': 'Monte Carlo tolerancing', 'installation_doctor': 'Installation check', 'batch_results': 'Batch results', 'optimization': 'Optimization report'}


def report_title(kind):
    return TITLES.get(kind, kind.replace('_', ' ').capitalize())


def report_window(parent, kind, result, record_text, reference=None, project=None):
    """The report dialog: warnings, then one tab per view and the numerical record."""
    dialog = QDialog(parent)
    dialog.setWindowTitle(report_title(kind))
    dialog.resize(1080, 780)
    layout = QVBoxLayout(dialog)
    pages, warnings = report_pages(kind, result, reference, project)
    for text in warnings:
        label = QLabel(text)
        label.setObjectName('warning')
        label.setWordWrap(True)
        layout.addWidget(label)
    tabs = QTabWidget()
    layout.addWidget(tabs, 1)
    for title, widget in pages:
        tabs.addTab(widget, title)
    text = QPlainTextEdit()
    text.setReadOnly(True)
    text.setPlainText(record_text)
    tabs.addTab(text, 'Numerical record')
    return dialog, layout


def record_text(result):
    from ..imaging import jsonable
    data = json.dumps(jsonable(result), indent=2)
    return data[:50000] + ('\nDisplay shortened; the export contains every sample.' if len(data) > 50000 else '')
