"""Frame contract: strict validation before any key, stable keys, complete frames."""
import threading

import numpy as np
import pytest

from studio import frame
from studio.model import example
from studio.physical_models import ModelDataError


def flare_bench():
    p = example()
    p.preview['scene'] = 'Flare bench'
    return p


def test_invalid_enabled_model_fails_in_prepare_before_a_key_exists():
    p = flare_bench()
    p.physics['absorption'] = True  # Glass has no absorption data
    with pytest.raises(ModelDataError):
        frame.prepare(p, 32, 21)


def test_keys_are_stable_and_follow_every_computational_input():
    a = frame.prepare(flare_bench(), 32, 21, 'fast')
    assert frame.prepare(flare_bench(), 32, 21, 'fast').key == a.key
    assert frame.prepare(flare_bench(), 32, 21, 'regular').key != a.key
    assert frame.prepare(flare_bench(), 32, 22, 'fast').key != a.key
    moved = flare_bench()
    moved.preview['light_x'] = .2
    assert frame.prepare(moved, 32, 21, 'fast').key != a.key
    caller = flare_bench()
    prepared = frame.prepare(caller, 32, 21)
    assert prepared.project is not caller


def test_unsupported_scenes_and_settings_are_refused():
    p = example()
    p.preview['scene'] = 'Unsupported scene'
    assert not frame.supports(p)
    with pytest.raises(frame.UnsupportedScene):
        frame.prepare(p, 32, 21)
    with pytest.raises(ValueError):
        frame.prepare(flare_bench(), 32, 21, 'unknown')


@pytest.mark.gpu
def test_render_frame_returns_a_complete_frame_with_the_contract_fields():
    prepared = frame.prepare(flare_bench(), 24, 16, 'fast')
    from studio.render import GPU, DeviceError
    with pytest.raises(DeviceError, match='NVIDIA'):
        frame.render_frame(prepared)
    try:
        gpu = GPU()
    except (DeviceError, OSError) as exc:
        pytest.skip(str(exc))
    try:
        image, report = frame.render_frame(prepared, gpu)
    finally:
        gpu.close()
    assert image.shape == (16, 24, 3) and np.isfinite(image).all() and image.sum() > 0
    for key in ('complete', 'completion', 'estimator', 'quality', 'elapsed_ms', 'rays', 'backend', 'fallback_reason',
                'device_failed', 'energy_interval', 'unresolved', 'numerical_qualified', 'qualified', 'detail'):
        assert key in report
    assert report['complete'] is True and report['qualified'] is False and report['key'] == prepared.key
    assert report['estimator'] == 'device_area_flare' and report['backend'] == 'CUDA' and report['rays'] > 0


def test_cancellation_returns_nothing():
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        frame.render_frame(frame.prepare(flare_bench(), 24, 16), cancel=cancel)


def test_selection_is_validated_keyed_and_flare_only():
    whole = frame.prepare(flare_bench(), 32, 21)
    chosen = frame.prepare(flare_bench(), 32, 21, selected=[(1, 0)])
    assert chosen.selected == ((1, 0),) and chosen.key != whole.key
    with pytest.raises(ValueError):
        frame.prepare(flare_bench(), 32, 21, selected=[])
    with pytest.raises(ValueError):
        frame.prepare(flare_bench(), 32, 21, selected=[(0, 1)])  # not an alternating reflection path
    bokeh = example()
    bokeh.preview['scene'] = 'Bokeh lights'
    with pytest.raises(ValueError):
        frame.prepare(bokeh, 32, 21, selected=[(1, 0)])


def test_flare_is_served_even_when_the_document_remembers_an_imported_subject():
    p = flare_bench()
    p.preview['scene_path'] = 'remembered-import.glb'
    assert frame.supports(p)
    bokeh = example()
    bokeh.preview.update(scene='Bokeh lights', scene_path='remembered-import.glb')
    assert not frame.supports(bokeh)

@pytest.mark.parametrize('selected', [[(1.5, 0)], [('1', 0)]])
def test_selection_does_not_coerce_nonintegral_surface_identifiers(selected):
    with pytest.raises(ValueError, match='Invalid reflecting surface'):
        frame.prepare(flare_bench(), 32, 21, selected=selected)
