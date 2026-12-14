import os
import sys
import time
import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication, QDialog


@pytest.fixture
def desktop(tmp_path, monkeypatch):
    monkeypatch.setenv("LENSSTUDIO_BACKEND", "cpu")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    app = QApplication.instance() or QApplication([])
    if "--smoke" not in sys.argv:
        sys.argv.append("--smoke")
    from studio.app import Window

    w = Window()
    w.auto_timer.stop()
    w.render_timer.stop()
    w.show()
    app.processEvents()
    yield w
    w.dirty = False
    w.close()
    deadline = time.monotonic() + 5
    while (w.jobs.pending or w.persistence.jobs.pending) and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.002)
    app.processEvents()


def test_prescription_rectangular_paste_is_validated_as_one_exact_transaction(desktop):
    w = desktop
    from studio.ui.prescription import PrescriptionModel

    assert isinstance(w.table.model(), PrescriptionModel)
    w.table.paste_text("57.123456789012345\t7\n-61\t0", 0, 1)
    assert w.p.surfaces[0].radius == 57.123456789012345 and w.p.surfaces[0].thickness == 7.0
    assert w.p.surfaces[1].radius == -61.0
    assert len(w.undo_stack) == 1
    w.undo()
    assert w.p.surfaces[0].radius == 50.0 and w.p.surfaces[0].thickness == 5.0
    before = w.p.to_dict()
    history = len(w.undo_stack)
    assert not w.table.paste_text("55\t-1\n-60\t0", 0, 1)
    assert w.p.to_dict() == before and len(w.undo_stack) == history
    assert "Following gap" in w.table.last_error or "thickness" in w.table.last_error.lower()


def test_exposure_edit_retains_current_analysis_and_linear_image(desktop):
    w = desktop
    image = np.ones((10, 12, 3), np.float32) * 0.25
    w.analysis_result = {"qualified": True, "efl_mm": 50.0}
    w.publish_image(image, "render", getattr(w, "render_generation", 0))
    generation = w.render_generation
    w.edit_preview("exposure", 2.0)
    assert w.analysis_result["efl_mm"] == 50.0
    assert w.render_generation == generation and w.last_image is image
    assert w.image_revision == w.revision and w.save_image_button.isEnabled()
    assert np.array_equal(w.preview_image.linear, image)


def test_image_one_to_one_pixels_and_exposure_preserve_linear_data():
    app = QApplication.instance() or QApplication([])
    from studio.app import ImageView

    view = ImageView()
    view.resize(400, 260)
    values = np.zeros((8, 12, 3), np.float32)
    values[2, 4] = [0.25, 0.5, 2.0]
    view.show_array(values)
    view.set_zoom(1.0)
    rect = view.image_rect()
    sample = view.pixel_at(QPointF(rect.left() + 4.5, rect.top() + 2.5))
    assert sample["xy"] == (4, 2) and sample["linear_rgb"] == pytest.approx([0.25, 0.5, 2.0])
    view.set_exposure(2.0)
    assert np.array_equal(view.linear, values)
    assert view.pixel_at(QPointF(rect.left() + 4.5, rect.top() + 2.5))["linear_rgb"] == pytest.approx(
        [0.25, 0.5, 2.0]
    )
    histogram = view.histogram()
    assert sum(histogram["counts"][0]) == 96
    assert view.image.width() == 12 and view.image.height() == 8
    assert view.accessibleName() and view.accessibleDescription()
    view.close()
    app.processEvents()


def test_async_save_keeps_newer_edits_dirty_and_writes_captured_revision(desktop, tmp_path):
    w = desktop
    w.path = tmp_path / "study.lens"
    q = w.p.clone()
    q.name = "Captured"
    w.commit(q)
    w.save()
    q = w.p.clone()
    q.name = "Newer"
    w.commit(q)
    deadline = time.monotonic() + 5
    while w.persistence.jobs.pending and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.002)
    from studio.model import Project

    assert Project.load(w.path).name == "Captured" and w.p.name == "Newer" and w.dirty


def test_motion_numeric_factor_uses_full_precision_and_displays_physical_movement(desktop):
    from studio.model import example

    w = desktop
    w.replace_document(example("Counterrotating anamorphic study"))
    control = w.motion_numbers["front_corrector"]
    control.setValue(0.123456789012345)
    assert w.p.motion["controls"]["front_corrector"]["value"] == 0.123456789012345
    assert "deg" in w.motion_values["front_corrector"].text()
    assert len(w.undo_stack) == 1


def test_document_tabs_keep_history_results_selection_and_save_receipts_separate(desktop, tmp_path):
    from studio.model import example

    w = desktop
    first = w.session
    q = w.p.clone()
    q.surfaces[0].radius = 62.0
    w.commit(q)
    w.select_surface(1)
    w.analysis_result = {"qualified": True, "efl_mm": 62.0}
    w.path = tmp_path / "first.lens"
    w.save()
    second = w.documents.add(example("Achromatic doublet"), dirty=True)
    assert w.session is second and not w.undo_stack and w.analysis_result is None
    q = w.p.clone()
    q.name = "Second edited"
    w.commit(q)
    w.documents.activate(0)
    assert w.session is first and w.p.surfaces[0].radius == 62.0 and w.lens_view.index == 1
    assert w.analysis_result["efl_mm"] == 62.0 and len(w.undo_stack) == 1
    deadline = time.monotonic() + 5
    while w.persistence.jobs.pending and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.002)
    assert not first.dirty and second.dirty
    w.documents.activate(1)
    w.undo()
    assert w.p.name == "Achromatic doublet"


def test_document_camera_restores_cancelled_drag_and_survives_2d(desktop):
    from studio.model import example
    from PySide6.QtCore import QEvent
    from test_navigation10 import pointer
    w=desktop;w.layout_mode.setCurrentText('3D');w.lens_view.standard_view('Front')
    camera=w.lens_view.navigation_snapshot();point=QPointF(200,200)
    pointer(w.lens_view,QEvent.MouseButtonPress,point);pointer(w.lens_view,QEvent.MouseMove,point+QPointF(50,40))
    w.documents.add(example('Achromatic doublet'))
    assert w.session.view_state.get('camera_3d') is None
    w.documents.activate(0)
    assert w.lens_view.navigation_snapshot()==camera
    w.layout_mode.setCurrentText('XZ');w.documents.activate(1);w.documents.activate(0)
    assert not w.lens_view.view_3d
    w.layout_mode.setCurrentText('3D');assert w.lens_view.navigation_snapshot()==camera


def test_modeless_workbench_rejects_stale_candidate(desktop):
    from studio.ui.workbenches import StudyWorkbench

    w = desktop
    workbench = StudyWorkbench(w)
    workbench.snapshot = w.session.snapshot()
    workbench.candidate = w.p.clone()
    q = w.p.clone()
    q.sensor_distance += 2.0
    w.commit(q)
    workbench.accept_candidate()
    assert w.p.sensor_distance == q.sensor_distance and "changed" in workbench.status.text()
    workbench.jobs.close()
    workbench.close()


def test_candidate_cannot_overwrite_newer_display_edits(desktop):
    from studio.ui.workbenches import StudyWorkbench

    w = desktop
    tool = StudyWorkbench(w)
    tool.snapshot = w.session.snapshot()
    tool.candidate = w.p.clone()
    tool.candidate.surfaces[0].radius += 1
    w.edit_preview("exposure", 2.0)
    tool.accept_candidate()
    assert w.p.preview["exposure"] == 2.0 and w.p.surfaces[0].radius == 50.0
    assert "changed" in tool.status.text()
    tool.jobs.close()
    tool.close()


def test_comparison_repaints_reuse_prepared_pixels(monkeypatch):
    app = QApplication.instance() or QApplication([])
    from studio.ui.image_view import ImageView

    view = ImageView()
    view.resize(400, 260)
    view.show_array(np.ones((8, 12, 3)))
    calls = []
    convert = view._display_image
    monkeypatch.setattr(
        view, "_display_image", lambda values: (calls.append(values.shape), convert(values))[1]
    )
    view.set_comparison(np.ones((8, 12, 3)) * 0.5)
    view.show()
    app.processEvents()
    for _ in range(4):
        view.grab()
    assert len(calls) == 1
    view.set_exposure(1.0)
    assert len(calls) == 3
    view.close()


def test_dependency_graph_and_constraint_witnesses_have_real_geometry(desktop):
    from studio.ui.productivity import Dependencies
    from studio.engineering import constraint_report

    w = desktop
    q = w.p.clone()
    q.links = [
        {
            "target": {"surface_uid": q.surfaces[1].uid, "property": "radius"},
            "expression": "-r",
            "inputs": {"r": {"surface_uid": q.surfaces[0].uid, "property": "radius"}},
        }
    ]
    q.constraints = {"enabled": True, "min_edge_thickness_mm": 1.0, "max_surface_slope": 2.0}
    w.commit(q)
    tool = Dependencies(w)
    tool.show()
    QApplication.processEvents()
    assert len(tool.graph.scene().items()) >= 5
    report = constraint_report(w.p)
    tool.job_finished(w.revision, "constraints", report)
    index = next(i for i, (_, witness) in enumerate(tool.witnesses) if witness.get("sampled_min_points_mm"))
    tool.inspect_witness(index)
    points = tool.geometry_view.inspected_paths[0]
    assert len(points) == 2 and points[1][2] - points[0][2] == pytest.approx(
        tool.witnesses[index][1]["sampled_min"]
    )
    assert all(value > 0 for _, value in tool.witness_plot.curves[0][1])
    tool.jobs.close()
    tool.close()


def test_new_workbenches_open_with_production_dialog_polish(desktop, monkeypatch):
    from studio.ui.theme import apply_theme
    from studio.ui.productivity import (
        SweepBuilder,
        ExportQueue,
        StorageManager,
        GlassComparison,
        Dependencies,
    )
    from studio.ui.workbenches import StudyWorkbench
    from studio.ui.dashboard import Dashboard

    import sys

    callback_errors = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, value, trace: callback_errors.append(str(value)))
    apply_theme(QApplication.instance())
    w = desktop
    dialogs = [
        kind(w)
        for kind in (
            SweepBuilder,
            ExportQueue,
            StorageManager,
            GlassComparison,
            Dependencies,
            StudyWorkbench,
            Dashboard,
        )
    ]
    try:
        for dialog in dialogs:
            dialog.show()
            QApplication.processEvents()
            assert dialog.isVisible() and dialog.width() > 0 and dialog.height() > 0
            dialog.reject()
            QApplication.processEvents()
            assert not callback_errors and not dialog.isVisible()
            assert dialog.result() == QDialog.Rejected
    finally:
        for dialog in dialogs:
            dialog.jobs.close()
            dialog.close()


def test_productivity_workspaces_open_without_blocking_document_editing(desktop):
    from studio.ui.productivity import (
        SweepBuilder,
        ExportQueue,
        StorageManager,
        GlassComparison,
        Dependencies,
    )

    w = desktop
    dialogs = [kind(w) for kind in (SweepBuilder, ExportQueue, StorageManager, GlassComparison, Dependencies)]
    for dialog in dialogs:
        dialog.show()
        assert not dialog.isModal()
    q = w.p.clone()
    q.name = "Editable while tools are open"
    w.commit(q)
    assert w.p.name == q.name
    for dialog in dialogs:
        dialog.jobs.close()
        dialog.close()


def test_closing_document_retires_bound_tools_but_keeps_export_queue(desktop):
    import threading
    import shiboken6
    from studio.model import example
    from studio.ui.productivity import show
    from studio.ui.dashboard import show as dashboard

    w = desktop
    w.dirty = False
    show(w, "dependencies")
    show(w, "queue")
    dashboard(w)
    bound = w.dependencies_window
    board = w.dashboards[w.session.identity]
    queue = w.queue_window
    jobs = bound.jobs
    entered = threading.Event()

    def running(cancel):
        entered.set()
        cancel.wait(5)

    jobs.submit(w.revision, "document-study", running)
    assert entered.wait(2)
    old_id = w.session.identity
    w.documents.add(example(), dirty=False)
    w.documents.close_tab(0)
    QApplication.processEvents()
    assert not shiboken6.isValid(bound) or not bound.isVisible()
    assert not shiboken6.isValid(board) or not board.isVisible()
    assert queue.isVisible(), "Queued immutable exports are independent of an open document"
    assert old_id not in w.dashboards
    assert jobs.closing
    deadline = time.monotonic() + 3
    while (jobs in w.aux_jobs or w.documents.retired_tools) and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(0.002)
    assert jobs not in w.aux_jobs and not w.documents.retired_tools
