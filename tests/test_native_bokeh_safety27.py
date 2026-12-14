"""Conservative prepass admission and empty native area maps."""
from types import SimpleNamespace

import numpy as np
import pytest

from studio import native_bokeh, optics
from studio.model import Surface, example


def test_cpu_focus_admission_checks_noncentral_wavelengths(monkeypatch):
    p = example('Double Gauss study')
    central = p.wavelengths[len(p.wavelengths)//2]
    probed = []
    def scales(project, pack, centers, radius, basis, width, height, wavelength):
        probed.append(wavelength)
        return [1.], [100. if wavelength == central else .01]
    monkeypatch.setattr(native_bokeh, '_light_scales', scales)
    assert native_bokeh._object_role_lights(p, 16, 12, [17]) == [17]
    assert set(probed) == set(p.wavelengths)


def test_cpu_focus_admission_cannot_qualify_an_unmeasurable_spread(monkeypatch):
    monkeypatch.setattr(native_bokeh, '_light_scales', lambda *args: ([None], [None]))
    assert native_bokeh._object_role_lights(example(), 16, 12, [17]) == [17]


def test_role_selection_does_not_treat_unknown_probe_rays_as_geometric_loss(monkeypatch):
    from studio.errors import NumericalError
    def unknown(*args, **kwargs):
        rays = np.zeros((len(args[2]), 11))
        rays[:, 9] = 6
        return rays, None, None
    p = example()
    monkeypatch.setattr(optics, 'system_trace', unknown)
    with pytest.raises(NumericalError, match='[Uu]nknown|[Nn]umerical'):
        native_bokeh._light_scales(p, optics.packed(p, p.wavelengths[0]), np.array([[0., 0., -1000.]]),
                                   4., np.eye(3), 16, 12, p.wavelengths[0])


@pytest.mark.parametrize('status', [3, 4, 5, 6, 8, 9, 10, 12])
def test_target_prepass_does_not_turn_unknown_optics_into_a_blocked_cell(monkeypatch, status):
    from studio.errors import NumericalError
    def unknown(*args, **kwargs):
        rays = np.zeros((len(args[2]), 11))
        rays[:, 9], rays[:, 10] = status, -1
        return rays, None, None
    monkeypatch.setattr(optics, 'system_trace', unknown)
    probe = native_bokeh._target_probe(SimpleNamespace(image_plane=lambda: 25.), np.empty(0), .55,
                                      np.array([0., 0., -1000.]), np.eye(3), 4.)
    with pytest.raises(NumericalError, match='[Uu]nknown|[Nn]onconverg|[Tt]arget'):
        native_bokeh._target_cells(1., 2, 4, 0., np.zeros(2), probe)


@pytest.mark.parametrize('status', [1, 2, 7, 11])
def test_target_prepass_can_keep_resolved_losses_distinct_from_unknowns(monkeypatch, status):
    def lost(*args, **kwargs):
        rays = np.zeros((len(args[2]), 11))
        rays[:, 9], rays[:, 10] = status, -1
        return rays, None, None
    monkeypatch.setattr(optics, 'system_trace', lost)
    probe = native_bokeh._target_probe(SimpleNamespace(image_plane=lambda: 25.), np.empty(0), .55,
                                      np.array([0., 0., -1000.]), np.eye(3), 4.)
    _, area, _ = native_bokeh._target_cells(1., 2, 0, 0., np.zeros(2), probe)
    assert not len(area)


def test_target_pruning_preserves_transmission_in_noncentral_wavelengths(monkeypatch):
    p = example('Double Gauss study')
    p.preview['scene'] = 'Bokeh lights'
    central = p.wavelengths[len(p.wavelengths)//2]
    probed, traced = [], []
    def factory(project, pack, wavelength, *args):
        probed.append(wavelength)
        return lambda targets: np.full((len(targets), 9), wavelength != central, bool)
    class Device:
        area_maps = area_maps_v2 = True
        def __init__(self):
            self.frame = np.zeros((12, 16, 3))
        def area_map_batch(self, project, origins, triangles, areas, orders, maps, wavelength,
                           width, height, color, levels, settings, reset, cancel):
            if reset:
                self.frame[:] = 0
            traced.append(wavelength)
            if wavelength != central:
                self.frame += color
            rows = np.zeros((len(maps), 40))
            rows[:, 22] = wavelength != central
            return rows
        def frame_read(self, width, height):
            return self.frame.copy()
    monkeypatch.setattr(native_bokeh, '_target_probe', factory)
    monkeypatch.setattr(native_bokeh, '_light_scales', lambda *args: ([1.], [.01]))
    image, report = native_bokeh.native_bokeh(p, 16, 12, gpu=Device(), lights=[17], background=False,
                                             grid=9, witnesses=16, target_rings=2, target_depth=0)
    assert set(probed) == set(p.wavelengths), probed
    assert set(traced) == set(p.wavelengths) and image.any()
    assert report['numerical_qualified'] is True


@pytest.mark.gpu
@pytest.mark.parametrize('stride', [12, 32])
def test_empty_area_geometry_clears_the_frame_without_a_zero_block_launch(stride):
    from studio.flare_preview import launch_mesh
    from studio.render import GPU
    g = GPU()
    try:
        if not g.area_maps or (stride == 32 and not getattr(g, 'area_maps_v2', False)):
            pytest.skip('Native area-map capability is required')
        p = example()
        p.surfaces = [Surface(0., 0., 1., 'Air', 'plane')]
        p.sensor_distance = 25.
        p.sensor_width, p.sensor_height = 4., 3.
        p.focusing = {'enabled': False, 'groups': [], 'samples': []}
        origins, triangles, areas = launch_mesh(9, 1., 0., rim=256)
        settings = np.array([3., .25, .025, .2, 2., 1e-3, np.pi, 256., 1., 0., .01, .01])
        def call(x, reset):
            maps = np.zeros((1, stride))
            if stride == 12:
                maps[0] = [x, 0., .1, 0., x, 0., -1000., 0., 0., 1., 1., 0.]
            else:
                maps[0, :3] = [x, 0., -1000.]
                maps[0, 3:6], maps[0, 6:9], maps[0, 9] = [1., 0., 0.], [0., 1., 0.], .1
                maps[0, 10:13], maps[0, 13:16] = [x, 0., 0.], [0., 0., 1.]
                maps[0, 16], maps[0, 31] = 1., 1.
            return g.area_map_batch(p, origins, triangles, areas, [()], maps, p.wavelengths[0],
                                     16, 12, np.ones(3), 3, settings, reset)
        assert call(0., True) is not None
        assert g.frame_read(16, 12).any()
        result = call(100., True)
        assert result is not None and result[0, 29] == 0 and result[0, 32] == 0
        assert not g.frame_read(16, 12).any()
        assert call(0., False) is not None
        assert g.frame_read(16, 12).any()
    finally:
        g.close()


@pytest.mark.gpu
def test_many_faint_maps_keep_their_power_after_a_bright_map():
    """512 faint overlapping maps add 0.2% power. Every tiny footprint must
    survive addition to the bright frame; comparing FP64 energy summaries to
    pixels detects summation loss independently of the optical quadrature."""
    from studio.flare_preview import launch_mesh
    from studio.render import GPU
    g = GPU()
    try:
        if not g.area_maps:
            pytest.skip('Native area-map capability is required')
        p = example()
        p.surfaces = [Surface(0., 0., 1., 'Air', 'plane')]
        p.sensor_distance = 25.
        p.sensor_width, p.sensor_height = 4., 3.
        p.focusing = {'enabled': False, 'groups': [], 'samples': []}
        origins, triangles, areas = launch_mesh(9, 1., 0., rim=256)
        settings = np.array([3., .25, .025, .2, 2., 1e-3, np.pi, 256., 1., 0., .01, .01])
        maps = np.array([[0., 0., .1, 0., 0., 0., -1000., 0., 0., 1., 1., 0.]])
        def call(data, reset):
            result = g.area_map_batch(p, origins, triangles, areas, [()]*len(data), data, p.wavelengths[0],
                                      16, 12, np.ones(3), 3, settings, reset)
            assert result is not None
            return result[:, 14].sum()
        total = call(maps, True)
        assert g.frame_read(16, 12).any()  # readback must not lose accumulation state
        faint = np.repeat(maps, 256, axis=0)
        faint[:, 10] = .002/512
        total += call(faint, False)
        total += call(faint, False)
        measured = g.frame_read(16, 12).sum((0, 1))*p.sensor_width*p.sensor_height/(16*12)
        np.testing.assert_allclose(measured, total, rtol=2e-6, atol=1e-15)
    finally:
        g.close()
