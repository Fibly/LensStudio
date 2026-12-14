"""Qt accessibility descriptions for custom optical and image canvases."""

from PySide6.QtGui import QAccessible
from PySide6.QtWidgets import QAccessibleWidget


class CanvasAccessible(QAccessibleWidget):
    def __init__(self, widget):
        super().__init__(widget, QAccessible.Graphic)

    def text(self, kind):
        widget = self.widget()
        if kind == QAccessible.Name:
            return widget.accessibleName()
        if kind == QAccessible.Description:
            detail = widget.accessibleDescription()
            if getattr(widget, "linear", None) is not None:
                detail += f" Image {widget.linear.shape[1]} by {widget.linear.shape[0]} pixels, exposure {widget.exposure:g} EV."
            if getattr(widget, "p", None) is not None:
                detail += f" Current surface {widget.index + 1}, {widget.p.surfaces[widget.index].kind}."
            return detail
        return super().text(kind)


def install_accessibility(app):
    if hasattr(app, "_lens_accessibility_factory"):
        return

    def factory(class_name, obj):
        if obj.__class__.__name__ in (
            "LensView",
            "ImageView",
            "NumericalPlot",
            "DiagnosticCharts",
            "PupilMap",
            "SpotView",
        ):
            return CanvasAccessible(obj)
        return None

    app._lens_accessibility_factory = factory
    QAccessible.installFactory(factory)
