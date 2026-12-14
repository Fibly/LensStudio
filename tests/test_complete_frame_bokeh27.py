"""Bokeh preview/export share the native complete-frame route and its diagnostics."""
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from studio import bokeh_beam, frame
from studio.model import example


@pytest.mark.parametrize('failed', [False, True])
def test_bokeh_contract_uses_the_native_entry_point_and_preserves_status(monkeypatch, failed):
    backend = 'CUDA / OptiX'
    p = example()
    p.preview['scene'] = 'Bokeh lights'
    prepared = frame.prepare(p, 6, 4, 'regular')
    device, cancel = SimpleNamespace(), threading.Event()
    calls = []
    image = np.full((4, 6, 3), .42)
    interval = {'lower': [1., 2., 3.], 'upper': [1., 2., 3.], 'closed': True}
    unresolved = {'emitter_spacing': 2 if failed else 0}

    def render(prepared, cancel):
        project, width, height = prepared.project, prepared.width, prepared.height
        quality, gpu = prepared.quality, device
        calls.append((project, width, height, quality, gpu, cancel))
        return image, {'estimator': 'device_area_lights',
                       'backend': backend, 'traced_rays': 28,
                       'device_failed': False, 'energy_interval': interval, 'unresolved': unresolved,
                       'numerical_qualified': not failed, 'pixel_response': 'box (pixel-area average)',
                       'lights_detail': {'traced_rays': 23}, 'background_detail': {'traced_rays': 5},
                       'model_warnings': ['A scoped model note']}

    def forbidden(*args, **kwargs):
        raise AssertionError('Frame bypassed the native bokeh entry point')

    monkeypatch.setattr(bokeh_beam, 'bokeh_beam', forbidden)
    device.complete_frame = render
    result, report = frame.render_frame(prepared, device=device, cancel=cancel)
    np.testing.assert_array_equal(result, image)
    assert calls == [(prepared.project, 6, 4, 'regular', device, cancel)]
    assert report['complete'] is True and report['rays'] == 28 and report['backend'] == backend
    assert report['numerical_qualified'] is (not failed)
    assert report['unresolved'] == unresolved and report['energy_interval'] == interval
    assert not report['device_failed'] and report['fallback_reason'] is None
    assert report['model_warnings'] == ['A scoped model note'] and report['qualified'] is False
