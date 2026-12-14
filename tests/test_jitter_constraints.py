"""Jitter geometry limits: analytic slopes, a measured starting design and starting-design limits."""
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from studio.design import manufacturing_check, steepest_surface
from studio.model import Surface, example


def lens(radius=10., aperture=6., kind='sphere', **extra):
    p = example(); p.analysis['backend'] = 'cpu'; p.fields = [0.]; p.wavelengths = [.5875618]
    p.surfaces = [Surface(radius, 25., aperture, 'Glass', kind, uid='front', **extra),
                  Surface(0., 0., aperture, 'Air', 'plane', uid='back')]
    return p


@pytest.mark.parametrize('radius', [10., -10.])
def test_slope_limit_names_surface_measurement_and_limit(radius):
    p = lens(radius)
    manufacturing_check(p, {'max_surface_slope': .751})
    with pytest.raises(ValueError, match=r'surface 1 slope 0\.75, limit 0\.749'):
        manufacturing_check(p, {'max_surface_slope': .749})


def test_aperture_at_the_sphere_edge_needs_no_samples_outside_it():
    manufacturing_check(lens(aperture=9.99995), {'max_surface_slope': 317.})


def test_flat_cylinder_and_asphere_slopes():
    for kind in ('plane', 'stop'):
        manufacturing_check(lens(0., kind=kind), {'max_surface_slope': 0.})
    for p, passing, failing in ((lens(kind='cylinder', angle=45.), .751, .749),
                                (lens(0., 2., 'asphere', coefficients=[.01] + [0.] * 11), .321, .319)):
        limits = {'max_surface_slope': passing, 'max_asphere_departure_mm': .2}
        manufacturing_check(p, limits)
        with pytest.raises(ValueError):
            manufacturing_check(p, {**limits, 'max_surface_slope': failing})


def test_aperture_outside_the_sag_domain_names_the_surface():
    with pytest.raises(ValueError, match='Surface 1.*outside real sag domain'):
        manufacturing_check(lens(aperture=10.01), {})


def test_steepest_surface_matches_the_spherical_formula():
    slope, surface = steepest_surface(lens(10., 8.))
    assert surface == 1 and slope == pytest.approx(8 / np.sqrt(100 - 64), rel=1e-9)


def test_a_starting_design_outside_the_limits_ends_the_run_after_one_measurement():
    from studio.jitter_contract import JitterRequest
    from studio.jitter_metrics import Evaluator
    from studio.jitter_search import run
    p = lens(aperture=8.); before = p.to_dict()
    request = JitterRequest.create(p, {'evaluations': 8, 'seconds': 10., 'sample_grid': 7, 'validation_grid': 11,
                                       'guidance': False, 'local_models': False, 'local_learning': False,
                                       'goals': [{'type': 'rms_spot'}]})
    evaluator = Evaluator(request.settings)
    with patch('studio.runtime.user_directory', return_value=Path('__unused_jitter_profile__')), \
            patch('studio.jitter_search.Evaluator', return_value=evaluator):
        with pytest.raises(ValueError, match=r'starting design does not meet.*surface 1 slope 1\.333.*limit 1'):
            run(request)
    assert evaluator.measurements == 1 and p.to_dict() == before
