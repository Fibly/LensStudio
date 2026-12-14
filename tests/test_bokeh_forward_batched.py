"""Batched forward Bokeh-lights transport against the serial reference."""
import numpy as np
import pytest

from studio import bokeh_forward as bf
from studio.model import example
from test_pushforward_batched import RecordingDevice

LIGHTS = [17, 3]


def scene():
    p = example('Double Gauss study')
    p.preview['scene'] = 'Bokeh lights'
    p.sensor_distance += 2.
    return p


def frame(**options):
    defaults = dict(grid=9, lights=LIGHTS, launch_samples=16, emitter_samples=2, replicates=2, background_samples=2,
                    components=True)
    return bf.bokeh_lights_forward(scene(), 24, 16, **{**defaults, **options})


def assert_same(first, second):
    image, report, parts = first
    other, other_report, other_parts = second
    np.testing.assert_array_equal(image, other)
    for key in ('lights', 'background'):
        for a, b in zip(parts[key], other_parts[key]):
            np.testing.assert_array_equal(a, b)
    for key in ('energy', 'energy_se', 'lights_energy', 'background_energy', 'statuses', 'unresolved_fraction'):
        assert report[key] == other_report[key], key


def test_batched_lights_are_bit_identical_to_the_serial_reference():
    serial = frame(strategy='serial')
    batched = frame()
    assert_same(serial, batched)
    groups = 2 * len(LIGHTS) * 2  # replicates x lights x emitters
    assert serial[1]['stages']['transport']['calls'] == groups * 3 * 2 + 2 * 3  # mesh + residual, + background
    assert batched[1]['stages']['transport']['calls'] == 3 + 2 * 3
    assert batched[1]['stages']['locate']['calls'] == groups


def test_chunking_by_memory_bound_does_not_change_the_frame():
    whole = frame()
    # A feasible single-map budget also forces the background to tile pixels.
    chunked = frame(max_ray_bytes=160*88)
    assert_same(whole, chunked)
    assert chunked[1]['stages']['chunks'] == 2 * len(LIGHTS) * 2 and whole[1]['stages']['chunks'] == 1


def test_device_dataflow_uses_one_lights_call_per_band():
    device = RecordingDevice()
    assert_same(frame(), frame(gpu=device))
    groups = 2 * len(LIGHTS) * 2
    lights_calls = [n for n in device.calls['trace_irradiance'] if n != 24 * 16 * 2]
    assert len(lights_calls) == 3
    assert device.calls['raster_footprints'] == groups * 3


def test_fused_raster_uses_one_call_per_replicate_band_and_channel():
    device = RecordingDevice()
    per_map = frame(gpu=RecordingDevice())
    fused = frame(gpu=device, raster='fused')
    from studio.render import spectral_weights
    # One call per replicate and nonzero (band, channel) weight of the colour response.
    assert device.calls['raster_footprints'] == 2 * int((spectral_weights(scene().wavelengths) > 0).sum())
    scale = np.abs(per_map[0]).max()
    np.testing.assert_allclose(fused[0], per_map[0], rtol=0, atol=1e-6 * scale)
    assert fused[1]['raster'] == 'fused'


def test_serial_reference_rejects_fused_raster():
    with pytest.raises(ValueError):
        frame(strategy='serial', raster='fused')
