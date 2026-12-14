"""Saved pixels and metadata must describe the one frame that actually ran."""
import json
import threading

import numpy as np
import pytest

from studio.model import example
from studio.services.export_queue import render_export
from studio.session import DocumentSession


pytestmark = pytest.mark.usefixtures('stub_export_gpu')


@pytest.mark.parametrize('scene,mode', [('Flare bench', 'reference'), ('Bokeh lights', 'fast'),
                                       ('Focus chart', 'fast'), ('Depth study', 'reference')])
def test_export_saves_one_linear_frame_without_averaging_or_sample_claims(tmp_path, monkeypatch, scene, mode):
    import OpenEXR
    p = example()
    p.preview.update(scene=scene, exposure=12.)
    calls = []
    pixels = np.linspace(.001, .1, 32*16*3).reshape(16, 32, 3)
    def render(self, snapshot, width, height, sample, cancel, **kwargs):
        calls.append((sample, kwargs['fast']))
        return (pixels, {'complete': True, 'quality': 'fast' if kwargs['fast'] else 'regular',
                         'backend': 'CUDA', 'qualified': False, 'numerical_qualified': True,
                         'estimator': 'adaptive_area_beam', 'rays': 123, 'unresolved': {},
                         'fallback_reason': None}), None, None
    monkeypatch.setattr('studio.services.preview.PreviewService.render', render)
    def forbidden_legacy(*args, **kwargs):
        raise AssertionError('A complete-frame export entered the legacy repeated flare route')
    monkeypatch.setattr('studio.render.physical_flare', forbidden_legacy)
    progress = []
    target = tmp_path/'frame.exr'
    result = render_export(DocumentSession(p).snapshot(), target,
                           {'mode': mode, 'backend': 'cpu', 'width': 32, 'height': 16,
                            'samples': 999, 'require_resolved': True}, threading.Event(),
                           lambda done, total: progress.append((done, total)))
    assert calls == [(0, mode == 'fast')]
    assert progress == [(1, 1)]
    with OpenEXR.File(str(target)) as saved:
        np.testing.assert_allclose(saved.channels()['RGB'].pixels, pixels, rtol=1e-7)
    metadata = json.loads(target.with_suffix('.exr.json').read_text())
    diagnostics = metadata['diagnostics']
    assert diagnostics['frames'] == 1 and diagnostics['rays'] == 123
    assert diagnostics['qualified'] is False and diagnostics['numerical_qualified'] is True
    assert 'samples' not in diagnostics and 'requested_samples' not in diagnostics
    assert result['metadata']['linear_EXR_exposure_applied'] is False


@pytest.mark.parametrize('complete,resolved', [(False, True), (True, False)])
@pytest.mark.parametrize('scene', ['Bokeh lights', 'Focus chart', 'Depth study'])
def test_incomplete_or_unresolved_export_keeps_the_previous_file(tmp_path, monkeypatch, complete, resolved, scene):
    p = example()
    p.preview['scene'] = scene
    def render(*args, **kwargs):
        return (np.ones((16, 32, 3)), {'complete': complete, 'numerical_qualified': resolved,
                                      'qualified': False, 'backend': 'CUDA'}), None, None
    monkeypatch.setattr('studio.services.preview.PreviewService.render', render)
    monkeypatch.setattr('studio.render.physical_flare', lambda *a, **k: (_ for _ in ()).throw(
        AssertionError('A complete-frame export entered the legacy flare route')))
    target = tmp_path/'frame.exr'
    target.write_bytes(b'previous')
    with pytest.raises((ValueError, RuntimeError)):
        render_export(DocumentSession(p).snapshot(), target,
                       {'backend': 'cpu', 'width': 32, 'height': 16, 'require_resolved': True},
                       threading.Event())
    assert target.read_bytes() == b'previous'
    assert not target.with_suffix('.exr.json').exists()


def test_cancellation_at_frame_completion_preserves_previous_export(tmp_path, monkeypatch):
    p = example()
    p.preview['scene'] = 'Flare bench'
    def render(*args, **kwargs):
        return (np.ones((16, 32, 3)), {'complete': True, 'numerical_qualified': True,
                                      'qualified': False, 'backend': 'CUDA'}), None, None
    monkeypatch.setattr('studio.services.preview.PreviewService.render', render)
    monkeypatch.setattr('studio.render.physical_flare', lambda *a, **k: (_ for _ in ()).throw(
        AssertionError('A complete-frame export entered the legacy flare route')))
    target = tmp_path/'frame.exr'
    target.write_bytes(b'previous')
    cancel = threading.Event()
    with pytest.raises(InterruptedError):
        render_export(DocumentSession(p).snapshot(), target,
                       {'backend': 'cpu', 'width': 32, 'height': 16}, cancel,
                       lambda done, total: cancel.set())
    assert target.read_bytes() == b'previous'
