"""Built-in camera scenes must reach the shared complete-frame entry point."""
import threading
import types

import numpy as np
import pytest

from studio import frame
from studio.model import example


def test_each_builtin_image_mode_reaches_the_complete_frame_contract():
    from studio.ui.editors import IMAGE_MODES
    for _, scene in IMAGE_MODES:
        if scene is not None:
            p = example()
            p.preview['scene'] = scene
            assert frame.supports(p), scene


@pytest.mark.parametrize('scene', ['Focus chart', 'Depth study'])
@pytest.mark.parametrize('quality', ['fast', 'regular'])
def test_camera_scene_uses_one_native_scene_frame(monkeypatch, scene, quality):
    calls = []
    cancel = threading.Event()
    module = types.SimpleNamespace()

    def compute(prepared, cancel):
        project, width, height = prepared.project, prepared.width, prepared.height
        gpu, quality = module, prepared.quality
        calls.append((project.preview['scene'], width, height, quality, gpu, cancel))
        return np.full((height, width, 3), .125), {
            'backend': 'cuda', 'estimator': 'native_area_scene', 'quality': quality,
            'numerical_qualified': True, 'unresolved': {}, 'traced_rays': 38,
            'pixel_response': 'box',
            'energy_interval': {'lower': [1., 2., 3.], 'upper': [1., 2., 3.]},
        }

    module.complete_frame = compute
    p = example()
    p.preview['scene'] = scene
    assert frame.supports(p)
    prepared = frame.prepare(p, 32, 21, quality)
    image, report = frame.render_frame(prepared, device=module, cancel=cancel)
    assert calls == [(scene, 32, 21, quality, module, cancel)]
    np.testing.assert_array_equal(image, .125)
    assert report['complete'] and report['numerical_qualified']
    assert report['qualified'] is False and report['backend'] == 'cuda'
    assert report['rays'] == 38 and report['quality'] == quality
    assert report['energy_interval'] == report['detail']['energy_interval']
    assert report['per_path'] is None and report['pixel_response'] == 'box'


@pytest.mark.parametrize('scene', ['Focus chart', 'Depth study'])
def test_camera_scene_retains_unresolved_gpu_transport_details(monkeypatch, scene):
    module = types.SimpleNamespace()
    detail = {
        'backend': 'CUDA / OptiX', 'estimator': 'device_pixel_box',
        'energy_interval': {'closed': False},
        'numerical_qualified': False, 'unresolved': {'source_interpolation': 2},
        'traced_rays': 19,
    }
    module.complete_frame = lambda *args, **kwargs: (np.zeros((21, 32, 3)), detail)
    p = example()
    p.preview['scene'] = scene
    _, report = frame.render_frame(frame.prepare(p, 32, 21), module)
    assert not report['numerical_qualified'] and not report['qualified']
    assert report['unresolved'] == detail['unresolved']
    assert report['fallback_reason'] is None and not report['device_failed']
    assert report['backend'] == 'CUDA / OptiX' and report['rays'] == 19


@pytest.mark.parametrize('scene', ['Focus chart', 'Depth study'])
def test_camera_scene_cancellation_propagates_without_a_frame(monkeypatch, scene):
    module = types.SimpleNamespace()

    def cancelled(*args, **kwargs):
        raise InterruptedError('Scene cancelled')

    module.complete_frame = cancelled
    p = example()
    p.preview['scene'] = scene
    with pytest.raises(InterruptedError, match='Scene cancelled'):
        frame.render_frame(frame.prepare(p, 32, 21), module, cancel=threading.Event())


@pytest.mark.parametrize('scene', ['Focus chart', 'Depth study'])
def test_imported_camera_subject_keeps_the_existing_imported_scene_route(scene):
    p = example()
    p.preview.update(scene=scene, scene_path='owned-fixture.glb')
    assert not frame.supports(p)
    with pytest.raises(frame.UnsupportedScene):
        frame.prepare(p, 32, 21)
