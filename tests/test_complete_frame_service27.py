"""Preview boundary tests: genuine complete frames, strict warm-cache validation and recovery."""
import threading

import numpy as np
import pytest

from studio import frame
from studio.model import example
from studio.physical_models import ModelDataError
from studio.services.preview import PreviewService
from studio.session import DocumentSession


def snapshot(scene='Bokeh lights'):
    p = example()
    p.preview['scene'] = scene
    return DocumentSession(p).snapshot(calculation_only=True)


def rendered(prepared, device=None, cancel=None):
    return np.full((prepared.height, prepared.width, 3), .25), {
        'complete': True, 'completion': 'complete', 'quality': prepared.quality,
        'estimator': 'adaptive_area_beam', 'key': prepared.key, 'rays': 123,
        'elapsed_ms': 12., 'backend': 'cuda' if device else 'cpu', 'numerical_qualified': True,
        'qualified': False, 'fallback_reason': None, 'device_failed': False,
        'unresolved': {}, 'detail': {},
    }


@pytest.mark.parametrize('backend', ['auto', 'cpu'])
def test_camera_gpu_is_independent_of_analysis_and_legacy_device_preferences(monkeypatch, backend):
    monkeypatch.setitem(frame.ROUTES, 'Focus chart', 'camera')
    p = example()
    p.preview.update(scene='Focus chart', bokeh_backend='cpu')
    p.analysis['backend'] = backend
    source = DocumentSession(p).snapshot(calculation_only=True)
    device, calls = object(), []
    def compute(prepared, device=None, cancel=None):
        calls.append(device)
        return rendered(prepared, device, cancel)
    monkeypatch.setattr(frame, 'render_frame', compute)
    service = PreviewService()
    try:
        service.render(source, 32, 21, 0, threading.Event(), gpu=device)
        assert calls == [device]
    finally:
        service.close()


def test_one_frame_is_cached_without_fabricating_sample_work(monkeypatch):
    calls = []
    def compute(*args, **kwargs):
        calls.append(1)
        return rendered(*args, **kwargs)
    monkeypatch.setattr(frame, 'render_frame', compute)
    service = PreviewService()
    try:
        first = service.render(snapshot(), 32, 21, 0, threading.Event())[0]
        first[1]['unresolved']['external_edit'] = 1
        second = service.render(snapshot(), 32, 21, 99, threading.Event())[0]
        assert len(calls) == 1
        np.testing.assert_array_equal(first[0], second[0])
        assert second[1]['frame_cache_hit'] and second[1]['complete']
        assert 'sample_count' not in second[1]
        assert second[1]['qualified'] is False
        assert second[1]['unresolved'] == {} and not first[0].flags.writeable
        assert second[1]['generation']['sample'] == 99
    finally:
        service.close()


def test_invalid_enabled_model_cannot_reuse_a_warm_frame(monkeypatch):
    monkeypatch.setattr(frame, 'render_frame', rendered)
    service = PreviewService()
    try:
        service.render(snapshot(), 32, 21, 0, threading.Event())
        invalid = snapshot().project()
        invalid.physics['absorption'] = True
        with pytest.raises(ModelDataError):
            service.render(DocumentSession(invalid).snapshot(), 32, 21, 0, threading.Event())
    finally:
        service.close()


def test_nested_cpu_fallback_is_refused_and_never_cached(monkeypatch):
    device = object()
    calls = []
    def failure(*args, **kwargs):
        calls.append(1)
        image, report = rendered(*args, **kwargs)
        report.update(backend='cpu', fallback_reason='CUDA context lost', device_failed=True)
        return image, report
    monkeypatch.setattr(frame, 'render_frame', failure)
    service = PreviewService()
    try:
        for _ in range(2):
            with pytest.raises(RuntimeError, match='CUDA context lost'):
                service.render(snapshot(), 32, 21, 0, threading.Event(), gpu=device)
        assert len(calls) == 2
    finally:
        service.close()


def test_cancellation_after_render_does_not_cache_or_publish(monkeypatch):
    cancel = threading.Event()
    def compute(*args, **kwargs):
        value = rendered(*args, **kwargs)
        cancel.set()
        return value
    monkeypatch.setattr(frame, 'render_frame', compute)
    service = PreviewService()
    try:
        with pytest.raises(InterruptedError):
            service.render(snapshot(), 32, 21, 0, cancel)
        assert not service.frame_entries and service.frame_bytes == 0
    finally:
        service.close()


def test_frame_cache_is_bounded_and_does_not_pin_a_larger_native_buffer(monkeypatch):
    calls = []
    backing = np.ones((40, 32, 3))
    def compute(prepared, device=None, cancel=None):
        calls.append(1)
        _, report = rendered(prepared, device, cancel)
        return backing[:prepared.height], report
    monkeypatch.setattr(frame, 'render_frame', compute)
    service = PreviewService()
    service.frame_limit = 32*21*3*8
    first = snapshot()
    p = first.project()
    p.preview['light_x'] += .01
    changed = DocumentSession(p).snapshot(calculation_only=True)
    try:
        image = service.render(first, 32, 21, 0, threading.Event())[0][0]
        backing[:] = 9
        np.testing.assert_array_equal(image, 1.)
        service.render(changed, 32, 21, 0, threading.Event())
        service.render(first, 32, 21, 0, threading.Event())
        assert len(calls) == 3 and service.frame_bytes <= service.frame_limit
    finally:
        service.close()


def test_path_isolation_uses_the_same_frame_engine_and_a_distinct_cache_key(monkeypatch):
    calls = []
    def compute(prepared, device=None, cancel=None):
        calls.append(prepared.selected)
        return rendered(prepared, device, cancel)
    monkeypatch.setattr(frame, 'render_frame', compute)
    def forbidden_legacy_adapter(*args, **kwargs):
        raise AssertionError('Path selection bypassed the production frame engine')
    monkeypatch.setattr('studio.beam.flare_beam', forbidden_legacy_adapter)
    service = PreviewService()
    source = snapshot('Flare bench')
    try:
        all_paths = service.render(source, 32, 21, 0, threading.Event())[0]
        selected = service.render(source, 32, 21, 0, threading.Event(), selected=[(1, 0)])[0]
        service.render(source, 32, 21, 0, threading.Event())
        assert calls == [None, ((1, 0),)]
        assert all_paths[1]['key'] != selected[1]['key']
        with pytest.raises(ValueError):
            service.render(source, 32, 21, 0, threading.Event(), selected=[(1.5, 0)])
    finally:
        service.close()


def test_missing_gpu_does_not_publish_or_poison_a_recovered_device(monkeypatch):
    service = PreviewService()
    try:
        with pytest.raises(RuntimeError, match='NVIDIA'):
            service.render(snapshot(), 32, 21, 0, threading.Event())
        assert not service.frame_entries
        monkeypatch.setattr(frame, 'render_frame', rendered)
        result = service.render(snapshot(), 32, 21, 0, threading.Event(), gpu=object())[0]
        assert result[1]['backend'] == 'cuda' and not result[1]['frame_cache_hit']
    finally:
        service.close()


@pytest.mark.parametrize('scene,preference', [('Flare bench', 'flare_backend'), ('Bokeh lights', 'bokeh_backend')])
def test_successful_cuda_routing_for_an_optix_preference_still_caches(monkeypatch, scene, preference):
    calls = []
    def compute(*args, **kwargs):
        calls.append(1)
        return rendered(*args, **kwargs)
    monkeypatch.setattr(frame, 'render_frame', compute)
    p = snapshot(scene).project()
    p.preview[preference] = 'optix'
    source, device = DocumentSession(p).snapshot(calculation_only=True), object()
    service = PreviewService()
    try:
        first = service.render(source, 32, 21, 0, threading.Event(), gpu=device)
        second = service.render(source, 32, 21, 1, threading.Event(), gpu=device)
        assert first[0][1]['backend'] == 'cuda' and first[1] is None
        assert first[2] is second[2] is None
        assert len(calls) == 1 and second[0][1]['frame_cache_hit'] is True
    finally:
        service.close()
