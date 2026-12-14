import json
import threading
import numpy as np
import pytest
from studio.contracts import TaskRequest, Completion
from studio.session import DocumentSession
from studio.model import example


def test_imaging_services_cancel_before_creating_native_work():
    from studio.services.imaging import calculate
    from studio.imaging import ray_fans

    cancel = threading.Event()
    cancel.set()
    request = TaskRequest("cancel", "ray_fans", DocumentSession(example()).snapshot())
    with pytest.raises(InterruptedError):
        calculate(request, cancel)
    with pytest.raises(InterruptedError):
        ray_fans(example(), cancel=cancel)


def test_failed_imaging_condition_preserves_diagnostics_in_saved_record(tmp_path, monkeypatch):
    from studio.services.imaging import calculate
    from studio.scientific_status import ScientificConditionError

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    evidence = {
        "field_xy_deg": [12, 0],
        "stop_surface_uid": "stop",
        "targets": [{"status": 7, "residual_mm": 0.02}],
    }

    def fail(*args, **kwargs):
        raise ScientificConditionError("Unresolved physical condition", evidence)

    monkeypatch.setattr("studio.imaging.ray_fans", fail)
    request = TaskRequest("failed", "ray_fans", DocumentSession(example()).snapshot())
    result = calculate(request, threading.Event())
    record = json.loads(__import__("pathlib").Path(result.data["failed_run"]).read_text())
    assert result.completion == Completion.FAILED and result.qualified is False
    assert record["completion"] == "failed" and record["result"]["diagnostics"] == evidence


def test_flare_inspection_reconstructs_real_world_intersections():
    from studio.services.flare_inspection import inspect
    from studio.geometry import frames
    from studio.exchange import surface_sag

    p = example()
    p.preview.update(light_x=0.0, light_y=0.0)
    result = inspect(DocumentSession(p).snapshot(calculation_only=True), (1, 0), 0.55, threading.Event())
    count = 0
    for entries in result["events"]:
        for event in entries:
            surface = p.surfaces[event["surface"] - 1]
            rotation, origin = frames(p)[event["surface"] - 1]
            local = (np.asarray(event["point_mm"]) - origin) @ rotation
            assert local[2] == pytest.approx(float(surface_sag(surface, *local[:2])), abs=1e-8)
            count += 1
    assert count > 0 and result["path"] == [2, 1]


def test_csv_import_records_exact_source_and_explicit_units(tmp_path):
    from studio.spectral_data import import_csv

    path = tmp_path / "source.csv"
    raw = b"wavelength_nm,efficiency\n500,0.7\n600,0.8\n"
    path.write_bytes(raw)
    rows, source = import_csv(
        path, ["wavelength_um", "efficiency"], unit="nm", maximum=1, cancel=threading.Event()
    )
    assert rows == [[0.5, 0.7], [0.6, 0.8]] and source["input_wavelength_unit"] == "nm"
    assert source["sha256"] == __import__("hashlib").sha256(raw).hexdigest() and path.read_bytes() == raw


def test_shared_save_destination_is_rejected_before_overwriting(tmp_path):
    from studio.services.persistence import save_document
    from studio.storage import destination_lease, DestinationBusyError

    path = tmp_path / "shared.lens"
    path.write_text("previous")
    with destination_lease(path):
        with pytest.raises(DestinationBusyError):
            save_document(DocumentSession(example()).snapshot(), path)
    assert path.read_text() == "previous"
