"""Multi-condition aiming and parallel CPU aiming return exactly what one condition at a time returns."""
import numpy as np
import pytest

import studio.optics as optics
from studio import _core
from studio.model import example


def project(name='Double Gauss study'):
    p = example(name)
    p.analysis['fields'] = [{'x': 0., 'y': 0.}, {'x': 3., 'y': 0.}, {'x': 0., 'y': 4.}]
    return p


def same(a, b):
    if isinstance(a, dict): return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)): return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if isinstance(a, np.ndarray): return a.shape == b.shape and np.array_equal(a, b, equal_nan=True)
    if isinstance(a, float) and np.isnan(a): return isinstance(b, float) and np.isnan(b)
    return a == b


def test_parallel_cpu_aiming_tiles_equal_one_call():
    p = project(); prepared = optics.PreparedOptics(p, distance=np.inf, device=False)
    surfaces, source, infinite, launch = prepared.aim_source([0., 3.], np.inf, p.wavelengths[0])
    stop = optics.stop_index(prepared.p)
    xy = optics.pupil(15, prepared.p.surfaces[stop].aperture * .995)
    from studio.aiming import ReachabilityAtlas
    seeds = ReachabilityAtlas(surfaces, stop, source, infinite, launch).candidates(xy)
    whole = _core.aim_candidates(surfaces, xy, stop, source, infinite, launch, seeds)
    tiled = optics._aim_tiles(lambda tile: _core.aim_candidates(surfaces, xy[tile], stop, source, infinite, launch, seeds[tile]), len(xy), None, size=7)
    assert whole.tobytes() == tiled.tobytes()


def test_cancelled_tiles_stop_with_the_usual_error():
    import threading
    cancel = threading.Event(); cancel.set()
    with pytest.raises(InterruptedError, match='Optical work cancelled'):
        optics._aim_tiles(lambda tile: np.zeros((tile.stop - tile.start, 9)), 40, cancel)


@pytest.mark.gpu
@pytest.mark.parametrize('name', ['Double Gauss study', 'Zoom study'])
def test_analysis_is_identical_with_and_without_multi_condition_prefetch(name, monkeypatch):
    p = project(name)
    with_prefetch = optics.analyze(p, n=9, distance=float('inf'))
    monkeypatch.setattr(optics.PreparedOptics, 'prefetch_aims', lambda self, requests: None)
    without = optics.analyze(p, n=9, distance=float('inf'))
    assert with_prefetch['backend'] == without['backend']
    assert same(with_prefetch, without)


@pytest.mark.gpu
def test_multi_condition_kernels_match_single_condition_calls():
    p = project(); prepared = optics.PreparedOptics(p, distance=np.inf)
    if not getattr(prepared.gpu, 'multi_aiming', False): pytest.skip('CUDA multi-condition aiming unavailable')
    from studio.aiming import ReachabilityAtlas, launch_origins
    stop = optics.stop_index(prepared.p); xy = optics.pupil(9, prepared.p.surfaces[stop].aperture * .995)
    plans = [prepared.aim_source(field, np.inf, w) for field in ([0., 0.], [3., 0.], [0., 4.]) for w in p.wavelengths]
    sets = {key: i for i, key in enumerate(dict.fromkeys(id(plan[0]) for plan in plans))}
    stacked = np.stack([next(plan[0] for plan in plans if id(plan[0]) == key) for key in sets])
    origins = [launch_origins(s, stop, source, infinite, launch)[0] for s, source, infinite, launch in plans]
    for mode in (False, True):
        multi = prepared.gpu.seedmap_multi(stacked, np.concatenate(origins), np.repeat(np.arange(len(plans)), [len(o) for o in origins]),
                                           [sets[id(plan[0])] for plan in plans], np.array([plan[1] for plan in plans]), [int(mode)] * len(plans), stop, True)
        single = np.concatenate([prepared.gpu.seedmap(s, o, stop, source, infinite, mode) for (s, source, infinite, _), o in zip(plans, origins)])
        assert multi.tobytes() == single.tobytes()
    seeds = [ReachabilityAtlas(s, stop, source, infinite, launch, gpu=prepared.gpu).candidates(xy) for s, source, infinite, launch in plans]
    multi = prepared.gpu.aim_candidates_multi(stacked, np.tile(xy, (len(plans), 1)), np.repeat(np.arange(len(plans)), len(xy)), [sets[id(plan[0])] for plan in plans],
                                              np.array([plan[1] for plan in plans]), [plan[3] for plan in plans], stop, True, np.concatenate(seeds))
    single = np.concatenate([prepared.gpu.aim_candidates(s, xy, stop, source, infinite, launch, k) for (s, source, infinite, launch), k in zip(plans, seeds)])
    assert multi.tobytes() == single.tobytes()
    prepared.close()


def test_a_cancelled_parallel_solve_starts_no_native_work():
    import threading
    cancel = threading.Event(); started = []
    def function(tile):
        started.append(tile); cancel.set(); return np.zeros((tile.stop - tile.start, 9))
    with pytest.raises(InterruptedError, match='Optical work cancelled'):
        optics._aim_tiles(function, 400, cancel, size=4)
    # Tiles already running may finish; none starts after the cancellation.
    assert len(started) <= 4


@pytest.mark.gpu
def test_multi_condition_wrappers_reject_malformed_records():
    p = project(); prepared = optics.PreparedOptics(p, distance=np.inf)
    if not getattr(prepared.gpu, 'multi_aiming', False): pytest.skip('CUDA multi-condition aiming unavailable')
    s = prepared.surfaces(p.wavelengths[0])
    with pytest.raises(ValueError):
        prepared.gpu.seedmap_multi(s[None, :, :20], np.zeros((1, 3)), [0], [0], np.zeros((1, 3)), [0], 1, True)
    with pytest.raises(ValueError):
        prepared.gpu.aim_candidates_multi(s[None], np.zeros((1, 2)), [0], [0], np.zeros((1, 3)), [0.], 1, True, np.zeros((1, 16, 3)))
    prepared.close()


@pytest.mark.gpu
def test_prefetch_in_small_groups_gives_the_same_analysis(monkeypatch):
    p = project('Zoom study')
    reference = optics.analyze(p, n=9, distance=float('inf'))
    monkeypatch.setattr(optics, '_PREFETCH_BYTES', 1)
    grouped = optics.analyze(p, n=9, distance=float('inf'))
    assert same(reference, grouped)


@pytest.mark.gpu
def test_multi_condition_wrappers_require_one_value_per_condition():
    p = project(); prepared = optics.PreparedOptics(p, distance=np.inf)
    if not getattr(prepared.gpu, 'multi_aiming', False): pytest.skip('CUDA multi-condition aiming unavailable')
    s = prepared.surfaces(p.wavelengths[0])
    with pytest.raises(ValueError):
        prepared.gpu.aim_candidates_multi(s[None], np.zeros((1, 2)), [0], [0], np.zeros((1, 3)), np.empty((1, 0)), 1, True, np.zeros((1, 16, 4)))
    with pytest.raises(ValueError):
        prepared.gpu.seedmap_multi(s[None], np.zeros((1, 3)), [[0]], [0], np.zeros((1, 3)), [0], 1, True)
    prepared.close()


def test_cancellation_is_seen_while_waiting_behind_other_tiles():
    import threading, time
    gate = threading.Event(); cancel = threading.Event()
    blockers = [optics._aim_workers().submit(gate.wait, 5) for _ in range(8)]
    timer = threading.Timer(.05, cancel.set); timer.start(); begin = time.perf_counter()
    try:
        with pytest.raises(InterruptedError, match='Optical work cancelled'):
            optics._aim_tiles(lambda tile: np.zeros((tile.stop - tile.start, 9)), 64, cancel, size=4)
        assert time.perf_counter() - begin < 1.
    finally:
        gate.set(); timer.cancel()
        for blocker in blockers: blocker.result()


def test_skipped_image_mappings_leave_every_other_analysis_value_unchanged():
    p = project()
    full = optics.analyze(p, n=9, distance=float('inf')); light = optics.analyze(p, n=9, distance=float('inf'), mappings=False)
    assert all(value is None for value in light['image_mapping_per_wavelength'].values())
    for a, b in zip(full['rows'], light['rows']):
        assert np.isnan(b['distortion_vector_percent'])
        for key in a:
            if not key.startswith(('distortion_', 'chief_', 'parabasal_')): assert a[key] == b[key] or (a[key] != a[key] and b[key] != b[key])
