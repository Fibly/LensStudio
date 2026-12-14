"""Point-sampled flare deposits only rays that land on the sensor.

The sensor is 12 x 8 mm on a 64 x 40 image. Every launched ray of the single
path reaches the same image point with unit power, so the flux integrated over
the sensor is exactly 1 per channel when the point is on the sensor and exactly
0 when it is off it (spectral weights are normalized for equal-energy white).
"""
import numpy as np
import pytest

from studio.model import example
from studio.render import physical_flare, sensor_pixels

WIDTH, HEIGHT, SW, SH = 64, 40, 12., 8.
BIG = np.finfo(np.float64).max


@pytest.fixture
def point_at(monkeypatch):
    monkeypatch.setattr('studio.flare_preview.source_projection', lambda *args: {'status': 'on_sensor'})

    def render(x, y):
        def trace(p, o, d, path, wavelength, gpu=None, s=None):
            rays = np.zeros((len(o), 9))
            rays[:, 0], rays[:, 1], rays[:, 7], rays[:, 8] = x, y, 1., 1.
            return rays
        monkeypatch.setattr('studio.render.path_trace', trace)
        p = example()
        p.sensor_width, p.sensor_height = SW, SH
        image, metrics = physical_flare(p, WIDTH, HEIGHT, samples=64, seed=0)
        return image.astype(float).sum((0, 1)) * SW * SH / (WIDTH * HEIGHT), metrics
    return render


# Column u = (1/2 - x/w) W and row v = (1/2 + y/h) H; pixels cover [0, W) x [0, H).
OFF_SENSOR = [
    (6.075, 0.),    # u = -0.4: truncation toward zero used to bin it in column 0
    (-6.075, 0.),   # u = 64.4
    (0., -4.05),    # v = -0.25
    (0., 4.05),     # v = 40.25
    (6., 0.),       # u = 0 exactly is the first column; x = 6 + tiny is not
    (1e300, 0.),    # far finite coordinates must not overflow an integer cast
    (0., -1e300),
    (BIG, 0.), (-BIG, 0.), (0., BIG), (0., -BIG),  # nor the pixel scaling itself
]
ON_SENSOR = [(5.99, 0.), (-5.99, 0.), (0., 3.99), (0., -3.99), (0., 0.)]


@pytest.mark.parametrize('x,y', [(6. + 1e-9, 0.)] + [c for c in OFF_SENSOR if c != (6., 0.)])
def test_rays_beyond_any_sensor_edge_deposit_no_flux(point_at, x, y):
    flux, metrics = point_at(x, y)
    np.testing.assert_array_equal(flux, 0.)
    assert metrics[0]['energy'] == 0. and metrics[0]['valid_rays'] == 0


def test_sensor_pixels_rejects_extreme_and_nonfinite_points_without_floating_point_errors():
    x = np.array([BIG, -BIG, 0., 0., np.inf, np.nan, 6.075, 5.99, 0.])
    y = np.array([0., 0., BIG, -BIG, 0., 0., 0., 0., 3.99])
    with np.errstate(all='raise'):
        column, row, inside = sensor_pixels(x, y, SW, SH, WIDTH, HEIGHT)
    assert inside.tolist() == [False] * 7 + [True, True]
    # u = (1/2 - 5.99/12) * 64 = 0.0533 -> column 0; v = (1/2 + 3.99/8) * 40 = 39.95 -> row 39.
    assert column[7] == 0 and row[7] == 20 and column[8] == 32 and row[8] == 39


@pytest.mark.parametrize('x,y', ON_SENSOR + [(6., 0.)])
def test_rays_on_the_sensor_keep_their_complete_flux(point_at, x, y):
    flux, metrics = point_at(x, y)
    np.testing.assert_allclose(flux, 1., rtol=1e-6)
    assert metrics[0]['energy'] == pytest.approx(1.)
    assert metrics[0]['valid_rays'] == 64 * 3
