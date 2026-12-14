"""Shared native plot chrome with measured labels, ticks, units and legends."""
import functools
import logging
import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen, QPainterPath
from .theme import COLORS, SERIES, scaled as px


def safe_paint(method):
    """A paint error in a chart is logged and the frame left as drawn; an
    exception escaping a Qt paint override would end the process."""
    @functools.wraps(method)
    def paint(self, event):
        try:
            return method(self, event)
        except Exception:
            logging.getLogger('studio.plots').exception('%s could not be drawn', type(self).__name__)
    return paint


def limits(points):
    points = np.asarray(points, float)
    points = points[np.isfinite(points).all(1)]
    if not len(points):
        return np.array([0., 0.]), np.array([1., 1.])
    low, high = points.min(0), points.max(0)
    for i in range(2):
        if high[i] - low[i] < max(abs(high[i]), 1.) * 1e-12:
            delta = max(abs(high[i]) * .05, 1e-6)
            low[i] -= delta
            high[i] += delta
    return low, high


def nice_ticks(low, high, count=5):
    """Ticks at 1, 2 or 5 times a power of ten that cover [low, high]."""
    low, high = float(low), float(high)
    if not np.isfinite([low, high]).all() or high <= low:
        return np.linspace(low, high, count) if np.isfinite([low, high]).all() else np.array([0., 1.])
    raw = (high - low) / max(count, 1)
    power = 10 ** np.floor(np.log10(raw))
    if not np.isfinite(power) or power <= 0 or not np.isfinite(raw):
        return np.linspace(low, high, count)
    step = next(m * power for m in (1, 2, 2.5, 5, 10) if m * power >= raw * (1 - 1e-9))
    start = np.floor(low / step + 1e-9) * step
    stop = np.ceil(high / step - 1e-9) * step
    ticks = start + step * np.arange(int(round((stop - start) / step)) + 1)
    # Values within rounding of zero print as 0.
    ticks[abs(ticks) < step * 1e-9] = 0.
    return ticks


def tick_label(value, step):
    value, step = float(value), float(step)
    if not np.isfinite(value):
        return str(value)
    if not np.isfinite(step) or step <= 0:
        return format(value, '.4g')
    if value == 0:
        return '0'
    magnitude = max(abs(value), step)
    if magnitude >= 1e5 or magnitude < 1e-4:
        # Scientific labels carry enough digits to tell adjacent ticks apart.
        scale = 10 ** np.floor(np.log10(step))
        mantissa = step / scale if np.isfinite(scale) and scale > 0 else 1.
        fractional = np.isfinite(mantissa) and abs(mantissa - round(mantissa)) > 1e-9  # a 2.5 step needs one more digit
        digits = int(min(15, max(1, np.floor(np.log10(magnitude)) - np.floor(np.log10(step)) + 1 + fractional)))
        return format(value, f'.{digits - 1}e')
    decimals = max(0, -int(np.floor(np.log10(step) + 1e-9)))
    if abs(round(step * 10 ** decimals) - step * 10 ** decimals) > 1e-6:
        decimals += 1
    return format(value, f'.{min(decimals, 6)}f')


def axes(p, rect, low, high, title, xlabel='', ylabel='', legends=(), *, xlim=None, ylim=None, styles=None, colors=None):
    """Draws the frame and returns (plot rectangle, data to screen mapping).
    xlim/ylim fix a range; otherwise the data range expands to round ticks.
    styles and colors give each legend entry's line style and colour."""
    low, high = np.array(low, float), np.array(high, float)

    def usable(fixed):
        return fixed is not None and len(fixed) == 2 and np.isfinite(fixed).all() and fixed[1] > fixed[0]
    xlim, ylim = (xlim if usable(xlim) else None), (ylim if usable(ylim) else None)
    ticks = []
    for axis, fixed in enumerate((xlim, ylim)):
        if fixed is not None:
            low[axis], high[axis] = fixed
            values = nice_ticks(low[axis], high[axis])
            values = values[(values >= low[axis] - 1e-12 * max(1, abs(low[axis]))) & (values <= high[axis] + 1e-12 * max(1, abs(high[axis])))]
        else:
            values = nice_ticks(low[axis], high[axis])
            low[axis], high[axis] = values[0], values[-1]
        ticks.append(values)
    p.fillRect(rect, QColor(COLORS['surface.canvas']))
    p.setPen(QColor(COLORS['text.primary']))
    # Spacing follows the interface scale with the text.
    p.drawText(QRectF(rect.left()+px(12), rect.top()+px(8), rect.width()-px(24), px(22)), Qt.AlignLeft | Qt.AlignVCenter, title)
    fm = p.fontMetrics()
    ystep = ticks[1][1] - ticks[1][0] if len(ticks[1]) > 1 else 1.
    xstep = ticks[0][1] - ticks[0][0] if len(ticks[0]) > 1 else 1.
    ytexts = [tick_label(float(y), ystep) for y in ticks[1]]
    left = max(px(56), max(fm.horizontalAdvance(label) for label in ytexts) + (px(34) if ylabel else px(18)))
    legend_y = rect.top() + px(38)
    lx = rect.left()+px(12)
    for i, name in enumerate(legends):
        width = fm.horizontalAdvance(name) + px(32)
        if lx+width > rect.right()-px(12) and lx > rect.left()+px(12):
            lx = rect.left()+px(12)
            legend_y += px(19)
        pen = QPen(QColor(colors[i] if colors else SERIES[i % len(SERIES)]), 2)
        if styles:
            pen.setStyle(styles[i])
        p.setPen(pen)
        p.drawLine(QPointF(lx, legend_y+px(5)), QPointF(lx+px(14), legend_y+px(5)))
        p.setPen(QColor(COLORS['text.secondary']))
        p.drawText(QPointF(lx+px(20), legend_y+px(9)), name)
        lx += width
    top = legend_y + (px(27) if legends else px(14))
    plot = QRectF(rect.left()+left, top, max(30, rect.width()-left-px(24)), max(30, rect.bottom()-top-px(53)))
    span = high - low
    span[span == 0] = 1.

    def point(v):
        return QPointF(plot.left()+(v[0]-low[0])/span[0]*plot.width(), plot.bottom()-(v[1]-low[1])/span[1]*plot.height())
    for value in ticks[0]:
        x = point((value, low[1])).x()
        p.setPen(QPen(QColor(COLORS['grid']), 1))
        p.drawLine(QPointF(x, plot.top()), QPointF(x, plot.bottom()))
        p.setPen(QColor(COLORS['text.secondary']))
        p.drawText(QRectF(x-px(40), plot.bottom()+px(4), px(80), px(18)), Qt.AlignCenter, tick_label(float(value), xstep))
    for value, text in zip(ticks[1], ytexts):
        y = point((low[0], value)).y()
        p.setPen(QPen(QColor(COLORS['grid']), 1))
        p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
        p.setPen(QColor(COLORS['text.secondary']))
        p.drawText(QRectF(rect.left()+px(4), y-px(9), left-px(12), px(18)), Qt.AlignRight | Qt.AlignVCenter, text)
    if low[1] < 0 < high[1]:
        # The zero line is the reference for signed quantities.
        p.setPen(QPen(QColor(COLORS['border.default']), 1))
        y = point((low[0], 0.)).y()
        p.drawLine(QPointF(plot.left(), y), QPointF(plot.right(), y))
    p.setPen(QPen(QColor(COLORS['border.default']), 1))
    p.drawRect(plot)
    p.setPen(QColor(COLORS['text.secondary']))
    p.drawText(QRectF(plot.left(), plot.bottom()+px(24), plot.width(), px(20)), Qt.AlignCenter, xlabel)
    if ylabel:
        p.save()
        p.translate(rect.left()+px(12), plot.center().y())
        p.rotate(-90)
        text = fm.elidedText(ylabel, Qt.ElideRight, int(max(plot.height(), 40)))
        p.drawText(QRectF(-max(plot.height(), 40)/2, -px(10), max(plot.height(), 40), px(18)), Qt.AlignCenter, text)
        p.restore()
    return plot, point


def curve(p, values, point, color, plot, dots=False, style=Qt.SolidLine):
    p.save()
    p.setClipRect(plot.adjusted(-1, -1, 1, 1))
    pen = QPen(QColor(color), 1.6)
    pen.setStyle(style)
    p.setPen(pen)
    path = QPainterPath()
    active = False
    marks = []
    for v in values:
        if not np.isfinite(v).all():
            active = False
            continue
        pos = point(v)
        path.lineTo(pos) if active else path.moveTo(pos)
        active = True
        if dots:
            marks.append(pos)
    p.setBrush(Qt.NoBrush)
    p.drawPath(path)
    if marks:
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        for pos in marks:
            p.drawEllipse(pos, 2.5, 2.5)
    p.restore()
