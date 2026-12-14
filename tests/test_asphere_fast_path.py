"""Polynomial asphere roots: the certified fast path must return the first root
found by an independent bracketed solve, on the CPU and the GPU alike."""
import numpy as np
import pytest
from scipy.optimize import brentq

from studio import _core
from studio.model import example
from studio.optics import packed

COEFFICIENTS = {4: -2e-5, 5: 3e-8}  # A4 and A6 slots of the 33-double layout


def asphere(radius=40., aperture=15., conic=-.5):
    p = example('Studio singlet'); row = packed(p, p.wavelengths[0])[:1].copy()
    row[0, 1] = radius; row[0, 2] = aperture; row[0, 3] = conic; row[0, 8] = 2.
    row[0, [4, 5, 6, 7, *range(25, 33)]] = 0.
    for slot, value in COEFFICIENTS.items(): row[0, slot] = value
    row[0, 13:22] = np.eye(3).ravel(); row[0, 22:25] = 0.
    return np.ascontiguousarray(row)


def sag(s, x, y):
    # NaN outside the conic domain, where the bracketing scan finds no crossing.
    q = x * x + y * y; c = 1 / s[1]
    with np.errstate(invalid='ignore'):
        z = c * q / (1 + np.sqrt(1 - (1 + s[3]) * c * c * q))
    return z + s[4] * q * q + s[5] * q ** 3


def first_root(s, o, d, t_max=200.):
    residual = lambda t: o[2] + d[2] * t - sag(s, o[0] + d[0] * t, o[1] + d[1] * t)
    ts = np.linspace(0, t_max, 20001); values = np.array([residual(t) for t in ts])
    crossing = np.nonzero(np.signbit(values[:-1]) != np.signbit(values[1:]))[0]
    if not len(crossing): return None
    i = crossing[0]; return brentq(residual, ts[i], ts[i + 1], xtol=1e-14, rtol=1e-15)


def rays(count=400, seed=3):
    rng = np.random.default_rng(seed); s = asphere()[0]
    r = 14 * np.sqrt(rng.uniform(size=count)); phi = rng.uniform(0, 2 * np.pi, count)
    targets = np.column_stack([r * np.cos(phi), r * np.sin(phi), sag(s, r * np.cos(phi), r * np.sin(phi))])
    origins = np.column_stack([rng.uniform(-8, 8, count), rng.uniform(-8, 8, count), np.full(count, -30.)])
    directions = targets - origins; directions /= np.linalg.norm(directions, axis=1)[:, None]
    return np.ascontiguousarray(origins), np.ascontiguousarray(directions)


def test_hits_match_an_independent_bracketed_root():
    s = asphere(); o, d = rays()
    result = _core.trace(s, o, d, float('nan'))
    for i in range(len(o)):
        t = first_root(s[0], o[i], d[i]); assert t is not None and result[i, 8] == 1
        np.testing.assert_allclose(result[i, :3], o[i] + d[i] * t, rtol=0, atol=1e-9)


def test_a_ray_crossing_the_cap_twice_returns_the_nearer_crossing():
    # Travelling across a curved cap, the line meets the surface twice inside
    # the search range; the first crossing is the physical hit.
    s = asphere(); o = np.array([[-30., 0., 1.]]); d = np.array([[1., 0., .002]]); d /= np.linalg.norm(d)
    t = first_root(s[0], o[0], d[0])
    result = _core.trace(s, o, d, float('nan'))
    assert result[0, 8] == 1 and result[0, 0] < 0
    np.testing.assert_allclose(result[0, :3], o[0] + d[0] * t, rtol=0, atol=1e-9)


@pytest.mark.gpu
def test_gpu_and_cpu_agree_on_asphere_hits():
    from studio.render import GPU
    s = asphere(); o, d = rays(2000, 5)
    cpu = _core.trace(s, o, d, float('nan'))
    gpu = GPU()
    try:
        device = gpu.trace_diagnostic(s, o, d)
    finally:
        gpu.close()
    assert np.array_equal(device[:, 8], cpu[:, 8])
    hit = cpu[:, 8] == 1
    np.testing.assert_allclose(device[hit, :3], cpu[hit, :3], rtol=0, atol=1e-9)


@pytest.mark.parametrize('origin,direction', [((0., 0., -30.), (0., 0., 1.)), ((5., 3., 20.), (0., -.1, -1.))])
def test_axial_and_reversed_rays_hit_where_the_sag_says(origin, direction):
    s = asphere(); o = np.array([origin]); d = np.array([direction]); d /= np.linalg.norm(d)
    result = _core.trace(s, o, d, float('nan'))
    assert result[0, 8] == 1
    x, y, z = result[0, :3]; assert abs(z - sag(s[0], x, y)) < 1e-9
