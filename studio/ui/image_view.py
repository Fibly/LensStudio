"""Inspectable linear images with fit, physical 1:1, pan, exposure and comparisons."""

import numpy as np
import time
from PySide6.QtCore import Qt, QPointF, QRectF, QSize, Signal
from PySide6.QtGui import QColor, QPainter, QImage, QPen
from PySide6.QtWidgets import QLabel, QMenu, QApplication
from .theme import COLORS


class ImageView(QLabel):
    viewChanged = Signal(object)
    pixelInspected = Signal(object)
    comparisonDropped = Signal()
    splitChanged = Signal(float)
    shown = Signal()

    def __init__(self, placeholder="No image yet"):
        super().__init__(placeholder)
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(200, 140)
        self.image = None
        self.linear = None
        self.display_frame = None
        self.comparison_frame = None
        self.badge = ""
        self.zoom = None
        self.pan = QPointF()
        self.drag = None
        self.exposure = 0.0
        self.normalize = False
        self.desqueeze=1.
        self.denoise=False
        self.fireflies=False
        self.show_histogram = False
        self.show_clipping = False
        self.show_overlays = True
        self.show_center = False
        self.show_thirds = False
        self.show_centroids = True
        self.show_selection = True
        self.show_source = True
        self.show_dial = True
        self.flare_controls = None
        self.comparison = None
        self.comparison_image = None
        # Compare as a wipe over one image, or side by side (held or candidate left, live right).
        self.compare_mode = 'wipe'
        self.split = 0.5
        self._histogram = None
        self._clipping = None
        self.overlay=None
        self.scene_overlay=None
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName("Linear image inspector")
        self.setAccessibleDescription(
            "F fits image; 1 shows one image pixel per screen pixel; plus and minus zoom; arrow keys pan. Pointer inspection reports linear RGB. Exposure changes display only."
        )
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.context_menu)
        from .graphics import canvas
        self.rhi_canvas=canvas(self)
        if self.rhi_canvas:self.rhi_canvas.hide()

    def showEvent(self, event):
        super().showEvent(event)
        self.shown.emit()

    def accelerated(self):
        # The GPU canvas draws one image with an optional wipe; side by side is drawn here.
        if self.comparison is not None and self.compare_mode == 'side':
            return False
        return self.rhi_canvas is not None and not self.rhi_canvas.failed

    def side_by_side(self):
        return self.comparison is not None and self.compare_mode == 'side'

    def set_compare_mode(self, mode):
        self.compare_mode = 'side' if mode == 'side' else 'wipe'
        if self.linear is not None:
            self.set_exposure(self.exposure)
        self.update()

    @property
    def image(self):
        # Compatibility for image consumers (including the lens-view inset).
        # GPU painting and navigation never request this CPU representation.
        if self._image is None and self.linear is not None:
            self._image = self._display_image(self.linear)
        return self._image

    @image.setter
    def image(self, value):
        self._image = value

    def image_size(self):
        if self.linear is not None:return QSize(self.linear.shape[1], self.linear.shape[0])
        return self._image.size() if self._image is not None else QSize()

    def prepare_frame(self, linear):
        from ..display import LinearFrame, cleanup_image
        if self.denoise or self.fireflies:
            linear = cleanup_image(linear, denoise=self.denoise, fireflies=self.fireflies)
            linear.setflags(write=False)
        return LinearFrame(linear)

    def show_array(self, array, normalize=False, exposure=0.0):
        started=time.perf_counter()
        prepared=getattr(array,'display_frame',None)
        if isinstance(array, np.ndarray) and array.dtype == np.float32 and array.ndim == 3 and array.flags.c_contiguous and not array.flags.writeable:
            # An immutable frame is shared without a copy; a writable one is copied
            # so later changes by its owner cannot alter what is shown.
            self.linear = array
        else:
            self.linear = np.array(array, dtype=np.float32, copy=True)
        if self.linear.ndim == 2:
            self.linear = np.repeat(self.linear[:, :, None], 3, axis=2)
        if self.linear.ndim != 3 or self.linear.shape[2] < 3:
            raise ValueError("Image needs an H × W × RGB array")
        self.linear = self.linear[:, :, :3]
        self.linear.setflags(write=False)
        if getattr(self, 'comparison', None) is not None and self.comparison.shape != self.linear.shape:
            # A held comparison of another size cannot be wiped against this frame.
            self.comparison = None
            self.comparison_frame = None
            self.comparison_image = None
            self.comparisonDropped.emit()
        self.display_frame = prepared if prepared is not None and not (self.denoise or self.fireflies) else self.prepare_frame(self.linear)
        self._cleanup_key=(self.denoise,self.fireflies)
        self.normalize = normalize
        self.set_exposure(exposure)
        self.last_present_ms=(time.perf_counter()-started)*1000

    def set_exposure(self, exposure):
        started=time.perf_counter()
        self.exposure = float(exposure)
        if self.linear is not None:
            key=(self.denoise,self.fireflies)
            if getattr(self,'_cleanup_key',None)!=key:
                self.display_frame=self.prepare_frame(self.linear);self._cleanup_key=key
                self.comparison_frame=None if self.comparison is None else self.prepare_frame(self.comparison)
            self.image = None if self.accelerated() else self._display_image(self.linear)
        self.comparison_image = None if self.comparison is None or self.accelerated() else self._display_image(self.comparison)
        self._histogram = None
        self._clipping = None
        self.update()
        self.last_present_ms=(time.perf_counter()-started)*1000

    def show_shared_frame(self,other):
        """Present one immutable frame in two inspectors without two tone maps."""
        if (self.denoise,self.fireflies)!=(other.denoise,other.fireflies):
            self.show_array(other.linear,other.normalize,other.exposure);return
        started=time.perf_counter();self.linear=other.linear;self._image=other._image
        self.display_frame=other.display_frame;self._cleanup_key=(self.denoise,self.fireflies)
        self.normalize=other.normalize;self.exposure=other.exposure
        self.comparison_image=None if self.comparison is None or self.accelerated() else self._display_image(self.comparison)
        self._histogram=None;self._clipping=None;self.update();self.last_present_ms=(time.perf_counter()-started)*1000

    def _display_image(self, linear):
        from ..display import cleanup_image
        if self.denoise or self.fireflies:linear=cleanup_image(linear,denoise=self.denoise,fireflies=self.fireflies)
        from ..optics import _core
        if hasattr(_core,'display_pixels'):
            pixels=_core.display_pixels(linear,self.normalize,self.exposure)
            return QImage(pixels.data,pixels.shape[1],pixels.shape[0],pixels.strides[0],QImage.Format_RGB888).copy()
        values = np.nan_to_num(np.array(linear, dtype=np.float32, copy=True), nan=0.0, posinf=0.0, neginf=0.0)
        if self.normalize:
            values /= max(float(values.max()), 1e-20)
            values *= 2.0**self.exposure
        else:
            values *= 2.0**self.exposure
            np.maximum(values, 0, out=values)
            np.divide(values, 1 + values, out=values)
        np.clip(values, 0, 1, out=values)
        np.power(values, 1 / 2.2, out=values)
        values *= 255
        pixels = np.ascontiguousarray(values, dtype=np.uint8)
        return QImage(
            pixels.data, pixels.shape[1], pixels.shape[0], pixels.strides[0], QImage.Format_RGB888
        ).copy()

    def image_rect(self):
        size=self.image_size()
        if size.isEmpty():
            return QRectF()
        if self.side_by_side():
            return self.half_rect(1)
        scale = (
            min(self.width() / (size.width()*self.desqueeze), self.height() / size.height())
            if self.zoom is None
            else self.zoom / self.devicePixelRatioF()
        )
        width, height = size.width() * scale*self.desqueeze, size.height() * scale
        return QRectF(
            (self.width() - width) / 2 + self.pan.x(),
            (self.height() - height) / 2 + self.pan.y(),
            width,
            height,
        )

    def fit(self):
        self.zoom = None
        self.pan = QPointF()
        self.update()
        self.viewChanged.emit((self.zoom, QPointF(self.pan)))

    def set_desqueeze(self,factor):
        factor=float(factor)
        if not np.isfinite(factor) or not 1<=factor<=4:raise ValueError('Desqueeze must be between 1 and 4')
        self.desqueeze=factor;self.update()

    def set_zoom(self, zoom, anchor=None):
        before = self.image_rect()
        self.zoom = max(0.01, min(float(zoom), 64.0))
        if anchor is not None and not before.isEmpty():
            after = self.image_rect()
            factor = after.width() / before.width()
            self.pan += anchor - (after.topLeft() + (anchor - before.topLeft()) * factor)
        self.update()
        self.viewChanged.emit((self.zoom, QPointF(self.pan)))

    def sync_view(self, state):
        self.zoom, self.pan = state[0], QPointF(state[1])
        self.update()

    def pixel_at(self, pos):
        rect = self.image_rect()
        if self.linear is None or rect.isEmpty() or not rect.contains(pos):
            return None
        x = min(self.linear.shape[1] - 1, int((pos.x() - rect.left()) / rect.width() * self.linear.shape[1]))
        y = min(self.linear.shape[0] - 1, int((pos.y() - rect.top()) / rect.height() * self.linear.shape[0]))
        return {
            "xy": (x, y),
            "linear_rgb": self.linear[y, x].astype(float).tolist(),
            "display_exposure_EV": self.exposure,
        }

    def histogram(self):
        if self.linear is None:
            return {"counts": [], "edges": []}
        if self._histogram is not None:
            return self._histogram
        display = np.nan_to_num(
            np.maximum(self.linear, 0) * 2.0**self.exposure, nan=0.0, posinf=1.0, neginf=0.0
        )
        counts = [
            np.histogram(np.clip(display[:, :, i], 0, 1), bins=64, range=(0, 1))[0].tolist() for i in range(3)
        ]
        self._histogram = {
            "counts": counts,
            "edges": np.linspace(0, 1, 65).tolist(),
            "above_one_fraction": float(np.mean(display >= 1)),
            "negative_fraction": float(np.mean(self.linear < 0)),
            "nonfinite_count": int(np.sum(~np.isfinite(self.linear))),
        }
        return self._histogram

    def set_comparison(self, linear):
        if linear is not None and self.linear is not None and np.shape(linear) != self.linear.shape:
            raise ValueError("Wipe comparison requires matching image dimensions")
        self.comparison = None if linear is None else np.array(linear, dtype=np.float32, copy=True)
        if self.comparison is not None:self.comparison.setflags(write=False)
        self.comparison_frame = None if self.comparison is None else self.prepare_frame(self.comparison)
        self.comparison_image = None if self.comparison is None or self.accelerated() else self._display_image(self.comparison)
        self.update()

    def set_split(self, factor):
        self.split = max(0.0, min(1.0, float(factor)))
        self.update()

    def set_overlay(self, key, value):
        setattr(self, key, value)
        self.update()

    def add_overlay_actions(self, menu):
        def toggle(label, key):
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(getattr(self, key))
            action.setEnabled(key == 'show_overlays' or self.show_overlays)
            action.toggled.connect(lambda value: self.set_overlay(key, value))

        toggle('Show overlays · H', 'show_overlays')
        tools = self.flare_controls
        if tools and tools.active(self):
            menu.addSeparator()
            toggle('Ghost centers (dots)', 'show_centroids')
            toggle('Selected path outline and label', 'show_selection')
            bounds = menu.addAction(tools.show_bounds.text())
            bounds.setCheckable(True)
            bounds.setChecked(tools.show_bounds.isChecked())
            bounds.setEnabled(self.show_overlays)
            bounds.toggled.connect(tools.show_bounds.setChecked)
            toggle('Source image marker', 'show_source')
            toggle('Light direction dial', 'show_dial')
        menu.addSeparator()
        toggle('Image center', 'show_center')
        toggle('Rule of thirds', 'show_thirds')
        menu.addSeparator()
        toggle('RGB histogram', 'show_histogram')
        toggle('Highlight linear RGB ≥ 1 after exposure', 'show_clipping')

    def context_menu(self, pos):
        menu = QMenu(self)
        menu.addAction("Fit · F", self.fit)
        menu.addAction("1:1 · 1", lambda: self.set_zoom(1.0))
        menu.addSeparator()
        self.add_overlay_actions(menu)
        menu.addSeparator()
        sample = self.pixel_at(QPointF(pos))
        copy = menu.addAction("Copy pixel values")
        copy.setEnabled(sample is not None)
        # The values at the clicked point, not the last hover tooltip.
        copy.triggered.connect(lambda: QApplication.clipboard().setText(
            f"Pixel {sample['xy']}\tlinear RGB\t" + "\t".join(f"{v:.9g}" for v in sample["linear_rgb"])) if sample else None)
        menu.exec(self.mapToGlobal(pos))
        menu.deleteLater()

    def current_zoom(self):
        size = self.image_size()
        return self.zoom or (self.image_rect().height() / size.height() * self.devicePixelRatioF() if not size.isEmpty() else 1.0)

    def wheelEvent(self, event):
        size=self.image_size()
        if size.isEmpty():
            return
        from ..schematic import wheel_steps
        self.set_zoom(self.current_zoom() * 1.2 ** wheel_steps(event), event.position())
        event.accept()

    def clamp_pan(self):
        """Keep at least a tenth of the image on screen."""
        rect = self.image_rect()
        if rect.isEmpty():
            return
        margin_x, margin_y = rect.width() * .1, rect.height() * .1
        dx = max(0., margin_x - rect.right()) - max(0., rect.left() - (self.width() - margin_x))
        dy = max(0., margin_y - rect.bottom()) - max(0., rect.top() - (self.height() - margin_y))
        self.pan += QPointF(dx, dy)

    def half_rect(self, half):
        """Side by side: the image fitted into the left (0) or right (1) half, with a gap between."""
        size = self.image_size()
        gap = 8
        width = (self.width() - gap) / 2
        scale = min(width / (size.width() * self.desqueeze), self.height() / size.height())
        w, h = size.width() * scale * self.desqueeze, size.height() * scale
        left = (width - w) / 2 + (width + gap if half else 0)
        return QRectF(left, (self.height() - h) / 2, w, h)

    def split_x(self):
        rect = self.image_rect()
        return rect.left() + rect.width() * self.split

    def mousePressEvent(self, event):
        self.setFocus()
        if self.drag is not None:
            event.accept()
            return
        if self.side_by_side():
            event.accept()
            return
        if event.button() == Qt.LeftButton and self.comparison is not None and abs(event.position().x() - self.split_x()) < 6:
            # Drag the wipe line itself.
            self.drag = ('split', event.button())
            event.accept()
        elif event.button() in (Qt.MiddleButton, Qt.LeftButton):
            self.drag = (event.position(), QPointF(self.pan), event.button())
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()

    def mouseMoveEvent(self, event):
        if self.drag and self.drag[0] == 'split':
            rect = self.image_rect()
            if rect.width() > 0:
                self.set_split((event.position().x() - rect.left()) / rect.width())
                self.splitChanged.emit(self.split)
        elif self.drag:
            if not event.buttons() & self.drag[2]:
                self.drag = None
                self.unsetCursor()
            else:
                self.pan = self.drag[1] + event.position() - self.drag[0]
                self.clamp_pan()
                self.update()
                self.viewChanged.emit((self.zoom, QPointF(self.pan)))
        elif self.comparison is not None and not self.side_by_side():
            self.setCursor(Qt.SplitHCursor if abs(event.position().x() - self.split_x()) < 6 else Qt.ArrowCursor)
        sample = self.pixel_at(event.position())
        if sample:
            self.setToolTip(
                f"Pixel {sample['xy']} · linear RGB " + ", ".join(f"{v:.9g}" for v in sample["linear_rgb"])
            )
            self.pixelInspected.emit(sample)
        elif self.toolTip():
            self.setToolTip("")
            self.pixelInspected.emit(None)

    def leaveEvent(self, event):
        self.pixelInspected.emit(None)
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if self.drag and event.button() == self.drag[-1]:
            self.drag = None
            self.unsetCursor()

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key_H and not event.modifiers():
            self.set_overlay('show_overlays', not self.show_overlays)
        elif key == Qt.Key_F:
            self.fit()
        elif key == Qt.Key_1:
            self.set_zoom(1.0)
        elif key in (Qt.Key_Plus, Qt.Key_Equal, Qt.Key_Minus):
            # Zoom from the fitted scale around the centre, as the wheel does.
            self.set_zoom(self.current_zoom() * (1.2 if key != Qt.Key_Minus else 1 / 1.2), QPointF(self.width() / 2, self.height() / 2))
        elif key in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            self.pan += QPointF(
                20 if key == Qt.Key_Right else -20 if key == Qt.Key_Left else 0,
                20 if key == Qt.Key_Down else -20 if key == Qt.Key_Up else 0,
            )
            self.clamp_pan()
            self.update()
            self.viewChanged.emit((self.zoom, QPointF(self.pan)))
        else:
            super().keyPressEvent(event)

    def paintEvent(self, event):
        started=time.perf_counter()
        if self.image_size().isEmpty():
            if self.rhi_canvas:self.rhi_canvas.hide()
            return super().paintEvent(event)
        accelerated=self.accelerated()
        if accelerated:
            ratio=self.devicePixelRatioF();rect=self.image_rect()
            # Without overlay callbacks the overlay depends only on this key, so an
            # unchanged overlay is neither repainted nor uploaded again.
            key=None if self.overlay or self.scene_overlay else (self.size(),ratio,self.badge,self.show_histogram,self.show_clipping,
                self.show_overlays,self.show_center,self.show_thirds,
                id(self.linear),self.exposure,self.split if self.comparison is not None else None,(rect.x(),rect.y(),rect.width(),rect.height()),
                getattr(self,'comparison_labels',None))
            reuse=key is not None and key==getattr(self,'_overlay_key',None)
            if not reuse:
                frame=getattr(self,'_overlay_image',None)
                if frame is None or frame.width()!=round(self.width()*ratio) or frame.height()!=round(self.height()*ratio):
                    frame=QImage(round(self.width()*ratio),round(self.height()*ratio),QImage.Format_RGBA8888)
                frame.setDevicePixelRatio(ratio);frame.fill(Qt.transparent);painter=QPainter(frame)
        else:
            if self.rhi_canvas:self.rhi_canvas.hide()
            painter=QPainter(self);reuse=False
        if not (accelerated and reuse):
            self.paint_contents(painter, images=not accelerated)
            painter.end()
        if accelerated:
            self.rhi_canvas.setGeometry(self.rect())
            self.rhi_canvas.set_linear_frame(self.display_frame,self.image_rect(),self.size(),self.normalize,
                                            self.exposure,self.comparison_frame,self.split,
                                            self.zoom is None or self.zoom<1)
            if reuse:self.rhi_canvas.update()
            else:
                self._overlay_image=None  # the canvas keeps the uploaded image
                self.rhi_canvas.set_frame(frame);self._overlay_key=key
            self.rhi_canvas.show()
        self.last_overlay_ms=(time.perf_counter()-started)*1000

    def paint_contents(self,painter, *, images=True):
        if images:painter.fillRect(self.rect(), QColor(COLORS["surface.canvas"]))
        painter.setRenderHint(QPainter.SmoothPixmapTransform, self.zoom is None or self.zoom < 1)
        rect = self.image_rect()
        if images:painter.drawImage(rect, self.image)
        if self.side_by_side():
            if self.comparison_image is None:self.comparison_image=self._display_image(self.comparison)
            other = self.half_rect(0)
            painter.drawImage(other, self.comparison_image)
            labels = getattr(self, "comparison_labels", None) or ("Held", "Live")
            painter.setPen(QColor(COLORS["canvas_text"]))
            for frame, label in ((other, labels[0]), (rect, labels[1])):
                painter.drawText(QPointF(frame.left() + 6, frame.top() + 18), label)
        elif self.comparison is not None:
            if images:
                if self.comparison_image is None:self.comparison_image=self._display_image(self.comparison)
                painter.save()
                painter.setClipRect(QRectF(rect.left(), rect.top(), rect.width() * self.split, rect.height()))
                painter.drawImage(rect, self.comparison_image)
                painter.restore()
            painter.setPen(QPen(QColor(COLORS["accent"]), 1))
            painter.drawLine(
                QPointF(rect.left() + rect.width() * self.split, rect.top()),
                QPointF(rect.left() + rect.width() * self.split, rect.bottom()),
            )
            labels = getattr(self, "comparison_labels", None)
            if labels:
                painter.setPen(QColor(COLORS["canvas_text"]))
                x = rect.left() + rect.width() * self.split
                painter.drawText(QPointF(max(rect.left() + 6, x - 6 - painter.fontMetrics().horizontalAdvance(labels[0])), rect.top() + 18), labels[0])
                painter.drawText(QPointF(min(rect.right() - painter.fontMetrics().horizontalAdvance(labels[1]) - 6, x + 6), rect.top() + 18), labels[1])
        if self.show_overlays and self.show_clipping:
            if self._clipping is None:
                mask = np.any(self.linear * 2.0**self.exposure >= 1, axis=2)
                rgba = np.zeros((*mask.shape, 4), np.uint8)
                rgba[mask] = [255, 50, 80, 150]
                self._clipping = QImage(
                    rgba.data, rgba.shape[1], rgba.shape[0], rgba.strides[0], QImage.Format_RGBA8888
                ).copy()
            painter.drawImage(rect, self._clipping)
        if self.show_overlays:
            if self.show_thirds or self.show_center:
                self.paint_guides(painter, rect)
            if self.overlay:self.overlay(self,painter)
            if self.scene_overlay:self.scene_overlay(self,painter)
        if self.badge:
            painter.fillRect(
                QRectF(
                    8, 8, min(self.width() - 16, painter.fontMetrics().horizontalAdvance(self.badge) + 20), 28
                ),
                QColor(COLORS["overlay_fill"]),
            )
            painter.setPen(QColor(COLORS["badge"]))
            painter.drawText(18, 27, self.badge)
        if self.show_overlays and self.show_histogram:
            data = self.histogram()
            height = 70
            left = self.width() - 174
            top = self.height() - 86
            painter.fillRect(QRectF(left - 6, top - 6, 172, 82), QColor(COLORS["overlay_fill"]))
            maximum = max([max(row) for row in data["counts"]] + [1])
            for row, color in zip(data["counts"], (COLORS["state.error"], COLORS["state.success"], COLORS["accent"])):
                painter.setPen(QColor(color))
                for i, count in enumerate(row):
                    painter.drawLine(
                        QPointF(left + i * 2.5, top + height),
                        QPointF(left + i * 2.5, top + height - height * count / maximum),
                    )

    def paint_guides(self, painter, rect):
        painter.save()
        painter.setClipRect(rect, Qt.IntersectClip)
        for color, width in ((QColor(0, 0, 0, 125), 3), (QColor(255, 255, 255, 195), 1)):
            painter.setPen(QPen(color, width))
            if self.show_thirds:
                for fraction in (1 / 3, 2 / 3):
                    x = rect.left() + rect.width() * fraction
                    y = rect.top() + rect.height() * fraction
                    painter.drawLine(QPointF(x, rect.top()), QPointF(x, rect.bottom()))
                    painter.drawLine(QPointF(rect.left(), y), QPointF(rect.right(), y))
            if self.show_center:
                center = rect.center()
                for delta in (QPointF(10, 0), QPointF(0, 10)):
                    painter.drawLine(center - delta, center + delta)
        painter.restore()
