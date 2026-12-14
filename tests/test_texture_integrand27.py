"""Exact launch-preimage texture integrand: integral of bilinear L(UV) x linear P over the
part of a launch triangle whose sensor image falls inside a pixel box (independent
references: tests/fixtures/texture-integrand27)."""
from pathlib import Path

import numpy as np
import pytest

from studio import _core

FIXTURES = Path(__file__).parent / 'fixtures' / 'texture-integrand27'
CASES = ('polynomial', 'polynomial_clockwise', 'black', 'constant_hdr', 'single_texel_inside', 'single_texel_complement',
         'checker_8x8_diagonal', 'checker_8x8_complement', 'checker_256x192_diagonal', 'checker_256x192_complement')
EVERYWHERE = (-1e9, 1e9, -1e9, 1e9)


def launch_integral(triangle, texture, power=(1., 1., 1.), sensor=None, rect=EVERYWHERE, outside=(0., 0., 0.), prefix=True):
    """Integral over launch UV (texel = (u (w - 1), v (h - 1)), rows follow v)."""
    triangle = np.ascontiguousarray(triangle, float)
    h, w = texture.shape[:2]
    affine = np.array([w - 1., 0., 0., h - 1., 0., 0., *outside])
    sensor = triangle if sensor is None else np.ascontiguousarray(sensor, float)
    twice = _core.launch_texture_integral(sensor, np.array(rect, float), np.array(power, float), triangle,
                                          np.ascontiguousarray(texture, float), affine, prefix)
    (ax, ay), (bx, by), (cx, cy) = triangle
    return twice * abs((bx - ax) * (cy - ay) - (by - ay) * (cx - ax)) / 2


@pytest.mark.parametrize('prefix', [True, False])
@pytest.mark.parametrize('name', CASES)
def test_whole_triangle_integrals_match_the_exact_reference(name, prefix):
    z = np.load(FIXTURES / 'exact.npz')
    expected = z[name + '_expected']
    got = launch_integral(z[name + '_triangle'], z[name + '_texture'], prefix=prefix)
    assert np.allclose(got, expected, rtol=1e-11, atol=1e-14 * max(1., np.abs(expected).max()))


def test_whole_triangle_with_linear_power_matches():
    z = np.load(FIXTURES / 'weighted.npz')
    got = launch_integral(z['triangle_uv'], z['texture'], z['vertex_power'])
    assert np.allclose(got, z['whole_triangle_integral_rgb'], rtol=1e-13, atol=0)


@pytest.mark.parametrize('prefix', [True, False])
@pytest.mark.parametrize('key', ['affine', 'line'])
def test_pixel_preimages_of_affine_and_rank_one_maps_match(key, prefix):
    z = np.load(FIXTURES / 'weighted.npz')
    grid = np.array([[launch_integral(z['triangle_uv'], z['texture'], z['vertex_power'], z[key + '_sensor_pixels'],
                                      (x, x + 1., y, y + 1.), prefix=prefix) for x in range(4)] for y in range(4)])
    reference = z[key + '_launch_integral_rgb']
    assert np.abs(grid - reference).max() <= 1e-13 * np.abs(reference).max()
    # A rank-1 (line) image needs no inverse Jacobian: the pixel masses still partition the whole.
    assert np.allclose(grid.sum((0, 1)), z['whole_triangle_integral_rgb'], rtol=1e-12)


def test_constant_surround_adds_the_outside_area_exactly():
    texture = np.zeros((3, 3, 3))
    # Launch triangle reaching outside the unit texture square: area outside x surround.
    triangle = np.array([[-.5, -.5], [1.5, -.5], [-.5, 1.5]])
    got = launch_integral(triangle, texture, outside=(.025, .5, 2.))
    inside = .5  # part of [0,1]^2 with u + v <= 1
    assert np.allclose(got, np.array([.025, .5, 2.]) * (2. - inside), rtol=1e-13)


def test_invalid_textures_are_refused():
    tri = np.array([[0., 0.], [1., 0.], [0., 1.]])
    with pytest.raises(Exception):
        launch_integral(tri, -np.ones((3, 3, 3)))
    with pytest.raises(Exception):
        launch_integral(tri, np.ones((1, 3, 3)))
    with pytest.raises(ValueError, match='invertible'):
        _core.launch_texture_integral(tri, np.array(EVERYWHERE), np.ones(3), tri, np.ones((3, 3, 3)),
                                      np.array([1., 2., 2., 4., 0, 0, 0, 0, 0]))


def test_prefix_runs_equal_cell_clipping_and_partition_the_whole():
    """Full-cell runs from row prefix moments against exact per-cell clipping, on random
    triangles over a texture wide enough to form long runs, with a constant surround."""
    rng = np.random.default_rng(27)
    texture = rng.uniform(0, 2, (41, 57, 3))
    worst = 0.
    for _ in range(60):
        triangle = rng.uniform(-.2, 1.2, (3, 2))
        sensor = triangle @ rng.uniform(-6, 6, (2, 2)) + rng.uniform(-2, 2, 2)
        power = rng.uniform(.1, 1, 3)
        outside = (.025, .5, 0.)
        whole = launch_integral(triangle, texture, power, sensor, outside=outside)
        assert np.allclose(whole, launch_integral(triangle, texture, power, sensor, outside=outside, prefix=False),
                           rtol=1e-11, atol=0)
        lo, hi = np.floor(sensor.min(0)).astype(int), np.ceil(sensor.max(0)).astype(int)
        parts = sum(launch_integral(triangle, texture, power, sensor, (x, x + 1., y, y + 1.), outside)
                    for x in range(lo[0], hi[0]) for y in range(lo[1], hi[1]))
        worst = max(worst, np.abs(parts - whole).max() / np.abs(whole).max())
    assert worst < 1e-11
