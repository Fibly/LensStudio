"""Native integral-only camera nodes against the closed-form projected solid angle.

Air planes: R100 front at z = 0, R8 rear at z = 5, sensor at z = 10 (40 mm, 16 px). The
pixel-box irradiance of a constant radiance through the R8 disk is the closed-form
projected solid angle integrated per pixel by 48-point Gauss quadrature. Needs CUDA.
"""
import math

import numpy as np
import pytest

pytestmark = pytest.mark.gpu


def test_camera_nodes_match_the_closed_form_disk_irradiance():
    from studio import bokeh_beam as bb, native_camera as nc, optics
    from studio.model import Surface, example
    from studio.pushforward import Stages
    from studio.render import GPU, spectral_weights
    p = example()
    p.preview['scene'] = 'Bokeh lights'
    p.surfaces = [Surface(0., 5., 100., 'Air', 'plane'), Surface(0., 5., 8., 'Air', 'plane')]
    p.sensor_width = p.sensor_height = 40.
    p.sensor_distance = 5.
    size, d, radius = 16, 5., 8.
    t, w = np.polynomial.legendre.leggauss(48)
    t, w = (t + 1) / 2, w / 2
    s = (np.arange(size)[:, None] + t[None]).ravel()
    x, y = ((.5 - s / size) * 40)[None], ((s / size - .5) * 40)[:, None]
    r2 = x * x + y * y
    e = math.pi / 2 * (1 - (d * d + r2 - radius ** 2) / np.sqrt((d * d + r2 + radius ** 2) ** 2 - 4 * r2 * radius ** 2))
    e = (e * np.tile(w, size)[None] * np.tile(w, size)[:, None]).reshape(size, 48, size, 48).sum((1, 3))
    back = bb.scene_lights(p)[5]
    exact = e[..., None] * back
    packs = [optics.packed(p, wl) for wl in p.wavelengths]
    gpu = GPU()
    try:
        if not nc.available(gpu):
            pytest.skip('The CUDA library has no integral-only area maps')
        settings = bb.settings_for('fast', bb.BOKEH_PRESETS['fast'])
        image, report = nc.camera_field(p, packs, spectral_weights(p.wavelengths) / len(p.wavelengths), back, size,
                                        size, settings, gpu, None, Stages(), {'kind': 0})
    finally:
        gpu.close()
    error = np.abs(image - exact)
    assert error.sum() <= .01 * exact.sum() and abs(image.sum() / exact.sum() - 1) <= .005
    assert error.max() <= .02 * exact.max()
    assert report['backend'] == 'cuda' and report['unknown_launch_fraction'] == 0
    assert not any(report['unresolved'].values())
