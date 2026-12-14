"""Run controls distinguish pausing, recovery, and candidate review."""
import json
from pathlib import Path
import os
import threading
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication

from studio.jitter_contract import JitterRequest, JitterResult
from studio.jitter_search import run
from studio.ui.jitter import JitterWorkbench
from test_preview8_ui import editor as editor


def wait_until(predicate):
    deadline = time.monotonic() + 15
    while not predicate():
        QApplication.processEvents()
        assert time.monotonic() < deadline, 'Optimizer did not reach the expected state'
        time.sleep(.005)


@pytest.fixture
def page(editor):
    bench = JitterWorkbench(editor)
    settings = bench.settings()
    settings.update(evaluations=24, seconds=30., guidance=False, local_models=False,
                    local_learning=False, sample_grid=7, validation_grid=11,
                    verification_interval=0,
                    goals=[{'type': 'rms_spot', 'target': 0., 'tolerance': .1}],
                    conditions={'fields': [[0, 0]], 'wavelengths': [.5875618]})
    bench.load_settings(settings)
    yield bench
    bench.jobs.close()
    bench.close()


def test_empty_workbench_cannot_compare_or_export_nonexistent_results(page):
    assert page.run_button.isEnabled()
    assert not page.cancel_button.isEnabled()
    assert not page.resume_button.isEnabled()
    assert not page.compare_button.isEnabled()
    assert not page.export_button.isEnabled()
    assert not page.continue_button.isEnabled()
    assert not page.apply_button.isEnabled()


def test_compact_optimizer_keeps_all_run_and_candidate_actions_unclipped(editor):
    from studio.ui.theme import apply_theme

    # Match the desktop entry point, including Windows fonts in offscreen Qt.
    apply_theme(QApplication.instance())
    bench = editor.open_optimizer('Jitter search')
    bench.tabs.setCurrentIndex(4)
    editor.resize(1100, 800)
    buttons = (bench.run_button, bench.cancel_button, bench.resume_button, bench.saved_button,
               bench.apply_button, bench.compare_button, bench.continue_button, bench.export_button)
    for _ in range(5):
        QApplication.processEvents()
    for button in buttons:
        rect = QRect(button.mapTo(bench, QPoint()), button.size())
        assert bench.visibleRegion().intersected(rect).boundingRect() == rect, button.text()
        assert button.visibleRegion().boundingRect() == button.rect(), (
            button.text(), button.geometry(), button.parentWidget().geometry(), bench.size(),
            bench.tabs.geometry(), bench.result_tabs.geometry())


def test_pause_waits_for_checkpoint_then_resumes_same_run_and_original_budget(page, monkeypatch):
    import studio.jitter_search as search

    measuring = threading.Event()
    release = threading.Event()

    def bounded_run(request, cancel, progress, **kwargs):
        def report(evaluation, merit):
            progress(evaluation, merit)
            if evaluation >= 6 and not measuring.is_set():
                measuring.set()
                assert release.wait(10)
        return run(request, cancel, report, **kwargs)

    monkeypatch.setattr(search, 'run', bounded_run)
    page.run_button.click()
    try:
        wait_until(measuring.is_set)
        request_id = page.request.request_id
        checkpoint = page.checkpoint
        page.cancel_button.click()
        assert page.run_state == 'pausing'
        assert not page.cancel_button.isEnabled()
        assert not page.resume_button.isEnabled()
        assert not page.run_button.isEnabled()
        assert not page.saved_button.isEnabled()
        page.start()
        assert page.request.request_id == request_id
    finally:
        release.set()
    wait_until(lambda: not page.jobs.pending)
    assert page.run_state == 'paused'
    assert checkpoint.is_file()
    assert page.resume_button.isEnabled()
    assert not page.apply_button.isEnabled()
    assert page.compare_button.isEnabled()  # saved geometry is reviewable
    page.evaluations.setValue(48)
    page.resume_button.click()
    assert page.request.request_id == request_id
    assert page.checkpoint == checkpoint
    assert page.evaluations.value() == 24
    assert not page.resume_button.isEnabled()
    wait_until(lambda: not page.jobs.pending)
    assert page.result.report['evaluations'] >= 6
    assert page.result.report['budget']['evaluations'] == 24


def test_failed_worker_offers_existing_checkpoint_without_claiming_it_is_applied(page, monkeypatch):
    import studio.jitter_search as search

    def interrupted_then_failed(request, cancel, progress, **kwargs):
        interrupted = threading.Event()
        run(request, interrupted,
            lambda evaluation, merit: interrupted.set() if evaluation >= 6 else None, **kwargs)
        raise RuntimeError('Device unavailable during optimization')

    monkeypatch.setattr(search, 'run', interrupted_then_failed)
    page.run_button.click()
    wait_until(lambda: not page.jobs.pending)
    assert page.run_state == 'failed'
    assert 'Device unavailable' in page.status.text()
    assert page.resume_button.isEnabled()
    assert page.run_button.isEnabled() and page.saved_button.isEnabled()
    assert not page.cancel_button.isEnabled()
    assert not page.apply_button.isEnabled()
    request_id, checkpoint = page.request.request_id, page.checkpoint
    monkeypatch.setattr(search, 'run', run)
    page.resume_button.click()
    wait_until(lambda: not page.jobs.pending)
    assert page.request.request_id == request_id
    assert page.checkpoint == checkpoint
    assert page.result is not None


def test_startup_failure_without_checkpoint_leaves_fresh_start_available(page, monkeypatch):
    import studio.jitter_search as search

    def unavailable(*args, **kwargs):
        raise OSError('Cannot create optimizer checkpoint')

    monkeypatch.setattr(search, 'run', unavailable)
    page.run_button.click()
    wait_until(lambda: not page.jobs.pending)
    assert page.run_state == 'failed'
    assert page.run_button.isEnabled() and page.saved_button.isEnabled()
    assert not page.resume_button.isEnabled()
    assert not page.compare_button.isEnabled()
    assert not page.export_button.isEnabled()
    assert 'Cannot create optimizer checkpoint' in page.status.text()


@pytest.mark.parametrize('status, reason, state', [
    ('validation_incomplete', 'Independent CPU validation did not complete within the run budget.', 'unverified'),
    ('no_feasible_candidate', 'A selected field is blocked.', 'no_candidate'),
])
def test_incomplete_result_explains_next_action_without_calling_it_a_crash(page, status, reason, state):
    page.snapshot = page.window.session.snapshot()
    page.request = JitterRequest.create(page.window.p, page.settings())
    result = run(page.request)
    payload = result.to_dict()
    payload['report'].update(status=status, apply_allowed=False)
    payload['report']['final_validation']['reason'] = reason
    if status == 'no_feasible_candidate':
        payload['report']['best_merit'] = None
        payload['report']['pareto_candidates'] = []
    page.job_done(page.snapshot.revision, 'jitter9', JitterResult(
        json.dumps(payload['candidate']), json.dumps(payload['report'])))
    assert page.run_state == state
    assert reason in page.status.text()
    assert not page.apply_button.isEnabled()
    assert page.continue_button.isEnabled()
    assert page.run_hint.text()


def test_saved_picker_prefers_resume_when_checkpoint_has_remaining_budget(page, tmp_path):
    from studio.ui.jitter_saved import SavedRunsDialog

    request = JitterRequest.create(page.window.p, page.settings())
    cancel = threading.Event()
    result = run(request, cancel, lambda evaluation, merit: cancel.set() if evaluation >= 6 else None)
    path = tmp_path / 'paused.json'
    path.write_text(json.dumps(result.report['checkpoint']), encoding='utf-8')
    dialog = SavedRunsDialog(page, tmp_path)
    try:
        dialog.add_path(path)
        assert dialog.resume_button.isEnabled() and dialog.resume_button.isDefault()
        assert not dialog.start_button.isDefault()
        assert 'remaining' in dialog.details.text().lower()
    finally:
        dialog.close()


def test_verified_finished_run_does_not_offer_resume_for_leftover_validation_slots(page, tmp_path):
    from studio.jitter_saved import SavedRun

    page.snapshot = page.window.session.snapshot()
    page.request = JitterRequest.create(page.window.p, page.settings())
    result = run(page.request)
    assert result.report['apply_allowed']
    payload = result.to_dict()
    # Successful final validation can leave a few reserved slots unused.
    payload['report']['checkpoint'].update(evaluations=22, elapsed_seconds=1.)
    saved = SavedRun(tmp_path / 'finished.json', payload)
    assert saved.remaining == (2, 29.)
    assert 'finished' in saved.resume_problem().lower()


def test_saved_run_list_does_not_duplicate_checkpoint_and_result_for_small_clock_drift(page, tmp_path):
    from studio.jitter_saved import recent_saved_runs

    request = JitterRequest.create(page.window.p, page.settings())
    payload = run(request).to_dict()
    checkpoint_dir = tmp_path / 'jitter-checkpoints'
    checkpoint_dir.mkdir()
    result_dir = tmp_path / 'jitter-results'
    result_dir.mkdir()
    (checkpoint_dir / 'run.json').write_text(json.dumps(payload['report']['checkpoint']), encoding='utf-8')
    payload['report']['checkpoint']['elapsed_seconds'] += .001
    result_path = result_dir / 'run.json'
    result_path.write_text(json.dumps(payload), encoding='utf-8')
    # The completed result was saved after its checkpoint, as in the desktop path.
    os.utime(result_path, (time.time() + 1, time.time() + 1))
    saved = recent_saved_runs(tmp_path)
    assert len(saved) == 1
    assert saved[0].path == result_path


def test_budget_names_custom_when_values_leave_a_preset(page):
    page.preset.setCurrentText('Deep')
    assert (page.evaluations.value(), page.seconds.value()) == (2048, 600)
    assert page.preset.currentText() == 'Deep'
    page.evaluations.setValue(100)
    assert page.preset.currentText() == 'Custom'
    # Custom is a label only: the stored settings keep a valid preset and the edited values.
    settings = page.settings()
    assert settings['preset'] == 'Balanced' and settings['evaluations'] == 100
    JitterRequest.create(page.window.p, settings)
    page.evaluations.setValue(64)
    page.seconds.setValue(15)
    assert page.preset.currentText() == 'Quick'


def test_apply_explains_why_it_is_unavailable_after_settings_change(page):
    page.snapshot = page.window.session.snapshot()
    page.request = JitterRequest.create(page.window.p, page.settings())
    page.verified_settings = page.settings()
    result = run(page.request)
    assert result.report['apply_allowed']
    page.job_done(page.snapshot.revision, 'jitter9', result)
    assert page.apply_button.isEnabled()
    page.seed.setValue(page.seed.value() + 1)
    page.update_run_actions()
    assert not page.apply_button.isEnabled()
    assert 'Settings changed' in page.apply_button.toolTip()
    if result.report['final_validation'].get('improvement_verified'):
        assert 'Settings changed' in page.run_hint.text()


def test_applied_candidate_keeps_its_undo_hint_after_later_refreshes(page):
    page.snapshot = page.window.session.snapshot()
    page.request = JitterRequest.create(page.window.p, page.settings())
    page.verified_settings = page.settings()
    page.job_done(page.snapshot.revision, 'jitter9', run(page.request))
    page.apply_candidate()
    assert page.run_state == 'applied'
    page.window.ui_events.preview_changed.emit()
    assert page.run_state == 'applied'
    assert 'Undo' in page.run_hint.text()


def test_saved_run_list_keeps_separate_executions_of_the_same_request(page, tmp_path):
    from studio.jitter_saved import recent_saved_runs

    request = JitterRequest.create(page.window.p, page.settings())
    payload = run(request).to_dict()
    results = tmp_path / 'jitter-results'
    results.mkdir()
    checkpoints = tmp_path / 'jitter-checkpoints'
    checkpoints.mkdir()
    # A finished execution, then a later execution of the same request paused early.
    (results / 'first.json').write_text(json.dumps(payload), encoding='utf-8')
    paused = dict(payload['report']['checkpoint'], evaluations=4)
    later = checkpoints / 'second.json'
    later.write_text(json.dumps(paused), encoding='utf-8')
    os.utime(later, (time.time() + 1, time.time() + 1))
    assert [saved.path.stem for saved in recent_saved_runs(tmp_path)] == ['second', 'first']


def test_overflowing_merit_is_never_verified(page):
    settings = page.settings()
    settings['goals'] = [{'type': 'rms_spot', 'target': 0., 'tolerance': 1e-200}]
    # The starting design cannot be measured, so the run explains that instead of verifying it.
    with pytest.raises(ValueError, match='larger goal tolerances'):
        run(JitterRequest.create(page.window.p, settings))


def test_seed_range_matches_the_seed_field(page):
    settings = page.settings()
    settings['seed'] = 2 ** 31
    with pytest.raises(ValueError):
        JitterRequest.create(page.window.p, settings)
    settings['seed'] = page.seed.maximum()
    JitterRequest.create(page.window.p, settings)


def test_damaged_elapsed_time_cannot_offer_an_unlimited_resume(page, tmp_path):
    from studio.jitter_saved import load_saved_run

    request = JitterRequest.create(page.window.p, page.settings())
    cancel = threading.Event()
    data = run(request, cancel, lambda *_: cancel.set()).report['checkpoint']
    data['elapsed_seconds'] = 'OVERFLOW'
    path = tmp_path / 'damaged.json'
    path.write_text(json.dumps(data).replace('"OVERFLOW"', '-1e309'), encoding='utf-8')
    with pytest.raises(ValueError):
        load_saved_run(path)


def test_result_that_cannot_be_saved_keeps_its_warning(page, monkeypatch):
    import studio.storage as storage

    page.snapshot = page.window.session.snapshot()
    page.request = JitterRequest.create(page.window.p, page.settings())
    page.verified_settings = page.settings()
    result = run(page.request)
    publish = storage.atomic_json

    def refuse_results(path, *args, **kwargs):
        if Path(path).parent.name == 'jitter-results':
            raise OSError('Disk full')
        return publish(path, *args, **kwargs)

    monkeypatch.setattr(storage, 'atomic_json', refuse_results)
    page.jobs.submit(page.snapshot.revision, 'jitter9', lambda cancel: result)
    wait_until(lambda: not page.jobs.pending)
    assert page.result is not None and page.run_state != 'failed'
    assert 'Disk full' in page.status.text()
