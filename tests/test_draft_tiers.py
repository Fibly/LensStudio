"""Flare draft grids: coarser launch grids only while drafts keep missing the budget."""
import threading

import numpy as np

from studio.model import example
from studio.services.preview import DRAFT_BUDGET_MS, FLARE_DRAFT_GRIDS, FlareDraftGrids, PreviewService


def report(elapsed, trace=None):
    return {'elapsed_ms': elapsed, 'stage_timings': {'trace_ms': elapsed * .8 if trace is None else trace}}


def test_warm_up_and_single_slow_drafts_never_change_the_grid():
    grids = FlareDraftGrids(); key = 'lens'
    for _ in range(2): grids.record(key, report(300.))
    assert grids.grid(key) == 17
    for elapsed in (60., 60., 20., 60., 60., 20.): grids.record(key, report(elapsed))
    assert grids.grid(key) == 17


def test_three_slow_drafts_step_one_grid_down_with_a_new_warm_up():
    grids = FlareDraftGrids(); key = 'lens'
    for _ in range(2): grids.record(key, report(55.))
    for _ in range(3): grids.record(key, report(55.))
    assert grids.grid(key) == 13
    for _ in range(4): grids.record(key, report(45.))
    assert grids.grid(key) == 13
    grids.record(key, report(45.)); assert grids.grid(key) == 9
    for _ in range(10): grids.record(key, report(80.))
    assert grids.grid(key) == FLARE_DRAFT_GRIDS[-1] == 9


def test_a_finer_grid_returns_only_when_its_predicted_trace_fits_with_margin():
    grids = FlareDraftGrids(); key = 'lens'
    for _ in range(5): grids.record(key, report(55.))
    for _ in range(5): grids.record(key, report(45.))
    assert grids.grid(key) == 9
    grids.states[key]['missed'].clear()
    # 30 ms at 9 with a 22 ms trace predicts 8 + 22 * (13/9)^2 = 54 ms at 13: stay.
    for _ in range(30): grids.record(key, report(30., 22.))
    assert grids.grid(key) == 9
    # 12 ms with a 6 ms trace predicts 18.5 ms, within 80% of the budget.
    for _ in range(11): grids.record(key, report(12., 6.))
    assert grids.grid(key) == 9
    grids.record(key, report(12., 6.)); assert grids.grid(key) == 13
    assert DRAFT_BUDGET_MS <= 33


def test_lens_structures_keep_separate_grids():
    grids = FlareDraftGrids()
    for _ in range(5): grids.record('a', report(55.))
    assert grids.grid('a') == 13 and grids.grid('b') == 17


def test_service_flare_drafts_use_draft_quality_and_reuse_an_unchanged_frame(monkeypatch):
    service = PreviewService(); used = []
    def render(prepared, device=None, cancel=None):
        used.append(prepared.quality)
        return np.zeros((prepared.height, prepared.width, 3)), {'complete': True, 'backend': 'cpu',
            'numerical_qualified': True, 'qualified': False, 'quality': prepared.quality, 'detail': {}}
    monkeypatch.setattr('studio.frame.render_frame', render)
    p = example('Double Gauss'); p.preview['scene'] = 'Flare bench'
    try:
        for _ in range(7): service.draft(p, 32, 24, threading.Event())
        assert used == ['draft']
        # Identity labels do not make a different optical image.
        q = p.clone()
        for surface in q.surfaces: surface.uid += 'x'
        service.draft(q, 32, 24, threading.Event())
        assert used == ['draft']
        q.preview['light_x'] += .01
        service.draft(q, 32, 24, threading.Event())
        assert used == ['draft', 'draft']
    finally:
        service.close()


def test_slow_flare_edits_only_reduce_the_live_pixel_grid(monkeypatch):
    from studio.session import DocumentSession
    import studio.services.preview as preview
    service = PreviewService()
    p = example('Double Gauss study')
    p.preview['scene'] = 'Flare bench'
    sizes = []

    def compute(prepared, **kwargs):
        sizes.append((prepared.width, prepared.height, prepared.quality))
        return np.ones((prepared.height, prepared.width, 3)), {'complete': True, 'backend': 'CUDA'}

    ticks = iter(i * .05 for i in range(100))
    from types import SimpleNamespace
    monkeypatch.setattr(preview, 'time', SimpleNamespace(perf_counter=lambda: next(ticks)))
    monkeypatch.setattr('studio.frame.render_frame', compute)
    try:
        for _ in range(6):
            p.preview['light_x'] += .01
            service.draft(p, 170, 102, threading.Event())
        assert sizes[:5] == [(170, 102, 'draft')] * 5
        assert sizes[5] == (130, 78, 'draft')
        service.render(DocumentSession(p).snapshot(), 170, 102, 0, threading.Event())
        assert sizes[-1] == (170, 102, 'regular')
    finally:
        service.close()


def test_frames_without_a_measured_trace_scale_as_a_whole():
    grids = FlareDraftGrids(); key = 'lens'
    for _ in range(5): grids.record(key, report(55.))
    assert grids.grid(key) == 13
    # 24 ms at 13 with no trace timing predicts 41 ms at 17: no promotion.
    for _ in range(20): grids.record(key, {'elapsed_ms': 24., 'stage_timings': {'trace_ms': 0.}})
    assert grids.grid(key) == 13


def test_draft_refuses_a_failed_gpu_result_even_on_repeated_requests(monkeypatch):
    service = PreviewService(); used = []
    def render(prepared, device=None, cancel=None):
        used.append(prepared.quality)
        return np.zeros((prepared.height, prepared.width, 3)), {'complete': True, 'backend': 'cpu',
            'fallback_reason': 'Device lost', 'device_failed': True, 'quality': prepared.quality,
            'numerical_qualified': True, 'qualified': False, 'detail': {}}
    monkeypatch.setattr('studio.frame.render_frame', render)
    p = example('Double Gauss'); p.preview['scene'] = 'Flare bench'
    device = object()
    try:
        for _ in range(8):
            import pytest
            with pytest.raises(RuntimeError, match='Device lost'):
                service.draft(p, 32, 24, threading.Event(), gpu=device)
        assert used == ['draft'] * 8
    finally:
        service.close()


def test_a_grid_that_missed_the_budget_is_not_tried_again():
    grids = FlareDraftGrids(); key = 'lens'
    for _ in range(5): grids.record(key, report(55.))
    assert grids.grid(key) == 13
    for _ in range(40): grids.record(key, {'elapsed_ms': 10., 'stage_timings': {'trace_ms': 1., 'raster_ms': 1.}})
    assert grids.grid(key) == 13


def test_raster_time_counts_as_grid_dependent():
    grids = FlareDraftGrids(); key = 'lens'
    for _ in range(5): grids.record(key, report(55.))
    for _ in range(5): grids.record(key, report(45.))
    grids.states[key]['missed'].clear()
    # 23 ms with 1 ms trace and 10 ms raster predicts 12 + 11 * (13/9)^2 = 35 ms at 13.
    for _ in range(30): grids.record(key, {'elapsed_ms': 23., 'stage_timings': {'trace_ms': 1., 'raster_ms': 10.}})
    assert grids.grid(key) == 9
