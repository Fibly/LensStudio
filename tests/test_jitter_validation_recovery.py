"""Recover sampling failures with measured refinement, never extra search or weaker gates."""
import math

from studio.design import steepest_surface
from studio.jitter_contract import JitterRequest
from studio.jitter_search import run
from studio.model import example


def test_anamorphic_focus_refines_past_the_failed_fixed_pair_within_original_budget():
    project = example('Anamorphic study')
    project.analysis['backend'] = 'cpu'
    before = project.to_dict()
    request = JitterRequest.create(project, {
        'evaluations': 24, 'seconds': 45., 'sample_grid': 11, 'validation_grid': 31,
        'guidance': False, 'local_models': False, 'local_learning': False, 'verification_interval': 0,
        'goals': [{'type': kind, 'target': 0., 'tolerance': .01}
                  for kind in ('rms_spot', 'spot_circle', 'field_curvature')],
        'constraints': {'max_surface_slope': math.ceil(steepest_surface(project)[0] * 100) / 100},
        'conditions': {'fields': [[0, 0], [5, 0], [0, 5]], 'distances': [project.preview['distance']]},
    })
    report = run(request).report
    assert report['apply_allowed'], report['final_validation']
    assert report['final_validation']['sampling_converged']
    assert report['final_validation']['convergence_grid'] >= 71
    assert report['final_validation']['improvement_verified']
    assert report['verified_merit'] < report['initial_verified_merit']
    assert report['evaluations'] <= 24 and report['elapsed_seconds'] < 45.
    assert project.to_dict() == before


def test_nonconvergent_measurements_remain_unverified_and_explain_the_failure(monkeypatch):
    import studio.jitter_search as search

    class Measured:
        def __init__(self, *args):
            self.measurements = 0

        def __call__(self, project, grid, *, independent=False):
            self.measurements += 1
            return {'merit': float(grid)**2, 'residual': [float(grid)],
                    'objectives': [{'type': 'rms_spot', 'value': float(grid), 'normalized_error': float(grid)}],
                    'qualification': {'numerical': True, 'complete_conditions': True}}

    monkeypatch.setattr(search, 'Evaluator', Measured)
    request = JitterRequest.create(example(), {
        'evaluations': 24, 'seconds': 60., 'guidance': False, 'local_models': False,
        'local_learning': False, 'verification_interval': 0,
        'goals': [{'type': 'rms_spot', 'tolerance': .01}],
    })
    report = search.run(request).report
    assert not report['apply_allowed']
    assert not report['final_validation']['sampling_converged']
    assert 'converg' in report['final_validation']['reason'].lower()
    checks = report['final_validation']['checks']
    assert any('rms_spot' == item['goal'] and not item['converged'] for item in checks)
    assert len({row['grid'] for row in report['history'] if row.get('independent')}) >= 3
    assert report['evaluations'] <= 24


def test_rejected_independent_measurement_reports_its_actual_reason(monkeypatch):
    import studio.jitter_search as search

    class Measured:
        def __init__(self, *args):
            self.measurements = 0

        def __call__(self, project, grid, *, independent=False):
            self.measurements += 1
            if independent:
                raise ValueError('A selected field is blocked; fewer than three valid rays')
            return {'merit': 1., 'residual': [1.],
                    'objectives': [{'type': 'rms_spot', 'value': 1., 'normalized_error': 1.}],
                    'qualification': {'numerical': True, 'complete_conditions': True}}

    monkeypatch.setattr(search, 'Evaluator', Measured)
    request = JitterRequest.create(example(), {
        'evaluations': 24, 'seconds': 60., 'guidance': False, 'local_models': False,
        'local_learning': False, 'verification_interval': 0, 'goals': [{'type': 'rms_spot'}],
    })
    report = search.run(request).report
    assert not report['apply_allowed']
    assert 'selected field is blocked' in report['final_validation']['reason']


def test_resuming_a_verified_checkpoint_cannot_apply_without_fresh_final_validation():
    request = JitterRequest.create(example(), {
        'evaluations': 8, 'seconds': 30., 'guidance': False, 'local_models': False,
        'local_learning': False, 'verification_interval': 0,
        'goals': [{'type': 'rms_spot', 'target': 0., 'tolerance': .1}],
    })
    completed = run(request).report
    assert completed['apply_allowed'] and completed['evaluations'] == 8
    resumed = run(request, checkpoint=completed['checkpoint']).report
    assert not resumed['apply_allowed']
    assert resumed['final_validation']['sampling_converged'] is False
