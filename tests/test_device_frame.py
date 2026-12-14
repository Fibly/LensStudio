"""Integration checks for the actual CUDA frame renderer and OptiX shader."""
import threading

import numpy as np
import pytest

from studio import frame
from studio.model import example
from studio.render import DeviceError, GPU
from studio.scene import MeshScene
from studio.services.preview import PreviewService
from studio.session import DocumentSession


@pytest.fixture(scope='module')
def gpu():
    try:
        device = GPU()
    except (OSError, DeviceError) as error:
        pytest.skip(str(error))
    try:
        yield device
    finally:
        device.close()


@pytest.mark.parametrize('scene', frame.ROUTES)
@pytest.mark.gpu
def test_live_edits_and_release_never_render_on_cpu(gpu, monkeypatch, scene):
    def forbidden(*args, **kwargs):
        pytest.fail('A production render entered a legacy CPU path')

    monkeypatch.setattr('studio.render.cpu_preview', forbidden)
    monkeypatch.setattr('studio.optics.system_trace', forbidden)
    project = example()
    project.analysis['backend'] = 'cpu'
    project.preview.update(scene=scene, bokeh_backend='cpu', flare_backend='cpu')
    snapshot = DocumentSession(project).snapshot(calculation_only=True)
    service, cancel = PreviewService(), threading.Event()
    try:
        draft = service.draft(snapshot, 32, 21, cancel, gpu=gpu)[0]
        (image, report), failed, reason = service.render(snapshot, 32, 21, 0, cancel, gpu=gpu, fast=True)
        assert failed is reason is None
        assert image.shape == draft.shape == (21, 32, 3)
        assert image.max() > 0 and np.isfinite(image).all()
        assert not report['frame_cache_hit'] and report['quality'] == 'fast'
        assert report['backend'].startswith('CUDA') and report['complete']
        if scene == 'Flare bench':
            assert report['source']['valid_rays'] > 0
            assert all(key in report['per_path'][0] for key in frame.PATH_FIELDS)
        else:
            assert report['detail']['optix_queries'] > 0
    finally:
        service.close()


@pytest.mark.gpu
def test_chart_with_unbounded_air_planes_integrates_the_whole_hemisphere(gpu):
    p = example()
    p.sensor_width = p.sensor_height = .1
    p.sensor_distance = 50.
    for surface in p.surfaces:
        surface.kind, surface.material = 'plane', 'Air'
        surface.aperture_unbounded = True
    # At this size every sample sees the constant .025 surround. The nominal
    # radius changes the importance distribution, never the transmitted power.
    p.preview.update(scene='Focus chart', chart_width_mm=.001)
    for radius in (10., 50.):
        p.surfaces[-1].aperture = radius
        image, report = frame.render_frame(frame.prepare(p, 16, 16, 'fast'), gpu)
        assert report['detail']['domain'] == 'sensor-facing hemisphere'
        np.testing.assert_allclose(image, .025 * np.pi, rtol=.005)


@pytest.mark.gpu
def test_selected_paths_add_up_to_the_complete_image(gpu):
    p = example('Double Gauss study')
    p.preview['scene'] = 'Flare bench'
    paths = [(1, 0), (2, 0)]

    def render(selected):
        return frame.render_frame(frame.prepare(p, 48, 32, 'regular', selected), gpu)

    combined, report = render(paths)
    a, _ = render(paths[:1])
    b, _ = render(paths[1:])
    np.testing.assert_allclose(combined, a + b, rtol=1e-10, atol=1e-14)
    np.testing.assert_allclose(np.sum([row['energy'] for row in report['per_path']], axis=0),
                               report['detail']['energy'], rtol=1e-10)


@pytest.mark.parametrize('elements', [12, 20])
@pytest.mark.gpu
def test_shared_incident_rays_match_separately_traced_paths(gpu, elements):
    from scripts.benchmark_device_frames import stress_lens
    from studio.render import reflection_paths
    p = stress_lens(elements)
    p.preview['scene'] = 'Flare bench'
    paths = reflection_paths(p)
    assert len(paths) == (276 if elements == 12 else 780)
    # Spread selected reflections from the entrance to the rear group.
    # Only the combined render has enough paths to reuse incident rays.
    subset = [paths[i] for i in np.linspace(0, len(paths)-1, 2*len(p.surfaces), dtype=int)]

    def render(selected):
        return frame.render_frame(frame.prepare(p, 64, 43, 'draft', selected), gpu)

    combined, report = render(subset)
    split = len(subset) // 2
    a, ra = render(subset[:split])
    b, rb = render(subset[split:])
    assert report['numerical_qualified'] and ra['numerical_qualified'] and rb['numerical_qualified']
    assert combined.max() > 0
    np.testing.assert_allclose(combined, a + b, rtol=1e-9, atol=1e-13)
    np.testing.assert_allclose([r['energy'] for r in report['per_path']],
                               [r['energy'] for r in ra['per_path'] + rb['per_path']], rtol=1e-9, atol=1e-15)


@pytest.mark.parametrize('elements,polarized', [(20, False), (24, False), (32, False),
                                               (18, True), (24, True)])
@pytest.mark.gpu
def test_long_lens_motion_traces_all_ghosts_and_never_populates_cache(gpu, elements, polarized):
    from scripts.benchmark_device_frames import stress_lens
    from studio.render import reflection_paths
    p = stress_lens(elements)
    p.preview['scene'] = 'Flare bench'
    p.physics['polarization'] = polarized  # 18 elements leave two groups in the last warp.
    service = PreviewService()
    cancel = threading.Event()

    def move():
        (image, metrics, report), failed, reason = service.draft(
            p, 160, 107, cancel, gpu=gpu, diagnostics=True, prepare=True)
        assert failed is reason is None
        assert report['key'] is None and report['quality'] == 'draft'
        assert report['estimator'] == 'device_motion_flare' and report['backend'] == 'CUDA'
        assert report['numerical_qualified'] and not service.frame_entries
        assert [m['path'] for m in metrics] == reflection_paths(p)
        samples = 8 if polarized else 32
        assert report['detail']['pupil_samples'] == samples
        assert report['rays'] == samples * len(metrics) * len(p.wavelengths)
        assert image.max() > 0 and np.isfinite(image).all()
        np.testing.assert_allclose(np.sum([row['energy'] for row in report['per_path']], axis=0),
                                   report['detail']['energy'], rtol=1e-9)
        return image

    try:
        first = move()
        cancel.set()
        with pytest.raises(InterruptedError):
            move()
        cancel.clear()
        p.preview['light_x'] += .025
        assert not np.array_equal(first, move())
        # A previous launch table must never bypass a stricter path budget.
        p.preview['path_budget'] = 100
        with pytest.raises(ValueError, match='budget'):
            move()
        p.preview['path_budget'] = 2048
        for quality in ('fast', 'regular'):
            with pytest.raises(ValueError, match='draft'):
                frame.prepare(p, 160, 107, quality, motion=True)
            spec = frame.prepare(p, 160, 107, quality, selected=[(1, 0)])
            _, result = frame.render_frame(spec, gpu)
            assert result['estimator'] == 'device_area_flare'
            assert result['detail']['rings'] == (96 if quality == 'regular' else 24)
    finally:
        service.close()


@pytest.mark.gpu
def test_focused_bokeh_disc_has_a_flat_center_and_resolved_edge(gpu):
    # Focused singlet from the independent 16 x 12 area reference. Checking
    # energy alone misses a broken-up image of an otherwise uniform emitter.
    p = example()
    p.sensor_width, p.sensor_height = .8, .6
    p.sensor_distance = 51.871657721261684
    p.preview.update(scene='Bokeh lights', distance=1000.,
                     bokeh_scene={'radius_mm': 4., 'spacing_mm': 80.})
    for surface in p.surfaces:
        surface.aperture = .2
    _, fast = frame.render_frame(frame.prepare(p, 96, 72, 'fast'), gpu)
    assert fast['detail']['camera_light_bands'] > 0
    assert fast['detail']['camera_grid'] == [96, 72]
    assert not fast['detail']['reduced_surround']
    image, report = frame.render_frame(frame.prepare(p, 16, 12, 'regular'), gpu)
    assert report['detail']['camera_light_bands'] >= len(p.wavelengths)
    # Reference is the emitter's excess above the background.
    p.preview['bokeh_scene']['grid_translation_mm'] = [600., 0., 0.]
    surround, _ = frame.render_frame(frame.prepare(p, 16, 12, 'regular'), gpu)
    excess = image - surround
    assert excess.sum() == pytest.approx(.0785761865, rel=.005)
    np.testing.assert_allclose(excess[6, 3:9, 0],
                               [.00011412, .00048047, .00048420, .00048584, .00048593, .00048581],
                               atol=.000005)


@pytest.mark.gpu
def test_only_fast_defocused_surround_can_use_a_smaller_grid(gpu):
    p = example('Double Gauss study')
    p.preview['scene'] = 'Bokeh lights'
    p.sensor_distance += 2
    fast, report = frame.render_frame(frame.prepare(p, 97, 65, 'fast'), gpu)
    detail = report['detail']
    assert detail['camera_light_bands'] == 0 and detail['reduced_surround']
    assert detail['camera_grid'] == [49, 33]
    assert detail['optix_queries'] == 49 * 33 * len(p.wavelengths) * 256
    final, report = frame.render_frame(frame.prepare(p, 97, 65, 'regular'), gpu)
    assert report['detail']['camera_grid'] == [97, 65]
    assert not report['detail']['reduced_surround']
    assert fast.shape == final.shape == (65, 97, 3)
    assert np.abs(fast - final).sum() / final.sum() < .01


@pytest.mark.gpu
def test_optix_materials_and_cancelled_render_recovery(gpu, monkeypatch):
    monkeypatch.delenv('LENSSTUDIO_BACKEND', raising=False)
    p = example()
    p.preview.update(scene_path='subject.glb', environment_strength=1., light_intensity=0.)
    p.physics['polarization'] = True
    vertices = [[[-10000., -10000., 0.], [10000., -10000., 0.], [0., 10000., 0.]]]
    mesh = MeshScene(vertices, [[1., 1., 1.]], np.zeros((1, 3, 2)), [np.array([[[1., 0., 0.]]])])

    class CancelDuringLaunch:
        calls = 0

        def is_set(self):
            self.calls += 1
            return self.calls >= 3

    try:
        assert mesh.handle, mesh.backend_reason
        with pytest.raises(InterruptedError):
            frame.render_imported(p, mesh, 32, 21, 48, gpu, CancelDuringLaunch())
        image, report = frame.render_imported(p, mesh, 32, 21, 48, gpu, threading.Event())
        assert report['backend'] == 'CUDA / OptiX' and report['sample_count'] == 48
        assert image[..., 0].max() > 0 and not image[..., 1:].any()
        assert mesh.bvh is None
        mesh.close()
        with pytest.raises(DeviceError, match='OptiX'):
            frame.render_imported(p, mesh, 32, 21, 48, gpu, threading.Event())
    finally:
        mesh.close()
