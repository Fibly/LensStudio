"""Saved and unverified candidates remain usable without bypassing Apply checks."""
import json
import os
import threading
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication

from studio.jitter_contract import JitterRequest, JitterResult
from studio.jitter_search import run
from studio.model import example
from test_preview8_ui import editor as editor


@pytest.fixture
def artifact(tmp_path):
    project = example()
    project.analysis['backend'] = 'cpu'
    project.wavelengths = [.5875618]
    project.fields = [0.]
    project.surfaces[0].radius = 55.
    request = JitterRequest.create(project, {
        'evaluations': 16, 'seconds': 30., 'sample_grid': 7, 'validation_grid': 11,
        'guidance': False, 'local_models': False, 'local_learning': False,
        'verification_interval': 0,
        'variables': [{'reference': {'surface_uid': project.surfaces[0].uid, 'property': 'radius'},
                       'lower': 35., 'upper': 75.}],
        'goals': [{'type': 'rms_spot', 'target': 0., 'tolerance': .1}],
    })
    result = run(request)
    payload = result.to_dict()
    # An interrupted result still contains useful measured geometry, without permission to Apply.
    payload['report']['apply_allowed'] = False
    payload['report']['status'] = 'validation_incomplete'
    path = tmp_path / 'saved-result.json'
    path.write_text(json.dumps(payload), encoding='utf-8')
    return project, request, payload, path


def test_continue_selected_unverified_alternative_preserves_original_and_settings(editor, artifact):
    from studio.ui.jitter import JitterWorkbench
    _, _, payload, _ = artifact
    page = JitterWorkbench(editor)
    settings = page.settings()
    settings.update(evaluations=77, seconds=95., seed=19)
    page.load_settings(settings)
    candidate = editor.p.clone()
    candidate.surfaces[0].radius = 47.
    payload['report']['pareto_candidates'] = [{
        'project': candidate.to_dict(), 'objectives': [], 'merit': 1., 'verified': False,
    }]
    page.snapshot = editor.session.snapshot()
    page.request = JitterRequest.create(editor.p, page.settings())
    page.job_done(editor.revision, 'jitter9', JitterResult(
        json.dumps(editor.p.to_dict()), json.dumps(payload['report'])))
    page.candidates.setCurrentIndex(1)
    original = editor.session
    before = original.project.to_dict()

    page.continue_button.click()

    assert len(editor.documents.sessions) == 2
    assert original.project.to_dict() == before and not original.undo_stack
    assert editor.p.surfaces[0].radius == 47.
    assert editor.session.dirty and editor.session.path is None
    next_page = editor.jitter_workbench
    assert next_page.settings()['evaluations'] == 77
    assert next_page.settings()['seconds'] == 95.
    assert next_page.settings()['seed'] == 19
    assert next_page.result is None and not next_page.apply_button.isEnabled()
    assert 'unverified' in next_page.status.text().lower()
    assert not next_page.jobs.pending
    editor.documents.activate(0)
    assert editor.p.to_dict() == before
    editor.documents.sessions[1].dirty = False
    page.close()


def test_saved_picker_shows_unverified_runs_and_recovers_exhausted_candidate(editor, artifact):
    from studio.runtime import user_directory
    from studio.ui.jitter import JitterWorkbench
    from studio.ui.jitter_saved import SavedRunsDialog
    _, _, payload, _ = artifact
    root = user_directory()
    directory = root / 'jitter-results'
    directory.mkdir(parents=True, exist_ok=True)
    checkpoint = payload['report']['checkpoint']
    checkpoint['evaluations'] = checkpoint['request']['settings']['evaluations']
    target = directory / 'opaque-id.json'
    target.write_text(json.dumps(payload), encoding='utf-8')
    page = JitterWorkbench(editor)
    dialog = SavedRunsDialog(page, root)

    assert dialog.table.rowCount() == 1
    assert payload['candidate']['name'] in dialog.table.item(0, 0).text()
    assert 'unverified' in dialog.table.item(0, 2).text().lower()
    assert not dialog.resume_button.isEnabled()
    assert dialog.start_button.isEnabled()
    assert 'budget' in dialog.details.text().lower()
    original = editor.p.to_dict()
    dialog.start_button.click()
    assert dialog.action == 'start'
    assert dialog.selected_candidate['project'] == payload['candidate']
    assert editor.p.to_dict() == original
    dialog.close()
    page.close()


def test_old_engine_can_seed_fresh_run_but_cannot_resume(editor, artifact):
    from studio.jitter_saved import load_saved_run
    from studio.ui.jitter import JitterWorkbench
    _, request, payload, path = artifact
    payload['report']['checkpoint']['engine_id'] = 'retired-engine'
    path.write_text(json.dumps(payload), encoding='utf-8')
    saved = load_saved_run(path)
    assert 'engine' in saved.resume_problem().lower()
    page = JitterWorkbench(editor)
    original = editor.session
    page.open_candidate_start(saved.candidate_options[0], saved.settings, request.request_id)

    assert editor.session is not original
    assert editor.p.surfaces[0].radius == payload['candidate']['surfaces'][0]['radius']
    assert original.project.to_dict() != editor.p.to_dict()
    assert not editor.jitter_workbench.apply_button.isEnabled()
    editor.session.dirty = False
    page.close()


def test_saved_checkpoint_resume_restores_original_in_new_document(editor, artifact):
    from studio.jitter_saved import load_saved_run
    from studio.ui.jitter import JitterWorkbench
    _, request, _, path = artifact
    cancel = threading.Event()
    interrupted = run(request, cancel, lambda evaluation, merit: cancel.set() if evaluation >= 6 else None)
    checkpoint = interrupted.report['checkpoint']
    assert interrupted.report['status'] == 'cancelled'
    path.write_text(json.dumps(checkpoint), encoding='utf-8')
    saved = load_saved_run(path)
    assert saved.resume_problem() is None
    page = JitterWorkbench(editor)
    original = editor.session
    before = original.project.to_dict()

    page.resume_saved_run(saved)
    next_page = editor.jitter_workbench
    deadline = time.monotonic() + 15
    while next_page.jobs.pending:
        QApplication.processEvents()
        assert time.monotonic() < deadline, 'Saved run did not finish'
        time.sleep(.005)

    assert original.project.to_dict() == before and not original.undo_stack
    assert editor.p.to_dict() == checkpoint['request']['source_project']
    assert next_page.result is not None
    assert next_page.result.report['evaluations'] >= 6
    assert next_page.checkpoint == path
    editor.session.dirty = False
    page.close()


def test_recent_runs_deduplicate_checkpoint_and_result_without_hiding_unverified(tmp_path, artifact):
    from studio.jitter_saved import recent_saved_runs
    _, _, payload, _ = artifact
    for folder, data in [('jitter-checkpoints', payload['report']['checkpoint']),
                         ('jitter-results', payload)]:
        directory = tmp_path / folder
        directory.mkdir()
        (directory / 'same-run.json').write_text(json.dumps(data), encoding='utf-8')
    runs = recent_saved_runs(tmp_path)
    assert len(runs) == 1
    assert runs[0].candidate_options[0]['project'] == payload['candidate']
    assert not runs[0].candidate_options[0]['verified']


def test_malformed_saved_file_does_not_replace_selection(editor, artifact, monkeypatch):
    from studio.ui.jitter import JitterWorkbench
    from studio.ui.jitter_saved import SavedRunsDialog
    from PySide6.QtWidgets import QFileDialog
    _, _, _, path = artifact
    page = JitterWorkbench(editor)
    dialog = SavedRunsDialog(page, path.parent)
    dialog.add_path(path)
    selected = dialog.selected_run.path
    bad_path = path.parent / 'broken.json'
    bad_path.write_text('{not json', encoding='utf-8')
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *a: (str(bad_path), ''))
    dialog.browse_button.click()
    assert dialog.selected_run.path == selected
    assert 'could not' in dialog.message.text().lower()
    assert dialog.start_button.isEnabled()
    dialog.close()
    page.close()


def test_browsing_another_valid_run_selects_its_geometry(editor, artifact):
    from studio.ui.jitter import JitterWorkbench
    from studio.ui.jitter_saved import SavedRunsDialog
    _, _, payload, path = artifact
    page = JitterWorkbench(editor)
    dialog = SavedRunsDialog(page, path.parent)
    dialog.add_path(path)
    payload['candidate']['surfaces'][0]['radius'] = 61.
    second = path.with_name('second-result.json')
    second.write_text(json.dumps(payload), encoding='utf-8')
    dialog.add_path(second)
    assert dialog.selected_run.path == second
    assert dialog.selected_candidate['project']['surfaces'][0]['radius'] == 61.
    dialog.close()
    page.close()


def test_repeated_runs_keep_separate_checkpoints(editor):
    from studio.ui.jitter import JitterWorkbench
    page = JitterWorkbench(editor)
    settings = page.settings()
    settings.update(evaluations=8, seconds=20., guidance=False, local_models=False, local_learning=False,
                    sample_grid=7, validation_grid=11,
                    goals=[{'type': 'rms_spot', 'target': 0., 'tolerance': .1}],
                    conditions={'fields': [[0, 0]], 'wavelengths': [.5875618]})
    page.load_settings(settings)
    paths = []
    for _ in range(2):
        page.run_button.click()
        deadline = time.monotonic() + 15
        while page.jobs.pending:
            QApplication.processEvents()
            assert time.monotonic() < deadline
            time.sleep(.005)
        assert page.result is not None
        paths.append(page.checkpoint)
    assert paths[0] != paths[1]
    assert all(path.is_file() for path in paths)
    assert all((path.parent.parent / 'jitter-results' / path.name).is_file() for path in paths)
    page.close()


def test_continue_control_fits_the_embedded_optimizer_area(editor):
    page = editor.open_optimizer('Jitter search')
    page.tabs.setCurrentIndex(4)
    page.candidates.setItemText(0, 'Best independently verified candidate')
    editor.resize(1100, 800)
    for _ in range(5):
        QApplication.processEvents()
    # Tab pages scroll inside an opaque viewport, so the button reports its own unclipped region.
    button = page.continue_button
    assert button.isVisible()
    assert button.visibleRegion().boundingRect() == button.rect()
    assert QRect(button.mapTo(page, QPoint()), button.size()).bottom() <= page.height()


def test_continue_is_unavailable_while_another_run_is_pending(editor, artifact):
    from studio.ui.jitter import JitterWorkbench
    _, _, payload, _ = artifact
    page = JitterWorkbench(editor)
    page.snapshot = editor.session.snapshot()
    page.request = JitterRequest.create(editor.p, page.settings())
    page.job_done(editor.revision, 'jitter9', JitterResult(
        json.dumps(editor.p.to_dict()), json.dumps(payload['report'])))
    page.jobs.pending[987] = object()
    original = editor.session
    try:
        page.continue_candidate()
        assert editor.session is original
        assert len(editor.documents.sessions) == 1
    finally:
        page.jobs.pending.clear()
        page.close()
