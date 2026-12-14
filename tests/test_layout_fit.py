"""Pages fit their areas: fields narrow, control rows wrap and wrapped text keeps its own height."""
import os
import sys
import time

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from studio.app import Window
from studio.ui.theme import apply_theme


def settle(seconds):
    app = QApplication.instance()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(.02)


@pytest.fixture
def w(tmp_path):
    app = QApplication.instance() or QApplication([])
    # Real font metrics: the offscreen platform measures text with placeholder boxes otherwise.
    if not app.property('lens_test_theme'):
        # Once per process: restyling every live widget is slow.
        apply_theme(app)
        app.setProperty('lens_test_theme', True)
    if '--smoke' not in sys.argv:
        sys.argv.append('--smoke')
    window = Window()
    window.auto_timer.stop()
    window.render_timer.stop()
    window.autosave = tmp_path / 'recovery'
    window.resize(1500, 960)
    window.show()
    settle(.5)
    yield window
    for session in window.documents.sessions:
        session.dirty = False
    window.close()
    settle(.3)


def sideways(root):
    return [area for area in root.findChildren(QScrollArea)
            if area.isVisible() and area.widget() is not None and area.horizontalScrollBar().isVisible()]


def test_look_workspace_fits_at_1500(w):
    w.switch_workspace('Look')
    settle(1)
    assert sideways(w) == []


def test_wrapped_descriptions_keep_their_height(w):
    w.reveal_properties('element')
    settle(.3)
    page = w.properties.pages['element']
    for label in page.findChildren(QLabel):
        if label.isVisible() and label.wordWrap() and label.text():
            needed = label.heightForWidth(label.contentsRect().width())
            assert label.height() <= needed + 2 * label.fontMetrics().height(), label.text()


def test_flow_rows_wrap_in_a_narrow_page():
    app = QApplication.instance() or QApplication([])
    if not app.property('lens_test_theme'):
        # Once per process: restyling every live widget is slow.
        apply_theme(app)
        app.setProperty('lens_test_theme', True)
    from studio.ui.kit import flow_row, allow_narrow
    root = QWidget()
    layout = QVBoxLayout(root)
    combo = QComboBox()
    combo.addItem('A long choice that would widen the page')
    buttons = [QPushButton(f'Button {n}') for n in range(4)]
    layout.addWidget(flow_row(combo, *buttons))
    allow_narrow(root)
    root.resize(220, 300)
    root.show()
    app.processEvents()
    assert all(b.geometry().right() <= root.width() for b in buttons)
    assert len({b.y() for b in buttons}) > 1
    assert combo.width() <= root.width()
    root.close()
