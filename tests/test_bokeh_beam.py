"""Bokeh-lights area beams: radiance split, normalization and box response.

Normalization uses straight propagation to the sensor (as in
test_bokeh_forward): the power one luminous disc sends through a flat aperture
disc is the closed-form coaxial view factor. Overlapping discs are checked
against the native last-matching-disc lookup point by point, visible emitter
areas against the closed-form circle-circle overlap and a dense lattice, and
the background against the closed-form irradiance through an offset disk
aperture integrated over each pixel by Gauss quadrature.
"""
import math
import threading

import numpy as np
import pytest

from studio import bokeh_beam as bb
from studio.model import example
from test_bokeh_forward import APERTURE, LIGHT, SENSOR, coaxial_view_factor, scene, straight

BUDGET = {'regular': .001, 'fast': .005}


def lights_only(p, quality, **options):
    image, report, parts = bb.bokeh_beam(p, 15, 9, quality=quality, lights=[LIGHT], background=False,
                                         components=True, **options)
    return parts['lights'].sum((0, 1)) * SENSOR * SENSOR / (15 * 9), report


@pytest.mark.parametrize('quality', ['regular', 'fast'])
def test_coaxial_disc_power_matches_the_exact_view_factor(monkeypatch, quality):
    straight(monkeypatch)
    p = scene()
    from studio.optics import packed
    distance = packed(p)[0, 24] + p.preview['distance']
    energy, report = lights_only(p, quality)
    centers, basis, radius, local, disc, back = bb.scene_lights(p)
    exact = math.pi * (disc[LIGHT] - back) * math.pi * radius * radius * coaxial_view_factor(radius, APERTURE,
                                                                                            distance)
    np.testing.assert_allclose(energy, exact, rtol=BUDGET[quality])
    assert report['pixel_response'] == 'box (pixel-area average)' and report['qualified'] is False


def test_tilted_disc_emits_with_its_projected_area(monkeypatch):
    straight(monkeypatch)
    p = scene()
    flat, _ = lights_only(p, 'regular')
    p.preview['bokeh_scene'] = {'grid_rotation_deg': [30., 0., 0.]}
    tilted, _ = lights_only(p, 'regular')
    # Far, small, on-axis disc: power scales with cos(tilt) to ~(aperture/distance)^2.
    np.testing.assert_allclose(tilted / flat, math.cos(math.radians(30.)), rtol=2e-4)


def test_own_disc_radiances_match_the_native_lookup_without_overlap():
    centers, basis, radius, local, disc, back = bb.scene_lights(scene())
    np.testing.assert_array_equal(back, [.003, .004, .008])
    np.testing.assert_array_equal(disc[LIGHT], [12., 11., 11.])


def test_overlapping_discs_reproduce_the_native_last_match_rule():
    """background + sum of masked (L_i - background) equals the native lookup everywhere."""
    from studio import _core
    from studio.bokeh import packed_grid
    p = scene()
    p.preview['bokeh_scene'] = {'radius_mm': 70., 'spacing_mm': 80., 'grid_rotation_deg': [10., -5., 0.]}
    centers, basis, radius, local, disc, back = bb.scene_lights(p)
    rng = np.random.default_rng(5)
    plane = rng.uniform([-300, -200], [300, 200], (4000, 2))
    grid = packed_grid(p)
    rays = np.zeros((len(plane), 9))
    rays[:, :3] = grid[9:12] + np.column_stack([plane, np.zeros(len(plane))]) @ basis + basis[2]
    rays[:, 3:6] = -basis[2]
    rays[:, 7:9] = 1.
    native = _core.bokeh_colors(rays, grid)
    split = np.tile(back, (len(plane), 1))
    for i in range(len(local)):
        offsets = plane - local[i]
        on = np.einsum('ni,ni->n', offsets, offsets) < radius * radius
        keep = np.zeros(len(plane), bool)
        keep[on] = bb.emission_mask(local, radius, i, offsets[on])
        split[keep] += disc[i] - back
    np.testing.assert_allclose(split, native, rtol=0, atol=1e-12)
    assert np.any(native != back)  # the sample does cover overlapping discs


# ------------------------------------------------------------- emitters

def lens_area(r, d):
    return 2 * r * r * math.acos(d / (2 * r)) - d / 2 * math.sqrt(4 * r * r - d * d)


@pytest.mark.parametrize('rings', [1, 2, 5])
def test_visible_cells_integrate_the_last_match_area_exactly(rings):
    local = np.array([[0., 0.], [80., 0.]])
    centroid, area, _, indicator = bb.emitter_cells(local, 50., 0, rings)
    assert 0 < len(area) <= 3 * rings * rings  # cells wholly under the later disc carry nothing
    np.testing.assert_allclose(area.sum(), math.pi * 2500 - lens_area(50., 80.), rtol=1e-9)
    assert indicator < 1e-9
    assert (centroid * area[:, None]).sum(0)[0] < 0  # the visible centroid lies away from the covering disc
    # Four later discs against a dense lattice of the last-match rule.
    rng = np.random.default_rng(2)
    local = np.r_[[[0., 0.]], rng.uniform(-1.5, 1.5, (4, 2))]
    centroid, area, _, _ = bb.emitter_cells(local, 1., 0, rings)
    g = (np.arange(3000) + .5) / 3000 * 2 - 1
    x, y = np.meshgrid(g, g)
    points = np.column_stack([x.ravel(), y.ravel()])
    points = points[(points ** 2).sum(1) < 1]
    keep = bb.emission_mask(local, 1., 0, points)
    np.testing.assert_allclose(area.sum(), keep.sum() * (2 / 3000) ** 2, rtol=2e-4)
    np.testing.assert_allclose((centroid * area[:, None]).sum(0) / area.sum(), points[keep].mean(0), atol=2e-3)


def test_grid_centre_light_visible_fraction_matches_the_exact_value():
    p = scene()
    p.preview['bokeh_scene'] = {'radius_mm': 50., 'spacing_mm': 80.}
    _, _, radius, local, _, _ = bb.scene_lights(p)
    _, area, _, _ = bb.emitter_cells(local, radius, LIGHT, 3)
    np.testing.assert_allclose(area.sum() / (math.pi * radius ** 2), .7918239226763445, rtol=1e-10)


@pytest.mark.parametrize('quality', ['regular', 'fast'])
def test_overlapped_light_power_matches_a_lattice_view_factor_reference(monkeypatch, quality):
    """R50 discs 80 mm apart: light 17 keeps 79.2% of its disc. Reference: a dense
    lattice of its visible points times the closed-form point-to-disc view factor."""
    straight(monkeypatch)
    p = scene()
    p.preview['bokeh_scene'] = {'radius_mm': 50., 'spacing_mm': 80.}
    from studio.optics import packed
    z = packed(p)[0, 24] + p.preview['distance']
    _, _, r, local, disc, back = bb.scene_lights(p)
    n = 2000
    g = (np.arange(n) + .5) / n * 2 - 1
    x, y = np.meshgrid(g * r, g * r)
    points = np.column_stack([x.ravel(), y.ravel()])
    points = points[(points ** 2).sum(1) < r * r]
    points = points[bb.emission_mask(local, r, LIGHT, points)]
    rho2 = ((points + local[LIGHT]) ** 2).sum(1)
    a2 = APERTURE ** 2
    factor = .5 * (1 - (z * z + rho2 - a2) / np.sqrt((z * z + rho2 + a2) ** 2 - 4 * a2 * rho2))
    exact = (disc[LIGHT] - back) * (2 * r / n) ** 2 * math.pi * factor.sum()
    energy, report = lights_only(p, quality)
    np.testing.assert_allclose(energy, exact, rtol=BUDGET[quality])
    light = report['lights_detail']['per_light'][0]
    assert light['cells'] > 0 and abs(light['visible_fraction'] - .7918239226763445) < 1e-9
    assert report['lights_detail']['unresolved']['emitter_spacing'] == 0


# ----------------------------------------------------------- background

D, RA, CX, CY = 5., 8., 3., -2.  # mock aperture disk 5 mm in front of the sensor, off axis


def offset_aperture(monkeypatch, p):
    """Reverse rays are transmitted iff they cross the offset disk; the rear
    surface is a plane in that disk's plane, large enough to hold it."""
    p.surfaces[-1].kind = 'plane'
    p.surfaces[-1].aperture = 12.
    p.sensor_distance = D

    def trace(project, surfaces, origins, directions, plane, **kwargs):
        assert kwargs.get('reverse')
        o, d = np.asarray(origins, float), np.asarray(directions, float)
        hit = o + (-D / d[:, 2])[:, None] * d
        inside = (hit[:, 0] - CX) ** 2 + (hit[:, 1] - CY) ** 2 < RA * RA
        rays = np.zeros((len(o), 11))
        rays[:, :3], rays[:, 3:6], rays[:, 7] = hit, d, 1.
        rays[:, 8], rays[:, 9] = inside, np.where(inside, 0, 1)
        return rays, None, None
    monkeypatch.setattr('studio.optics.system_trace', trace)


def disk_irradiance(x, y):
    """Projected solid angle of the offset disk seen from sensor point (x, y)."""
    rho2 = (x - CX) ** 2 + (y - CY) ** 2
    return math.pi / 2 * (1 - (D * D + rho2 - RA * RA) / np.sqrt((D * D + rho2 + RA * RA) ** 2 - 4 * rho2 * RA * RA))


def pixel_irradiance(p, width, height, nodes=48):
    t, w = np.polynomial.legendre.leggauss(nodes)
    t, w = (t + 1) / 2, w / 2
    xs = (np.arange(width)[:, None] + t[None]).ravel()
    ys = (np.arange(height)[:, None] + t[None]).ravel()
    e = disk_irradiance(((.5 - xs / width) * p.sensor_width)[None], ((ys / height - .5) * p.sensor_height)[:, None])
    e = e * np.tile(w, width)[None] * np.tile(w, height)[:, None]
    return e.reshape(height, nodes, width, nodes).sum((1, 3))


def test_background_matches_the_offset_aperture_pixel_integrals(monkeypatch):
    """A 40 mm, 12x12 sensor: the field changes by orders of magnitude across a
    few pixels, so the quadtree must refine below the initial grid."""
    p = scene()
    offset_aperture(monkeypatch, p)
    width = height = 12
    exact = pixel_irradiance(p, width, height)[..., None] * bb.scene_lights(p)[5]
    images = {}
    for quality, l1 in (('fast', .01), ('regular', .005)):
        _, report, parts = bb.bokeh_beam(p, width, height, quality=quality, lights=[], components=True)
        image = images[quality] = parts['background']
        error = np.abs(image - exact)
        assert error.sum() <= l1 * exact.sum(), (quality, error.sum() / exact.sum())
        assert abs(image.sum() / exact.sum() - 1) <= BUDGET[quality]
        assert error.max() <= .02 * exact.max()
        detail = report['background_detail']
        assert detail['method'].startswith('area-beam') and not any(detail['unresolved'].values())
        assert detail['smallest_cell_px'] < 1 and report['numerical_qualified'] is True
    assert np.abs(images['fast'] - images['regular']).sum() <= .01 * images['regular'].sum()


def test_box_cells_integrate_biquadratic_fields_exactly():
    """Cells larger and smaller than a pixel, unaligned: a biquadratic field is
    reproduced by every cell, so pixel integrals match the closed form."""
    def field(x, y):
        return (1 + .3 * x - .05 * x * x) * (2 - .4 * y + .1 * y * y)

    def primitive(f0, f1, f2, a, b):
        return f0 * (b - a) + f1 * (b * b - a * a) / 2 + f2 * (b ** 3 - a ** 3) / 3
    cells = np.array([[.25, 2.75, .5, 1.5], [2.75, 3.5, 0., 2.], [0., .25, 0., .5], [.25, 2.75, 0., .5],
                      [0., .25, .5, 2.], [3.5, 4., 0., 2.], [.25, 2.75, 1.5, 2.]])
    xs = np.stack([cells[:, 0], cells[:, :2].mean(1), cells[:, 1]], 1)
    ys = np.stack([cells[:, 2], cells[:, 2:].mean(1), cells[:, 3]], 1)
    values = field(xs[:, None, :], ys[:, :, None])[..., None]
    image = bb._box_cells(cells, values, 4, 2)[..., 0]
    expected = np.array([[primitive(1, .3, -.05, px, px + 1) * primitive(2, -.4, .1, py, py + 1) for px in range(4)]
                         for py in range(2)])
    np.testing.assert_allclose(image, expected, rtol=1e-12)


def test_refusals_cancellation_and_device_fallback(monkeypatch):
    from studio.physical_models import ModelDataError
    from studio.render import DeviceError
    p = scene()
    p.physics['absorption'] = True
    with pytest.raises(ModelDataError):
        bb.bokeh_beam(p, 15, 9, lights=[LIGHT])
    p = scene()
    p.physics.update(polarization=True, coatings=True, source_stokes=[1., .5, 0., 0.])
    polarized, _ = bb.bokeh_beam(p, 15, 9, quality='fast', lights=[LIGHT], background=False)
    assert np.isfinite(polarized).all() and polarized.sum() > 0  # admitted since the ABI 12 adjoint contraction
    with pytest.raises(ValueError):
        bb.bokeh_beam(scene(), 15, 9, quality='draft')
    straight(monkeypatch)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        bb.bokeh_beam(scene(), 15, 9, lights=[LIGHT], cancel=cancel)
    from test_pushforward_batched import RecordingDevice

    class Failing(RecordingDevice):
        def raster_footprints(self, *args, **kwargs):
            raise DeviceError('raster lost')
    cpu, _ = bb.bokeh_beam(scene(), 15, 9, quality='fast', lights=[LIGHT], background=False)
    image, report = bb.bokeh_beam(scene(), 15, 9, quality='fast', lights=[LIGHT], background=False, gpu=Failing())
    np.testing.assert_array_equal(image, cpu)
    assert report['fallback_reason'] == 'raster lost'


def test_real_transport_frame_is_finite_and_fast_tracks_regular():
    p = example('Double Gauss study')
    p.preview['scene'] = 'Bokeh lights'
    p.sensor_distance += 2.
    options = dict(lights=[LIGHT, 3], components=True, background_grid=8)
    fast, report, fast_parts = bb.bokeh_beam(p, 32, 21, quality='fast', **options)
    regular, _, regular_parts = bb.bokeh_beam(p, 32, 21, quality='regular', **options)
    assert np.isfinite(fast).all() and fast.max() > 0
    assert report['lights_detail']['unknown_launch_fraction'] == 0
    lights = np.abs(fast_parts['lights'] - regular_parts['lights']).sum() / regular_parts['lights'].sum()
    background = np.abs(fast_parts['background'] - regular_parts['background']).sum() / regular_parts['background'].sum()
    assert lights <= .01 and background <= .01, (lights, background)


@pytest.mark.parametrize('width,height,step,levels', [(1, 1, 1, 1), (1, 1, 1, 3), (5, 3, 2, 2), (7, 5, 4, 3)])
def test_refined_field_integrates_quadratic_fields_exactly_on_every_cell(width, height, step, levels):
    """Nodes of the finest cells (including odd remainder cells) have exact keys:
    a field quadratic in x and y is reproduced exactly whatever the refinement."""
    def field(px):
        x, y = px[:, 0], px[:, 1]
        return np.column_stack([1 + x * x, (1 + .5 * x - .1 * x * x) * (2 + y * y)])

    def primitive(a, b, c0, c1, c2):
        return c0 * (b - a) + c1 * (b * b - a * a) / 2 + c2 * (b ** 3 - a ** 3) / 3
    image, cells, nodes, unresolved = bb.refine_field(field, width, height, step, levels, 1e-12, 0.)
    assert unresolved > 0 or len(cells) > 0
    for py in range(height):
        for px in range(width):
            first = primitive(px, px + 1, 1, 0, 1)
            second = primitive(px, px + 1, 1, .5, -.1) * primitive(py, py + 1, 2, 0, 1)
            np.testing.assert_allclose(image[py, px], [first, second], rtol=1e-12)


# ------------------------------------------------- background direction support

def rear_case(kind):
    import json
    from pathlib import Path
    from studio.model import Surface
    p = example()
    p.preview['scene'] = 'Bokeh lights'
    p.sensor_width = p.sensor_height = 40.
    if kind == 'tilted':
        # Rear R4 aperture tilted 60 degrees about Y: seen from either side of its own plane.
        p.surfaces = [Surface(0., 20., 100., 'Air', 'plane'), Surface(0., 5., 4., 'Air', 'plane')]
        p.surfaces[1].tilt = [0., 60., 0.]
        return p, np.array([[-20., 0., 25.], [20., 5., 25.], [0., -18., 25.], [3., 2., 25.]])
    root = Path(__file__).resolve().parents[1] / 'validation' / 'render-qualification27' / 'rear-bound-turn3.json'
    coefficients = json.loads(root.read_text())['coefficients'] if root.exists() else None
    if coefficients is None:
        pytest.skip('saved asphere counterexample is not present')
    p.surfaces = [Surface(0., 5., 100., 'Air', 'plane'), Surface(0., 2., 1., 'Air', 'asphere', coefficients=coefficients)]
    return p, np.array([[-10., 0., 7.], [0., 0., 7.], [6., -4., 7.]])


@pytest.mark.parametrize('kind', ['tilted', 'asphere'])
def test_background_direction_domain_encloses_every_transmitted_ray(kind):
    """Native reverse rays from each node over the whole sensor-side hemisphere:
    every transmitted one lies in the node's domain (its disk crossing on the
    plane, or the hemisphere fallback)."""
    from studio.optics import packed, system_trace
    p, nodes = rear_case(kind)
    s = packed(p, p.wavelengths[0])
    domain = bb._RearDomain(s[-1:])
    planar, centre, radius = domain.disks(nodes)
    rng = np.random.default_rng(11)
    transmitted = 0
    for i, node in enumerate(nodes):
        cosine = rng.uniform(1e-3, 1, 60000)
        angle = rng.uniform(0, 2 * np.pi, len(cosine))
        sine = np.sqrt(1 - cosine * cosine)
        d = np.column_stack([sine * np.cos(angle), sine * np.sin(angle), -cosine])
        rays = system_trace(p, s, np.tile(node, (len(d), 1)), d, float('nan'), reverse=True)[0]
        valid = rays[:, 8] > 0
        transmitted += int(valid.sum())
        if planar[i]:
            hit = node[:2] + d[valid, :2] * ((domain.top - node[2]) / d[valid, 2])[:, None]
            assert np.all(np.hypot(*(hit - centre[i]).T) <= radius[i]), kind
    assert transmitted > 0
    if kind == 'tilted':
        assert planar.all()
        # The ray Codex traced: sensor (-20, 0, 25) to the rear vertex, transmitted, inside the disk.
        d = np.array([20., 0., -5.]) / np.hypot(20., 5.)
        hit = nodes[0, :2] + d[:2] * (domain.top - 25.) / d[2]
        assert np.hypot(*(hit - centre[0])) <= radius[0]
    else:
        # Interval bounds of this polynomial are loose: the complete hemisphere is used.
        assert not planar.any()


def test_tilted_rear_aperture_background_renders_with_its_full_support():
    p, _ = rear_case('tilted')
    _, report, parts = bb.bokeh_beam(p, 8, 8, quality='fast', lights=[], components=True)
    detail = report['background_detail']
    assert np.isfinite(parts['background']).all() and parts['background'].sum() > 0
    assert detail['direction_domains']['rear_plane'] > 0 and detail['unknown_launch_fraction'] == 0
