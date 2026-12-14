"""Performance paths must retain immutable inputs and measured physical truth."""
import threading

import numpy as np
import pytest


def test_worker_presentation_payload_keeps_raw_values_and_owns_writable_input():
    from studio import display
    raw = np.array([[[2., -.5, 4.], [1., 3., 0.]]], np.float32)
    image = display.prepare_image(raw)
    raw[:] = 99
    assert not image.flags.writeable
    np.testing.assert_array_equal(image, [[[2., -.5, 4.], [1., 3., 0.]]])
    assert image.display_frame.maximum == 4.
    assert len(image.display_frame.payload) == 32
    assert image.display_frame.payload is image.display_frame.payload


def test_completed_graphics_commands_cannot_admit_a_previous_uploaded_image():
    from types import SimpleNamespace
    from studio.ui.graphics import RhiCanvas
    old, new = object(), object()
    canvas = SimpleNamespace(failed=False, completion_error=None, fence_enabled=True,
                             completed_serial=7, rendered_serial=7, _uploaded_linear=old)
    # A new document generation can arrive before its queued image upload.
    assert not RhiCanvas.frame_completed(canvas, new, 5)
    canvas._uploaded_linear = new
    canvas.rendered_serial = 8
    assert not RhiCanvas.frame_completed(canvas, new, 5)
    canvas.completed_serial = 8
    assert RhiCanvas.frame_completed(canvas, new, 5)
    assert not RhiCanvas.frame_completed(canvas, new, 8)


def test_ordered_evaluations_retain_failures_and_candidate_isolation():
    from studio.jitter_contract import JitterRequest
    from studio.jitter_metrics import Evaluator
    from studio.model import example
    p = example('Studio singlet')
    p.analysis['backend'] = 'cpu'
    settings = JitterRequest.create(p, {'goals': [{'type': 'rms_spot'}]}).settings
    evaluator = Evaluator(settings)
    bad = p.clone()
    bad.sensor_distance = float('nan')
    before = p.to_dict()
    rows = evaluator.evaluate_many([p, bad, p.clone()], 11, independent=True)
    assert [r['status'] for r in rows] == ['measured', 'failed', 'measured']
    assert rows[0]['data']['merit'] == rows[2]['data']['merit']
    assert rows[1]['error']
    rows[0]['data']['residual'][0] = -123
    assert rows[2]['data']['residual'][0] != -123
    assert p.to_dict() == before


def test_ordered_evaluations_poll_cancellation_before_physical_work():
    from studio.jitter_contract import JitterRequest
    from studio.jitter_metrics import Evaluator
    from studio.model import example
    p = example()
    cancel = threading.Event()
    cancel.set()
    evaluator = Evaluator(JitterRequest.create(p).settings, cancel)
    with pytest.raises(InterruptedError):
        evaluator.evaluate_many([p], 11)


def test_per_head_convergence_does_not_discard_other_physical_labels():
    from scripts import train_jitter14
    coarse = np.array([.02, 100., 100., .5, .1, 1., 0., 0., 1., 1., 1., .04, .5, 1.])
    medium = coarse.copy()
    fine = coarse.copy()
    fine[0] = .1  # Only RMS spot has failed the convergence threshold.
    mask, delta = train_jitter14.convergence_labels({'11': coarse.tolist(), '21': medium.tolist(), '31': fine.tolist()})
    assert not mask[0]
    assert all(mask[1:])
    assert delta[0] == pytest.approx(.08)


def test_ml_merit_is_compared_at_matching_verified_time_not_the_final_score():
    from scripts.qualify_jitter14 import compare
    def point(t, merit):
        return {'elapsed_seconds': t, 'verified_merit': merit, 'matched_merit': merit, 'sampling_converged': True}
    baseline = {'elapsed_seconds': 2., 'verified_merit': 4., 'apply_allowed': True,
                'verified_progress': [point(.5, 9.), point(1.5, 4.)]}
    slower = {'elapsed_seconds': 4., 'verified_merit': 2., 'apply_allowed': True,
              'verified_progress': [point(1., 8.), point(3., 2.)]}
    result = compare(baseline, slower)
    assert result['verified_speedup'] == .5
    assert result['matched_time_seconds'] == 2.
    assert result['verified_merit_improvement'] == -1.


def test_local_only_improvement_cannot_admit_a_pretrained_model():
    from scripts.qualify_jitter14 import summarize
    baseline = {'elapsed_seconds': 4., 'verified_merit': 10., 'apply_allowed': True, 'verified_progress': []}
    improved = {'elapsed_seconds': 1., 'verified_merit': 1., 'apply_allowed': True, 'pretrained_ranked_proposals': 0,
                'verified_progress': [{'elapsed_seconds': .25, 'verified_merit': 1., 'matched_merit': 1., 'sampling_converged': True}]}
    rows = [{'kind': kind, 'runs': [{'conventional': baseline, 'local': baseline, 'hybrid': improved} for _ in range(9)]}
            for kind in ('ordinary', 'aspheric', 'anamorphic')]
    result = summarize(rows)
    assert result['admitted_families'] == []
    assert not result['expansion_allowed']


def test_context_matches_scalar_physics_and_invalidates_after_an_optical_edit():
    from studio.evaluation import EvaluationContext
    from studio.optics import analyze
    from studio.model import example
    p = example('Studio singlet')
    p.analysis['backend'] = 'cpu'
    scalar = analyze(p, 11)
    with EvaluationContext() as context:
        shared = analyze(p, 11, context=context)
        changed = p.clone()
        changed.surfaces[0].radius *= 1.1
        after = analyze(changed, 11, context=context)
    np.testing.assert_array_equal(scalar['spots'][0], shared['spots'][0])
    assert scalar['efl_x_mm'] == shared['efl_x_mm']
    assert scalar['efl_x_mm'] != after['efl_x_mm']


def test_sensor_plane_reuses_geometry_and_launches_without_reusing_image_coordinates():
    from studio.evaluation import EvaluationContext
    from studio.optics import analyze
    from studio.model import example
    p = example('Studio singlet')
    p.analysis['backend'] = 'cpu'
    changed = p.clone()
    changed.sensor_distance += 3.
    reference = analyze(changed, 11)
    with EvaluationContext() as context:
        first = context.prepared(p, 3000.)
        second = context.prepared(changed, 3000.)
        assert first is not second
        assert first.surfaces() is second.surfaces()
        assert context.launch(p, [0, 0], 3000., 11, .5875618, first) is context.launch(changed, [0, 0], 3000., 11, .5875618, second)
        measured = analyze(changed, 11, context=context)
    np.testing.assert_array_equal(reference['spots'][0], measured['spots'][0])


def test_sensor_pickup_invalidates_shared_geometry_before_resolving_links():
    from studio.evaluation import EvaluationContext
    from studio.optics import analyze
    from studio.model import example
    p = example('Studio singlet')
    p.analysis['backend'] = 'cpu'
    p.links = [{'target': {'surface_uid': p.surfaces[0].uid, 'property': 'radius'},
                'inputs': {'plane': {'property': 'sensor_distance'}}, 'expression': 'plane'}]
    p.validate()
    changed = p.clone()
    changed.sensor_distance += 10.
    # A caller may change an input without resolving its optical pickup first.
    reference = analyze(changed, 11)
    with EvaluationContext() as context:
        analyze(p, 11, context=context)
        measured = analyze(changed, 11, context=context)
    np.testing.assert_array_equal(reference['spots'][0], measured['spots'][0])


def test_zero_coordinate_sensor_plane_cannot_alias_unprojected_wave_rays():
    from studio.evaluation import EvaluationContext
    from studio.model import example
    p=example('Studio singlet');p.analysis['backend']='cpu'
    p.sensor_distance=5.;p.sensor_offset=-10.
    for surface in p.surfaces:surface.group='Shifted lens'
    for configuration in p.configurations:configuration['groups']={'Shifted lens':-15.}
    assert p.image_plane()==0.
    with EvaluationContext() as context:
        prepared=context.prepared(p,3000.)
        _,o,d,_=context.launch(p,[0,0],3000.,11,.5875618,prepared)
        context.trace(prepared,o,d,.5875618,image=True)
        unprojected=context.trace(prepared,o,d,.5875618,image=False)
        expected=prepared.trace(o,d,.5875618,image=False)
        np.testing.assert_array_equal(unprojected,expected)


def test_batched_conditions_match_scalar_rows_and_weighted_transport():
    from studio.evaluation import EvaluationContext
    from studio.optics import analyze
    from studio.model import example
    p = example('Achromatic doublet')
    p.analysis['backend'] = 'cpu'
    p.physics['absorption'] = True
    for material in p.materials.values():
        material.absorption = [[.4, .001], [.8, .002]]
    scalar = analyze(p, 11)
    with EvaluationContext(batch_conditions=True) as context:
        batched = analyze(p, 11, context=context)
    assert scalar['rows'] == batched['rows']
    for a, b in zip(scalar['spots'], batched['spots']):
        np.testing.assert_array_equal(a, b)


def test_missing_training_head_remains_finite_without_erasing_other_labels():
    from scripts.train_jitter10_models import head_statistics
    from studio.jitter_descriptor import HEADS
    y = np.ones((4, len(HEADS)))
    y[:, 1] = [2., 3., 4., 5.]
    mask = np.ones_like(y, dtype=bool)
    mask[:, 0] = False
    y[:, 0] = np.nan
    mean, scale = head_statistics(y, mask, np.ones(4, dtype=bool))
    assert np.isfinite(mean).all() and np.isfinite(scale).all()
    assert mean[1] == 3.5
    assert mean[0] == 0.


def test_missing_model_head_abstains_from_only_the_dependent_goals():
    from studio.jitter_model import Guidance
    from studio.jitter_contract import JitterRequest
    from studio.model import example
    model = Guidance()
    model.metadata['measured_heads'] = ['focal_length', 'focal_length_y', 'feasibility']
    p = example('Studio singlet')
    allowed = JitterRequest.create(p, {'goals': [{'type': 'focal_length'}]}).settings
    missing = JitterRequest.create(p, {'goals': [{'type': 'rms_spot'}]}).settings
    _, reason = model.coverage(p, missing)
    assert 'head' in reason.lower() and 'measured' in reason.lower()
    assert model.coverage(p, allowed)[1] != reason


def test_corrupt_model_dimensions_abstain_before_inference(tmp_path):
    import json
    import hashlib
    from studio.jitter_model import Guidance
    source = Guidance()
    weights = dict(source.weights)
    weights['x_scale'] = weights['x_scale'][:-1]
    np.savez_compressed(tmp_path / 'weights.npz', **weights)
    metadata = dict(source.metadata)
    metadata['weights_sha256'] = hashlib.sha256((tmp_path / 'weights.npz').read_bytes()).hexdigest()
    (tmp_path / 'metadata.json').write_text(json.dumps(metadata))
    with pytest.raises(ValueError, match='dimensions'):
        Guidance(tmp_path)


def test_malformed_model_archive_reports_a_contract_error(tmp_path):
    import hashlib
    import json
    from studio.jitter_model import Guidance
    metadata=dict(Guidance().metadata)
    raw=b'PK\x03\x04truncated archive'
    (tmp_path/'weights.npz').write_bytes(raw)
    metadata['weights_sha256']=hashlib.sha256(raw).hexdigest()
    (tmp_path/'metadata.json').write_text(json.dumps(metadata))
    with pytest.raises(ValueError):Guidance(tmp_path)


def test_staged_model_changes_invalidate_checkpoint_engine_identity(tmp_path):
    from studio.jitter_search import engine_identity
    (tmp_path / 'metadata.json').write_text('{}')
    first = engine_identity(tmp_path)
    (tmp_path / 'metadata.json').write_text('{"different":true}')
    assert engine_identity(tmp_path) != first


def test_independent_cpu_verification_never_reuses_a_search_measurement():
    from studio.jitter_contract import JitterRequest
    from studio.jitter_metrics import Evaluator
    from studio.model import example
    p = example('Studio singlet')
    p.analysis['backend'] = 'cpu'
    evaluator = Evaluator(JitterRequest.create(p, {'goals': [{'type': 'rms_spot'}]}).settings)
    rows = evaluator.evaluate_many([p, p], 11)
    assert [r['physical_evaluations'] for r in rows] == [1, 0]
    rows = evaluator.evaluate_many([p, p], 11, independent=True)
    assert [r['physical_evaluations'] for r in rows] == [1, 1]


def test_classical_batches_keep_order_failures_and_a_hard_evaluation_cap():
    from studio.optimize import evaluate_many, merit
    from studio.model import example
    p = example('Studio singlet')
    p.analysis['backend'] = 'cpu'
    bad = p.clone()
    bad.sensor_distance = float('nan')
    rows = evaluate_many([p, bad, p], max_evaluations=2)
    assert [r['status'] for r in rows] == ['measured', 'failed']
    np.testing.assert_array_equal(rows[0]['residual'], merit(p)[0])


def test_corpus_resume_recovers_only_an_interrupted_tail_and_preserves_evidence(tmp_path):
    from scripts.train_jitter14 import resume_count
    path = tmp_path / 'paired.jsonl'
    complete = b'{"record":0,"family":0,"split":"train"}\n'
    tail = b'{"record":1,'
    path.write_bytes(complete + tail)
    assert resume_count(path) == 1
    assert path.read_bytes() == complete
    assert next(tmp_path.glob('interrupted-tail-*.bin')).read_bytes() == tail
    path.write_bytes(complete + b'corrupt\n')
    with pytest.raises(ValueError, match='completed'):
        resume_count(path)


def test_family_replicates_never_cross_calibration_or_test_splits():
    from scripts.train_jitter14 import prescription, split_family
    groups = []
    for index in (0, 192, 96, 288, 144, 336):
        _, _, group = prescription(index)
        groups.append((group, split_family(group)))
    assert groups == [(0, 'train'), (0, 'train'), (96, 'validation'), (96, 'validation'), (144, 'test'), (144, 'test')]


def test_completed_drafts_dispatch_only_the_latest_candidate_and_keep_one_undo(monkeypatch):
    import os
    import sys
    import time
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    monkeypatch.setenv('LENSSTUDIO_BACKEND', 'cpu')
    from PySide6.QtWidgets import QApplication
    from studio.app import Window
    application = QApplication.instance() or QApplication([])
    monkeypatch.setattr(sys, 'argv', [*sys.argv, '--smoke'])
    window = Window()
    window.auto_timer.stop()
    window.render_timer.stop()
    gate = threading.Event()
    dispatch, inputs = [], []
    submit = window.jobs.submit
    def observed_submit(revision, kind, work, **kwargs):
        if kind == 'draft':
            dispatch.append(time.monotonic())
        return submit(revision, kind, work, **kwargs)
    def draft(p, width, height, cancel, **kwargs):
        inputs.append(p.sensor_distance)
        gate.wait(5)
        return np.zeros((8, 8, 3), np.float32), None, None
    monkeypatch.setattr(window.jobs, 'submit', observed_submit)
    monkeypatch.setattr(window.preview_service, 'draft', draft)
    def pump(predicate):
        end = time.monotonic() + 5
        while not predicate() and time.monotonic() < end:
            application.processEvents()
            time.sleep(.002)
        assert predicate()
    try:
        initial_undo = len(window.undo_stack)
        candidates = [window.p.clone() for _ in range(3)]
        for i, p in enumerate(candidates):
            p.sensor_distance += i + 1
        window.update_draft(candidates[0])
        pump(lambda: bool(inputs))
        window.update_draft(candidates[1])
        window.update_draft(candidates[2])
        assert len(dispatch) == 1
        gate.set()
        pump(lambda: len(inputs) == 2 and not window.draft_busy)
        assert inputs == [candidates[0].sensor_distance, candidates[-1].sensor_distance]
        from studio.window_preview import DRAFT_MAX_HZ
        assert dispatch[1] - dispatch[0] >= 1 / DRAFT_MAX_HZ - .001
        window.commit_interaction(candidates[-1])
        assert len(window.undo_stack) == initial_undo + 1
        window.begin_interaction()
        window.update_draft(candidates[1])
        window.cancel_interaction()
        assert window.draft_pending is None and not window.draft_timer.isActive()
        assert window.p.sensor_distance == candidates[-1].sensor_distance
    finally:
        gate.set()
        window.dirty = False
        window.close()
        pump(window.jobs.drained)
