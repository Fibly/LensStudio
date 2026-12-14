"""Layout geometry: no visible widget sits outside its parent, is squeezed below its minimum or cuts off its label."""
import os
import sys

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import (QApplication, QWidget, QAbstractScrollArea, QLabel, QScrollBar, QMenu, QSplitterHandle,
                               QSizeGrip, QRubberBand, QFocusFrame, QHeaderView, QAbstractSpinBox, QComboBox,
                               QStackedWidget, QTabBar, QProgressBar)

from studio.app import Window, STYLE

SKIP = (QScrollBar, QMenu, QSplitterHandle, QSizeGrip, QRubberBand, QFocusFrame, QHeaderView)


def settle_layouts():
    """Apply pending layout passes, as Qt does before painting."""
    from PySide6.QtCore import QEvent
    app = QApplication.instance()
    for _ in range(3):
        app.sendPostedEvents(None, QEvent.LayoutRequest)
        app.processEvents()


def problems(root):
    settle_layouts()
    found = []
    for widget in root.findChildren(QWidget):
        if not widget.isVisible() or isinstance(widget, SKIP) or widget.isWindow():
            continue
        parent = widget.parentWidget()
        if parent is None or isinstance(parent, (QAbstractSpinBox, QComboBox, QStackedWidget, QAbstractScrollArea, QTabBar)):
            continue
        g = widget.geometry()
        if g.width() <= 0 or g.height() <= 0:
            continue
        in_viewport = isinstance(parent.parentWidget(), QAbstractScrollArea)
        rect = parent.rect()
        if not in_viewport and (g.left() < -1 or g.top() < -1 or g.right() > rect.right() + 1 or g.bottom() > rect.bottom() + 1):
            found.append(f'outside parent: {type(widget).__name__} {widget.objectName()} {g.getRect()} in {rect.getRect()}')
        need = max(widget.minimumSizeHint().height(), widget.minimumSize().height())
        if (widget.layout() is None and not isinstance(widget, (QLabel, QAbstractScrollArea, QProgressBar))
                and g.height() < need - 3):
            found.append(f'squeezed: {type(widget).__name__} {widget.objectName()} {g.height()} < {need}')
        if (isinstance(widget, QLabel) and type(widget) is QLabel and not widget.wordWrap() and widget.text()
                and '<' not in widget.text()):
            margins = widget.contentsMargins()
            needed = widget.fontMetrics().horizontalAdvance(widget.text().split('\n')[0]) + margins.left() + margins.right()
            if needed > g.width() + 3:
                found.append(f'clipped label: "{widget.text()[:40]}" {g.width()} < {needed}')
    return found


@pytest.fixture(params=[(1366, 768), (900, 700)], ids=['1366', '900'])
def desktop(request, tmp_path):
    from studio.ui.theme import apply_theme
    app = QApplication.instance() or QApplication([])
    # Fonts and style as in the application, so text widths are measured with the shipped font.
    apply_theme(app)
    if '--smoke' not in sys.argv:
        sys.argv.append('--smoke')
    w = Window()
    w.auto_timer.stop()
    w.render_timer.stop()
    w.autosave = tmp_path / 'recovery'
    w.resize(*request.param)
    w.show()
    app.processEvents()
    w.workspaces.adapt_size()
    app.processEvents()
    yield w
    w.dirty = False
    w.close()
    app.processEvents()


def test_workspaces_and_properties_fit(desktop):
    app = QApplication.instance()
    w = desktop
    found = []
    for name in w.workspaces.names():
        w.switch_workspace(name)
        app.processEvents()
        found += [f'{name}: {p}' for p in problems(w)]
    w.switch_workspace(w.workspaces.names()[0])
    app.processEvents()
    for key, button in w.properties.buttons.items():
        if button.isHidden():
            continue
        w.properties.show_tab(key)
        app.processEvents()
        found += [f'properties {key}: {p}' for p in problems(w.properties)]
    assert found == []
