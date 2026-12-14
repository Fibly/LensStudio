"""RMS focus requests do not depend on the minimum-circle search."""
import numpy as np

from studio.focal_surface import best_planes


def test_rms_focus_is_returned_where_the_circle_search_cannot_bracket():
    points = np.array([[0., 0], [1, 0], [100, 0]]); slopes = np.array([[0., 0], [-1, 0], [1, 0]]); weights = np.array([1, 1, 1e-9])
    assert best_planes(points, slopes, weights, minimum_z_shift=-10)['status'] == 'unbracketed_focus'
    rms = best_planes(points, slopes, weights, minimum_z_shift=-10, criterion='rms')
    assert rms['status'] == 'sampled' and 'circle_shift_mm' not in rms
    w = weights / weights.sum(); a = points - (points * w[:, None]).sum(0); b = slopes - (slopes * w[:, None]).sum(0)
    assert np.isclose(rms['rms_shift_mm'], -np.sum(w[:, None] * a * b) / np.sum(w[:, None] * b * b))


def test_rms_values_are_unchanged_where_both_criteria_succeed():
    rng = np.random.default_rng(4); points = rng.normal(size=(60, 2)); slopes = -points * .1 + rng.normal(scale=.01, size=(60, 2))
    both = best_planes(points, slopes); rms = best_planes(points, slopes, criterion='rms')
    for key in ('rms_shift_mm', 'sensor_rms_mm', 'minimum_rms_mm', 'sensor_centroid_mm'):
        assert rms[key] == both[key]
