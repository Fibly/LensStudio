"""Number field behaviour: parsing, scrub grid, Mixed, error state, full-value tooltip and Undo grouping."""
import os
import sys
from decimal import Decimal

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt
from PySide6.QtGui import QValidator
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QLineEdit

from studio.app import Window, STYLE
from studio.ui.controls import numeric


@pytest.fixture
def host():
    app = QApplication.instance() or QApplication([])
    root = QWidget()
    layout = QVBoxLayout(root)
    other = QLineEdit()
    field = numeric(0, 100, ' mm')
    layout.addWidget(other)
    layout.addWidget(field)
    root.show()
    other.setFocus()
    app.processEvents()
    yield app, field, other
    root.close()


@pytest.mark.parametrize('text, expected', [
    ('25.4', 25.4), ('=2*25.4', 50.8), ('1 in', 25.4), ('3 cm', 30.0), ('12.5mm', 12.5),
])
def test_expressions_and_units(host, text, expected):
    _, field, _ = host
    assert field.validate(text, len(text))[0] == QValidator.Acceptable
    assert field.valueFromText(text) == pytest.approx(expected)


def test_relative_entries(host):
    _, field, _ = host
    field.setValue(10.)
    assert field.expression_value('+=5') == pytest.approx(15.)
    assert field.expression_value('/=2') == pytest.approx(5.)


@pytest.mark.parametrize('text', ['abc', '1 deg', '500'])
def test_invalid_or_out_of_range_entries_are_not_acceptable(host, text):
    _, field, _ = host
    assert field.validate(text, len(text))[0] != QValidator.Acceptable


def test_scrub_grid(host):
    _, field, _ = host
    assert field.scrub_resolution(.1, False) == Decimal('0.01')
    assert field.scrub_resolution(.1, True) == Decimal('0.001')


def test_display_keeps_full_precision(host):
    _, field, _ = host
    field.setDecimals(3)
    field.setValue(12.3456789)
    assert field.value() == 12.3456789
    assert field.lineEdit().text() == '12.346 mm'


def test_mixed_shows_mixed_and_typing_applies_the_shown_value(host):
    app, field, other = host
    field.setValue(12.5)
    received = []
    field.valueChanged.connect(received.append)
    field.set_mixed(True)
    assert field.lineEdit().text() == 'Mixed'
    field.setFocus()
    app.processEvents()
    assert field.lineEdit().text() == '12.5 mm'
    field.lineEdit().selectAll()
    QTest.keyClicks(field, '12.5')
    QTest.keyClick(field, Qt.Key_Return)
    app.processEvents()
    assert received == [12.5] and not field.mixed
    other.setFocus()
    app.processEvents()
    assert field.lineEdit().text() == '12.5 mm'


def test_out_of_range_entry_keeps_text_and_shows_the_range(host):
    app, field, _ = host
    field.setValue(12.5)
    field.setFocus()
    app.processEvents()
    field.lineEdit().selectAll()
    QTest.keyClicks(field, '500')
    QTest.keyClick(field, Qt.Key_Return)
    app.processEvents()
    assert field.property('error') is True
    assert field.lineEdit().text() == '500 mm'
    assert field.value() == 12.5
    assert field.range_message() == 'Enter a value from 0 mm to 100 mm.'
    QTest.keyClick(field, Qt.Key_Escape)
    app.processEvents()
    assert not field.property('error') and field.lineEdit().text() == '12.5 mm'


@pytest.fixture
def desktop(tmp_path):
    app = QApplication.instance() or QApplication([])
    if app.styleSheet() != STYLE:
        app.setStyleSheet(STYLE)
    if '--smoke' not in sys.argv:
        sys.argv.append('--smoke')
    w = Window()
    w.auto_timer.stop()
    w.render_timer.stop()
    w.autosave = tmp_path / 'recovery'
    w.resize(1600, 900)
    w.show()
    app.processEvents()
    yield w
    w.dirty = False
    w.close()
    app.processEvents()


def test_element_diameter_is_mixed_when_the_surfaces_differ_and_typing_sets_both(desktop):
    w = desktop
    app = QApplication.instance()
    p = w.p.clone()
    p.surfaces[0].aperture, p.surfaces[1].aperture = 12.5, 10.
    w.commit(p)
    w.properties.show_tab('element')
    app.processEvents()
    tab = w.element_tab
    tab.sync()
    assert tab.diameter.mixed and tab.diameter.lineEdit().text() == 'Mixed'
    undo_depth = len(w.undo_stack)
    tab.diameter.setFocus()
    app.processEvents()
    tab.diameter.lineEdit().selectAll()
    QTest.keyClicks(tab.diameter, '20')
    QTest.keyClick(tab.diameter, Qt.Key_Return)
    app.processEvents()
    assert w.p.surfaces[0].aperture == 10. and w.p.surfaces[1].aperture == 10.
    assert len(w.undo_stack) == undo_depth + 1
    assert not tab.diameter.mixed


def test_gallery_builds_every_section_in_each_mode(tmp_path):
    from studio.ui.kit.gallery import Gallery
    from studio.ui.kit import Badge, Banner, ProgressStrip, Section
    app = QApplication.instance() or QApplication([])
    gallery = Gallery()
    gallery.show()
    try:
        for scale, contrast in (('80%', False), ('160%', True)):
            gallery.scale.setCurrentText(scale)
            gallery.contrast.setChecked(contrast)
            gallery.apply()
            app.processEvents()
            page = gallery.scroll.widget()
            assert len(page.findChildren(Badge)) >= 4
            assert len(page.findChildren(Banner)) == 3
            assert len(page.findChildren(ProgressStrip)) == 2
            assert len(page.findChildren(Section)) >= 2
    finally:
        from studio.ui.preferences import apply_preferences
        apply_preferences(app, 100, False, 'comfortable')
        gallery.close()


def test_icons_keep_their_stroke_on_the_20_px_grid():
    from PySide6.QtCore import QSize
    app = QApplication.instance() or QApplication([])  # noqa: F841 - pixmaps need an application
    from studio.ui import icons
    assert icons.grid_for(QSize(16, 16)) == 16 and icons.grid_for(QSize(20, 20)) == 20
    assert 'stroke-width="1.5"' in icons.source('lens', 16)
    assert 'stroke-width="1.2"' in icons.source('lens', 20)
    pixmap = icons.icon('lens').pixmap(QSize(20, 20))
    assert not pixmap.toImage().isNull() and pixmap.width() == 20
