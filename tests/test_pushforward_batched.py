"""Batched orchestration and the refined surrogate of the flare control variate.

Batched transport traces many launch rows per call, but every ray is traced
independently, so with the default per-map raster the batched frame must be
bit-identical to the serial reference. A recording device that delegates to
the CPU transport exercises the device dataflow and its call counts on CPU.
"""
import threading

import numpy as np
import pytest

from studio import pushforward as pf
from studio.model import example
from test_pushforward import (HEIGHT, PATH, R, WIDTH, chord_integral, clear, column_bounds, column_energies,
                              energy, install, interior_triangle, project, replicate_energies, segment_fraction,
                              within)


class RecordingDevice:
    """CPU-backed stand-in for the CUDA flare/bokeh entry points."""

    def __init__(self):
        self.calls = {'flare_vertices': [], 'trace_irradiance': [], 'raster_footprints': 0}

    def flare_vertices(self, p, origins, nodes, wavelength, backend='cuda', cancel=None):
        from studio import optics
        self.calls['flare_vertices'].append(len(origins))
        result = np.empty((len(origins), 11))
        unique, inverse = np.unique(nodes, axis=0, return_inverse=True)
        s = optics.packed(p, wavelength)
        direction = np.array([p.preview.get('light_x', .1), p.preview.get('light_y', .05), 1.])
        direction /= np.linalg.norm(direction)
        for index, row in enumerate(unique):
            chosen = np.flatnonzero(inverse.ravel() == index)
            result[chosen] = optics.system_trace(p, s, origins[chosen], np.tile(direction, (len(chosen), 1)),
                                                 p.image_plane(), path=row[1:row[0] + 1].tolist(),
                                                 wavelength=wavelength)[0]
        return result

    def trace_irradiance(self, p, s, o, d, plane, wavelength, reverse=False, cancel=None, endpoint=False):
        from studio import optics
        self.calls['trace_irradiance'].append(len(o))
        return optics.system_trace(p, s, o, d, plane, reverse=reverse, wavelength=wavelength, endpoint=endpoint)[0]

    def raster_footprints(self, p, rays, triangles, areas, color, width, height):
        from studio import _core
        self.calls['raster_footprints'] += 1
        return _core.raster_footprints(np.asarray(rays)[None], triangles, areas, color, width, height,
                                       p.sensor_width, p.sensor_height)


def gauss():
    p = example('Double Gauss study')
    p.preview['scene'] = 'Flare bench'
    p.preview.update(light_x=.2, light_y=.08)
    return p


PATHS = [(2, 1), (5, 2), (12, 4)]


def frame(p=None, **options):
    defaults = dict(grid=9, samples=64, replicates=2, selected=PATHS, components=True)
    return pf.flare_control_variate(gauss() if p is None else p, 40, 27, **{**defaults, **options})


def assert_same(first, second):
    image, report, parts = first
    other, other_report, other_parts = second
    np.testing.assert_array_equal(image, other)
    np.testing.assert_array_equal(parts['mesh'], other_parts['mesh'])
    for a, b in zip(parts['residual'], other_parts['residual']):
        np.testing.assert_array_equal(a, b)
    for key in ('energy', 'energy_se', 'mesh_energy', 'residual_energy', 'statuses', 'per_path', 'unresolved_fraction',
                'negative_pixels'):
        assert report[key] == other_report[key], key


# ----------------------------------------------------------- uniform parity

def test_batched_frame_is_bit_identical_to_the_serial_reference():
    serial = frame(strategy='serial')
    batched = frame(strategy='batched')
    assert_same(serial, batched)
    assert serial[1]['strategy'] == 'serial' and batched[1]['strategy'] == 'batched'
    # One transport call per path and band instead of one per map and sample set.
    assert serial[1]['stages']['transport']['calls'] == len(PATHS) * 3 * (1 + 2)
    assert batched[1]['stages']['transport']['calls'] == len(PATHS) * 3
    assert batched[1]['stages']['locate']['calls'] == 2


def test_batched_frame_handles_unknowns_and_contradictions_identically(monkeypatch):
    def mixed(xy):
        failed = xy[:, 0] > 3.
        flag = np.where(xy[:, 1] > 2., True, ~failed)
        return xy * .5, flag, np.where(failed, 3, 0), np.where(failed, np.nan, 1.)
    install(monkeypatch, mixed)
    serial = pf.flare_control_variate(project(), WIDTH, HEIGHT, grid=9, samples=256, replicates=2, selected=[PATH],
                                      components=True, strategy='serial')
    batched = pf.flare_control_variate(project(), WIDTH, HEIGHT, grid=9, samples=256, replicates=2, selected=[PATH],
                                       components=True)
    assert_same(serial, batched)
    assert batched[1]['unresolved_fraction'] > 0


def test_chunking_by_memory_bound_does_not_change_the_frame():
    whole = frame()
    chunked = frame(max_ray_bytes=1)
    assert_same(whole, chunked)
    assert chunked[1]['stages']['chunks'] == len(PATHS) and whole[1]['stages']['chunks'] == 1


def test_device_dataflow_batches_paths_and_samples_into_one_call_per_band():
    device = RecordingDevice()
    batched = frame(gpu=device)
    cpu = frame()
    assert_same(cpu, batched)
    rows = 3 * (len(pf.LaunchMesh(9, gauss().surfaces[0].aperture).xy) + 2 * 64)
    assert device.calls['flare_vertices'] == [rows] * 3
    assert device.calls['raster_footprints'] == len(PATHS) * 3
    assert batched[1]['backend'] == 'cuda' and batched[1]['stages']['raster']['calls'] == len(PATHS) * 3


def test_fused_raster_trades_per_path_mesh_energy_for_one_raster_call_per_band():
    device = RecordingDevice()
    per_map = frame(gpu=RecordingDevice())
    fused = frame(gpu=device, raster='fused')
    assert device.calls['raster_footprints'] == 3
    scale = np.abs(per_map[0]).max()
    np.testing.assert_allclose(fused[0], per_map[0], rtol=0, atol=1e-6 * scale)
    assert fused[1]['raster'] == 'fused' and all(row['mesh_energy'] is None for row in fused[1]['per_path'])


def test_serial_reference_rejects_options_it_does_not_implement():
    with pytest.raises(ValueError):
        frame(strategy='serial', raster='fused')
    with pytest.raises(ValueError):
        frame(strategy='serial', surrogate='refined')
    with pytest.raises(ValueError):
        frame(strategy='other')


def test_batched_cancellation_publishes_nothing():
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        frame(cancel=cancel)


def test_batched_device_failure_restarts_the_whole_frame_on_the_cpu():
    from studio.render import DeviceError

    class Failing(RecordingDevice):
        def raster_footprints(self, *args, **kwargs):
            raise DeviceError('raster lost')
    image, report, _ = frame(gpu=Failing())
    np.testing.assert_array_equal(image, frame()[0])
    assert report['fallback_reason'] == 'raster lost' and report['backend'] == 'cpu'


# --------------------------------------------------------- refined surrogate

def run_refined(levels=2, **kwargs):
    return pf.flare_control_variate(project(), WIDTH, HEIGHT, grid=9, samples=kwargs.pop('samples', 4096),
                                    replicates=kwargs.pop('replicates', 8), selected=[PATH], components=True,
                                    surrogate='refined', levels=levels, **kwargs)


def production_refinement(mesh, levels):
    """Production adaptive refinement of a circular clip boundary (radius 2.5 mm)."""
    from studio.adaptive_flare import refine
    p = project()

    def trace(points, rows, wavelength, cancel):
        rays = np.zeros((len(points), 11))
        rays[:, :2] = points[:, :2]
        inside = np.hypot(points[:, 0], points[:, 1]) < 2.5
        rays[:, 7], rays[:, 8], rays[:, 9] = 1., inside, np.where(inside, 0, 1)
        return rays
    origins = np.column_stack([mesh.xy, np.zeros(len(mesh.xy))])
    states, _ = refine(p, [[origins, trace(origins, None, None, None), mesh.triangles, mesh.areas]], [PATH],
                       .5875618, trace, levels, WIDTH, HEIGHT)
    xy, _, triangles, areas = states[0]
    return xy[:, :2], triangles, areas


def test_refined_locator_partitions_the_disk_and_contains_each_point():
    mesh = pf.LaunchMesh(9, R)
    xy, triangles, areas = production_refinement(mesh, levels=2)
    assert len(triangles) > len(mesh.triangles)
    locator = pf.RefinedLocator(mesh, xy, triangles, areas, levels=2)
    points = pf.disk_samples(4096, R, pf.sample_generator('flare_residual', 9, 9))
    shared = locator.shared(points)
    leaf, bary = locator.locate(shared)
    inside = shared[0] >= 0
    assert np.all(leaf[inside] >= 0) and np.all(leaf[~inside] == -1)
    assert bary[inside].min() > -1e-9 and bary[inside].max() < 1 + 1e-9
    corners = xy[triangles[leaf[inside]]]
    np.testing.assert_allclose(np.einsum('nk,nkd->nd', bary[inside], corners), points[inside], atol=1e-12)
    np.testing.assert_allclose(areas.sum(), mesh.areas.sum(), rtol=1e-12)


def test_refined_surrogate_is_consistent_on_the_curved_stop_and_beats_the_uniform_mesh(monkeypatch):
    def stop(xy):
        inside = np.sum(xy * xy, 1) < 4.
        return xy, inside, np.where(inside, 0, 1), np.ones(len(xy))
    install(monkeypatch, stop)
    _, report, parts = run_refined()
    within(replicate_energies(parts), .25)
    uniform = pf.flare_control_variate(project(), WIDTH, HEIGHT, grid=9, samples=4096, replicates=8,
                                       selected=[PATH], components=True)
    within(replicate_energies(uniform[2]), .25)
    # The refined surrogate removes most of the mesh's boundary bias. Its whole-image
    # replicate spread is not asserted: with scrambled Sobol samples a longer
    # staircase residual boundary can raise it even as the residual area shrinks.
    assert abs(energy(parts['mesh']) - .25) < abs(energy(uniform[2]['mesh']) - .25) / 2
    assert report['surrogate'] == 'refined' and report['refinement']['levels'] == 2
    assert report['refinement']['leaves'] > report['refinement']['base_triangles']


def test_refined_surrogate_corrects_hidden_openings_and_obstructions(monkeypatch):
    centre, rho, _ = interior_triangle()

    def hole(xy):
        inside = np.hypot(*(xy - centre).T) < rho
        return xy * .5, inside, np.where(inside, 0, 1), np.ones(len(xy))
    install(monkeypatch, hole)
    _, _, parts = run_refined(samples=8192)
    within(replicate_energies(parts), rho * rho / (R * R))

    def obstruction(xy):
        blocked = np.hypot(*(xy - centre).T) < rho
        return xy * .5, ~blocked, np.where(blocked, 1, 0), np.ones(len(xy))
    install(monkeypatch, obstruction)
    _, _, parts = run_refined(samples=8192)
    within(replicate_energies(parts), 1 - rho * rho / (R * R))


@pytest.mark.parametrize('kind', ['nonlinear', 'line'])
def test_refined_surrogate_column_distribution(monkeypatch, kind):
    if kind == 'nonlinear':
        install(monkeypatch, lambda xy: (np.column_stack([.3 * xy[:, 0] * abs(xy[:, 0]), xy[:, 1]]), *clear(xy)))

        def inverse(v):
            return np.copysign(np.sqrt(abs(v) / .3), v)
    else:
        install(monkeypatch, lambda xy: (np.column_stack([xy[:, 0], np.zeros(len(xy))]), *clear(xy)))

        def inverse(v):
            return v
    # Exact line footprints leave only the thin disk rim as a residual. Resolve
    # that rare support instead of treating an unhit rim as zero uncertainty.
    _, _, parts = run_refined(samples=65536 if kind == 'line' else 8192)
    exact = np.array([chord_integral(*map(inverse, column_bounds(i))) for i in range(WIDTH)])
    replicas = np.array([column_energies(parts['mesh'] + r) for r in parts['residual']])
    mean = replicas.mean(0)
    se = replicas.std(0, ddof=1) / np.sqrt(len(replicas))
    assert np.max(abs((mean - exact)[se > 0] / se[se > 0])) < 5
    np.testing.assert_allclose(mean[se == 0], exact[se == 0], atol=1e-9)


def test_refined_surrogate_keeps_unknowns_as_an_interval(monkeypatch):
    def failing(xy):
        failed = xy[:, 0] > 3.
        return xy * .5, ~failed, np.where(failed, 6, 0), np.where(failed, 0., 1.)
    install(monkeypatch, failing)
    _, report, parts = run_refined()
    within(replicate_energies(parts), 1 - segment_fraction(3.))
    assert report['unresolved_fraction'] == pytest.approx(segment_fraction(3.), abs=.01)


def test_refined_real_transport_matches_across_chunking_and_the_device_dataflow():
    whole = frame(surrogate='refined', levels=2)
    chunked = frame(surrogate='refined', levels=2, max_ray_bytes=1)
    assert_same(whole, chunked)
    device = RecordingDevice()
    assert_same(whole, frame(surrogate='refined', levels=2, gpu=device))
    # Base rows plus at most one midpoint call per refinement level, per band.
    assert 3 * 2 <= len(device.calls['flare_vertices']) <= 3 * (1 + 2)
    assert whole[1]['numerical_qualified'] and whole[1]['refinement']['leaves'] > 0
