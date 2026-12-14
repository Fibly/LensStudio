"""Native bokeh lights (point-source area maps) against the independent Python area beam.

Both routes trace the same native transport with the same enabled models; they
share the exact visible-cell emitter quadrature but integrate each map with
different code (native production engine vs studio.beam). These tests need CUDA.
"""
import numpy as np
import pytest

from studio.bokeh_beam import bokeh_beam
from studio.model import example
from studio.native_bokeh import available, native_bokeh

pytestmark = pytest.mark.gpu


@pytest.fixture(scope='module')
def device():
    from studio.render import GPU
    gpu = GPU()
    if not available(gpu):
        gpu.close()
        pytest.skip('The CUDA library has no area-map route')
    yield gpu
    gpu.close()


def plane_front(**scene):
    from test_bokeh_forward import scene as base
    p = base()
    if scene:
        p.preview['bokeh_scene'] = scene
    return p


def compare(a, b):
    lit = b > 1e-3 * b.max()
    local = np.abs(a - b) <= .02 * np.abs(b) + .002 * b.max()
    return np.abs(a - b).sum() / b.sum(), local[lit].mean(), np.abs(a.sum() / b.sum() - 1)


CASES = {
    'plane_front': lambda: plane_front(),
    'overlap_R50': lambda: plane_front(radius_mm=50., spacing_mm=80.),
    'tilted_disc': lambda: plane_front(grid_rotation_deg=[30., 0., 0.]),
}


@pytest.mark.parametrize('name', list(CASES))
@pytest.mark.parametrize('quality', ['fast', 'regular'])
def test_native_lights_agree_with_the_area_beam(device, name, quality):
    p = CASES[name]()
    _, _, reference = bokeh_beam(p, 64, 43, quality=quality, lights=[17], background=False, components=True,
                                 gpu=device)
    _, report, parts = native_bokeh(p, 64, 43, quality=quality, lights=[17], background=False, components=True,
                                    gpu=device)
    assert report['estimator'] == 'native_bokeh_area_maps' and report['backend'] == 'cuda'
    l1, local, power = compare(parts['lights'], reference['lights'])
    assert l1 <= .01 and local >= .995 and power <= .005, (l1, local, power)
    assert report['numerical_qualified'] is True and report['energy_interval']['closed'] is True
    if name == 'overlap_R50':
        assert abs(report['lights_detail']['per_light'][0]['visible_fraction'] - .7918239226763445) < 1e-9


def test_polarized_coated_source_with_intensity_100_agrees(device):
    p = plane_front()
    p.physics.update(polarization=True, coatings=True, source_stokes=[100., 30., 0., 20.])
    _, _, reference = bokeh_beam(p, 48, 32, quality='fast', lights=[17], background=False, components=True,
                                 gpu=device)
    _, report, parts = native_bokeh(p, 48, 32, quality='fast', lights=[17], background=False, components=True,
                                    gpu=device)
    l1, local, power = compare(parts['lights'], reference['lights'])
    assert l1 <= .01 and power <= .005, (l1, power)
    assert np.sum(report['lights_energy']) > 50 * np.sum(native_bokeh(plane_front(), 48, 32, quality='fast',
                                                                     lights=[17], background=False,
                                                                     gpu=device)[1]['lights_energy'])


def test_near_focus_is_either_accurate_or_reported_unresolved(device):
    """Near focus the cell images are dots: centroid quadrature aliases the pixel box
    unless cells are spaced finely relative to the point spread."""
    from studio.optics import autofocus
    p = example('Double Gauss study')
    p.preview['scene'] = 'Bokeh lights'
    p = autofocus(p, p.preview['distance'])
    _, report, parts = native_bokeh(p, 96, 64, quality='fast', lights=[17], background=False, components=True,
                                    gpu=device)
    light = report['lights_detail']['per_light'][0]
    assert light['psf_px'] is not None and light['psf_px'] < 4
    if report['unresolved']['emitter_spacing']:
        assert report['numerical_qualified'] is False
        return
    _, _, fine = native_bokeh(p, 96, 64, quality='fast', lights=[17], background=False, components=True, gpu=device,
                              emitter_px=.05, psf_cells=40., max_emitter_rings=48)
    l1, local, power = compare(parts['lights'], fine['lights'])
    assert l1 <= .01 and local >= .995 and power <= .005, (l1, local, power)


def test_a_library_without_area_maps_falls_back_to_the_cpu_route(device, monkeypatch):
    monkeypatch.setattr(device, 'area_maps', False)
    _, report = native_bokeh(plane_front(), 15, 9, quality='fast', lights=[17], background=False, gpu=device)
    assert report['estimator'] == 'bokeh_area_beam' and report['fallback_reason']


FOCUSED = 'fixtures/render-focus27'


def focused_project():
    import json
    from pathlib import Path
    from studio.model import Project
    root = Path(__file__).resolve().parent / FOCUSED
    summary = json.loads((root / 'reference.json').read_text(encoding='utf8'))
    return Project.from_dict(summary['project']), np.load(root / 'reference.npz')['image'].astype(float), summary


def test_object_role_renders_the_focused_reference_accurately(device):
    """A sharply imaged finite emitter (point spread 1e-4 px, image ~8.6 px): the aperture
    role aliases (6.3% L1) and is reported unresolved; the object role integrates the
    emitter area as footprints and meets the Fast gates against the independent reference."""
    p, reference, summary = focused_project()
    _, report, parts = native_bokeh(p, summary['width'], summary['height'], quality='fast', lights=[17],
                                    background=False, components=True, gpu=device)
    assert report['lights_detail']['per_light'][0]['role'] == 'object'
    l1, local, power = compare(parts['lights'], reference)
    assert l1 <= .01 and local >= .995 and power <= .005, (l1, local, power)
    _, aperture, _ = native_bokeh(p, summary['width'], summary['height'], quality='fast', lights=[17],
                                  background=False, components=True, gpu=device, role='aperture')
    assert aperture['unresolved']['emitter_spacing'] == 1 and aperture['numerical_qualified'] is False


def test_roles_agree_where_both_are_valid(device):
    """Mid focus (point spread ~2 px, emitter image ~3 px): both roles converge to the same
    pixel-box measurement."""
    from studio.optics import autofocus
    p = example('Double Gauss study')
    p.preview['scene'] = 'Bokeh lights'
    p = autofocus(p, p.preview['distance'])
    p.sensor_distance += .3
    _, _, converged = native_bokeh(p, 96, 64, quality='regular', lights=[17], background=False, components=True,
                                   gpu=device, role='aperture')
    for role in ('aperture', 'object'):
        _, report, fast = native_bokeh(p, 96, 64, quality='fast', lights=[17], background=False, components=True,
                                       gpu=device, role=role)
        l1, local, power = compare(fast['lights'], converged['lights'])
        assert l1 <= .01 and local >= .995 and power <= .005, (role, l1, local, power)


def test_cpu_fallback_reports_near_focus_lights_it_cannot_resolve(device, monkeypatch):
    p, _, summary = focused_project()
    monkeypatch.setattr(device, 'area_maps', False)
    _, report = native_bokeh(p, summary['width'], summary['height'], quality='fast', lights=[17], background=False,
                             gpu=device)
    assert report['estimator'] == 'bokeh_area_beam' and report['unresolved']['near_focus_cpu'] == 1
    assert report['numerical_qualified'] is False
