"""Spectral sample ordinals, protected previews and deterministic tile prefixes."""
import numpy as np
import pytest

from studio.pupil_sampling import random_coordinates


def test_sobol_direction_numbers_match_the_published_first_eight_points():
    from studio.reference_sampling import sobol_words
    expected = [[0., 0.], [.5, .5], [.75, .25], [.25, .75],
                [.375, .375], [.875, .875], [.625, .125], [.125, .625]]
    np.testing.assert_array_equal(np.array([sobol_words(i) for i in range(8)])/2**32, expected)


def test_scrambled_sobol_keeps_each_axis_stratified_in_power_of_two_prefixes():
    points = np.array([random_coordinates(16, i*3+1, pattern='sobol', bands=3, seed=91)
                       for i in range(32)])
    for axis in range(2):
        for pixel in range(16):
            assert sorted(np.floor(points[:, axis, pixel]*32).astype(int)) == list(range(32))


def test_per_band_sequence_keeps_the_first_phase_and_advances_once_per_band():
    for global_sample, ordinal in [(1, 1), (4, 2), (7, 3)]:
        actual = random_coordinates(64, global_sample, pattern='r2_per_band', bands=3)
        expected = random_coordinates(64, ordinal)
        np.testing.assert_array_equal(actual, expected)


def test_guarded_sobol_keeps_every_early_sample_exactly():
    for sample in (0, 1, 2, 3, 23, 24, 47, 94, 95):
        actual = random_coordinates(64, sample, pattern='sobol_guarded', bands=3, prefix=32)
        np.testing.assert_array_equal(actual, random_coordinates(64, sample))
    after = random_coordinates(64, 96, pattern='sobol_guarded', bands=3, prefix=32)
    np.testing.assert_array_equal(after, random_coordinates(64, 0, pattern='sobol', bands=3))
    assert not np.array_equal(after, random_coordinates(64, 96))


@pytest.mark.parametrize('pattern', ['r2', 'r2_per_band', 'sobol', 'sobol_guarded'])
def test_scrambles_are_repeatable_finite_and_independent_of_tiles(pattern):
    kwargs = dict(pattern=pattern, bands=3, seed=481, prefix=32)
    whole = random_coordinates(127, 109, **kwargs)
    pieces = [random_coordinates(43, 109, **kwargs), random_coordinates(84, 109, offset=43, **kwargs)]
    for axis in range(2):
        np.testing.assert_array_equal(whole[axis], np.concatenate([part[axis] for part in pieces]))
        assert np.all(np.isfinite(whole[axis]))
        assert np.all((whole[axis] > 0) & (whole[axis] < 1))
    different = random_coordinates(127, 109, **{**kwargs, 'seed': 482})
    assert not np.array_equal(whole, different)


@pytest.mark.gpu
@pytest.mark.parametrize('pattern,sample', [('r2', 109), ('r2_per_band', 109), ('sobol', 109),
                                          ('sobol_guarded', 95), ('sobol_guarded', 96)])
def test_cpu_and_native_coordinate_warps_and_pdf_weights_match(pattern, sample):
    import ctypes
    from studio.model import example
    from studio.optics import packed
    from studio.pupil_sampling import domain, sensor_origins
    from studio.render import GPU
    p = example()
    p.preview.update(sample_sequence=pattern, sample_seed=481, sample_prefix=32)
    width, height = 16, 12
    origins = sensor_origins(p, width, height)
    pupil = domain(packed(p))
    u, v = random_coordinates(width*height, sample, pattern=pattern, bands=3, seed=481, prefix=32)
    directions, pdf = pupil.sample(origins, u, v)
    expected_weight = np.maximum(0., -directions[:, 2])/pdf
    center = np.ascontiguousarray(pupil.center, dtype=float)
    actual = np.empty((width*height, 7))
    gpu = GPU()
    try:
        gpu._sampling(p)
        native = gpu.lib.image_samples_context_gpu
        ptr = ctypes.c_void_p; i = ctypes.c_int; d = ctypes.c_double
        native.argtypes = [ptr, ptr, i, i, d, ptr, i, i, d, d, d, ctypes.c_uint, ptr]
        native.restype = i
        assert native(gpu.handle, None, 0, 1, pupil.radius, center.ctypes.data,
                      width, height, p.sensor_width, p.sensor_height, p.image_plane(), sample, actual.ctypes.data) == 0
        np.testing.assert_allclose(actual[:, :3], origins, atol=1e-13, rtol=1e-13)
        np.testing.assert_allclose(actual[:, 3:6], directions, atol=1e-13, rtol=1e-12)
        np.testing.assert_allclose(actual[:, 6], expected_weight, atol=1e-13, rtol=1e-12)
    finally:
        gpu.close()


@pytest.mark.gpu
def test_partial_spectral_batches_restore_sampling_state_and_keep_early_pixels():
    from studio.model import example
    from studio.render import GPU
    p = example('Zoom study')
    p.preview.update(adaptive_sampling=False, sample_sequence='sobol_guarded')
    gpu = GPU()
    try:
        early = gpu.render_samples(p, 32, 21, 0, 24)[0]
        frames = [gpu.render(p, 32, 21, sample) for sample in range(94, 99)]
        actual = gpu.render_samples(p, 32, 21, 94, 5)[0]
        np.testing.assert_allclose(actual, np.mean(frames, axis=0), rtol=3e-6, atol=1e-9)
        p.preview['sample_sequence'] = 'r2'
        np.testing.assert_array_equal(early, gpu.render_samples(p, 32, 21, 0, 24)[0])
        first = gpu.render_samples(p, 32, 21, 102, 6)[0]
        p.preview['sample_sequence'] = 'sobol'
        gpu.render_samples(p, 32, 21, 102, 6)
        p.preview['sample_sequence'] = 'r2'
        np.testing.assert_array_equal(first, gpu.render_samples(p, 32, 21, 102, 6)[0])
    finally:
        gpu.close()
