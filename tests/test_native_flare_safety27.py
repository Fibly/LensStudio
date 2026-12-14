"""Real-device boundary, coverage and cap regressions, independent of beam.py."""
import numpy as np
import pytest
from scipy.integrate import quad
from scipy.spatial import cKDTree
from scipy.stats import qmc

from studio.flare_preview import launch_mesh
from studio.model import Surface, example
from studio.native_flare import available, native_flare

pytestmark = pytest.mark.gpu


@pytest.fixture(scope='module')
def device():
    from studio.render import GPU
    gpu = GPU()
    if not available(gpu):
        gpu.close()
        pytest.skip('The checked native production extension is required')
    yield gpu
    gpu.close()


def aperture_scene():
    p = example()
    reflectance = [[.4, .5], [.7, .5]]
    p.surfaces = [Surface(0., 1., 4., 'Air', 'plane', reflectance=reflectance),
                  Surface(0., 1., 1e4, 'Air', 'plane', decenter=[1e4, 0., 0.]),
                  Surface(0., 1., 1e4, 'Air', 'plane', decenter=[0., 1e4, 0.]),
                  Surface(0., 0., 4., 'Air', 'plane', reflectance=reflectance)]
    p.focusing = {'enabled': False, 'groups': [], 'samples': []}
    p.sensor_width = p.sensor_height = 12.
    p.sensor_distance = 5.
    p.preview.update(scene='Flare bench', reflection_order=2, light_x=0., light_y=0.)
    p.validate()
    return p


def reference(width=64):
    # Actual intersection of three circles, integrated by horizontal slices.
    # No tracer, launch mesh, native footprint or production clipping is used.
    result = np.zeros((width, width, 3))
    step = 12 / width
    def arc(y):
        return y*y/(1e4+np.sqrt(1e8-y*y))
    for row in range(width):
        ya, yb = max(0., 12*(row/width-.5)), min(4., 12*((row+1)/width-.5))
        if ya >= yb:
            continue
        for col in range(width):
            xa, xb = 12*(.5-(col+1)/width), 12*(.5-col/width)
            if xb <= 0 or xa >= 4:
                continue
            def length(y):
                return max(0., min(xb, np.sqrt(max(0., 16-y*y)),
                                   np.sqrt(max(0., 2e4*y-y*y)))-max(xa, arc(y)))
            points = [16/2e4]
            for x in (max(0., xa), min(4., xb)):
                points += [np.sqrt(max(0., 16-x*x)), arc(x), np.sqrt(max(0., 2e4*x-x*x))]
            value, error = quad(length, ya, yb, points=sorted({v for v in points if ya < v < yb}),
                                epsabs=2e-13, epsrel=2e-12, limit=100)
            assert error < 2e-10
            result[row, col] = value * .0625 / (np.pi*16*step*step)
    return result


@pytest.mark.parametrize('quality', ['fast', 'regular'])
def test_two_aperture_edges_do_not_erase_the_admitted_corner(device, quality):
    expected = reference()
    image, report = native_flare(aperture_scene(), 64, 64, gpu=device, quality=quality, selected=[(3, 0)])
    assert not report['fallback_reason'] and report['numerical_qualified'], report
    assert abs(image.sum()/expected.sum()-1) <= (.005 if quality == 'fast' else .001)
    assert abs(image-expected).max() <= .05*expected.max()


def test_the_level_limit_cannot_silently_qualify_unresolved_geometry(device):
    image, report = native_flare(aperture_scene(), 64, 64, gpu=device, selected=[(3, 0)],
                                 levels=1, boundary_px=1e-6)
    assert np.isfinite(image).all() and report['energy_interval']['closed']
    assert report['unresolved']['refinement_limit'] > 0
    assert report['numerical_qualified'] is False


def test_independent_witnesses_find_an_opening_missed_by_vertices_and_midpoints(device):
    p = aperture_scene()
    origins, triangles, _ = launch_mesh(9, 4., -20., rim=256)
    edges = np.unique(np.sort(np.concatenate([triangles[:, [0, 1]], triangles[:, [1, 2]],
                                              triangles[:, [2, 0]]]), axis=1), axis=0)
    xy = np.concatenate([origins[:, :2], origins[edges, :2].mean(1)])
    uv = qmc.Sobol(2, scramble=True, seed=7613).random_base2(10)
    witnesses = 4*np.sqrt(uv[:, :1])*np.c_[np.cos(2*np.pi*uv[:, 1]), np.sin(2*np.pi*uv[:, 1])]
    distance = cKDTree(xy).query(witnesses)[0]
    distance[np.linalg.norm(witnesses, axis=1) > 3.5] = 0
    centre = witnesses[distance.argmax()]
    radius = min(.2, distance.max()*.7)
    assert cKDTree(xy).query(centre)[0] > radius
    p.surfaces[1] = Surface(0., 1., radius, 'Air', 'plane', decenter=[*centre, 0.])
    p.surfaces[2] = Surface(0., 1., 4., 'Air', 'plane')
    p.validate()
    image, report = native_flare(p, 64, 64, gpu=device, selected=[(3, 0)], grid=9, levels=12)
    expected = .0625*(radius/4)**2
    measured = image.sum((0, 1))*(12/64)**2
    assert not report['fallback_reason'], report
    np.testing.assert_allclose(measured, expected, rtol=.005)
    assert report['witness_passes'] and report['numerical_qualified'], report
