import threading
import pytest
from studio.model import example
from studio.session import DocumentSession


def test_sweep_resume_reuses_matching_completed_jobs_and_keeps_failed_coordinates(tmp_path, monkeypatch):
    from studio.services import sweeps

    p = example()
    ref = {"surface_uid": p.surfaces[0].uid, "property": "radius"}
    snapshot = DocumentSession(p).snapshot()
    calls = []

    def execute(q, kind, settings, cancel):
        calls.append(q.surfaces[0].radius)
        if q.surfaces[0].radius == 60:
            raise ValueError("Physical condition blocked")
        return {"qualified": True, "backend": "CPU", "efl_mm": q.surfaces[0].radius}

    monkeypatch.setattr("studio.analysis_runs.execute", execute)
    spec = {
        "axes": [{"reference": ref, "values": [50.0, 60.0]}],
        "kind": "system",
        "settings": {"backend": "cpu"},
    }
    first = sweeps.run(snapshot, spec, tmp_path / "runs", checkpoint=tmp_path / "checkpoint.json")
    second = sweeps.run(
        snapshot, spec, tmp_path / "runs", checkpoint=tmp_path / "checkpoint.json", resume=True
    )
    assert calls == [50.0, 60.0, 60.0] and len(second["rows"]) == 2
    assert first["rows"][1]["coordinates"] == [60.0] and not first["rows"][1]["success"]
    changed = {**spec, "axes": [{"reference": ref, "values": [55.0, 60.0]}]}
    with pytest.raises(ValueError, match="match"):
        sweeps.run(snapshot, changed, tmp_path / "runs", checkpoint=tmp_path / "checkpoint.json", resume=True)


def test_storage_retention_moves_only_selected_runs_and_can_restore(tmp_path):
    from studio.services.retention import archive, restore, inventory

    folder = tmp_path / "analysis-runs" / "run-one"
    folder.mkdir(parents=True)
    (folder / "run.json").write_text("{}")
    other = tmp_path / "analysis-runs" / "run-two"
    other.mkdir()
    (other / "run.json").write_text("{}")
    records = inventory(tmp_path / "analysis-runs")
    assert len(records) == 2
    receipt = archive(tmp_path / "analysis-runs", ["run-one"])
    assert not folder.exists() and other.exists()
    restore(tmp_path / "analysis-runs", receipt)
    assert folder.exists() and (folder / "run.json").read_text() == "{}"
    with pytest.raises(ValueError):
        archive(tmp_path / "analysis-runs", ["../outside"])


def test_render_queue_cancellation_and_quality_checks_preserve_previous_export(tmp_path):
    from studio.services.export_queue import render_export

    snapshot = DocumentSession(example()).snapshot()
    target = tmp_path / "image.exr"
    target.write_bytes(b"previous")
    with pytest.raises(ValueError, match="quality"):
        render_export(snapshot, target, {"mode": "fast", "require_qualified": True}, threading.Event())
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        render_export(snapshot, target, {"mode": "reference", "samples": 2}, cancel)
    assert target.read_bytes() == b"previous"


def test_render_queue_migrates_cpu_presets_without_editing_the_project(tmp_path, monkeypatch, stub_export_gpu):
    import numpy as np
    from studio.services.export_queue import render_export

    snapshot = DocumentSession(example()).snapshot()
    used = []

    def render(self, snapshot, width, height, sample, cancel, **kwargs):
        used.append(snapshot.project().analysis["backend"])
        return (np.ones((height, width, 3)), {"backend": "CUDA", "numerical": 0, "complete": True}), None, None

    monkeypatch.setattr("studio.services.preview.PreviewService.render", render)
    monkeypatch.setattr("studio.services.export_queue.save_render", lambda *args: None)
    render_export(
        snapshot,
        tmp_path / "image.exr",
        {"backend": "cpu", "samples": 1, "width": 16, "height": 16},
        threading.Event(),
    )
    assert used == ["cuda"] and snapshot.project().analysis.get("backend", "auto") == "auto"
