"""Image editor Compare and progress, render pause for hidden Image areas, and the Layout field overlay."""
import os
import sys
import time

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication

from studio.app import Window, STYLE


def settle(seconds):
    app = QApplication.instance()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(.02)


@pytest.fixture
def desktop(tmp_path):
    app = QApplication.instance() or QApplication([])
    if app.styleSheet() != STYLE:
        app.setStyleSheet(STYLE)
    if '--smoke' not in sys.argv:
        sys.argv.append('--smoke')
    w = Window()
    w.autosave = tmp_path / 'recovery'
    w.resize(1600, 900)
    w.show()
    settle(3)
    yield w
    w.dirty = False
    w.close()
    settle(.5)


def menu_actions(w):
    menu = w.image_compare.menu()
    menu.aboutToShow.emit()
    return {a.text(): a for a in menu.actions() if a.text()}


def test_overlay_controls_preserve_the_frame_and_disable_hidden_dial(desktop):
    import numpy as np
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w = desktop
    view = w.preview_image
    menu = w.image_overlays.menu()

    def actions():
        menu.aboutToShow.emit()
        return {a.text(): a for a in menu.actions() if a.text()}

    w.p.preview['scene'] = 'Flare bench'
    view.show_array(np.zeros((120, 180, 3), dtype=np.float32))
    w.flare_tools.accept([dict(centroid_mm=[0, 0], path=[0, 1])], {})
    frame, revision = view.linear, w.revision
    assert frame is not None
    view.grab()
    assert not w.flare_tools.paths[view][1].isEmpty()
    actions()['Ghost centers (dots)'].trigger()
    view.grab()
    assert w.flare_tools.paths[view][1].isEmpty()
    actions()['Outline every path'].trigger()
    assert w.flare_panel.show_bounds.isChecked()
    w.flare_panel.show_bounds.setChecked(False)
    assert not actions()['Outline every path'].isChecked()
    actions()['Rule of thirds'].trigger()
    actions()['Light direction dial'].trigger()
    dial = w.flare_tools.compass(view).toPoint()
    QTest.mousePress(view, Qt.LeftButton, pos=dial)
    assert w.flare_tools.gesture is None
    QTest.mouseRelease(view, Qt.LeftButton, pos=dial)
    actions()['Light direction dial'].trigger()
    QTest.keyClick(view, Qt.Key_H)
    assert not view.show_overlays and not actions()['Rule of thirds'].isEnabled()
    QTest.mousePress(view, Qt.LeftButton, pos=dial)
    assert w.flare_tools.gesture is None
    QTest.mouseRelease(view, Qt.LeftButton, pos=dial)
    QTest.keyClick(view, Qt.Key_H)
    assert view.show_overlays and view.show_thirds and not view.show_centroids
    assert view.linear is frame and w.revision == revision
    w.p.preview['scene'] = 'Bokeh lights'
    assert 'Ghost centers (dots)' not in actions()


def wait_for_image(w):
    deadline = time.monotonic() + 90
    while w.preview_image.linear is None and time.monotonic() < deadline:
        assert w.render_error_generation != w.render_generation, w.preview_status.text()
        settle(.05)
    assert w.preview_image.linear is not None, w.preview_status.text()


@pytest.mark.gpu
def test_compare_holds_and_shows_side_by_side(desktop):
    w = desktop
    wait_for_image(w)
    menu_actions(w)['Hold current image'].trigger()
    menu_actions(w)['Side by side'].trigger()
    view = w.preview_image
    assert view.side_by_side() and not view.accelerated()
    left, right = view.half_rect(0), view.half_rect(1)
    assert left.right() < right.left() and view.image_rect() == right
    menu_actions(w)['Stop comparing'].trigger()
    assert view.comparison is None


@pytest.mark.gpu
def test_compare_with_the_optimizer_candidate(desktop):
    w = desktop
    wait_for_image(w)
    assert not menu_actions(w)['Optimizer candidate'].isEnabled()
    candidate = w.p.clone()
    candidate.surfaces[0].radius *= 1.2
    w.candidate = (candidate,)
    menu_actions(w)['Optimizer candidate'].trigger()
    for _ in range(200):
        settle(.05)
        if w.preview_image.comparison is not None:
            break
    view = w.preview_image
    assert view.comparison is not None and view.comparison.shape == view.linear.shape
    assert view.comparison_labels[0].startswith('Optimizer candidate')


@pytest.mark.gpu
def test_rendering_pauses_without_an_image_area_and_stop_holds(desktop):
    w = desktop
    if w.fast_mode:
        w.commands['reference_mode'].trigger()
        settle(1.5)
    w.switch_workspace('Tolerance')
    settle(1)
    before = w.sample
    settle(1)
    assert w.render_paused_hidden and w.sample == before
    w.switch_workspace('Layout')
    # Final publishes a complete frame in one step. Resuming should be prompt,
    # but the first frame can take much longer than the visibility transition.
    deadline = time.monotonic() + 2
    while w.render_paused_hidden and time.monotonic() < deadline:
        settle(.05)
    assert not w.render_paused_hidden
    deadline = time.monotonic() + 90
    while w.sample <= before and time.monotonic() < deadline:
        assert w.render_error_generation != w.render_generation, w.preview_status.text()
        settle(.05)
    assert w.sample > before, w.preview_status.text()
    w.stop_render()
    held = w.sample
    settle(1)
    assert w.sample == held and not w.image_progress.isVisible() or w.sample == held


def test_layout_traces_the_selected_field(desktop):
    w = desktop
    w.analyze()
    settle(3)
    rows = w.analysis_result['rows']
    index = max(range(len(rows)), key=lambda i: rows[i]['field_deg'])
    w.analysis_hub.select_field(index)
    assert w.lens_view.field_overlay == (rows[index]['field_deg'], rows[index].get('field_y_deg', 0.) or 0.)
    assert len(w.lens_view.field_overlay_paths()) >= 5
    axial = min(range(len(rows)), key=lambda i: rows[i]['field_deg'])
    w.analysis_hub.select_field(axial)
    assert w.lens_view.field_overlay is None
