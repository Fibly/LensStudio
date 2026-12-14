import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from studio.model import example


def test_run_browser_keeps_damaged_records_visible_without_losing_healthy_runs(tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    from studio.analysis_runs import save_run
    from studio.ui.analysis_runs import RunLibrary
    import studio.runtime

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(studio.runtime, "user_directory", lambda: tmp_path)
    root = tmp_path / "analysis-runs"
    healthy = save_run(example(), "system", {}, {"backend": "CPU", "power": 2.0}, root)
    damaged = root / "damaged" / "run.json"
    damaged.parent.mkdir()
    damaged.write_text("{}", encoding="utf8")
    future = root / "future" / "run.json"
    future.parent.mkdir()
    future.write_text('{"schema":999}', encoding="utf8")
    window = RunLibrary(None)
    try:
        deadline = time.monotonic() + 5
        while window.jobs.pending and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.002)
        app.processEvents()
        assert window.table.rowCount() == 3
        contents = " ".join(
            window.table.item(i, j).text() for i in range(3) for j in range(window.table.columnCount())
        )
        assert "system" in contents.lower()
        assert "damaged" in contents.lower() and "incompatible" in contents.lower()
        assert damaged.read_text() == "{}" and json.loads(future.read_text()) == {"schema": 999}
        assert json.loads(healthy.read_text())["result"]["power"] == 2.0
    finally:
        window.jobs.close()
        window.close()


def test_overlapping_tolerance_checkpoint_owner_is_rejected_and_first_owner_finishes(tmp_path, monkeypatch):
    from studio import tolerancing

    p = example()
    p.tolerancing = {
        "variables": [{"property": "sensor_distance", "surface": -1, "lower": -0.1, "upper": 0.1}],
        "trials": 1,
        "seed": 123,
        "sample_grid": 5,
    }
    entered, release = threading.Event(), threading.Event()
    first_thread = [None]

    def performance(project, cancel=None):
        if first_thread[0] is None:
            first_thread[0] = threading.get_ident()
            entered.set()
            assert release.wait(5), "Checkpoint owner did not get released"
        return {"backend": "CPU", "score": 0.0, "pass": True, "targets": []}

    monkeypatch.setattr(tolerancing, "performance", performance)
    path = tmp_path / "checkpoint.json"
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(tolerancing.monte_carlo, p, checkpoint=path)
        assert entered.wait(5)
        try:
            with pytest.raises(OSError, match="(?i)destination.*busy"):
                tolerancing.monte_carlo(p, checkpoint=path)
        finally:
            release.set()
        assert first.result(timeout=5)["trial_count"] == 1
    state = json.loads(path.read_text())
    assert state["seed"] == 123 and state["trials"][0]["trial"] == 1
    assert not list(tmp_path.glob("*.tmp"))


def cli_batch(tmp_path, manifest):
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf8")
    env = dict(os.environ, LENSSTUDIO_BACKEND="cpu", PYTHONDONTWRITEBYTECODE="1")
    return subprocess.run(
        [sys.executable, "-m", "studio.cli", "--batch", str(path), "--output", str(tmp_path / "runs")],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )


@pytest.mark.parametrize(
    "manifest",
    [
        {},
        {"jobs": []},
        {"jobs": [{"project": "x", "kind": "unknown"}]},
        {"jobs": [{"project": "x", "kind": "spots", "conditions": {"zooms": []}}]},
    ],
)
def test_invalid_batch_manifest_exits_two_before_creating_results(tmp_path, manifest):
    completed = cli_batch(tmp_path, manifest)
    assert completed.returncode == 2, completed.stderr
    assert not (tmp_path / "runs").exists()


def test_failed_batch_job_exits_one_and_preserves_error_report(tmp_path):
    completed = cli_batch(tmp_path, {"jobs": [{"project": str(tmp_path / "missing.lens"), "kind": "spots"}]})
    assert completed.returncode == 1, completed.stderr
    rows = json.loads((tmp_path / "runs" / "batch-results.json").read_text())
    assert rows[0]["success"] is False and rows[0]["error"]


def test_completed_unqualified_batch_is_not_success_for_automation(tmp_path, monkeypatch, capsys):
    from studio import cli, analysis_runs

    path = tmp_path / "study.lens"
    example().save(path)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"jobs": [{"project": str(path), "kind": "spots"}]}))
    monkeypatch.setattr(
        analysis_runs,
        "execute",
        lambda *a, **k: {"backend": "CPU", "qualified": False, "reason": "Sampling insufficient"},
    )
    monkeypatch.setattr(
        sys, "argv", ["studio.cli", "--batch", str(manifest), "--output", str(tmp_path / "runs")]
    )
    assert cli.main() == 1
    rows = json.loads(capsys.readouterr().out)
    assert rows[0]["completed"] is True and rows[0]["qualified"] is False
    assert Path(rows[0]["run"]).exists()


def test_interrupted_cli_returns_130(tmp_path, monkeypatch):
    from studio import cli, analysis_runs

    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"jobs": [{"project": "study.lens", "kind": "spots"}]}))
    monkeypatch.setattr(sys, "argv", ["studio.cli", "--batch", str(manifest)])

    def interrupted(*args, **kwargs):
        raise KeyboardInterrupt()

    monkeypatch.setattr(analysis_runs, "batch", interrupted)
    assert cli.main() == 130


@pytest.mark.parametrize("corruption", ["list", "date", "backend", "qualification"])
def test_bad_index_summary_falls_back_to_validated_run_without_rewriting(tmp_path, corruption):
    from studio.analysis_runs import save_run
    from studio.services.run_index import scan_runs

    root = tmp_path / "runs"
    path = save_run(example(), "system", {}, {"backend": "CPU", "power": 2.0}, root)
    summary_path = path.with_name("summary.json")
    summary = json.loads(summary_path.read_text())
    if corruption == "list":
        summary = []
    elif corruption == "date":
        summary["created_utc"] = None
    elif corruption == "backend":
        summary["backend"] = {"error": "broken"}
    else:
        summary["qualified"] = "true"
    contents = json.dumps(summary)
    summary_path.write_text(contents, encoding="utf8")
    entries = scan_runs(root)
    assert len(entries) == 1 and entries[0]["state"] == "Healthy"
    assert entries[0]["created_utc"] and entries[0]["kind"] == "system"
    assert isinstance(entries[0]["backend"], str) and entries[0]["qualified"] is None
    assert summary_path.read_text(encoding="utf8") == contents


def test_launch_dispatches_headless_commands_without_constructing_desktop(monkeypatch, tmp_path):
    import runpy
    from studio import cli, app, runtime

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    monkeypatch.setenv("LENSSTUDIO_BACKEND", "auto")
    monkeypatch.setattr(runtime, "configure_logging", lambda: None)
    monkeypatch.setattr(sys, "argv", ["launch.py", "--cpu", "--doctor"])
    received = []
    monkeypatch.setattr(cli, "main", lambda argv: (received.append(argv), 0)[1])
    monkeypatch.setattr(app, "main", lambda: pytest.fail("Headless command opened the desktop"))
    with pytest.raises(SystemExit) as result:
        runpy.run_path(str(Path(__file__).parents[1] / "launch.py"), run_name="__main__")
    assert result.value.code == 0 and received == [["--doctor"]]


def test_library_recovers_transient_windows_stage_publication_lock(monkeypatch, tmp_path):
    from studio.library import Library

    library = Library(tmp_path / "library")
    replace = os.replace
    attempts = []

    def publish(source, target, **kwargs):
        if Path(source).name.startswith(".stage-") and Path(source).is_dir():
            attempts.append(str(source))
            if len(attempts) == 1:
                error = PermissionError("Temporary Windows reader lock")
                error.winerror = 5
                raise error
        return replace(source, target, **kwargs)

    monkeypatch.setattr(os, "rename", publish)
    monkeypatch.setattr(os, "replace", publish)
    project = example()
    entry = library.save_project(project)
    assert library.open(entry["id"]).to_dict() == project.to_dict()
    assert len(attempts) == 2 and not list(library.root.glob(".stage-*"))
