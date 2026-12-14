"""Polynomial asphere isolation at the edges of its search region and inputs."""
import numpy as np

from studio import _core
from studio.model import example
from studio.optics import packed


def surface(radius=0., aperture=1., conic=0., a4=0.):
    p = example('Studio singlet'); row = packed(p, p.wavelengths[0])[:1].copy()
    row[0, 1] = radius; row[0, 2] = aperture; row[0, 3] = conic; row[0, 8] = 2.
    row[0, [4, 5, 6, 7, *range(25, 33)]] = 0.; row[0, 4] = a4
    row[0, 10] = row[0, 11] = 1.
    row[0, 13:22] = np.eye(3).ravel(); row[0, 22:25] = 0.
    return np.ascontiguousarray(row)


def trace(s, origin, direction, clip):
    return _core.trace_detailed(s, np.array([origin], float), np.array([direction], float), float('nan'), False, clip)[0]


def test_unclipped_search_finds_a_first_root_in_the_corner_of_its_box():
    # z = r^4 / 2^40 on a flat base: the line meets it at t = 0.1032 and again
    # at 0.7458. The first crossing lies outside the disc the old sag bound
    # covered, in a corner of the square search box.
    s = surface(aperture=128., a4=2.**-40); origin = np.array([1024., 1024., 3.]); direction = np.array([-1024., -1024., -4.])
    ray = trace(s, origin, direction, False)
    assert ray[9] == 0
    np.testing.assert_allclose(ray[:3], origin + direction * 0.103209787235572572813, rtol=0, atol=1e-9)


def test_an_aperture_whose_square_underflows_admits_nothing():
    s = surface(aperture=2.**-600, a4=1.)
    ray = trace(s, [2.**-600, 2.**-600, -1.], [0., 0., 1.], True)
    assert ray[8] == 0 and ray[9] == 1


def test_no_root_is_accepted_outside_the_conic_domain():
    # The discriminant is -2^-60 along the whole line; rounding the radial
    # coordinate would put the line on the domain edge.
    s = surface(radius=2.**-100, aperture=1., a4=1.)
    ray = trace(s, [2.**-100, 2.**-130, -1.], [0., 0., 1.], False)
    assert ray[8] == 0 and ray[9] != 0


def test_ordinary_aspheres_still_hit_where_they_did():
    s = surface(radius=40., aperture=15., conic=-.5, a4=-2e-5)
    rng = np.random.default_rng(11); count = 200
    origins = np.column_stack([rng.uniform(-8, 8, count), rng.uniform(-8, 8, count), np.full(count, -30.)])
    directions = np.column_stack([rng.uniform(-.1, .1, count), rng.uniform(-.1, .1, count), np.ones(count)])
    for clip in (True, False):
        rays = _core.trace_detailed(s, origins, directions, float('nan'), False, clip)
        assert np.all(rays[:, 9] == 0)
        x, y, z = rays[:, 0], rays[:, 1], rays[:, 2]; q = x * x + y * y; c = 1 / 40.
        sag = c * q / (1 + np.sqrt(1 - .5 * c * c * q)) - 2e-5 * q * q
        np.testing.assert_allclose(z, sag, rtol=0, atol=1e-9)
