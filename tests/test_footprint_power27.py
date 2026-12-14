"""An affine footprint with linear transport must keep its spatial gradient."""
import numpy as np
import pytest


def input_and_reference():
    # Sensor coordinates (0,0), (4,0), (0,4); launch measure 1.
    # P(u,v)=1+2u+3v. The constant-Jacobian sensor density is P/8.
    rays = np.zeros((3, 11))
    rays[:, :2] = [[2., -2.], [-2., -2.], [2., 2.]]
    rays[:, 7], rays[:, 8] = [1., 3., 4.], 1.
    expected = np.zeros((4, 4, 3))
    for y in range(4):
        for x in range(4):
            if x+y <= 2:
                expected[y, x] = (1+.5*(x+.5)+.75*(y+.5))/8
            elif x+y == 3:
                expected[y, x] = .5*(1+.5*(x+1/3)+.75*(y+1/3))/8
    np.testing.assert_allclose(expected.sum((0, 1)), 8/3, rtol=0, atol=1e-15)
    return rays, np.array([[0, 1, 2]], np.int32), np.ones(1), expected


def test_cpu_footprint_integrates_linear_power_over_each_pixel():
    from studio import _core
    rays, triangles, areas, expected = input_and_reference()
    image = _core.raster_footprints(rays[None], triangles, areas, np.ones(3), 4, 4, 4., 4.)
    np.testing.assert_allclose(image, expected, rtol=2e-7, atol=2e-8)


def test_cpu_faint_footprints_survive_accumulation_after_a_bright_one():
    from studio import _core
    rays, triangles, areas, _ = input_and_reference()
    data = np.repeat(rays[None], 4097, axis=0)
    data[:, :, 7] = 1e-8
    data[0, :, 7] = 1.
    image = _core.raster_footprints(data, triangles, areas, np.ones(3), 4, 4, 4., 4.)
    np.testing.assert_allclose(image.sum((0, 1), dtype=float), 1+4096e-8, rtol=2e-7, atol=1e-9)


@pytest.mark.parametrize('line', [False, True])
def test_affine_linear_power_control_variate_cancels_sample_by_sample(line):
    from studio.pushforward import MeshTerm, residual_from_rays
    rays, triangles, areas, _ = input_and_reference()
    if line:
        rays[:, 0] = .5
    bary = np.array([[.8, .1, .1], [.1, .8, .1], [.1, .1, .8]])
    samples = np.zeros((len(bary), 11))
    samples[:, :2] = bary@rays[:, :2]
    samples[:, 7] = bary@rays[:, 7]
    samples[:, 8] = 1.
    term = MeshTerm.from_rays(rays, np.ones(3), triangles, areas, np.ones(3), None)
    residual, _ = residual_from_rays(samples, np.ones(3), (np.zeros(len(bary), int), bary),
                                     term, np.ones(3), 4, 4, 4., 4.)
    np.testing.assert_allclose(residual, 0., rtol=0, atol=1e-14)


@pytest.mark.parametrize('backend', ['cpu', pytest.param('cuda', marks=pytest.mark.gpu)])
@pytest.mark.parametrize('clipped', [False, True])
def test_linear_power_on_a_line_caustic_has_the_analytic_row_integrals(backend, clipped):
    from studio import _core
    # x is constant, y = 4*v (or 8*v with sensor clipping). Integrating
    # P=1+2*u+3*v over u in [0,1-v] gives 2-2*v*v.
    rays, triangles, areas, _ = input_and_reference()
    rays[:, :2] = [[.5, -2.], [.5, -2.], [.5, 6. if clipped else 2.]]
    edges = np.arange(5)/(8 if clipped else 4)
    primitive = 4*edges-4*edges**3/3
    expected = np.zeros((4, 4, 3))
    expected[:, 1, :] = np.diff(primitive)[:, None]
    if backend == 'cpu':
        image = _core.raster_footprints(rays[None], triangles, areas, np.ones(3), 4, 4, 4., 4.)
    else:
        from studio.model import example
        from studio.render import GPU
        p = example()
        p.sensor_width = p.sensor_height = 4.
        g = GPU()
        try:
            image = g.raster_footprints(p, rays, triangles, areas, np.ones(3), 4, 4)
        finally:
            g.close()
    np.testing.assert_allclose(image, expected, rtol=2e-7, atol=2e-8)


@pytest.mark.gpu
def test_gpu_footprint_integrates_linear_power_over_each_pixel():
    from studio.model import example
    from studio.render import GPU
    rays, triangles, areas, expected = input_and_reference()
    p = example()
    p.sensor_width = p.sensor_height = 4.
    g = GPU()
    try:
        image = g.raster_footprints(p, rays, triangles, areas, np.ones(3), 4, 4)
        np.testing.assert_allclose(image, expected, rtol=2e-7, atol=2e-8)
    finally:
        g.close()
