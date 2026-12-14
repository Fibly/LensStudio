"""Real 640-pixel Gauss ghost whose valid normal bracket was discarded."""
import json
from pathlib import Path

import numpy as np
import pytest

pytestmark = pytest.mark.gpu


def test_gauss_ghost_resolves_the_requested_curve_tolerance():
    from studio.model import Project
    from studio.native_flare import native_flare
    from studio.render import GPU
    data = json.loads((Path(__file__).parent/'fixtures/native-gauss-curve27/case.json').read_text())
    p = Project.from_dict(data['project'])
    gpu = GPU()
    try:
        image, report = native_flare(p, data['width'], data['height'], quality='fast', gpu=gpu,
                                     selected=[data['path']])
    finally:
        gpu.close()
    assert report['backend'] == 'cuda' and not report.get('fallback_reason')
    assert report['numerical_qualified'] and not any(report['unresolved'].values()), report['limit_detail']
    pixel = p.sensor_width*p.sensor_height/(data['width']*data['height'])
    np.testing.assert_allclose(image.sum((0, 1))*pixel, data['reference']['energy'], rtol=.01, atol=1e-17)
    value = image.sum(2)
    centroid = np.array([(value.sum(0)*(np.arange(data['width'])+.5)).sum(),
                         (value.sum(1)*(np.arange(data['height'])+.5)).sum()])/value.sum()
    index = data['reference']['dimensions'].index([data['width'], data['height']])
    assert np.linalg.norm(centroid-np.asarray(data['reference']['centroid_mean_px'][index])) <= .25
