"""Search must explore real changes even when guidance is absent or unusable."""
import numpy as np
import pytest

from studio.jitter_contract import JitterRequest
from studio.jitter_search import run
from studio.model import Material, example
from studio.optics import focal_lengths


@pytest.mark.parametrize('seed', [0, 7, 42])
@pytest.mark.parametrize('guidance', [False, True])
def test_continuous_search_moves_and_improves_independently_verified_optics(seed, guidance):
    p = example()
    p.analysis['backend'] = 'cpu'
    p.fields = [0.]
    p.wavelengths = [.5875618]
    p.surfaces[0].radius = 55.
    before = p.to_dict()
    request = JitterRequest.create(p, {
        'seed': seed, 'evaluations': 48, 'seconds': 30.,
        'sample_grid': 7, 'validation_grid': 11,
        'guidance': guidance, 'local_models': True, 'local_learning': False,
        'verification_interval': 0,
        'variables': [{'reference': {'surface_uid': p.surfaces[0].uid, 'property': 'radius'},
                       'lower': 35., 'upper': 75.}],
        'goals': [{'type': 'rms_spot', 'target': 0., 'tolerance': .1}],
    })
    result = run(request)
    assert result.candidate().surfaces[0].radius != 55.
    assert result.report['apply_allowed']
    assert result.report['verified_merit'] < result.report['initial_verified_merit']
    validation = result.report['final_validation']
    assert validation['independent_backend'] == 'CPU'
    assert validation['sampling_converged']
    assert validation['improvement_verified']
    assert p.to_dict() == before


@pytest.mark.parametrize('seed', [0, 7, 42])
@pytest.mark.parametrize('guidance', [False, True])
def test_material_only_search_moves_to_a_physically_better_glass(seed, guidance):
    p = example()
    p.analysis['backend'] = 'cpu'
    p.fields = [0.]
    p.wavelengths = [.5875618]
    p.materials['Dense'] = Material('Dense', coefficients=[1.65])
    desired = p.clone()
    desired.surfaces[0].material = 'Dense'
    target = focal_lengths(desired)[0]
    before = p.to_dict()
    request = JitterRequest.create(p, {
        'seed': seed, 'evaluations': 32, 'seconds': 60.,
        'sample_grid': 7, 'validation_grid': 11,
        'guidance': guidance, 'local_models': True, 'local_learning': False,
        'verification_interval': 0,
        'variables': [{'reference': {'surface_uid': p.surfaces[0].uid, 'property': 'material'},
                       'choices': ['Glass', 'Dense']}],
        'goals': [{'type': 'focal_length', 'target': target, 'tolerance': 1.}],
    })
    result = run(request)
    assert result.candidate().surfaces[0].material == 'Dense'
    assert result.report['apply_allowed']
    assert result.report['verified_merit'] < 1e-16
    assert result.report['initial_verified_merit'] > 1.
    assert result.report['final_validation']['sampling_converged']
    assert p.to_dict() == before


def test_an_invalid_local_choice_tries_a_feasible_alternative(monkeypatch):
    import studio.jitter_search as search

    class Measured:
        def __init__(self, *args): pass
        def __call__(self, p, grid, **kwargs):
            # A flat objective keeps the incumbent in place, while proposals
            # still have to explore the permitted positive aperture range.
            return {'merit': 1., 'residual': [1.],
                    'objectives': [{'value': 1., 'normalized_error': 1.}],
                    'qualification': {'numerical': True, 'complete_conditions': True}}

    def rank_invalid(pool, *args):
        # An inaccurate GP prefers a negative aperture when one is present.
        return int(np.argmin([point[0] for _, point in pool])), 'Local GP trust region', 0, len(pool)

    monkeypatch.setattr(search, 'Evaluator', Measured)
    monkeypatch.setattr(search.GuidanceBudget, 'permit', lambda *args: True)
    monkeypatch.setattr(search, 'rank_pool', rank_invalid)
    p = example()
    p.surfaces[0].aperture = .01
    request = JitterRequest.create(p, {
        'evaluations': 64, 'seconds': 60., 'guidance': False,
        'local_models': True, 'local_learning': False, 'verification_interval': 0,
        'variables': [{'reference': {'surface_uid': p.surfaces[0].uid, 'property': 'aperture'},
                       'lower': -.5, 'upper': 1.}],
        'goals': [{'type': 'rms_spot'}],
    })
    report = run(request).report
    assert report['local_ranked_proposals'] > 0
    records = report['checkpoint']['records'][1:]
    failed_guidance = [r for r in records if r['method'] == 'Infeasible proposal']
    assert not failed_guidance, 'Invalid guidance must not measure the unchanged incumbent'
    assert report['apply_allowed']
    assert not report['final_validation']['improvement_verified']


def test_invalid_bounded_local_steps_do_not_abort_the_search(monkeypatch):
    import studio.jitter_search as search

    class Measured:
        def __init__(self, *args): pass
        def __call__(self, p, grid, **kwargs):
            return {'merit': 1., 'residual': [1.],
                    'objectives': [{'value': 1., 'normalized_error': 1.}],
                    'qualification': {'numerical': True, 'complete_conditions': True}}

    monkeypatch.setattr(search, 'Evaluator', Measured)
    p = example()
    request = JitterRequest.create(p, {
        'evaluations': 24, 'seconds': 60., 'guidance': False,
        'local_models': False, 'local_learning': False, 'verification_interval': 0,
        'variables': [{'reference': {'surface_uid': p.surfaces[0].uid, 'property': 'aperture'},
                       'lower': -.5, 'upper': -.1}],
        'goals': [{'type': 'rms_spot'}],
    })
    result = run(request)
    assert result.candidate().to_dict() == p.to_dict()
    assert result.report['apply_allowed']
    assert not result.report['final_validation']['improvement_verified']
    assert len(result.report['checkpoint']['records']) == 1
    assert all(not row['qualified'] for row in result.report['history']
               if row['method'] in ('Infeasible proposal', 'Local least squares'))


def test_a_single_material_choice_does_not_claim_successful_search_steps():
    p = example()
    p.analysis['backend'] = 'cpu'
    request = JitterRequest.create(p, {
        'evaluations': 16, 'seconds': 60., 'guidance': False,
        'local_models': False, 'local_learning': False, 'verification_interval': 0,
        'sample_grid': 7, 'validation_grid': 11,
        'conditions': {'fields': [[0, 0]], 'wavelengths': [.5875618]},
        'variables': [{'reference': {'surface_uid': p.surfaces[0].uid, 'property': 'material'},
                       'choices': ['Glass']}],
        'goals': [{'type': 'focal_length', 'target': 40., 'tolerance': 1.}],
    })
    report = run(request).report
    assert len(report['checkpoint']['records']) == 1
    assert report['rejections']
    assert report['apply_allowed']
    assert not report['final_validation']['improvement_verified']

