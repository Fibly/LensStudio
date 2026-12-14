"""Forward Bokeh-lights prototype: decomposition, normalization and reciprocity.

Normalization cases replace the lens transport with straight propagation to
the sensor plane, so the power a luminous disc sends through a flat aperture
disc has the closed-form coaxial view factor. Reciprocity uses the real
native transport of the Double Gauss study.
"""
import math

import numpy as np
import pytest

from studio import bokeh_forward as bf
from studio.model import example

APERTURE = 8.
SENSOR = 40.
LIGHT = 17  # j = 0, k = 0: the light at the grid centre


def test_overlapping_native_discs_are_refused_instead_of_added():
    p = scene()
    p.preview.setdefault('bokeh_scene', {}).update(radius_mm=41., spacing_mm=80.)
    with pytest.raises(ValueError, match='overlap'):
        bf.bokeh_lights_forward(p, 16, 16, lights=[LIGHT], replicates=2)


def test_unvalidated_polarized_source_is_refused():
    p = scene()
    p.physics.update(polarization=True, source_stokes=[1., .5, 0., 0.])
    with pytest.raises(ValueError, match='polarized source'):
        bf.bokeh_lights_forward(p, 16, 16, lights=[LIGHT], replicates=2)


def straight(monkeypatch):
    """Forward rays continue unchanged to the image plane; reverse rays keep
    their sensor origin and direction. Unit transmission, always valid."""
    def trace(project, surfaces, origins, directions, plane, **kwargs):
        origins = np.asarray(origins, float)
        directions = np.asarray(directions, float)
        rays = np.zeros((len(origins), 11))
        if kwargs.get('reverse'):
            rays[:, :3] = origins
        else:
            t = (plane - origins[:, 2]) / directions[:, 2]
            rays[:, :3] = origins + t[:, None] * directions
        rays[:, 3:6] = directions
        rays[:, 7] = 1.
        rays[:, 8] = 1.
        return rays, None, None
    monkeypatch.setattr('studio.optics.system_trace', trace)


def scene():
    p = example()
    p.preview['scene'] = 'Bokeh lights'
    p.surfaces[0].kind = 'plane'
    p.surfaces[0].aperture = APERTURE
    p.sensor_width = p.sensor_height = SENSOR
    return p


def coaxial_view_factor(a, b, d):
    """View factor from a disc of radius a to a parallel coaxial disc of radius b at distance d."""
    r1, r2 = a / d, b / d
    x = 1 + (1 + r2 * r2) / (r1 * r1)
    return .5 * (x - math.sqrt(x * x - 4 * (r2 / r1) ** 2))


def lights_energy(p, **kwargs):
    image, report, parts = bf.bokeh_lights_forward(p, 15, 9, lights=[LIGHT], background=False, components=True,
                                                   **kwargs)
    pixel = SENSOR * SENSOR / (15 * 9)
    energies = np.array([r.sum((0, 1)) * pixel for r in parts['lights']])
    return energies, report


def test_scene_radiances_come_from_the_native_scene_function():
    disc, background = bf.scene_radiances(scene())
    np.testing.assert_array_equal(background, [.003, .004, .008])
    np.testing.assert_array_equal(disc[LIGHT], [12., 11., 11.])
    np.testing.assert_array_equal(disc[0], [12., 8., 5.])  # j = -3, k = -2
    assert disc.shape == (35, 3)


def test_coaxial_disc_power_matches_the_exact_view_factor(monkeypatch):
    straight(monkeypatch)
    p = scene()
    from studio.optics import packed
    distance = packed(p)[0, 24] + p.preview['distance']
    radius = 4.  # the scene's default luminous-disc radius
    energies, report = lights_energy(p, replicates=8, emitter_samples=4, launch_samples=256)
    disc, background = bf.scene_radiances(p)
    # Power = pi L A_e F through the full aperture; band weights sum to one per channel.
    exact = math.pi * (disc[LIGHT] - background) * math.pi * radius * radius * coaxial_view_factor(
        radius, APERTURE, distance)
    mean = energies.mean(0)
    se = energies.std(0, ddof=1) / np.sqrt(len(energies))
    assert np.all(abs(mean - exact) <= 4 * se + 1e-12 * exact), (mean, exact, se)
    # A 0.995-radius launch disc would lose ~1% of this power; the test resolves that.
    assert np.all(se < .002 * exact)
    assert report['experimental'] and report['physical_validation'] == 'unverified'


def test_tilted_disc_emits_with_its_projected_area(monkeypatch):
    straight(monkeypatch)
    p = scene()
    flat, _ = lights_energy(p, replicates=8)
    p.preview['bokeh_scene'] = {'grid_rotation_deg': [30., 0., 0.]}
    from studio.bokeh import light_grid
    normal = light_grid(p)[2][2]
    assert math.degrees(math.acos(abs(normal[2]))) == pytest.approx(30.)
    tilted, _ = lights_energy(p, replicates=8)
    ratio = tilted.mean(0) / flat.mean(0)
    se = ratio * np.hypot(tilted.std(0, ddof=1) / tilted.mean(0), flat.std(0, ddof=1) / flat.mean(0)) / np.sqrt(8)
    # Far, small, on-axis source: power scales with cos(tilt) to ~(aperture/distance)^2.
    assert np.all(abs(ratio - math.cos(math.radians(30.))) <= 4 * se + 1e-4)


def test_background_term_matches_the_uniform_radiance_integral(monkeypatch):
    straight(monkeypatch)
    p = scene()
    image, report, parts = bf.bokeh_lights_forward(p, 15, 9, lights=[], background=True, components=True,
                                                   replicates=4, background_samples=64)
    from studio.optics import packed
    from studio.pupil_sampling import domain, sensor_origins
    origin = sensor_origins(p, 15, 9)[4 * 15 + 7:4 * 15 + 8].copy()
    assert np.allclose(origin[0, :2], 0.)
    cmin = domain(packed(p)).geometry(origin)[3][0]
    # A uniform-radiance plane over the whole sampled cone: E = L pi sin^2(alpha).
    exact = bf.scene_radiances(p)[1] * math.pi * (1 - cmin * cmin)
    values = np.array([b[4, 7] for b in parts['background']])
    se = values.std(0, ddof=1) / np.sqrt(len(values))
    assert np.all(abs(values.mean(0) - exact) <= 4 * se + 1e-9 * exact)
    assert report['pixel_filter']['background'].startswith('irradiance at pixel centres')


def test_scene_is_background_plus_disc_excess(monkeypatch):
    straight(monkeypatch)
    image, report, parts = bf.bokeh_lights_forward(scene(), 15, 9, lights=[LIGHT], replicates=2,
                                                   background_samples=4, components=True)
    np.testing.assert_allclose(image, np.mean(parts['background'], 0) + np.mean(parts['lights'], 0))
    assert report['decomposition'].startswith('background radiance over the whole plane plus')


def test_lights_behind_the_launch_plane_are_refused(monkeypatch):
    straight(monkeypatch)
    p = scene()
    p.preview['distance'] = 5.
    with pytest.raises(ValueError, match='ahead of the launch plane'):
        bf.bokeh_lights_forward(p, 15, 9, lights=[LIGHT], background=False, replicates=2)


def test_invalid_enabled_physics_is_refused():
    from studio.physical_models import ModelDataError
    p = scene()
    p.physics['absorption'] = True
    with pytest.raises(ModelDataError):
        bf.bokeh_lights_forward(p, 15, 9, lights=[LIGHT], replicates=2)


@pytest.mark.parametrize('physics', ['ordinary', 'coated', 'polarization'])
def test_native_transport_is_reciprocal_for_forward_use(physics):
    """Forward transmission equals the reverse transmission of the reversed ray,
    the assumption that lets forward light deposits match reverse rendering."""
    from studio.optics import packed, system_trace
    from studio.physical_models import render_project
    p = example('Double Gauss study')
    if physics == 'coated':
        p.coatings = {'AR': {'layers': [{'n': 1.38, 'thickness_um': .1}]}}
        for surface in p.surfaces:
            if surface.kind != 'stop':
                surface.coating = 'AR'
        p.physics['coatings'] = True
    if physics == 'polarization':
        p.physics['polarization'] = True
    p, _ = render_project(p)
    w = .5875618
    s = packed(p, w)
    x = np.linspace(-3., 3., 7)
    origins = np.column_stack([x, .5 * x, np.full(7, -40.)])
    directions = np.column_stack([np.full(7, .02), np.full(7, -.01), np.ones(7)])
    directions /= np.linalg.norm(directions, axis=1)[:, None]
    forward = system_trace(p, s, origins, directions, p.image_plane(), wavelength=w)[0]
    ok = forward[:, 8] > 0
    assert ok.sum() >= 5
    back = system_trace(p, s, forward[ok, :3], -forward[ok, 3:6], float('nan'), reverse=True, wavelength=w)[0]
    assert np.all(back[:, 8] > 0)
    np.testing.assert_allclose(back[:, 7], forward[ok, 7], rtol=1e-9)
    np.testing.assert_allclose(back[:, 3:6], -directions[ok], atol=1e-9)


def test_real_transport_forward_frame_is_finite():
    p = example('Double Gauss study')
    p.preview['scene'] = 'Bokeh lights'
    p.sensor_distance += 2.
    image, report = bf.bokeh_lights_forward(p, 24, 16, grid=9, lights=[LIGHT], launch_samples=16,
                                            emitter_samples=1, replicates=2, background_samples=1)
    assert np.isfinite(image).all() and image.max() > 0
    assert report['unresolved_fraction'] == 0 and report['lights_energy'][0] > 0
