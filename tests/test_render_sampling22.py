"""Continuous pupil frames and valid proposal distributions across the sensor."""
import ctypes

import numpy as np
import pytest

from studio.pupil_sampling import ConeDomain, ImportanceDistribution, device_proposal, domain, random_coordinates, sensor_origins


@pytest.mark.parametrize('azimuth', [0., .7, 1.4, 2.1, 2.8, 3.5, 4.2, 4.9])
def test_adjacent_sensor_positions_do_not_rotate_pupil_samples_at_helper_threshold(azimuth):
    # The sphere lies entirely in front of this sensor plane. Crossing an
    # arbitrary helper-axis threshold must not rotate identical pupil samples.
    crossing = 3 * np.sqrt(1 / .9**2 - 1)
    radius = crossing + np.array([-1e-8, 1e-8])
    origins = np.column_stack([radius * np.cos(azimuth), radius * np.sin(azimuth), [3., 3.]])
    directions, pdf = ConeDomain(np.zeros(3), 1.).sample(origins, [.25, .25], [.125, .125])
    assert np.linalg.norm(directions[1] - directions[0]) < 1e-6
    np.testing.assert_allclose(pdf[1], pdf[0], rtol=1e-8)


@pytest.mark.parametrize('field_conditioned', [False, True])
def test_last_cdf_cell_cannot_send_a_sensor_facing_ray_outside_its_hemisphere(field_conditioned):
    # Cumulative addition and division by the separately rounded cell mass can
    # reconstruct 1.000000000000593 rather than the last half-open radial cell.
    weights = np.random.default_rng(3).random(2048)**5
    if field_conditioned:
        weights = np.tile(weights, (117, 1))
    importance = ImportanceDistribution(weights, 128, (8., 6.) if field_conditioned else None)
    directions, pdf = ConeDomain(np.zeros(3), 2.).sample(
        np.array([[0., 0., 1.]]), [np.nextafter(1., 0.)], [np.nextafter(1., 0.)], importance)
    assert directions[0, 2] < 0, 'The final sampled cell must stay inside the facing hemisphere'
    assert np.isfinite(directions).all() and np.isfinite(pdf).all() and np.all(pdf > 0)
    np.testing.assert_allclose(np.linalg.norm(directions, axis=1), 1., rtol=0, atol=3e-15)


def test_importance_rejects_a_field_with_no_normalizable_probability():
    weights = np.ones((117, 4))
    weights[53] = 0.
    with pytest.raises(ValueError, match='positive'):
        ImportanceDistribution(weights, 1, (8., 6.))


@pytest.mark.parametrize('field_conditioned', [False, True])
def test_large_finite_importance_weights_normalize_without_overflow(field_conditioned):
    weights = np.array([1e308, 1e308, 5e307])
    expected = np.array([.4, .4, .2])
    if field_conditioned:
        weights = np.tile([1., 1., .5], (117, 1))
        weights[58] = [1e308, 1e308, 5e307]
        expected = np.tile(expected, (117, 1))
    distribution = ImportanceDistribution(weights, 1, (8., 6.) if field_conditioned else None)
    np.testing.assert_allclose(distribution.probabilities, expected, rtol=2e-15, atol=0)
    np.testing.assert_allclose(distribution.probabilities.sum(axis=-1), 1., rtol=0, atol=2e-15)
    assert np.isfinite(distribution.probabilities).all()


@pytest.mark.parametrize('cell,count,lower,upper,middle', [
    (0, 1, 0., 1., .5),
    (0, 3, 0., 1 / 3, 1 / 6),
    (1, 3, 1 / 3, 2 / 3, .5),
    (2, 3, 2 / 3, 1., 5 / 6),
    (15, 16, 15 / 16, 1., 31 / 32),
    (127, 128, 127 / 128, 1., 255 / 256),
])
def test_final_cell_coordinates_remain_half_open_after_bin_offset(cell,count,lower,upper,middle):
    from studio.pupil_sampling import _cell_coordinate
    fractions = np.array([-1e-12, 0., np.nextafter(0., 1.), .5,
                          np.nextafter(1., 0.), 1., np.nextafter(1., np.inf), 1 + 1e-10])
    actual = _cell_coordinate(np.full(len(fractions), cell), count, fractions)
    assert np.all(actual >= lower) and np.all(actual < upper)
    assert actual[1] == lower
    assert actual[3] == middle


@pytest.mark.parametrize('field_conditioned', [False, True])
def test_cdf_exact_and_adjacent_endpoints_keep_valid_pdf_and_rays(field_conditioned):
    # An exact binary CDF gives independent boundary expectations. Side='right'
    # places .5 in radial cell one, while the previous representable value is
    # still in radial cell zero. Both azimuthal endpoints remain admissible.
    boundaries = np.array([.25, .5, .75])
    u = np.concatenate([[0.], np.nextafter(boundaries, 0.), boundaries,
                        np.nextafter(boundaries, 1.), [np.nextafter(1., 0.)]])
    u = np.repeat(u, 3)
    v = np.tile([0., np.nextafter(1., 0.), 1.], len(u) // 3)
    origins = np.tile([0., 0., 1.], (len(u), 1))
    probabilities = np.ones((117, 4) if field_conditioned else 4)
    importance = ImportanceDistribution(probabilities, 2, (8., 6.) if field_conditioned else None)
    directions, pdf = ConeDomain(np.zeros(3), 2.).sample(origins, u, v, importance)
    assert np.isfinite(directions).all() and np.isfinite(pdf).all() and np.all(pdf > 0)
    assert np.all(directions[:, 2] < 0)
    np.testing.assert_allclose(pdf, 1 / (2 * np.pi), rtol=0, atol=1e-16)
    np.testing.assert_allclose(np.linalg.norm(directions, axis=1), 1., rtol=0, atol=3e-15)
    np.testing.assert_array_equal(directions[u == .5, 2], -.5)


@pytest.mark.gpu
@pytest.mark.parametrize('sample', [0, 7, 1025])
@pytest.mark.parametrize('proposal_grid', [None, (2, 3), (3, 16), (16, 16), (128, 16)])
def test_native_finite_cone_coordinates_and_weights_match_cpu_across_helper_seam(sample,proposal_grid,monkeypatch):
    import studio.pupil_sampling as sampling
    from studio.model import Project, Surface, example
    from studio.optics import packed
    from studio.render import GPU

    p = Project(surfaces=[Surface(kind='plane', radius=0., aperture=1., material='Air')],
                materials=example().materials, sensor_distance=3., sensor_width=8., sensor_height=6.)
    p.preview['adaptive_sampling'] = False
    surfaces = packed(p, p.wavelengths[0])
    center = surfaces[-1, 22:25].copy()
    key = sampling.calibration_key(p, surfaces)
    importance = None
    if proposal_grid is None:
        monkeypatch.delitem(sampling._importance, key, raising=False)
    else:
        radial, angular = proposal_grid
        importance = ImportanceDistribution(np.random.default_rng(3).random(radial * angular)**5, radial)
        monkeypatch.setitem(sampling._importance, key, importance)
    proposal, radial, bound, report = device_proposal(p, surfaces)
    assert np.isfinite(bound)
    width, height = 32, 24
    origins = sensor_origins(p, width, height)
    u, v = random_coordinates(len(origins), sample)
    expected, pdf = domain(surfaces).sample(origins, u, v, importance)
    output = np.empty((len(origins), 7))
    gpu = GPU()
    try:
        function = gpu.lib.image_samples_context_gpu
        ptr = ctypes.c_void_p
        function.argtypes = [ptr, ptr, ctypes.c_int, ctypes.c_int, ctypes.c_double,
                             ptr, ctypes.c_int, ctypes.c_int, ctypes.c_double,
                             ctypes.c_double, ctypes.c_double, ctypes.c_uint, ptr]
        function.restype = ctypes.c_int
        with gpu.lock:
            code = function(gpu.handle, proposal.ctypes.data if len(proposal) else None,
                            report['proposal_bins'], radial, bound, center.ctypes.data,
                            width, height, p.sensor_width, p.sensor_height, p.image_plane(),
                            sample, output.ctypes.data)
        assert code == 0
        np.testing.assert_allclose(output[:, :3], origins, rtol=0, atol=2e-15)
        # CUDA fuses 1-cosine*cosine; NumPy subtracts a rounded product. The
        # square root amplifies that last bit near the cone axis (2.10e-14 in
        # this sample-zero case), while fused-sine reconstruction agrees to
        # 5.6e-16. Keep this far tighter than existing ray/image parity gates.
        np.testing.assert_allclose(output[:, 3:6], expected, rtol=0, atol=3e-14)
        np.testing.assert_allclose(output[:, 6], np.maximum(0, -expected[:, 2]) / pdf,
                                   rtol=3e-14, atol=2e-15)
    finally:
        gpu.close()


@pytest.mark.gpu
@pytest.mark.parametrize('field_conditioned', [False, True])
@pytest.mark.parametrize('sample', [0, 7, 1025])
def test_actual_gpu_render_uses_the_same_global_and_field_cdf_and_pdf(sample,field_conditioned,monkeypatch):
    import studio.pupil_sampling as sampling
    from studio.model import Project, Surface, example
    from studio.optics import packed
    from studio.render import GPU, cpu_preview

    p = Project(surfaces=[Surface(kind='plane', radius=0., aperture=1., material='Air')],
                materials=example().materials, sensor_distance=3., sensor_width=8., sensor_height=6.)
    p.preview.update(scene='Focus chart', distance=20., adaptive_sampling=False)
    surfaces = packed(p, p.wavelengths[sample % len(p.wavelengths)])
    weights = np.random.default_rng(23).random((117, 48) if field_conditioned else 48)**3
    importance = ImportanceDistribution(weights, 3, (p.sensor_width, p.sensor_height) if field_conditioned else None)
    monkeypatch.setitem(sampling._importance, sampling.calibration_key(p, surfaces), importance)
    expected = cpu_preview(p, 32, 24, sample)
    gpu = GPU()
    try:
        actual, report = gpu.render(p, 32, 24, sample, diagnostics=True)
        assert report['importance_cached']
        assert report['proposal_bins'] == 48
        assert report['proposal_fields'] == (117 if field_conditioned else 1)
        assert report['numerical'] == 0
        assert actual.max() > 0
        # The image is float32, using the established renderer parity gate.
        np.testing.assert_allclose(actual, expected, rtol=3e-6, atol=1e-10)
    finally:
        gpu.close()
