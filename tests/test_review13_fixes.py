"""Regressions for retained dependencies, export sampling and interrupted edits."""
import json
import os
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from studio.model import example
from studio.session import DocumentSession


def test_saved_document_keeps_imported_assets_after_age_and_count_retention(tmp_path, monkeypatch):
    from studio.project_bundle import import_bundle, save_bundle
    from studio.retention import prune
    from studio.services.persistence import save_document

    profile = tmp_path / "profile"
    monkeypatch.setattr("studio.runtime.user_directory", lambda: profile)
    reference = tmp_path / "reference.json"
    reference.write_text('{"retained": true}', encoding="utf8")
    project = example()
    project.jitter["reference_model"] = str(reference)
    bundle = tmp_path / "source.lenspack"
    save_bundle(project, bundle)
    imported = import_bundle(bundle)
    target = tmp_path / "saved.lens"
    save_document(DocumentSession(imported).snapshot(), target)
    asset = Path(json.loads(target.read_text())["jitter"]["reference_model"])
    now = time.time()
    imported_folder = next((profile / "imports").iterdir())
    os.utime(imported_folder, (now - 10 * 86400, now - 10 * 86400))
    for index in range(25):
        (profile / "imports" / f"newer-{index}").mkdir()

    prune(profile, now)

    assert target.is_file()
    assert json.loads(asset.read_text()) == {"retained": True}


@pytest.mark.gpu
@pytest.mark.parametrize("samples, desktop_budget", [(4, 6), (8, 128), (9, 6)])
def test_queued_cuda_export_uses_frame_quality_independently_of_legacy_samples(
    tmp_path, monkeypatch, samples, desktop_budget
):
    from studio.render import GPU
    from studio.services.export_queue import render_export

    project = example()
    project.preview["render_samples"] = desktop_budget
    project.preview["adaptive_sampling"] = False
    snapshot = DocumentSession(project).snapshot()
    captured = []
    monkeypatch.setattr("studio.services.export_queue.save_render", lambda path, image, *args: captured.append(image.copy()))
    try:
        gpu = GPU()
    except (RuntimeError, OSError) as error:
        pytest.skip(str(error))
    try:
        from studio import frame
        expected, _ = frame.render_frame(frame.prepare(project, 16, 16, 'regular'), gpu)
    finally:
        gpu.close()
    progress = []

    result = render_export(
        snapshot, tmp_path / "queued.exr",
        {"backend": "cuda", "samples": samples, "width": 16, "height": 16},
        threading.Event(), lambda done, total: progress.append((done, total)),
    )

    assert result["metadata"]["diagnostics"]["ignored_legacy_settings"] == ["samples"]
    assert result["metadata"]["diagnostics"]["backend"] == "CUDA / OptiX"
    assert progress == [(1, 1)]
    np.testing.assert_allclose(captured[0], expected, rtol=2e-6, atol=2e-8)
    assert snapshot.project().preview["render_samples"] == desktop_budget


@pytest.mark.gpu
def test_queued_export_never_publishes_a_failed_gpu_readback(tmp_path, monkeypatch):
    from studio.render import GPU, DeviceError
    from studio.services.export_queue import render_export

    render = GPU.complete_frame

    def fail_late(self, *args, **kwargs):
        render(self, *args, **kwargs)
        raise DeviceError("Injected readback failure")

    monkeypatch.setattr(GPU, "complete_frame", fail_late)
    monkeypatch.setattr("studio.render.cpu_preview", lambda *a, **k: pytest.fail("CPU retry"))
    target = tmp_path / "fallback.exr"
    with pytest.raises(DeviceError, match="Injected readback failure"):
        render_export(DocumentSession(example()).snapshot(), target,
                      {"backend": "cuda", "samples": 9, "width": 16, "height": 16}, threading.Event())
    assert not target.exists()


@pytest.mark.gpu
def test_cancelled_queue_after_cuda_batch_preserves_previous_export(tmp_path):
    from studio.render import GPU
    from studio.services.export_queue import render_export

    try:
        gpu = GPU()
    except (RuntimeError, OSError) as error:
        pytest.skip(str(error))
    gpu.close()
    target = tmp_path / "previous.exr"
    target.write_bytes(b"previous image")
    sidecar = Path(str(target) + ".json")
    sidecar.write_text("previous metadata")
    cancel = threading.Event()
    with pytest.raises(InterruptedError):
        render_export(
            DocumentSession(example()).snapshot(), target,
            {"backend": "cuda", "samples": 9, "width": 16, "height": 16}, cancel,
            lambda done, total: cancel.set(),
        )
    assert target.read_bytes() == b"previous image"
    assert sidecar.read_text() == "previous metadata"


@pytest.mark.gpu
def test_analysis_backend_reports_actual_cpu_and_mixed_transport(monkeypatch):
    from studio.optics import PreparedOptics
    from studio.render import GPU

    monkeypatch.setenv("LENSSTUDIO_BACKEND", "auto")
    try:
        gpu = GPU()
    except (RuntimeError, OSError) as error:
        pytest.skip(str(error))
    prepared = PreparedOptics(example(), gpu=gpu)
    try:
        origins = np.array([[0., 0., -30.]])
        directions = np.array([[0., 0., 1.]])
        prepared.trace(origins, directions)
        assert prepared.backend == "CPU"
        prepared.trace(np.tile(origins, (8192, 1)), np.tile(directions, (8192, 1)))
        assert prepared.backend == "Mixed CPU/CUDA"
    finally:
        prepared.close()
        gpu.close()


@pytest.mark.gpu
def test_wave_backend_separates_cpu_rays_from_cuda_quadrature_and_old_failures(monkeypatch):
    from studio.optics import wave_analysis
    from studio.render import GPU

    monkeypatch.setenv("LENSSTUDIO_BACKEND", "auto")
    try:
        gpu = GPU()
    except (RuntimeError, OSError) as error:
        pytest.skip(str(error))
    monkeypatch.setattr("studio.optics.analysis_gpu", lambda: gpu)
    gpu.last_wave_fallback = "An unrelated earlier operation failed"
    project = example()
    for surface in project.surfaces:
        surface.aperture = 2.
    try:
        result = wave_analysis(project, n=9, pixels=17)
        assert result["ray_transport_backend"] == "CPU"
        assert result["wave_backend"] == "CUDA"
        assert result["backend"] == "Mixed CPU/CUDA"
        assert result["fallback_reason"] is None
    finally:
        gpu.close()


def test_weighted_spectrum_flare_marker_is_on_sensor_and_does_not_use_shared_gpu(monkeypatch):
    from studio.flare_preview import source_projection

    def unexpected():
        pytest.fail("A CPU source diagnostic tried to acquire the shared GPU")

    monkeypatch.setattr("studio.optics.analysis_gpu", unexpected)
    project = example("Double Gauss study")
    project.analysis["backend"] = "cuda"
    project.analysis["wavelength_weights"] = [.2, .5, .3]
    project.preview.update(light_x=0., light_y=0.)
    before = project.to_dict()

    marker = source_projection(project)

    assert marker["status"] == "on_sensor"
    assert marker["valid_rays"] > 0
    np.testing.assert_allclose(marker["sensor_xy_mm"], [0., 0.], atol=1e-9)
    assert project.to_dict() == before


def test_invalid_flare_marker_configuration_is_not_reported_as_blocked():
    from studio.flare_preview import source_projection

    project = example()
    project.analysis["wavelength_weights"] = [1., 2.]

    marker = source_projection(project)

    assert marker["status"] == "unavailable"
    assert "spectral weights" in marker["reason"].lower()


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("event_type", ["FocusOut", "UngrabMouse", "WindowDeactivate", "Hide"])
def test_interrupted_numeric_scrub_restores_value_and_releases_input(qapp, monkeypatch, event_type):
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QCursor, QMouseEvent
    from PySide6.QtWidgets import QApplication
    from studio.ui.controls import PrecisionSpin

    field = PrecisionSpin()
    field.display_only = True
    field.setRange(-1000, 1000)
    field.setValue(10.)
    field.setSingleStep(1.)
    edit = field.lineEdit()
    cancelled = []
    field.scrubCancelled.connect(lambda: cancelled.append(field.value()))
    try:
        QApplication.sendEvent(edit, QMouseEvent(
            QEvent.MouseButtonPress, QPointF(10, 10), QPointF(10, 10),
            Qt.LeftButton, Qt.LeftButton, Qt.NoModifier,
        ))
        QApplication.sendEvent(edit, QMouseEvent(
            QEvent.MouseMove, QPointF(40, 10), QPointF(40, 10),
            Qt.NoButton, Qt.LeftButton, Qt.NoModifier,
        ))
        assert field.value() != 10.
        QApplication.setOverrideCursor(QCursor(Qt.BlankCursor))
        field._scrub["cursor"] = True
        monkeypatch.setattr(QApplication, "mouseButtons", lambda: Qt.LeftButton)

        QApplication.sendEvent(edit, QEvent(getattr(QEvent, event_type)))

        assert field.value() == 10.
        assert cancelled == [10.]
        assert field._scrub is None
        assert QApplication.overrideCursor() is None
        assert field.keyboardGrabber() is None
    finally:
        if field._scrub:
            field.cancel_scrub()
        field.close()


@pytest.mark.parametrize("text, suffix, expected", [
    ("1 m", " mm", 1000.),
    ("500 nm", " mm", .0005),
    ("1 rad", " deg", 57.29577951308232),
    ("1 in", " mm", 25.4),
    ("=2*5 mm", " mm", 10.),
    ("+=1 cm mm", " mm", 17.),
])
def test_numeric_unit_entry_converts_all_supported_units(qapp, text, suffix, expected):
    from PySide6.QtGui import QValidator
    from studio.ui.controls import numeric

    field = numeric(-10000, 10000, suffix)
    field.setValue(7.)
    try:
        assert field.validate(text, len(text))[0] == QValidator.Acceptable
        field.lineEdit().setText(text)
        field.interpretText()
        assert field.value() == pytest.approx(expected)
    finally:
        field.close()
