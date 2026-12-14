"""Editing regressions found by stress reviews: number entry, Mixed, Undo grouping, documents and paste."""
import os
import sys
import time
from types import SimpleNamespace

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtCore import Qt, QEvent, QPointF
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QLineEdit, QTableWidget, QTableWidgetItem, QScrollArea

from studio.app import Window, STYLE
from studio.model import example
from studio.ui.controls import numeric, configure_table, CellSpec


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def spin_host(app):
    hosts = []

    def make(low=0, high=100, suffix=' mm', decimals=15):
        root = QWidget()
        layout = QVBoxLayout(root)
        other = QLineEdit()
        field = numeric(low, high, suffix, decimals)
        layout.addWidget(other)
        layout.addWidget(field)
        root.show()
        other.setFocus()
        app.processEvents()
        hosts.append(root)
        return field, other
    yield make
    for root in hosts:
        root.close()


def enter(field, text):
    app = QApplication.instance()
    field.setFocus()
    app.processEvents()
    field.lineEdit().selectAll()
    QTest.keyClicks(field, text)
    QTest.keyClick(field, Qt.Key_Return)
    app.processEvents()


@pytest.mark.parametrize('text, expected', [('3 cm', 30.), ('1 in', 25.4), ('/=2', 5.), ('*=2', 20.), ('2*25.4', 50.8)])
def test_typed_expressions_and_units(spin_host, text, expected):
    field, _ = spin_host()
    field.setValue(10.)
    enter(field, text)
    assert field.value() == pytest.approx(expected)


def test_explicit_rounded_value_is_applied(spin_host):
    field, _ = spin_host(0, 100, ' mm', 3)
    field.setValue(12.3456789)
    enter(field, '12.346')
    assert field.value() == 12.346


def test_mixed_applies_once(spin_host):
    field, _ = spin_host()
    field.setValue(12.5)
    field.set_mixed(True)
    received = []
    field.valueChanged.connect(received.append)
    enter(field, '20')
    assert received == [20.]


def test_special_text_survives_focus(spin_host, app):
    field, _ = spin_host(.1, 256, '', 3)
    field.setSpecialValueText('No stop')
    field.setValue(.1)
    field.setFocus()
    app.processEvents()
    assert field.lineEdit().text() == 'No stop'


def test_numeric_zero_opens_in_a_table_editor(app):
    table = QTableWidget(1, 1)
    item = QTableWidgetItem()
    item.setData(Qt.EditRole, 0.)
    table.setItem(0, 0, item)
    configure_table(table, {0: CellSpec('number')})
    table.show()
    table.edit(table.model().index(0, 0))
    app.processEvents()
    assert table.findChild(QLineEdit).text() in ('0', '0.0')
    table.close()


def test_large_ranges_state_their_bounds(spin_host):
    field, _ = spin_host(-1e12, 1e12)
    enter(field, '1e13')
    assert field.property('error') is True
    message = field.range_message()
    assert '1e+12' in message


@pytest.fixture
def w(tmp_path, app):
    if app.styleSheet() != STYLE:
        app.setStyleSheet(STYLE)
    if '--smoke' not in sys.argv:
        sys.argv.append('--smoke')
    window = Window()
    window.auto_timer.stop()
    window.render_timer.stop()
    window.autosave = tmp_path / 'recovery'
    window.resize(1920, 1080)
    window.show()
    app.processEvents()
    yield window
    for session in window.documents.sessions:
        session.dirty = False
    window.close()
    app.processEvents()


def enter_property(w, spin, text, tab=None):
    if tab:
        w.reveal_properties(tab)
    parent = spin.parentWidget()
    while parent is not None:
        if isinstance(parent, QScrollArea):
            parent.ensureWidgetVisible(spin)
        parent = parent.parentWidget()
    enter(spin, text)


@pytest.mark.parametrize('action', ['escape', 'invalid'])
def test_mixed_cancel_changes_nothing(w, app, action):
    p = w.p.clone()
    p.surfaces[0].aperture, p.surfaces[1].aperture = 12.5, 10.
    w.commit(p)
    w.properties.show_tab('element')
    tab = w.element_tab
    tab.sync()
    before = [s.aperture for s in w.p.surfaces[:2]]
    field = tab.diameter
    field.setFocus()
    app.processEvents()
    field.lineEdit().selectAll()
    QTest.keyClicks(field, '30' if action == 'escape' else '0')
    if action == 'escape':
        QTest.keyClick(field, Qt.Key_Escape)
    tab.thickness.setFocus()
    app.processEvents()
    assert [s.aperture for s in w.p.surfaces[:2]] == before


def test_provenance_stays_in_its_document(w, app):
    p = example('Achromatic doublet')
    p.provenance['designer'] = 'B'
    second = w.documents.add(p)
    w.documents.activate(0)
    w.reveal_properties('lens')
    edit = w.design_details.widgets['designer']
    edit.setFocus()
    app.processEvents()
    QTest.keyClicks(edit, 'A')
    w.documents.activate(1)
    app.processEvents()
    assert w.session is second
    w.lens_view.setFocus()
    app.processEvents()
    assert second.project.provenance['designer'] == 'B'
    assert w.documents.sessions[0].project.provenance['designer'].endswith('A')


def test_two_enter_commits_are_two_undo_steps(w, monkeypatch):
    import studio.session
    clock = [1000.]
    monkeypatch.setattr(studio.session, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
    enter_property(w, w.radius, '61', 'surface')
    clock[0] += .1
    enter_property(w, w.radius, '62', 'surface')
    w.undo()
    assert w.p.surfaces[0].radius == 61.


def test_fnumber_keeps_entered_precision(w):
    p = w.p.clone()
    p.stop_uid = p.surfaces[0].uid
    w.replace_document(p, dirty=False)
    w.lens_strip.sync()
    initial = w.lens_strip.f_number.value()
    target = initial + .0001
    old = w.p.surfaces[0].aperture
    enter(w.lens_strip.f_number, repr(target))
    assert w.p.surfaces[0].aperture == pytest.approx(old * (initial / target), rel=1e-9)
    assert w.p.surfaces[0].aperture != old


def test_documents_keep_multi_selection(w, app):
    w.documents.add(example('Achromatic doublet'))
    w.documents.activate(0)
    w.lens_view.choose(0)
    w.lens_view.choose(1, extend=True)
    app.processEvents()
    assert w.lens_view.selection == [0, 1]
    w.documents.activate(1)
    app.processEvents()
    w.documents.activate(0)
    app.processEvents()
    assert w.lens_view.selection == [0, 1]


def test_plain_arithmetic_in_a_property(w):
    enter_property(w, w.radius, '2*25.4', 'surface')
    assert w.p.surfaces[0].radius == pytest.approx(50.8)


def test_cancelled_display_scrub_has_no_history(w, app):
    w.lens_view.setFocus()
    app.processEvents()
    spin = w.image_exposure
    line = spin.lineEdit()
    start = QPointF(line.rect().center())
    before, depth = w.p.to_dict(), len(w.undo_stack)
    for kind, point in ((QEvent.MouseButtonPress, start), (QEvent.MouseMove, start + QPointF(16, 0))):
        event = QMouseEvent(kind, point, QPointF(line.mapToGlobal(point.toPoint())),
                            Qt.LeftButton if kind == QEvent.MouseButtonPress else Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(line, event)
    QTest.keyClick(line, Qt.Key_Escape)
    app.processEvents()
    assert w.p.to_dict() == before
    assert len(w.undo_stack) == depth


def test_ragged_paste_is_rejected(w):
    w.reveal_editor('table')
    before = w.p.to_dict()
    history = len(w.undo_stack)
    assert not w.table.paste_text('55\t7\n-61', 0, 1)
    assert w.p.to_dict() == before and len(w.undo_stack) == history


def test_mixed_scrub_offsets_each_surface(w, app):
    p = w.p.clone()
    p.surfaces[0].aperture, p.surfaces[1].aperture = 12.5, 10.
    w.commit(p)
    w.properties.show_tab('element')
    tab = w.element_tab
    tab.sync()
    assert tab.diameter.mixed
    line = tab.diameter.lineEdit()
    start = QPointF(line.rect().center())
    steps = ((QEvent.MouseButtonPress, start), (QEvent.MouseMove, start + QPointF(8, 0)), (QEvent.MouseMove, start + QPointF(24, 0)),
             (QEvent.MouseButtonRelease, start + QPointF(24, 0)))
    for kind, point in steps:
        button = Qt.LeftButton if kind != QEvent.MouseMove else Qt.NoButton
        buttons = Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton
        QApplication.sendEvent(line, QMouseEvent(kind, point, QPointF(line.mapToGlobal(point.toPoint())), button, buttons, Qt.NoModifier))
        app.processEvents()
    front, back = w.p.surfaces[0].aperture, w.p.surfaces[1].aperture
    assert front != 12.5
    assert front - 12.5 == pytest.approx(back - 10., abs=1e-12)
