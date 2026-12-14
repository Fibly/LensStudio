"""Independent CPU proofs: each design and grid is measured once per run, and every logical evaluation is still recorded."""
import collections
import threading

from studio.model import example


def test_repeated_independent_proofs_are_measured_once(monkeypatch):
    from studio.jitter_contract import JitterRequest
    import studio.jitter_search as search
    calls = collections.Counter(); lock = threading.Lock()

    class Measured:
        def __init__(self, *args): self.measurements = 0
        def __call__(self, p, grid, *, independent=False):
            self.measurements += 1
            if independent:
                with lock: calls[(round(p.surfaces[0].radius, 9), grid)] += 1
            value = abs(p.surfaces[0].radius - 50) / 100
            return {'merit': value ** 2, 'residual': [value], 'objectives': [{'value': value, 'normalized_error': value}],
                    'qualification': {'numerical': True, 'complete_conditions': True}}

    monkeypatch.setattr(search, 'Evaluator', Measured)
    request = JitterRequest.create(example(), {'evaluations': 40, 'seconds': 60, 'guidance': False, 'local_models': False, 'local_learning': False,
                                               'goals': [{'type': 'rms_spot'}], 'verification_interval': 16})
    report = search.run(request).report
    independent = [row for row in report['history'] if row.get('independent')]
    # The incumbent is verified as progress and again at final validation.
    assert len(independent) > len(calls) and all(count == 1 for count in calls.values())
    assert report['physical_evaluations_this_run'] == report['evaluations'] - (len(independent) - len(calls))
    assert report['final_validation'].get('sampling_converged')


def fake_evaluator(calls):
    class Measured:
        def __init__(self, *args): self.measurements = 0
        def __call__(self, p, grid, *, independent=False):
            self.measurements += 1
            if independent: calls.append(grid)
            value = abs(p.surfaces[0].radius - 50) / 100
            return {'merit': value ** 2, 'residual': [value], 'objectives': [{'value': value, 'normalized_error': value}],
                    'qualification': {'numerical': True, 'complete_conditions': True}}
    return Measured


def test_a_reused_proof_still_rejects_a_changed_scene(monkeypatch, tmp_path):
    from studio.jitter_contract import JitterRequest
    import hashlib
    import studio.jitter_search as search
    calls = []; monkeypatch.setattr(search, 'Evaluator', fake_evaluator(calls))
    asset = tmp_path / 'scene.bin'; asset.write_bytes(b'original')
    request = JitterRequest.create(example(), {'evaluations': 40, 'seconds': 60, 'guidance': False, 'local_models': False, 'local_learning': False,
                                               'goals': [{'type': 'rms_spot'}], 'verification_interval': 16})
    import dataclasses, json
    settings = request.settings; settings['scene_assets'] = {str(asset): hashlib.sha256(b'original').hexdigest()}
    request = dataclasses.replace(request, settings_json=json.dumps(settings, sort_keys=True))
    original = search.Evaluator
    class ChangingEvaluator(original):
        def __call__(self, p, grid, *, independent=False):
            if not independent: asset.write_bytes(b'changed')
            return super().__call__(p, grid, independent=independent)
    monkeypatch.setattr(search, 'Evaluator', ChangingEvaluator)
    report = search.run(request).report
    assert not report['apply_allowed']
    assert any('imported scene changed' in failure['reason'] for failure in report['rejections'])


def test_proofs_never_exceed_the_remaining_evaluations(monkeypatch):
    # A run resumed one evaluation before its limit may measure only one more proof.
    from studio.jitter_contract import JitterRequest
    import threading
    import studio.jitter_search as search
    calls = []; Measured = fake_evaluator(calls); stop = threading.Event(); seen = [0]
    class Pausing(Measured):
        def __call__(self, p, grid, *, independent=False):
            if independent:
                seen[0] += 1
                if seen[0] >= 2: stop.set()
            return super().__call__(p, grid, independent=independent)
    monkeypatch.setattr(search, 'Evaluator', Pausing)
    request = JitterRequest.create(example(), {'evaluations': 8, 'seconds': 60, 'guidance': False, 'local_models': False, 'local_learning': False,
                                               'goals': [{'type': 'rms_spot'}], 'verification_interval': 0})
    first = search.run(request, stop).report
    assert first['status'] == 'cancelled' and first['evaluations'] < 8
    calls.clear()
    resumed = search.run(request, checkpoint=first['checkpoint']).report
    assert resumed['evaluations'] <= 8
    assert len(calls) <= 8 - first['evaluations']


def test_a_reused_proof_rejects_a_missing_image_reference(monkeypatch, tmp_path):
    from studio.jitter_contract import JitterRequest
    import dataclasses, json
    import numpy as np
    import studio.jitter_search as search
    reference = tmp_path / 'reference.npy'; np.save(reference, np.zeros((2, 2, 3)))
    calls = []; Measured = fake_evaluator(calls)
    class Deleting(Measured):
        def __call__(self, p, grid, *, independent=False):
            if not independent and reference.exists(): reference.unlink()
            return super().__call__(p, grid, independent=independent)
    monkeypatch.setattr(search, 'Evaluator', Deleting)
    request = JitterRequest.create(example(), {'evaluations': 40, 'seconds': 60, 'guidance': False, 'local_models': False, 'local_learning': False,
                                               'goals': [{'type': 'rms_spot'}], 'verification_interval': 16})
    settings = request.settings; settings['goals'][0]['reference_image'] = str(reference)
    request = dataclasses.replace(request, settings_json=json.dumps(settings, sort_keys=True))
    report = search.run(request).report
    assert not report['apply_allowed']
    assert any('requires a raw linear .npy reference' in failure['reason'] for failure in report['rejections'])
