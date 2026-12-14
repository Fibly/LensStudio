"""Configured final flare quality and explicit interactive drafts stay distinct."""
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from studio.flare_preview import PhysicalFlarePreview
from studio.model import example


@pytest.fixture
def clipped_pupil(monkeypatch):
    """An affine ghost behind a radius-2 stop in a radius-4 incident disk.

    The physical stop passes exactly one quarter of the incident power. Only
    transport is analytical; the production mesh refinement and pixel-area
    rasterizer reconstruct the clipped domain.
    """
    p = example()
    p.surfaces[0].aperture = 4.
    p.sensor_width = p.sensor_height = 12.
    p.wavelengths = [.5875618]
    p.preview.update(flare_grid=33, flare_refinement=2)

    def trace(project, surfaces, origins, directions, plane, **kwargs):
        rays = np.zeros((len(origins), 11))
        rays[:, :2] = origins[:, :2]
        rays[:, 7] = 1.
        rays[:, 8] = np.sum(origins[:, :2] ** 2, axis=1) < 4.
        rays[:, 9] = 1. - rays[:, 8]
        return rays, None, None

    monkeypatch.setattr('studio.optics.system_trace', trace)
    monkeypatch.setattr('studio.flare_preview.source_projection',
                        lambda *args: {'status': 'on_sensor'})
    return p


def clipped_frame(p, renderer=None, **options):
    return (renderer or PhysicalFlarePreview()).render(
        p, 64, 64, backend='cpu', selected=[(1, 0)], **options)


def test_default_final_quality_does_not_drop_coarse_clipped_pupil_energy(clipped_pupil):
    image, _, report = clipped_frame(clipped_pupil)
    # Irradiance integrated over the sensor recovers the known stop area ratio.
    flux = image.sum((0, 1), dtype=float) * (144. / 4096.)
    np.testing.assert_allclose(flux, .25, rtol=.02, atol=0.)
    assert report['refinement_levels'] == 2
    assert not report['draft']
    assert report['sampling_qualified'] is None


@pytest.mark.parametrize('levels', [0, 1, 3])
def test_omitted_options_honor_configured_refinement_including_zero(clipped_pupil, levels):
    clipped_pupil.preview['flare_refinement'] = levels
    image, _, report = clipped_frame(clipped_pupil)
    expected, _, explicit = clipped_frame(
        clipped_pupil, grid=33 if levels == 0 else 65, refinement=levels)
    np.testing.assert_array_equal(image, expected)
    assert report['refinement_levels'] == explicit['refinement_levels'] == levels
    assert report['draft'] == (levels == 0)


def test_explicit_grid_and_draft_are_preserved_and_have_separate_frame_cache(clipped_pupil):
    renderer = PhysicalFlarePreview()
    final, _, final_report = clipped_frame(clipped_pupil, renderer)
    draft, _, draft_report = clipped_frame(clipped_pupil, renderer, grid=17, refinement=0)
    assert draft_report['grid'] == 17 and draft_report['refinement_levels'] == 0
    assert draft_report['draft'] and not draft_report['frame_cache_hit']
    assert draft.sum() < final.sum() * .95
    again, _, cached = clipped_frame(clipped_pupil, renderer)
    np.testing.assert_array_equal(again, final)
    assert cached['frame_cache_hit'] and not final_report['frame_cache_hit']
    explicit, _, report = clipped_frame(clipped_pupil, grid=17)
    expected, _, _ = clipped_frame(clipped_pupil, grid=17, refinement=2)
    np.testing.assert_array_equal(explicit, expected)
    assert report['grid'] == 17


def test_gesture_service_uses_the_complete_fast_frame_contract(monkeypatch):
    from studio.services.preview import PreviewService
    p = example()
    p.preview['scene'] = 'Flare bench'
    calls = []

    def capture(prepared, device=None, cancel=None):
        calls.append(prepared.quality)
        return np.zeros((prepared.height, prepared.width, 3)), {'backend': 'cpu', 'complete': True,
            'numerical_qualified': True, 'qualified': False, 'quality': prepared.quality, 'detail': {}}

    service = PreviewService()
    monkeypatch.setattr('studio.frame.render_frame', capture)
    try:
        image, failed, reason = service.draft(p, 16, 16, threading.Event())
        assert image.shape == (16, 16, 3) and failed is None and reason is None
        assert calls == ['draft']
    finally:
        service.close()


def test_fast_flare_submits_one_complete_frame_with_the_selected_quality(monkeypatch):
    from studio import window_preview
    from studio.session import DocumentSession
    p = example()
    p.analysis['backend'] = 'cpu'
    p.preview['scene'] = 'Flare bench'
    calls = []
    submitted = []

    def capture(snapshot, width, height, sample, cancel, **options):
        calls.append(options)
        return (np.zeros((height, width, 3)), {'complete': True, 'detail': {'per_path': []}}), None, None

    owner = SimpleNamespace(
        p=p, gpu=object(), closing=False, blender_preview_paused=False, revision=3,
        session=DocumentSession(p),
        invalidate_image=lambda: None,
        preview_status=SimpleNamespace(setText=lambda text: None),
        flare_panel=SimpleNamespace(stop=SimpleNamespace(setEnabled=lambda enabled: None),
                                   set_progress=lambda *args: None),
        preview_service=SimpleNamespace(render=capture),
        jobs=SimpleNamespace(cancel=lambda kind: None,
                             submit=lambda revision, kind, work: submitted.append((kind, work))))
    monkeypatch.setattr('studio.display.prepare_preview', lambda result: result)
    window_preview.PreviewControl.compute_flare(owner)
    assert len(submitted) == 1 and submitted[0][0] == 'flare_physical'
    submitted[0][1](threading.Event())
    assert calls[0]['gpu'] is owner.gpu
    assert calls[0]['fast'] is True
    assert 'sample_budget' not in calls[0]
