"""Real decentered/clipped ghosts must resolve before claiming a qualified frame."""
import json
from pathlib import Path

import numpy as np
import pytest

pytestmark = pytest.mark.gpu
DATA = json.loads((Path(__file__).parent/'fixtures/native-gauss-curve27/remaining.json').read_text())


@pytest.mark.parametrize('case', DATA['cases'], ids=lambda case: case['id'])
def test_real_ghost_resolves_its_fixed_numerical_criteria(case):
    from studio.model import Project
    from studio.native_flare import native_flare
    from studio.render import GPU
    p = Project.from_dict(DATA['projects'][case['project']])
    ref = case['reference']
    g = GPU()
    try:
        image, report = native_flare(p, case['width'], case['height'], quality=case['quality'], gpu=g,
                                     selected=[ref['path']])
    finally:
        g.close()
    assert report['backend'] == 'cuda' and not report.get('fallback_reason')
    assert report['numerical_qualified'] and not any(report['unresolved'].values()), report['limit_detail']
    if 'initial_pass' in report:
        first = report['initial_pass']
        assert first['unresolved']['refinement_limit'] > 0
        assert report['grid'] - 1 == 2 * (first['grid'] - 1)
        assert report['traced_rays'] > first['traced_rays'] > 0
        assert report['elapsed_ms'] > first['elapsed_ms'] > 0
    check_ghost_pixels(p, case, image)


@pytest.mark.parametrize('case', DATA['cases'], ids=lambda case: case['id'])
def test_gpu_frame_resolves_real_ghost(case):
    from studio import frame
    from studio.model import Project
    from studio.render import GPU
    p = Project.from_dict(DATA['projects'][case['project']])
    prepared = frame.prepare(p, case['width'], case['height'], case['quality'],
                             selected=[case['reference']['path']])
    gpu = GPU()
    try:
        image, report = frame.render_frame(prepared, gpu)
    finally:
        gpu.close()
    assert report['backend'] == 'CUDA' and not report.get('fallback_reason')
    assert report['numerical_qualified'] and not any(report['unresolved'].values())
    check_ghost_pixels(p, case, image)


def check_ghost_pixels(p, case, image):
    ref = case['reference']
    power_limit, centroid_limit = (.01, .25) if case['quality'] == 'fast' else (.0025, .1)
    pixel = p.sensor_width*p.sensor_height/(case['width']*case['height'])
    np.testing.assert_allclose(image.sum((0, 1))*pixel, ref['energy'], rtol=power_limit, atol=1e-17)
    weights = image.sum(2)
    centre = np.array([(weights.sum(0)*(np.arange(case['width'])+.5)).sum(),
                       (weights.sum(1)*(np.arange(case['height'])+.5)).sum()])/weights.sum()
    dimension = ref['dimensions'].index([case['width'], case['height']])
    assert np.linalg.norm(centre-np.asarray(ref['centroid_mean_px'][dimension])) <= centroid_limit
