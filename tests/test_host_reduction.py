"""Host dataflow options that must not change the estimators.

Shared cone geometry for the bokeh background must reproduce the tiled
sampler bit for bit. Sparse accumulation only reorders FP64 sums, so it is
compared with dense per-map accumulation at FP64 roundoff, and every
discrete outcome (statuses, unknown measure, sample counts) must match exactly.
"""
import threading

import numpy as np
import pytest

from studio import bokeh_forward as bf
from studio import pushforward as pf
from studio.model import example
from studio.optics import packed
from studio.pupil_sampling import cone_directions, domain, sensor_origins
from test_bokeh_forward_batched import LIGHTS, scene
from test_pushforward import PATH, install, project
from test_pushforward_batched import PATHS, RecordingDevice, gauss


# ------------------------------------------------------ shared cone geometry

def poses():
    decentered = example('Double Gauss study')
    decentered.surfaces[0].decenter = [3., 0., 0.]
    tilted = example('Double Gauss study')
    tilted.surfaces[-1].tilt = [2., -1.5, 0.]
    near = example('Double Gauss study')
    near.sensor_distance = .5  # the sensor plane cuts the rear bound: hemisphere domain
    return {'decentered': decentered, 'tilted': tilted, 'hemisphere': near}


@pytest.mark.parametrize('name', ['decentered', 'tilted', 'hemisphere'])
def test_per_pixel_geometry_blocks_reproduce_the_tiled_sampler_bit_for_bit(name):
    p = poses()[name]
    s = packed(p, p.wavelengths[0])
    origins = sensor_origins(p, 15, 9)
    bounded = np.isfinite(domain(s).radius_for_plane(p.image_plane()))
    assert bounded == (name != 'hemisphere')
    samples = 5
    tiled = np.ascontiguousarray(np.tile(origins, (samples, 1)))
    rng = np.random.default_rng(3)
    u, v = rng.random(len(tiled)), rng.random(len(tiled))
    u[:3] = [0., np.nextafter(1., 0.), .5]
    v[:3] = [0., np.nextafter(1., 0.), .25]
    expected, expected_pdf = domain(s).sample(tiled, u, v)
    axis, ex, ey, cmin, omega = domain(s).geometry(origins)
    n = len(origins)
    for block in range(samples):
        part = slice(block * n, (block + 1) * n)
        np.testing.assert_array_equal(cone_directions(axis, ex, ey, cmin, u[part], v[part]), expected[part])
        np.testing.assert_array_equal(1. / omega, expected_pdf[part])


def test_background_with_shared_geometry_matches_the_serial_reference():
    serial = bf.bokeh_lights_forward(scene(), 24, 16, grid=9, lights=LIGHTS, launch_samples=16, emitter_samples=2,
                                     replicates=2, background_samples=3, components=True, strategy='serial')
    batched = bf.bokeh_lights_forward(scene(), 24, 16, grid=9, lights=LIGHTS, launch_samples=16, emitter_samples=2,
                                      replicates=2, background_samples=3, components=True, max_ray_bytes=160*88)
    for a, b in zip(serial[2]['background'], batched[2]['background']):
        np.testing.assert_array_equal(a, b)
    assert batched[1]['memory']['background_block_rows'] == 160


# ------------------------------------------------------- sparse reduction

def flare(**options):
    defaults = dict(grid=9, samples=64, replicates=2, selected=PATHS, components=True)
    return pf.flare_control_variate(gauss(), 40, 27, **{**defaults, **options})


def assert_roundoff(dense, sparse):
    image, report, parts = dense
    other, other_report, other_parts = sparse
    scale = max(np.abs(image).max(), 1e-300)
    np.testing.assert_allclose(other, image, rtol=0, atol=1e-12 * scale)
    for a, b in zip(parts['residual'], other_parts['residual']):
        np.testing.assert_allclose(b, a, rtol=0, atol=1e-12 * scale)
    for key in ('statuses', 'unresolved_fraction', 'unknown_vertices', 'surrogate_triangles'):
        assert report[key] == other_report[key], key
    np.testing.assert_allclose(other_report['energy'], report['energy'], rtol=1e-11)
    np.testing.assert_allclose(other_report['energy_interval']['upper'], report['energy_interval']['upper'],
                               rtol=1e-11)
    for row, other_row in zip(report['per_path'], other_report['per_path']):
        np.testing.assert_allclose(other_row['energy'], row['energy'], rtol=1e-11, atol=1e-300)
        np.testing.assert_allclose(other_row['residual_energy'], row['residual_energy'], rtol=1e-9, atol=1e-18)


@pytest.mark.parametrize('surrogate', ['uniform', 'refined'])
def test_sparse_flare_reduction_matches_dense_accumulation_at_roundoff(surrogate):
    dense = flare(surrogate=surrogate)
    sparse = flare(surrogate=surrogate, accumulate='sparse')
    assert_roundoff(dense, sparse)
    memory = sparse[1]['memory']
    assert sparse[1]['accumulate'] == 'sparse' and memory['sparse_points'] > 0
    assert memory['sparse_flushes'] == 2  # one reduction per replicate
    assert sparse[1]['stages']['reduce']['calls'] == 2


def test_sparse_buffer_bound_flushes_early_without_dropping_samples():
    dense = flare()
    bounded = flare(accumulate='sparse', max_sparse_points=100)
    assert_roundoff(dense, bounded)
    memory = bounded[1]['memory']
    assert memory['sparse_flushes'] > 2 and memory['sparse_peak_points'] <= 100 + 64 * 2


def test_sparse_reduction_keeps_unknowns_and_contradictions(monkeypatch):
    def mixed(xy):
        failed = xy[:, 0] > 3.
        flag = np.where(xy[:, 1] > 2., True, ~failed)
        return xy * .5, flag, np.where(failed, 3, 0), np.where(failed, np.nan, 1.)
    install(monkeypatch, mixed)
    options = dict(grid=9, samples=256, replicates=2, selected=[PATH], components=True)
    dense = pf.flare_control_variate(project(), 48, 48, **options)
    sparse = pf.flare_control_variate(project(), 48, 48, accumulate='sparse', **options)
    assert_roundoff(dense, sparse)
    assert sparse[1]['unresolved_fraction'] > 0 and not sparse[1]['energy_interval']['closed']


def test_sparse_device_dataflow_matches_the_cpu_sparse_frame_and_fused_raster():
    cpu = flare(accumulate='sparse')
    device = flare(accumulate='sparse', gpu=RecordingDevice())
    np.testing.assert_array_equal(cpu[0], device[0])
    fused = flare(accumulate='sparse', raster='fused', gpu=RecordingDevice())
    np.testing.assert_allclose(fused[0], cpu[0], rtol=0, atol=1e-6 * np.abs(cpu[0]).max())


def test_sparse_bokeh_lights_match_dense_accumulation_at_roundoff():
    options = dict(grid=9, lights=LIGHTS, launch_samples=16, emitter_samples=2, replicates=2, background_samples=2,
                   components=True)
    dense = bf.bokeh_lights_forward(scene(), 24, 16, **options)
    sparse = bf.bokeh_lights_forward(scene(), 24, 16, accumulate='sparse', **options)
    scale = np.abs(dense[0]).max()
    np.testing.assert_allclose(sparse[0], dense[0], rtol=0, atol=1e-12 * scale)
    for a, b in zip(dense[2]['lights'], sparse[2]['lights']):
        np.testing.assert_allclose(b, a, rtol=0, atol=1e-12 * scale)
    assert sparse[1]['statuses'] == dense[1]['statuses']
    assert sparse[1]['unresolved_fraction'] == dense[1]['unresolved_fraction']
    assert sparse[1]['memory']['sparse_points'] > 0


def test_sparse_options_are_batched_only_and_cancellable():
    with pytest.raises(ValueError):
        flare(strategy='serial', accumulate='sparse')
    with pytest.raises(ValueError):
        flare(accumulate='other')
    with pytest.raises(ValueError):
        bf.bokeh_lights_forward(scene(), 24, 16, lights=LIGHTS, replicates=2, strategy='serial', accumulate='sparse')
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        flare(accumulate='sparse', cancel=cancel)


def test_background_ray_budget_can_be_smaller_than_one_image():
    from studio.optics import system_trace
    sizes=[]
    class Device:
        def trace_irradiance(self,p,s,o,d,plane,wavelength,reverse=False,cancel=None,endpoint=False):
            sizes.append(len(o))
            return system_trace(p,s,o,d,plane,reverse=reverse,wavelength=wavelength,endpoint=endpoint)[0]
    options=dict(grid=9,lights=[],replicates=2,background_samples=2)
    reference=bf.bokeh_lights_forward(scene(),16,16,**options)
    image,report=bf.bokeh_lights_forward(scene(),16,16,gpu=Device(),max_ray_bytes=32*88,**options)
    np.testing.assert_allclose(image,reference[0],rtol=0,atol=1e-12*np.abs(reference[0]).max())
    assert max(sizes)<=32 and sum(sizes)==16*16*2*2*len(scene().wavelengths)
    assert report['memory']['background_chunk_rows']<=32
