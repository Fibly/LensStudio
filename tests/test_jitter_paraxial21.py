"""Literal optical systems constrain the optional model residual prior."""
import numpy as np
import pytest

from studio.jitter_descriptor import descriptor, physical
from studio.model import Material, Project, Surface


def planes():
    return Project(surfaces=[Surface(kind='plane', radius=0., thickness=5., aperture=3., material='Air'),
                             Surface(kind='stop', radius=0., thickness=5., aperture=2., material='Air'),
                             Surface(kind='plane', radius=0., thickness=0., aperture=3., material='Air')],
                   materials={'Air': Material('Air', coefficients=[1.])}, sensor_distance=5.)


def test_finite_object_stop_mapping_has_known_rms_and_chief_position():
    from studio.jitter_paraxial_prior import transformed_prior
    p = planes()
    c = {'distance': 20., 'field': [2., -1.], 'wavelength': .5875618, 'zoom': 0.}
    row = physical(transformed_prior(descriptor(p, c)[None]))[0]
    # At z=5 the pupil magnification is 25/20; at the image it is 35/20.
    assert row[0] == pytest.approx(2. * .995 * 1.4 / np.sqrt(2), rel=2e-6)
    np.testing.assert_allclose(row[6:8], 8. * np.tan(np.deg2rad(c['field'])), rtol=2e-6)


def test_thick_lens_prior_uses_principal_planes_and_reference_focal_length():
    from studio.jitter_paraxial_prior import transformed_prior
    p = Project(surfaces=[Surface(radius=100., thickness=5., aperture=2., material='Glass'),
                          Surface(radius=-100., thickness=0., aperture=2., material='Air')],
                materials={'Air': Material('Air', coefficients=[1.]), 'Glass': Material('Glass', coefficients=[1.5])},
                sensor_distance=99.15966386554622)
    c = {'distance': float('inf'), 'field': [0., 0.], 'wavelength': .4861327, 'zoom': 0.}
    row = physical(transformed_prior(descriptor(p, c)[None]))[0]
    np.testing.assert_allclose(row[1:3], 100.84033613445378, rtol=2e-6)
    assert row[0] < 2e-6


def test_singular_stop_mapping_is_finite_and_does_not_modify_descriptors():
    from studio.jitter_paraxial_prior import transformed_prior
    p = planes()
    c = {'distance': float('inf'), 'field': [0., 0.], 'wavelength': .5875618, 'zoom': 0.}
    a = descriptor(p, c)[None]
    before = a.copy()
    assert np.isfinite(transformed_prior(a)).all()
    np.testing.assert_array_equal(a, before)


def test_runtime_reconstructs_physical_metrics_from_zero_learned_residual(tmp_path):
    from test_guidance_cache21 import constant_guidance
    model = constant_guidance(tmp_path)
    model.metadata.pop('target')
    model.metadata['analytic_prior'] = 'paraxial_v1'
    model.weights['y_mean'][:] = 0.
    c = {'distance': 20., 'field': [2., -1.], 'wavelength': .5875618, 'zoom': 0.}
    row = model.predict_members(descriptor(planes(), c)[None])[0, 0]
    assert row[0] == pytest.approx(2. * .995 * 1.4 / np.sqrt(2), rel=2e-6)
    np.testing.assert_allclose(row[6:8], 8. * np.tan(np.deg2rad(c['field'])), rtol=2e-6)


@pytest.mark.parametrize('metadata', [{'analytic_prior': 'unknown'},
                                   {'analytic_prior': 'paraxial_v1', 'target': 'signed fidelity delta'}])
def test_runtime_rejects_an_unknown_or_incompatible_prior(tmp_path, metadata):
    from test_guidance_cache21 import constant_guidance
    model = constant_guidance(tmp_path)
    model.metadata.update(metadata)
    with pytest.raises(ValueError, match='prior'):
        model.validate_weights()
