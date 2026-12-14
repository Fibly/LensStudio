"""Optional ranking must handle selected spectral groups without empty work."""
import warnings

import pytest

from studio.jitter_contract import JitterRequest
from studio.model import example
from test_guidance_cache21 import constant_guidance


@pytest.mark.parametrize('selector', [
    {'fields': [[0., 0.]]},
    {'zooms': [0.]},
    {'distances': [2000.]},
])
@pytest.mark.parametrize('kind,merit', [
    ('chromatic_displacement', 3.0246666538899163),
    ('polychromatic_rms', 4.756166663472479),
])
def test_selected_spectral_groups_skip_unselected_conditions(tmp_path, selector, kind, merit):
    model = constant_guidance(tmp_path)
    # This literal model has RMS=2, feasibility=1, and centroid_x=5*sinh(wave).
    # With selected waves .4 and .7, the centroid separation is 1.739156880 mm.
    model.weights['skip_0'][-4, 6] = 1.
    p = example()
    settings = JitterRequest.create(p, {
        'conditions': {'fields': [[0., 0.], [4., 0.]], 'zooms': [0., .5],
                       'distances': [1000., 2000.], 'wavelengths': [.4, .55, .7]},
        'goals': [{'type': kind, 'target': 0., 'tolerance': 1.,
                   'selector': {**selector, 'wavelengths': [.4, .7]}}],
    }).settings
    # Empty unselected groups used to raise (chromatic) or emit invalid/empty
    # mean warnings (polychromatic) before the selector was applied.
    with warnings.catch_warnings():
        warnings.simplefilter('error', RuntimeWarning)
        score = model.rank(p, settings)
    assert score == pytest.approx(merit, rel=2e-6)

