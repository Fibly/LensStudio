"""Production native flare route: agreement with the adaptive beam, contract fields, fallback.

The native route runs on the device; these tests need CUDA. Agreement is
checked against studio.beam with the same physics (an independent integrator
with witnesses and curved-boundary refinement).
"""
import numpy as np
import pytest

from studio import frame
from studio.beam import flare_beam
from studio.model import example
from studio.native_flare import available, native_flare

pytestmark = pytest.mark.gpu


@pytest.fixture(scope='module')
def device():
    from studio.render import GPU
    gpu = GPU()
    if not available(gpu):
        gpu.close()
        pytest.skip('The CUDA library has no production flare route')
    yield gpu
    gpu.close()


def gauss():
    p = example('Double Gauss study')
    p.preview['scene'] = 'Flare bench'
    return p


SELECTED = [(2, 1), (4, 2), (8, 7), (10, 1), (12, 3)]


def agreement(a, b):
    lit = b > 1e-3 * b.max()
    local = np.abs(a - b) <= .02 * np.abs(b) + .002 * b.max()
    return np.abs(a - b).sum() / b.sum(), local[lit].mean(), abs(a.sum() / b.sum() - 1)


@pytest.mark.parametrize('quality', ['fast', 'regular'])
def test_native_route_agrees_with_the_adaptive_beam(device, quality):
    reference, beam_report = flare_beam(gauss(), 96, 64, quality='regular', selected=SELECTED, gpu=device)
    image, report = native_flare(gauss(), 96, 64, quality=quality, gpu=device, selected=SELECTED)
    assert report['estimator'] == 'native_area_flare' and report['backend'] == 'cuda'
    l1, local, power = agreement(image, reference)
    assert l1 <= .01 and local >= .995 and power <= .005, (l1, local, power)
    reference_paths = {tuple(r['path']): sum(r['energy']) for r in beam_report['per_path']}
    total = sum(reference_paths.values())
    for row in report['per_path']:
        expected = reference_paths[tuple(row['path'])]
        if expected >= 1e-4 * total:
            assert abs(sum(row['energy']) / expected - 1) <= .01, row['path']
        assert set(row) >= {'centroid_mm', 'bounds_mm', 'valid_rays', 'unknown_launch_fraction'}
    assert report['clipped_triangles'] > 0 and report['bisection_rays'] > 0  # boundary power is recovered
    assert report['energy_interval']['closed'] is True and report['numerical_qualified'] is True


def test_batch_splitting_does_not_change_the_frame(device):
    whole, _ = native_flare(gauss(), 64, 43, quality='fast', gpu=device, selected=SELECTED)
    single, report = native_flare(gauss(), 64, 43, quality='fast', gpu=device, selected=SELECTED, path_batch=1)
    np.testing.assert_allclose(single, whole, rtol=0, atol=1e-5 * whole.max())
    assert report['device_calls'] == len(SELECTED) * 3


def test_a_library_without_the_route_falls_back_to_the_cpu_beam_with_a_reason(device, monkeypatch):
    monkeypatch.setattr(device, 'production_flare', False)
    image, report = native_flare(gauss(), 32, 21, quality='fast', gpu=device, selected=SELECTED[:1])
    assert report['estimator'] == 'adaptive_area_beam' and report['fallback_reason']
    assert np.isfinite(image).all()


def test_frame_contract_serves_selected_paths_through_the_device_route(device):
    p = gauss()
    p.preview['scene_path'] = 'remembered-import.glb'  # flare transport never uses it
    prepared = frame.prepare(p, 48, 32, 'fast', selected=SELECTED[:2])
    image, report = frame.render_frame(prepared, device=device)
    assert report['backend'] == 'CUDA' and report['fallback_reason'] is None
    assert report['estimator'] == 'device_area_flare' and [row['path'] for row in report['per_path']] == [
        list(path) for path in SELECTED[:2]]
    assert set(report['per_path'][0]) == set(frame.PATH_FIELDS) and report['complete'] is True
