"""A cylindrical parabolic splitter focuses collimated rays to a true line.

The ideal specular geometry gives sensor x=d, sensor y=launch y. The launch
disk and displaced clear aperture intersect in a horizontal length
max(0, 2*sqrt(R^2-y^2)-d). Pixel-box powers follow its analytic antiderivative.
"""
import numpy as np
import pytest

from studio.model import Surface, example


def project():
    p = example()
    reflectance = [[.4, .5], [.7, .5]]
    p.surfaces = [Surface(50., 10., 4., 'Air', 'cylinder', conic=-1.,
                          decenter=[.0625, 0., 0.], reflectance=reflectance),
                  Surface(0., 0., 20., 'Air', 'plane', reflectance=reflectance)]
    p.sensor_distance = 15.
    p.sensor_width = p.sensor_height = 8.
    p.focusing = {'enabled': False, 'groups': [], 'samples': []}
    p.preview.update(scene='Flare bench', light_x=0., light_y=0., reflection_order=2)
    p.validate()
    return p


def reference():
    radius, delta, step = 4., .0625, 8/64
    edge = np.sqrt(radius**2-delta**2/4)
    y = np.clip(np.linspace(-4., 4., 65), -edge, edge)
    primitive = y*np.sqrt(np.maximum(0., radius**2-y*y))+radius**2*np.arcsin(y/radius)-delta*y
    power = np.diff(primitive)*.0625/(np.pi*radius**2)
    image = np.zeros((64, 64, 3))
    image[:, 31] = power[:, None]/step**2
    overlap = 2*radius**2*np.arccos(delta/(2*radius))-.5*delta*np.sqrt(4*radius**2-delta**2)
    np.testing.assert_allclose(image.sum((0, 1))*step**2, .0625*overlap/(np.pi*radius**2),
                               rtol=0, atol=1e-15)
    return image


def test_cylindrical_parabolic_reflection_has_the_analytic_line_map():
    from studio.optics import packed, system_trace
    p = project()
    rng = np.random.default_rng(27635)
    xy = rng.uniform(-2., 2., (37, 2))
    origins = np.c_[xy, np.full(len(xy), -20.)]
    directions = np.tile([0., 0., 1.], (len(xy), 1))
    rays = system_trace(p, packed(p, p.wavelengths[1]), origins, directions,
                         p.image_plane(), path=(1, 0))[0]
    assert np.all(rays[:, 8] > 0) and np.all(rays[:, 9] == 0)
    np.testing.assert_allclose(rays[:, 0], .0625, rtol=0, atol=2e-12)
    np.testing.assert_allclose(rays[:, 1], xy[:, 1], rtol=0, atol=2e-12)
    np.testing.assert_allclose(rays[:, 7], .0625, rtol=0, atol=1e-14)
    reference()


@pytest.mark.gpu
@pytest.mark.parametrize('quality', ['fast', 'regular'])
def test_native_line_caustic_integrates_launch_measure_across_pixels(quality, monkeypatch):
    from studio import beam
    from studio.native_flare import available, native_flare
    from studio.render import GPU
    def forbidden(*args, **kwargs):
        raise AssertionError('Native line-caustic check attempted CPU fallback')
    monkeypatch.setattr(beam, 'flare_beam', forbidden)
    g = GPU()
    try:
        if not available(g):
            pytest.skip('Native production area route is required')
        image, report = native_flare(project(), 64, 64, quality=quality, selected=[(1, 0)], gpu=g)
        expected = reference()
        assert report['backend'] == 'cuda' and report['numerical_qualified'], report
        assert abs(image.sum()/expected.sum()-1) <= (.005 if quality == 'fast' else .001)
        assert np.quantile(abs(image-expected), .99) <= (.02 if quality == 'fast' else .01)*expected.max()
        assert abs(image-expected).sum()/expected.sum() <= .01
    finally:
        g.close()
