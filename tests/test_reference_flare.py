"""Reference flare integrates traced pupil cells while preserving point-bin oracles."""
import threading
from unittest.mock import patch

import numpy as np
import pytest

import studio.render as render
from studio.model import example


def render_affine(*, scale=4., offset=0., blocked=False, focused=False, samples=2048, seed=0, waves=None,
                  paths=None, reconstruct=True, cancel=None):
    p = example(); p.sensor_width = p.sensor_height = 12.; p.surfaces[0].aperture = 4.
    p.wavelengths = [.5875618] if waves is None else waves

    def rays(project, origins, directions, path, wavelength, gpu=None, s=None):
        r = np.zeros((len(origins), 9))
        r[:, :2] = offset if focused else origins[:, :2] * scale + offset
        r[:, 7] = 1.; r[:, 8] = not blocked
        return r

    def detailed(project, surfaces, origins, directions, plane, **kwargs):
        r = np.zeros((len(origins), 11)); r[:, :9] = rays(project, origins, directions, [], .5875618)
        return r, None, None

    with patch.object(render, 'path_trace', side_effect=rays), \
            patch('studio.optics.system_trace', side_effect=detailed), \
            patch('studio.flare_preview.source_projection', return_value={'status': 'on_sensor'}):
        options = {} if reconstruct is None else {'reconstruct': reconstruct}
        return render.physical_flare(p, 64, 64, samples=samples, seed=seed,
                                     selected=[(1, 0)] if paths is None else paths, cancel=cancel, **options)


def test_extended_ghost_integrates_pixels_and_preserves_flux():
    image, _ = render_affine()
    # Incident disk radius 4 magnified 4 times: density 1/(pi*16**2).
    expected = 1 / (256 * np.pi)
    assert np.any(image > 0, axis=2).mean() > .99
    np.testing.assert_allclose(image, expected, rtol=2e-5, atol=1e-10)
    np.testing.assert_allclose(image.sum((0, 1), dtype=np.float64) * 144 / 4096, 144 / (256 * np.pi), rtol=2e-5)


def test_point_estimator_remains_available_for_independent_comparisons():
    image, _ = render_affine(reconstruct=None)
    assert np.any(image > 0, axis=2).mean() < .2


def test_focused_ghost_keeps_its_energy_and_stays_compact():
    image, _ = render_affine(focused=True)
    assert np.count_nonzero(np.any(image > 0, axis=2)) == 1
    np.testing.assert_allclose(image.sum((0, 1), dtype=np.float64) * 144 / 4096, 1., rtol=1e-3)


@pytest.mark.parametrize('options', [{'blocked': True}, {'offset': 100.}, {'paths': []}])
def test_blocked_off_sensor_and_empty_paths_stay_black(options):
    image, _ = render_affine(**options)
    assert np.isfinite(image).all() and not np.any(image)


def test_all_selected_paths_and_wavelengths_contribute():
    image, _ = render_affine(waves=[.4861327, .5875618, .6562725], paths=[(1, 0), (1, 0, 1, 0)])
    np.testing.assert_allclose(image, 2 / (256 * np.pi), rtol=2e-5, atol=1e-10)


@pytest.mark.parametrize('samples', [1, 2, 3])
def test_small_budgets_remain_finite(samples):
    image, _ = render_affine(samples=samples)
    assert image.shape == (64, 64, 3) and np.isfinite(image).all() and image.min() >= 0


def test_seed_repeats_exactly():
    a, _ = render_affine(seed=7); b, _ = render_affine(seed=7)
    np.testing.assert_array_equal(a, b)


def test_cancelled_render_stops():
    cancel = threading.Event(); cancel.set()
    with pytest.raises(InterruptedError):
        render_affine(cancel=cancel)
