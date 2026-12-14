"""Real spherical-reflection fold against independent radial pixel-box integrals.

The fixture integrates r*dtheta*dr through
rho(r)=r*(-R^2+2*(R-Z)*sqrt(R^2-r^2))/(R^2-2*r^2), including both branches.
It contains no candidate trace, mesh, raster or image normalization. All pixels
partition the known per-channel power .5**4. The native trace was separately
checked against this reflection formula before generating the fixture.
"""
import json
from pathlib import Path

import numpy as np
import pytest

from studio import beam
from studio.model import Project
from studio.native_flare import PRESETS, available, native_flare

pytestmark = pytest.mark.gpu
FIXTURE = Path(__file__).parent/'fixtures/render-fold27'


@pytest.fixture(scope='module')
def rendered():
    from studio.render import GPU
    gpu = GPU()
    if not available(gpu):
        gpu.close()
        pytest.skip('The checked native area extension is required')
    definition = json.loads((FIXTURE/'reference.json').read_text(encoding='utf8'))
    expected = np.load(FIXTURE/'reference.npz')['image']
    p = Project.from_dict(definition['project'])
    result = {}
    def forbidden(*args, **kwargs):
        raise AssertionError('A native fold regression entered the CPU recovery route')
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(beam, 'flare_beam', forbidden)
            for quality in ('fast', 'regular'):
                result[quality] = native_flare(p, 64, 64, quality=quality, gpu=gpu, selected=[(1, 0)])
            tighter = {key: PRESETS['regular'][key]*.5 for key in (
                'position_px', 'power', 'area_px2', 'boundary_px',
                'crossing_fraction', 'sagitta_ratio', 'boundary_position_px')}
            result['tight'] = native_flare(p, 64, 64, quality='regular', gpu=gpu,
                                           selected=[(1, 0)], **tighter)
        yield expected, result
    finally:
        gpu.close()


@pytest.mark.parametrize('quality', ['fast', 'regular', 'tight'])
def test_native_fold_preserves_the_box_image_and_known_power(rendered, quality):
    expected, frames = rendered
    image, report = frames[quality]
    assert report['backend'] == 'cuda' and not report['fallback_reason']
    assert report['numerical_qualified'] is True and not any(report['unresolved'].values()), report
    assert report['qualified'] is False  # independent evidence has a scoped meaning
    pixel = 1/64**2
    np.testing.assert_allclose(image.sum((0, 1))*pixel, .5**4,
                               rtol=.005 if quality == 'fast' else .001)
    limit = .02 if quality == 'fast' else .01
    assert np.quantile(abs(image-expected).max(2), .99) <= limit*expected.max()


def test_fast_fold_is_nearly_identical_to_regular(rendered):
    _, frames = rendered
    fast, regular = frames['fast'][0], frames['regular'][0]
    difference = abs(fast-regular)
    lit = regular > 1e-3*regular.max()
    assert difference.sum()/regular.sum() <= .01
    assert (difference <= .02*abs(regular)+.002*regular.max())[lit].mean() >= .995
    assert difference.max() <= .05*regular.max()


def test_regular_fold_converges_on_the_reused_device_context(rendered):
    _, frames = rendered
    regular, tight = frames['regular'][0], frames['tight'][0]
    assert abs(regular-tight).sum()/tight.sum() <= .005
