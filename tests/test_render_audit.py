"""Accuracy and timing audit: metrics, point integration, storage and CLI.

Expected values are analytic or literal. Optical transport is replaced by
affine mocks where the integral is known in closed form, so the audit's
integration and bookkeeping are checked independently of the lens model.
"""
import json
import math

import numpy as np
import pytest

from scripts import audit_render_accuracy as audit
from studio.model import example


# ---------------------------------------------------------------- status codes

def test_status_classes_follow_the_renderer_status_table():
    status = np.arange(13)
    valid, loss, unknown = audit.classify_status(status, valid=status == 0)
    assert np.flatnonzero(valid).tolist() == [0]
    # clipped, no_intersection, tir, barrel_clipped are resolved physical losses.
    assert np.flatnonzero(loss).tolist() == [1, 2, 7, 11]
    assert np.flatnonzero(unknown).tolist() == [3, 4, 5, 6, 8, 9, 10, 12]


def test_contradictory_flags_and_statuses_are_unknown():
    status = np.array([3, 0, 1, 0, 7, 11, 6])
    flag = np.array([True, False, False, True, True, False, False])
    valid, loss, unknown = audit.classify_status(status, valid=flag)
    # A valid flag with a nonzero status, or status 0 without a transmitted
    # ray, is a contradiction: neither power nor a resolved physical loss.
    assert valid.tolist() == [False, False, False, True, False, False, False]
    assert loss.tolist() == [False, False, True, False, False, True, False]
    assert unknown.tolist() == [True, True, False, False, True, False, True]


def test_corrupt_power_or_position_is_unknown_even_with_a_loss_status():
    rays = np.zeros((6, 11))
    rays[:, 8] = [1, 1, 1, 0, 0, 1]
    rays[:, 9] = [0, 0, 0, 1, 1, 0]
    rays[:, 7] = [.5, -.1, .5, np.nan, 0., np.inf]
    rays[2, 0] = np.inf
    valid, loss, unknown = audit._ray_outcomes(rays)
    assert valid.tolist() == [True, False, False, False, False, False]
    # Only the clean clipped ray (status 1, zero power) is a resolved loss.
    assert loss.tolist() == [False, False, False, False, True, False]
    assert unknown.tolist() == [False, True, True, True, False, True]


# ------------------------------------------------------------- launch sampling

def test_disk_points_cover_the_disk_uniformly():
    xy = audit.disk_points(1 << 14, 3., seed=5)
    radius2 = np.sum(xy * xy, axis=1)
    assert radius2.max() <= 9.
    # Uniform disk of radius R: E[r^2] = R^2 / 2, E[x] = 0.
    assert abs(radius2.mean() - 4.5) < .02
    assert np.all(abs(xy.mean(0)) < .01)
    assert not np.array_equal(xy, audit.disk_points(1 << 14, 3., seed=6))


def test_disk_points_require_a_power_of_two():
    with pytest.raises(ValueError):
        audit.disk_points(1000, 1., seed=0)


def test_launch_geometry_matches_the_flare_launch_mesh():
    from studio.flare_preview import launch_mesh
    p = example('Double Gauss study')
    radius, z, direction = audit.launch_geometry(p)
    origins, _, _ = launch_mesh(9, radius, z)
    assert np.all(origins[:, 2] == z)
    assert np.max(np.hypot(origins[:, 0], origins[:, 1])) == pytest.approx(radius * (1 - 1e-9), rel=1e-12)
    assert np.linalg.norm(direction) == pytest.approx(1.)
    assert direction[0] / direction[2] == pytest.approx(p.preview['light_x'])


# ---------------------------------------------------- point flare integration

def _affine_project(radius=4.):
    p = example()
    p.surfaces[0].aperture = radius
    p.sensor_width = p.sensor_height = 12.
    p.wavelengths = [.5875618]
    return p


@pytest.fixture
def quarter_stop(monkeypatch):
    """Identity ghost mapping behind a radius-2 stop in a radius-4 disk."""
    def trace(project, surfaces, origins, directions, plane, **kwargs):
        rays = np.zeros((len(origins), 11))
        rays[:, :2] = origins[:, :2]
        inside = np.sum(origins[:, :2] ** 2, axis=1) < 4.
        rays[:, 7] = 1.
        rays[:, 8] = inside
        rays[:, 9] = np.where(inside, 0, 1)
        return rays, None, None
    monkeypatch.setattr('studio.optics.system_trace', trace)
    monkeypatch.setattr('studio.flare_preview.source_projection', lambda *args: {'status': 'on_sensor'})
    return _affine_project()


def test_point_reference_recovers_the_stop_area_and_moments(quarter_stop):
    result = audit.point_flare_path(quarter_stop, (1, 0), 64, 64, samples=1 << 13, replicates=4, seed=1)
    transmitted = result['transmitted'].mean(0)
    # Stop area / incident disk area = (2/4)^2.
    np.testing.assert_allclose(transmitted, .25, atol=4 * result['transmitted'].std(0, ddof=1).max() + 1e-3)
    on_sensor = audit.channel_energy(result['mean'], 12., 12.)
    np.testing.assert_allclose(on_sensor, transmitted, rtol=1e-6)
    assert result['unknown_fraction'].max() == 0.
    moments = audit.image_moments(result['mean'], 12., 12.)
    assert np.all(abs(np.asarray(moments['centroid_mm'])) < .02)
    # Uniform disk of radius 2: <x^2> = <y^2> = R^2/4 = 1 mm^2; pixels add ~w^2/12.
    np.testing.assert_allclose(np.diag(moments['covariance_mm2']), 1., rtol=.03)


def test_point_reference_has_replayable_scrambles_distinct_from_regular(quarter_stop, monkeypatch):
    points = audit.disk_points
    observed = []

    def record(count, radius, seed):
        xy = points(count, radius, seed)
        observed.append(xy.copy())
        return xy

    monkeypatch.setattr(audit, 'disk_points', record)
    options = dict(samples=64, replicates=4, seed=0)
    first = audit.point_flare_path(quarter_stop, (1, 0), 16, 16, **options)
    again = audit.point_flare_path(quarter_stop, (1, 0), 16, 16, **options)
    np.testing.assert_array_equal(first['mean'], again['mean'])
    for index in range(4):
        np.testing.assert_array_equal(observed[index], observed[index + 4])
        # Regular physical_flare uses pass indices as Sobol seeds. The first
        # audit must not reuse those same coordinates as its reference.
        for regular_seed in range(16):
            assert not np.array_equal(observed[index], points(64, 4., regular_seed))
        for other in range(index):
            assert not np.array_equal(observed[index], observed[other])


def test_boundary_classes_distinguish_plane_power_from_sensor_power(monkeypatch):
    from studio.flare_preview import PhysicalFlarePreview

    def shifted(project, surfaces, origins, directions, plane, **kwargs):
        rays = np.zeros((len(origins), 11))
        rays[:, :2] = origins[:, :2]
        rays[:, 0] += 6.
        rays[:, 7:9] = 1.
        return rays, None, None

    monkeypatch.setattr('studio.optics.system_trace', shifted)
    monkeypatch.setattr('studio.flare_preview.source_projection', lambda *args: {'status': 'on_sensor'})
    p = _affine_project()
    result = audit.point_flare_path(p, (1, 0), 64, 64, samples=8192, replicates=4, seed=0, grids=(9,))
    mesh = result['mesh'][9]
    np.testing.assert_allclose(mesh['class_transmitted'].sum(1), 1., rtol=1e-12)
    np.testing.assert_allclose(mesh['class_on_sensor'].sum(1), result['on_sensor'], rtol=1e-12)
    np.testing.assert_allclose(result['on_sensor'], .5, atol=.002)
    # Sensor clipping cuts through all-valid triangles. Vertex inclusion alone
    # cannot recover the rasterized area on the sensor.
    draft, _, _ = PhysicalFlarePreview().render(p, 64, 64, backend='cpu', selected=[(1, 0)],
                                               grid=9, refinement=0)
    np.testing.assert_allclose(mesh['trapezoid_on_sensor'], audit.channel_energy(draft, 12., 12.), rtol=2e-6)
    np.testing.assert_allclose(mesh['trapezoid_on_sensor'], .5 * mesh['trapezoid_transmitted'], rtol=2e-6)
    arrays, metadata = audit._flatten_point(result)
    summary = audit._reference_summary(arrays, metadata, (9,), 12., 12., 64)
    assert set(summary['boundary']['9']) >= {'plane', 'on_sensor'}
    np.testing.assert_allclose(np.sum(list(summary['boundary']['9']['plane']['class_energy'].values()), axis=0), 1.)
    np.testing.assert_allclose(np.sum(list(summary['boundary']['9']['on_sensor']['class_energy'].values()), axis=0),
                               summary['energy_on_sensor'])


def test_mesh_classes_partition_the_disk_and_match_the_production_draft(quarter_stop):
    from studio.flare_preview import PhysicalFlarePreview
    result = audit.point_flare_path(quarter_stop, (1, 0), 64, 64, samples=1 << 13, replicates=4, seed=2,
                                    grids=(9,))
    classes = result['mesh'][9]
    energy = classes['class_transmitted']  # replicates x classes x channels
    # Classes are a partition of the same samples, so they sum to the total.
    np.testing.assert_allclose(energy.sum(1), result['transmitted'], rtol=1e-12)
    valid_class = energy[:, audit.MESH_CLASSES.index('all_valid'), 0]
    dropped = energy[:, [audit.MESH_CLASSES.index(c) for c in audit.DROPPED_CLASSES], 0].sum(1)
    trapezoid = classes['trapezoid_transmitted'][0]
    # Every all-valid triangle lies inside the convex stop and has unit power,
    # so its vertex trapezoid is exact; the point estimate agrees within noise.
    se = valid_class.std(ddof=1) / 2
    assert abs(valid_class.mean() - trapezoid) <= 4 * se + 1e-4
    # The coarse draft discards mixed triangles: the known 1/4 exceeds it.
    assert dropped.mean() > 10 * dropped.std(ddof=1) / 2
    assert trapezoid < .25
    draft, _, report = PhysicalFlarePreview().render(quarter_stop, 64, 64, backend='cpu', selected=[(1, 0)],
                                                     grid=9, refinement=0)
    np.testing.assert_allclose(audit.channel_energy(draft, 12., 12.)[0], trapezoid, rtol=1e-5)
    assert classes['triangles']['mixed'] == report['mixed_boundary_triangles']


def test_unknown_status_is_an_unresolved_interval_not_black(monkeypatch):
    """Rays beyond x = 3 report nonconvergence; the rest of the disk transmits."""
    def trace(project, surfaces, origins, directions, plane, **kwargs):
        rays = np.zeros((len(origins), 11))
        rays[:, :2] = origins[:, :2] * .5
        failed = origins[:, 0] > 3.
        rays[:, 7] = np.where(failed, 0., 1.)
        rays[:, 8] = ~failed
        rays[:, 9] = np.where(failed, 6, 0)
        return rays, None, None
    monkeypatch.setattr('studio.optics.system_trace', trace)
    p = _affine_project()
    result = audit.point_flare_path(p, (1, 0), 32, 32, samples=1 << 13, replicates=4, seed=3)
    theta = 2 * math.acos(3 / 4)
    segment = (theta - math.sin(theta)) / (2 * math.pi)  # circular-segment area / disk area
    unknown = result['unknown_fraction'].mean()
    assert unknown == pytest.approx(segment, abs=.01)
    bounds = audit.energy_interval(result)
    np.testing.assert_allclose(bounds['lower'], 1 - segment, atol=.01)
    # Passive optics transmit at most the launched power, so the unknown
    # measure widens the interval by exactly its launch fraction.
    np.testing.assert_allclose(np.asarray(bounds['upper']) - np.asarray(bounds['lower']), unknown, rtol=1e-12)
    assert bounds['closed'] is False


def test_deposit_excludes_points_just_outside_the_sensor():
    # 12 mm wide sensor, 10 columns of 1.2 mm; x decreases with column index.
    x = np.array([6.075, -6.075, 0., 5.99, -5.99, 0., 0.])
    y = np.array([0., 0., 4.05, 0., 0., 3.99, -3.99])
    image = audit.deposit(x, y, np.ones((7, 1)), 10, 8, 12., 8.)
    # Off-sensor points (|x| > 6 or |y| > 4) deposit nothing; the rest land in edge pixels.
    assert image.sum() * (12. * 8.) / 80 == pytest.approx(4.)
    assert image[4, 0, 0] > 0 and image[4, 9, 0] > 0 and image[7, 5, 0] > 0 and image[0, 5, 0] > 0
    big = np.finfo(np.float64).max
    with np.errstate(all='raise'):
        far = audit.deposit(np.array([big, -big, 0., 0., np.nan]), np.array([0., 0., big, -big, 0.]),
                            np.ones((5, 1)), 10, 8, 12., 8.)
    assert far.sum() == 0.


# ------------------------------------------------------------------- metrics

def test_channel_energy_uses_sensor_area_units():
    image = np.ones((4, 2, 3), np.float32)
    np.testing.assert_allclose(audit.channel_energy(image, 2., 4.), [8., 8., 8.])


def test_region_sums_split_rows_and_columns():
    image = np.zeros((4, 4, 3))
    image[..., 0] = np.arange(16).reshape(4, 4)
    regions = audit.region_sums(image, 2, 2)
    assert regions[..., 0].tolist() == [[0 + 1 + 4 + 5, 2 + 3 + 6 + 7], [8 + 9 + 12 + 13, 10 + 11 + 14 + 15]]


def test_replicate_statistics_and_z_scores():
    mean, se = audit.replicate_stats(np.array([1., 2., 3., 4.]))
    assert mean == 2.5
    assert se == pytest.approx(0.6454972243679028)
    assert audit.z_score(1.2, 1., .1, 0.) == pytest.approx(2.)
    assert audit.z_score(1.2, 1., 0., 0.) is None


def test_half_split_noise_floor():
    a = np.array([[[1., 1., 1.]]])
    b = np.array([[[3., 3., 3.]]])
    # Two independent half means differ by twice the full mean's noise scale.
    assert audit.l1_difference(a, b) == pytest.approx(6.)
    assert audit.half_split_floor(a, b) == pytest.approx(3.)


def test_image_moments_of_two_pixels():
    image = np.zeros((1, 2, 3))
    image[0, :, :] = 1.
    moments = audit.image_moments(image, 2., 1.)
    # Pixel centres at x = +0.5 and -0.5 mm (x decreases with column).
    assert moments['centroid_mm'] == pytest.approx([0., 0.])
    assert moments['covariance_mm2'][0][0] == pytest.approx(.25)


# --------------------------------------------------------- storage and resume

def test_units_are_reused_and_identity_is_enforced(tmp_path):
    calls = []

    def compute():
        calls.append(1)
        return {'value': np.arange(3.)}, {'note': 'x'}
    store = audit.Store(tmp_path, {'digest': 'a'}, max_bytes=1 << 20)
    arrays, meta = store.unit('case', {'kind': 'k'}, compute)
    again = audit.Store(tmp_path, {'digest': 'a'}, max_bytes=1 << 20)
    arrays2, meta2 = again.unit('case', {'kind': 'k'}, compute)
    assert len(calls) == 1 and again.computed == 0 and again.reused == 1
    np.testing.assert_array_equal(arrays2['value'], [0., 1., 2.])
    assert meta2 == {'note': 'x'}
    with pytest.raises(SystemExit):
        audit.Store(tmp_path, {'digest': 'b'}, max_bytes=1 << 20)


def test_input_digest_ignores_generated_ids_but_not_optics():
    _, first = audit.build_case('gauss_clipped_flare')
    _, second = audit.build_case('gauss_clipped_flare')
    assert audit.input_digest(first) == audit.input_digest(second)
    second.preview['light_x'] += 1e-6
    assert audit.input_digest(first) != audit.input_digest(second)
    _, third = audit.build_case('gauss_clipped_flare')
    third.surfaces[0].decenter = [2.9, 0., 0.]
    assert audit.input_digest(first) != audit.input_digest(third)


def test_json_outputs_respect_the_budget_and_keep_the_last_checkpoint(tmp_path):
    store = audit.Store(tmp_path, {'digest': 'a'}, max_bytes=1 << 20)
    store.max_bytes = store.written_bytes() + 1500
    store.write_json('summary.json', {'x': 'a' * 900})
    # Overwriting replaces the old file, so its size is not counted twice.
    store.write_json('summary.json', {'x': 'b' * 900})
    with pytest.raises(SystemExit):
        store.write_json('summary.json', {'x': 'c' * 2000})
    assert json.loads((tmp_path / 'summary.json').read_text()) == {'x': 'b' * 900}
    assert store.written_bytes() <= store.max_bytes
    assert not list(tmp_path.glob('*.tmp'))


def test_a_manifest_that_cannot_fit_is_refused(tmp_path):
    with pytest.raises(SystemExit):
        audit.Store(tmp_path, {'digest': 'a' * 200}, max_bytes=64)
    assert not (tmp_path / 'manifest.json').exists()


def test_output_budget_skips_images_and_records_it(tmp_path):
    store = audit.Store(tmp_path, {'digest': 'a'}, max_bytes=4096)
    assert store.save_images('case', 'big', {'image': np.random.default_rng(0).random((64, 64, 3))}) is None
    assert store.skipped == [{'case': 'case', 'name': 'big', 'reason': 'output budget'}]
    assert store.written_bytes() <= 4096


# -------------------------------------------------------------------- timing

def test_timed_series_separates_cold_unchanged_and_changed_frames():
    state = {'version': 0, 'seen': set(), 'changes': []}

    def render():
        hit = state['version'] in state['seen']
        state['seen'].add(state['version'])
        return {'cache_hit': hit}

    def change(k):
        state['changes'].append(k)
        state['version'] = k + 1
    result = audit.timed_series(render, change, 3, cached=lambda r: r['cache_hit'])
    assert result['cold_cache_hit'] is False
    # Unchanged repeats are reported as cache hits, not as render speedups.
    assert result['unchanged']['cache_hits'] == [True, True, True]
    assert result['changed']['cache_hits'] == [False, False, False]
    assert state['changes'] == [0, 1, 2]
    assert len(result['changed']['ms']) == 3 and result['changed']['p95_ms'] >= result['changed']['p50_ms']


# ----------------------------------------------------------------------- CLI

def test_cli_lists_cases(capsys):
    assert audit.main(['list']) == 0
    names = capsys.readouterr().out.split()
    assert {'singlet_chart', 'gauss_chart', 'gauss_clipped_chart', 'gauss_bokeh', 'singlet_flare',
            'gauss_flare', 'gauss_clipped_flare'} <= set(names)


def test_cli_requires_an_explicit_output_directory():
    with pytest.raises(SystemExit):
        audit.main(['run', '--cases', 'singlet_flare'])


def test_point_audit_refuses_missing_enabled_physics():
    from studio.physical_models import ModelDataError
    p = example()
    p.physics['absorption'] = True
    with pytest.raises(ModelDataError, match='Absorption'):
        audit.point_flare_path(p, (1, 0), 16, 16, samples=64, replicates=2, seed=0)


def test_cli_rejects_unknown_cases(tmp_path):
    with pytest.raises(SystemExit):
        audit.main(['run', '--output', str(tmp_path), '--cases', 'nonexistent'])


def test_cli_smoke_flare_run_resumes_without_recomputation(tmp_path):
    args = ['run', '--output', str(tmp_path), '--preset', 'smoke', '--cases', 'singlet_flare', '--backend', 'cpu']
    assert audit.main(args) == 0
    summary = json.loads((tmp_path / 'summary.json').read_text())
    case = summary['cases']['singlet_flare']
    assert case['status'] == 'complete'
    path = case['paths'][0]
    assert set(path['modes']) >= {'draft_g9', 'fast', 'fast_refined', 'regular'}
    for mode in path['modes'].values():
        assert len(mode['energy']) == 3 and 'z' in mode and 'centroid_shift_px' in mode
    assert 'reference' in path and 'unknown_fraction' in path['reference']
    assert summary['identity']['digest'] and summary['run']['units_computed'] > 0
    assert audit.main(args) == 0
    again = json.loads((tmp_path / 'summary.json').read_text())
    assert again['run']['units_computed'] == 0 and again['run']['units_reused'] > 0
    assert again['cases']['singlet_flare']['paths'] == case['paths']


def test_cli_smoke_lens_run_reports_regions(tmp_path):
    args = ['run', '--output', str(tmp_path), '--preset', 'smoke', '--cases', 'singlet_chart', '--backend', 'cpu']
    assert audit.main(args) == 0
    case = json.loads((tmp_path / 'summary.json').read_text())['cases']['singlet_chart']
    assert case['status'] == 'complete'
    fast = case['modes']['fast']
    assert np.asarray(fast['region_relative_error']).shape == (4, 4, 3)
    assert 'l1_relative' in fast and 'l1_noise_floor_relative' in case['regular']
    assert case['regular']['samples'] % len(case['wavelengths']) == 0
