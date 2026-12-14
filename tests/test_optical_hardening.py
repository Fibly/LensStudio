"""First-party regressions for optical ordering, aiming and physical sampling."""
import math

import numpy as np
import pytest

from studio.model import Surface, example
from studio.optics import PreparedOptics, _core, launch_bundle, packed


def test_roundoff_keeps_coincident_external_stop_after_rear_interface(tmp_path):
    from studio.exchange import read_lenssim

    # Handcrafted planar slabs and a curved exit, in mm. Compensated and
    # iterative accumulation put the rear vertex on opposite sides of roundoff.
    gaps = [4.2, 11.4, 3.8, 76.7, 9.9, 0.]
    accumulated = 0.
    for gap in gaps:
        accumulated += gap
    assert 0. < accumulated - math.fsum(gaps) < 1e-12
    records = {
        'lens name': 'First-party coincident rear stop', 'unit scale': .001,
        'aperture idx': 3, 'aperture r': 8., 'aperture d': 0.,
        'focus mode': 2, 'sensor pos': 130.,
        'ior1': 1.5, 'ior2': 1.5, 'ior3': 1.5,
    }
    for index, gap in enumerate(gaps, 1):
        records.update({f'd{index}': gap, f'r{index}': -50. if index == 6 else 0.,
                        f'dia{index}': 20.})
    source = tmp_path / 'coincident-rear-stop.txt'
    source.write_text('\n'.join(f'{key} = {value}' for key, value in records.items()),
                      encoding='utf8')
    p = read_lenssim(source)

    assert p.surfaces[-2].kind == 'sphere'
    assert p.surfaces[-2].radius == -50.
    assert p.surfaces[-1].kind == 'stop'
    assert p.positions()[-2:] == pytest.approx([106., 106.], abs=1e-12)
    assert p.provenance['source_records']['r6'] == '-50.0'
    origins = np.array([[0., 0., -1.], [2., 0., -1.], [6., 0., -1.]])
    directions = np.tile([0., 0., 1.], (len(origins), 1))
    traced = _core.trace_detailed(packed(p), origins, directions, p.image_plane())
    np.testing.assert_array_equal(traced[:, 9], 0.)


def _divergent_plane_sphere():
    p = example()
    p.analysis['backend'] = 'cpu'
    p.surfaces = [Surface(0., 5., 22., 'Air', 'stop'),
                  Surface(0., 15., 25., 'Glass', 'plane'),
                  Surface(18., 0., 13., 'Air', 'sphere')]
    p.sensor_distance = 100.
    return p


def test_reverse_aim_recovers_known_reciprocal_rays_after_direct_guess_misses():
    p = _divergent_plane_sphere()
    surfaces = packed(p)
    targets = np.array([[0., 0.], [0., -2.], [0., -10.], [-3., -10.]])
    origins = np.column_stack([targets, np.full(len(targets), -1.)])
    directions = np.tile([0., 0., 1.], (len(targets), 1))
    forward = _core.trace_detailed(surfaces, origins, directions, p.image_plane())
    np.testing.assert_array_equal(forward[:, 9], 0.)
    sensor_origins = np.ascontiguousarray(forward[:, :3])
    stop_world = np.column_stack([targets, np.zeros(len(targets))])
    initial = stop_world - sensor_origins
    initial /= np.linalg.norm(initial, axis=1)[:, None]
    guessed = _core.trace_detailed(surfaces, sensor_origins, initial,
                                  float('nan'), True, False)
    # These are failures of the initial guess, despite an explicitly known path.
    np.testing.assert_array_equal(guessed[2:, 9], 2.)
    original_targets = targets.copy()
    original_origins = sensor_origins.copy()

    aimed = _core.aim_reverse(surfaces, sensor_origins, targets, 0)

    np.testing.assert_array_equal(aimed[:, 3], 0.)
    np.testing.assert_array_equal(targets, original_targets)
    np.testing.assert_array_equal(sensor_origins, original_origins)
    np.testing.assert_allclose(aimed[:, :3], -forward[:, 3:6], atol=1e-10, rtol=0.)
    reciprocal = _core.trace_detailed(surfaces, sensor_origins, aimed[:, :3],
                                     float('nan'), True, True)
    np.testing.assert_array_equal(reciprocal[:, 9], 0.)
    np.testing.assert_allclose(reciprocal[:, :2], targets, atol=1e-8, rtol=0.)


def test_reverse_aim_keeps_aperture_clipping_in_actual_ray_diagnostics():
    p = _divergent_plane_sphere()
    p.surfaces[0].aperture = 1.
    surfaces = packed(p)
    origins = np.array([[0., 0., 120.]])
    targets = np.array([[2., 0.]])  # Outside the physical stop radius, 1 mm.
    aimed = _core.aim_reverse(surfaces, origins, targets, 0)
    assert aimed[0, 3] == 0.
    unclipped = _core.trace_detailed(surfaces, origins, aimed[:, :3],
                                    float('nan'), True, False)
    assert unclipped[0, 9] == 0.
    np.testing.assert_allclose(unclipped[0, :2], targets[0], atol=1e-8, rtol=0.)
    clipped = _core.trace_detailed(surfaces, origins, aimed[:, :3],
                                  float('nan'), True, True)
    assert clipped[0, 9] == 1. and clipped[0, 10] == 0.


def test_launch_bundle_samples_prepared_thermal_stop_radius():
    p = example()
    p.analysis['backend'] = 'cpu'
    p.surfaces[0].aperture = p.surfaces[1].aperture = 1.
    p.physics.update(thermal=True, temperature_C=40., mount_cte_per_K=0.)
    p.materials['Glass'].thermooptic = {'formula': 'linear_absolute',
                                     'dn_absolute_dT': 0., 'cte_per_K': .001}
    prepared = PreparedOptics(p, distance=np.inf)
    try:
        expected_radius = .995 * prepared.p.surfaces[0].aperture
        implicit, *_ = launch_bundle(p, 0., np.inf, n=5)
        explicit, *_ = launch_bundle(p, 0., np.inf, n=5, prepared=prepared)
        assert np.max(np.linalg.norm(implicit, axis=1)) == pytest.approx(expected_radius)
        np.testing.assert_array_equal(explicit, implicit)
        assert p.surfaces[0].aperture == 1.
    finally:
        prepared.close()
