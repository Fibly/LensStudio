"""Screen-sized drag targets at the centre of the selected lens assembly."""
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPen

from .transforms import complete_selection
from .ui.theme import COLORS, scaled


def controls(view):
    """Return the same pivot and endpoints for painting and pointer picking."""
    mode = view.handle_mode
    gesture = view.gesture
    if (not view.view_3d or view.read_only or view.sensor_selected or mode == 'hide'
            or not view.selection or view.reorder or view.box_pending
            or (gesture and gesture.get('handle') != mode)):
        return None, {}
    key = tuple(view.selection)
    if view.handle_selection != key:
        ids = complete_selection(view.p, key)
        view.handle_pivot = view.layout_origins[ids].mean(axis=0)
        view.handle_selection = key
    center = QPointF(*view.project_world([view.handle_pivot])[0])
    length = min(scaled(72), max(scaled(35), view.height() * .26))
    edge = scaled(13)
    bounds = QRectF(view.rect()).adjusted(edge, scaled(31), -edge, -edge)
    points = {}
    if mode == 'move':
        right, up = view.camera_axes()
        for axis in (2, 1, 0):
            if axis != 2 and getattr(view, 'z_lock', True):
                continue
            vector = QPointF(right[axis], -up[axis])
            norm = math.hypot(vector.x(), vector.y())
            if norm < .15:  # Viewing this axis end-on.
                continue
            direction = vector / norm
            for reach in (length, length - scaled(30)):
                point = center + direction * reach
                if reach >= scaled(30) and bounds.contains(point) and all(
                        (point - other).manhattanLength() > scaled(32) for other in points.values()):
                    points[axis] = point
                    break
    elif gesture:
        # During rotation and scaling show only the moving grip. The dial
        # follows the applied (possibly snapped or typed) value.
        start = gesture['start'] - gesture['pivot_screen']
        angle = -math.radians(gesture.get('angle', 0.))
        delta = QPointF(start.x()*math.cos(angle) - start.y()*math.sin(angle),
                        start.x()*math.sin(angle) + start.y()*math.cos(angle))
        points[gesture['axis']] = center + delta * gesture.get('factor', 1.)
    elif mode == 'rotate':
        # Three labelled grips on a single dial. The axis is chosen by the
        # grip, the signed angle by the pointer sweep around the pivot.
        for axis, angle in enumerate((0, -2*math.pi/3, 2*math.pi/3)):
            point = center + QPointF(math.cos(angle), math.sin(angle)) * length
            if bounds.contains(point):
                points[axis] = point
    else:
        for dx, dy in ((1,-1), (1,1), (-1,-1), (-1,1)):
            point = center + QPointF(dx, dy) * (length / math.sqrt(2))
            if bounds.contains(point):
                points[None] = point
                break
    return center, points


def hit_handle(view, pos):
    _, points = controls(view)
    for axis, point in points.items():
        delta = point - pos
        if math.hypot(delta.x(), delta.y()) <= scaled(14):
            return 'handle', axis
    return None


def paint_handles(view, painter):
    center, points = controls(view)
    if center is None:
        return
    painter.save()
    dark = QColor(COLORS['handle_outline'])
    radius = scaled(11)
    if not points and not view.gesture:
        right, up = view.camera_axes()
        end_on = view.handle_mode == 'move' and math.hypot(right[2], up[2]) < .15
        hint = 'Orbit to see Z' if end_on else 'Frame the selection to see handles'
        painter.setPen(QColor(COLORS['canvas_text']))
        painter.drawText(12, view.height()-12, hint)
    if view.handle_mode == 'rotate' and points:
        delta = next(iter(points.values())) - center
        reach = math.hypot(delta.x(), delta.y())
        painter.setPen(QPen(QColor(COLORS['canvas_text']), 1.5, Qt.DashLine))
        painter.setBrush(Qt.NoBrush)
        painter.drawEllipse(center, reach, reach)
    font = painter.font()
    font.setBold(True)
    font.setPixelSize(scaled(12))
    painter.setFont(font)
    for axis, point in points.items():
        label = '×' if axis is None else 'XYZ'[axis]
        color = QColor(COLORS['marker' if axis is None else 'gizmo_' + label.lower()])
        active = (view.gesture['axis'] == axis if view.gesture else view.hover == ('handle', axis))
        if view.handle_mode != 'rotate' or active:
            painter.setPen(QPen(dark, 4))
            painter.drawLine(center, point)
            painter.setPen(QPen(color, 2))
            painter.drawLine(center, point)
        rect = QRectF(point.x()-radius, point.y()-radius, radius*2, radius*2)
        painter.setPen(QPen(dark if active else color, 2))
        painter.setBrush(color if active else dark)
        if axis is None:
            painter.drawRoundedRect(rect, 3, 3)
        else:
            painter.drawEllipse(rect)
        painter.setPen(dark if active else color)
        painter.drawText(rect, Qt.AlignCenter, label)
    painter.setBrush(dark)
    painter.setPen(QPen(QColor(COLORS['highlight']), 1.5))
    painter.drawEllipse(center, 4, 4)
    painter.restore()
