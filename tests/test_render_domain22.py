"""Short rear clearance must not introduce a circular sampling-frame seam."""
import ctypes

import numpy as np
import pytest

from studio.model import Project, Surface, example
from studio.pupil_sampling import ConeDomain, device_proposal, random_coordinates
from studio.render import GPU, cpu_preview


def test_sensor_plane_cutting_bound_keeps_one_hemisphere_at_edge_pixels():
    # All origins lie in the same plane, including both sides of the sphere's
    # intersection circle x=sqrt(3). A shared pupil map must keep one frame.
    origins = np.array([[0., 0., 1.], [1.7, 0., 1.], [1.8, 0., 1.], [4., 0., 1.]])
    directions, pdf = ConeDomain(np.zeros(3), 2.).sample(
        origins, np.full(4, .25), np.full(4, .125))
    expected = np.tile([np.sqrt(7 / 32), -np.sqrt(7 / 32), -.75], (4, 1))
    np.testing.assert_allclose(directions, expected, rtol=0, atol=2e-15)
    np.testing.assert_allclose(pdf, 1 / (2 * np.pi), rtol=0, atol=1e-16)


def test_device_proposal_changes_domain_when_sensor_moves_with_no_importance_map():
    from studio.optics import packed
    p = Project(surfaces=[Surface(kind='plane', radius=0., aperture=2., material='Air')],
                materials=example().materials, sensor_distance=1.)
    surfaces = packed(p, p.wavelengths[0])
    for plane, hemisphere in [(1., True), (3., False), (2., True), (3., False)]:
        p.sensor_distance = plane
        proposal, _, radius, report = device_proposal(p, surfaces)
        assert len(proposal) == 0
        assert bool(np.isinf(radius)) is hemisphere
        assert (report['domain'] == 'sensor-facing hemisphere') is hemisphere


@pytest.mark.gpu
@pytest.mark.parametrize('plane', [1., 2.])
def test_cuda_short_clearance_samples_use_the_same_analytic_hemisphere(plane):
    width, height = 16, 12
    from studio.optics import packed
    p = Project(surfaces=[Surface(kind='plane', radius=0., aperture=2., material='Air')],
                materials=example().materials, sensor_distance=plane, sensor_width=8., sensor_height=6.)
    surfaces = packed(p, p.wavelengths[0])
    center = surfaces[-1, 22:25].copy()
    _, radial, bound, _ = device_proposal(p, surfaces)
    samples = np.empty((width * height, 7), dtype=np.float64)
    gpu = GPU()
    try:
        function = gpu.lib.image_samples_context_gpu
        ptr = ctypes.c_void_p
        function.argtypes = [ptr, ptr, ctypes.c_int, ctypes.c_int, ctypes.c_double,
                             ptr, ctypes.c_int, ctypes.c_int, ctypes.c_double,
                             ctypes.c_double, ctypes.c_double, ctypes.c_uint, ptr]
        function.restype = ctypes.c_int
        with gpu.lock:
            code = function(gpu.handle, None, 0, radial, bound, center.ctypes.data,
                            width, height, 8., 6., plane, 7, samples.ctypes.data)
        assert code == 0
        u, v = random_coordinates(len(samples), 7)
        cosine = 1 - u
        sine = np.sqrt(1 - cosine**2)
        expected = np.column_stack([sine * np.cos(2 * np.pi * v),
                                    -sine * np.sin(2 * np.pi * v), -cosine])
        np.testing.assert_allclose(samples[:, 3:6], expected, rtol=0, atol=2e-15)
        np.testing.assert_allclose(samples[:, 6], 2 * np.pi * cosine, rtol=0, atol=2e-15)
    finally:
        gpu.close()


@pytest.mark.gpu
def test_imported_scene_short_clearance_optix_matches_independent_cpu_scene():
    from studio.scene import MeshScene, render_scene
    p = Project(surfaces=[Surface(kind='plane', radius=0., aperture=2., material='Air')],
                materials=example().materials, sensor_distance=1., sensor_width=8., sensor_height=6.)
    p.preview['distance'] = 20.
    vertices = np.array([[[-400., -400., 0.], [400., -400., 0.], [0., 400., 0.]]])
    colors = np.array([[.7, .5, .3]])
    uv = np.zeros((1, 3, 2))
    scene = MeshScene(vertices, colors, uv, [None])
    cpu_scene = MeshScene(vertices, colors, uv, [None], cpu=True)
    gpu = GPU()
    try:
        assert scene.handle, scene.backend_reason
        expected = render_scene(p, cpu_scene, 33, 23, 17, device=False)
        actual, report = gpu.render_scene(p, scene, 33, 23, 17, diagnostics=True)
        assert report['backend'] == 'CUDA / OptiX device rendering'
        assert report['numerical'] == 0
        assert actual.max() > 0
        np.testing.assert_allclose(actual, expected, rtol=3e-6, atol=1e-8)
    finally:
        gpu.close()
        scene.close()
        cpu_scene.close()


@pytest.mark.gpu
@pytest.mark.parametrize('weighted', [False, True])
def test_short_clearance_reference_matches_cpu_after_sensor_and_batch_changes(weighted):
    p = Project(surfaces=[Surface(kind='plane', radius=0., aperture=2., material='Air')],
                materials=example().materials, sensor_distance=1., sensor_width=8., sensor_height=6.)
    p.preview.update(scene='Depth study', distance=20.)
    p.physics['polarization'] = weighted
    gpu = GPU()
    try:
        for plane, start, count in [(1., 0, 6), (2., 25, 5), (3., 4, 2), (1., 3, 1)]:
            p.sensor_distance = plane
            actual, report = gpu.render_samples(p, 32, 24, start, count)
            expected = np.mean([cpu_preview(p, 32, 24, index)
                                for index in range(start, start + count)], axis=0)
            np.testing.assert_allclose(actual, expected, rtol=3e-6, atol=1e-8)
            assert report['numerical'] == 0
            assert report['sample_count'] == count
    finally:
        gpu.close()
