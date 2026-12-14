"""Interface finish: number fields, readouts, breadcrumb, label columns, elided text and window pins."""
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QAbstractSpinBox, QLabel, QFormLayout

from studio.app import Window, STYLE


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
    w.resize(1920, 1080)
    w.show()
    app.processEvents()
    yield w
    w.dirty = False
    w.close()
    app.processEvents()


def test_number_fields_have_no_spin_arrows(desktop):
    from studio.ui.controls import numeric, integer
    for field in (numeric(0, 10, ' mm'), integer(0, 10)):
        assert field.buttonSymbols() == QAbstractSpinBox.NoButtons


def test_lens_strip_values_have_captions(desktop):
    strip = desktop.lens_strip
    captions = {label.text() for label in strip.findChildren(QLabel) if label.objectName() == 'readout_caption'}
    assert {'Focal length', 'f-number', 'Focus', 'Format', 'Squeeze'} <= captions
    for chip in strip.chips.values():
        assert chip.objectName() == 'metric'
        assert chip.caption.text() == chip.title
        assert chip.text().startswith(chip.title)


def test_lens_strip_keeps_document_name_when_narrow(desktop):
    app = QApplication.instance()
    desktop.resize(900, 700)
    app.processEvents()
    strip = desktop.lens_strip
    strip.fit()
    assert strip.document.width() >= min(strip.document.sizeHint().width(), 160) - 1
    # Squeeze gives way only when it reads 1x, which carries no information.
    assert strip.squeeze.isVisible() or strip.squeeze.text() == '1×'


def test_properties_breadcrumb_names_lens_and_selection(desktop):
    props = desktop.properties
    props.show_tab('element')
    text = props.title.text()
    assert text.startswith(desktop.p.name + '  ›  ')
    assert text.count('›') == 1
    props.show_tab('render')
    assert props.title.text() == desktop.p.name + '  ›  Render'


def test_property_labels_share_one_column_per_page(desktop):
    page = desktop.properties.pages['element']
    widths = set()
    for form in page.findChildren(QFormLayout):
        for row in range(form.rowCount()):
            item = form.itemAt(row, QFormLayout.LabelRole)
            widget = item.widget() if item is not None else None
            if isinstance(widget, QLabel) and widget.text():
                widths.add(widget.minimumWidth())
    assert len(widths) == 1


def test_resolution_link_elides_but_keeps_full_text(desktop):
    link = desktop.resolution_summary
    full = link.text()
    assert full.startswith('Output ')
    link.resize(60, link.height())
    link.fit()
    assert link.text() == full
    from PySide6.QtWidgets import QPushButton
    assert QPushButton.text(link) != full


def test_library_and_help_have_pins(desktop):
    library = desktop.open_global('library')
    assert library.pin.accessibleName() == 'Pin window'
    library.close()
    from studio.ui.help import show_help
    help_window = show_help(desktop, 'shortcuts')
    assert help_window.pin.accessibleName() == 'Pin window'
    help_window.close()


def test_global_window_focus_starts_in_content(desktop):
    window = desktop.open_global('preferences')
    QApplication.instance().processEvents()
    assert window.focusWidget() is not window.pin
    window.close()


def test_status_progress_hides_when_ready(desktop):
    from studio.ui.activity import Activity
    activity = desktop.findChild(Activity)
    activity.update_state()
    assert activity.progress.isHidden() == (activity.status.text() == 'Ready')


def test_shape_palette_items_fill_their_cells(desktop):
    from studio.ui.editor_tools import ShapePalette
    palette = desktop.findChild(ShapePalette)
    for row in range(palette.count()):
        assert palette.item(row).sizeHint() == palette.gridSize()


def test_property_panels_are_sections(desktop):
    from studio.ui.kit import Section
    from PySide6.QtWidgets import QGroupBox
    assert isinstance(desktop.pose_group, Section)
    assert isinstance(desktop.coefficient_group, Section)
    for page in desktop.properties.pages.values():
        assert page.findChildren(QGroupBox) == []


def test_link_rows_keep_their_height_in_a_short_area(desktop):
    from PySide6.QtWidgets import QPushButton
    app = QApplication.instance()
    desktop.resize(1366, 768)
    desktop.switch_workspace('Optimize')
    desktop.properties.show_tab('optimize')
    app.processEvents()
    links = [b for b in desktop.properties.pages['optimize'].findChildren(QPushButton) if b.objectName() == 'link' and b.isVisible()]
    assert links
    for link in links:
        assert link.height() >= link.sizeHint().height()


def test_embedded_tools_fit_their_host(desktop):
    app = QApplication.instance()
    desktop.resize(1366, 768)
    desktop.switch_workspace('Optimize')
    app.processEvents()
    page = desktop.optimize_window
    assert page.minimumWidth() == 0
    uid = desktop.workspaces.find_area('optimizer')
    area = desktop.workspaces.all_areas()[uid]
    assert page.width() <= area.width()
    history = desktop.open_global('history')
    history.show_page('sweeps')
    app.processEvents()
    frame = history.pages['sweeps']['frame']
    assert frame.widget().width() <= frame.viewport().width()
    history.close()


def test_window_pages_scroll_instead_of_compressing(desktop):
    from PySide6.QtWidgets import QScrollArea
    app = QApplication.instance()
    window = desktop.open_global('preferences')
    window.show_page('editing')
    window.resize(520, 380)
    app.processEvents()
    frame = window.pages['editing']['frame']
    assert isinstance(frame, QScrollArea)
    holder = frame.widget()
    assert holder.height() >= holder.minimumSizeHint().height()
    window.close()


def test_embedded_number_fields_keep_their_values_visible(desktop):
    from PySide6.QtWidgets import QAbstractSpinBox
    app = QApplication.instance()
    desktop.switch_workspace('Optimize')
    app.processEvents()
    page = desktop.optimize_window
    page.tabs.setCurrentIndex(page.tabs.count() - 1)
    app.processEvents()
    for spin in page.findChildren(QAbstractSpinBox):
        if spin.isVisible():
            assert spin.lineEdit().width() <= spin.width()


def test_replacing_the_document_retires_the_open_optimizer(desktop):
    from studio.model import example
    app = QApplication.instance()
    desktop.switch_workspace('Optimize')
    app.processEvents()
    old = desktop.optimize_window
    desktop.replace_document(example())
    for _ in range(40):
        app.processEvents()
    desktop.switch_workspace('Optimize')
    app.processEvents()
    assert desktop.optimize_window is not old


def test_deleting_the_window_during_a_focus_estimate_does_not_hang(tmp_path):
    """Deleting the layout's focus pool while its worker runs must not wait with the interpreter locked."""
    import subprocess
    script = tmp_path / 'focus_delete.py'
    script.write_text('''
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.argv = [sys.argv[0], "--smoke"]
import studio.focus_visual as focus_visual
def slow(project, preview=False):
    time.sleep(1.0)
    return {"valid": False}
focus_visual.focus_visual = slow
from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication
from studio.app import Window
app = QApplication(sys.argv)
w = Window()
w.show()
app.processEvents()
view = w.lens_view
view.focus_running = False
view.request_focus(getattr(view, "focus_key", None), w.p)
time.sleep(.1)
w.dirty = False
w.deleteLater()
app.sendPostedEvents(None, QEvent.DeferredDelete)
print("DELETED", flush=True)
''', encoding='utf8')
    env = {**os.environ, 'QT_QPA_PLATFORM': 'offscreen', 'PYTHONPATH': str(Path(__file__).resolve().parents[1])}
    result = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, timeout=120, env=env,
                            cwd=str(Path(__file__).resolve().parents[1]))
    assert 'DELETED' in result.stdout, result.stdout + result.stderr


def test_narrowing_the_window_keeps_buttons_that_still_fit(desktop):
    app = QApplication.instance()
    desktop.resize(1800, 900)
    app.processEvents()
    strip = desktop.lens_strip
    strip.fit()
    # The width at which only the key metrics have to give way.
    for chip in strip.chips.values():
        chip.hide()
    strip.metric_row.invalidate()
    strip.row.invalidate()
    base = strip.row.sizeHint().width()
    strip.fit()
    desktop.resize(base + 10, 900)
    app.processEvents()
    strip.fit()
    buttons = [*strip.secondary, strip.search_button, *strip.global_buttons.values()]
    assert [b.toolTip() for b in buttons if b.isHidden()] == []
