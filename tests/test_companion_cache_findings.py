"""Regressions from the coordinated cache and scene repair pass."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
import threading
import weakref

import numpy as np
import pytest

from studio.fast_preview import FastPreview
from studio.model import example
from studio.trace_cache import SharedTraceJobs, TraceKey


def test_transport_timeout_reaches_subscriber_instead_of_spinning_forever():
    jobs = SharedTraceJobs()
    cancel = threading.Event()

    def timed_out(shared_cancel):
        raise TimeoutError('Native transport timed out')

    try:
        with ThreadPoolExecutor(1) as clients:
            result = clients.submit(jobs.run, TraceKey(b'timeout'), timed_out, cancel)
            try:
                with pytest.raises(TimeoutError, match='Native transport timed out'):
                    result.result(timeout=1)
            finally:
                cancel.set()
    finally:
        jobs.close()


def test_cancelled_fast_preview_rejects_cached_calibration_and_image():
    project = example()
    preview = FastPreview()
    preview.render(project, 48, 32)
    cancel = threading.Event()
    cancel.set()

    with pytest.raises(InterruptedError):
        preview.calibrate(project, cancel)
    with pytest.raises(InterruptedError):
        preview.render(project, 48, 32, cancel)


def test_cached_fast_image_retains_backend_provenance():
    project = example()
    preview = FastPreview()
    original, first = preview.render(project, 48, 32)
    cached, second = preview.render(project, 48, 32)

    assert second['raster_cached']
    assert second.get('backend') == first['backend'] == 'CPU native sampled footprints'
    np.testing.assert_array_equal(cached, original)


def test_cached_bokeh_frame_skips_reprojection(monkeypatch):
    from studio import bokeh

    project = example()
    project.preview['scene'] = 'Bokeh lights'
    preview = FastPreview()
    original, _ = preview.render(project, 48, 32)

    def unexpected_reprojection(project):
        raise AssertionError('Cached bokeh frame recomputed its light-plane transform')

    monkeypatch.setattr(bokeh, 'packed_grid', unexpected_reprojection)
    cached, report = preview.render(project, 48, 32)
    assert report['raster_cached']
    np.testing.assert_array_equal(cached, original)


def test_fast_image_cache_releases_old_frames_at_its_byte_limit():
    project = example()
    preview = FastPreview(max_image_bytes=20_000)
    image, _ = preview.render(project, 40, 30)
    old = weakref.ref(image)
    del image

    _, report = preview.render(project, 41, 30)
    assert not report['raster_cached']
    assert old() is None
    _, report = preview.render(project, 41, 30)
    assert report['raster_cached']
    _, report = preview.render(project, 40, 30)
    assert not report['raster_cached']


def test_fast_image_larger_than_cache_is_returned_without_retention():
    project = example()
    preview = FastPreview(max_image_bytes=1024)
    image, report = preview.render(project, 40, 30)
    assert image.shape == (30, 40, 3) and np.isfinite(image).all()
    assert not report['raster_cached']
    old = weakref.ref(image)
    del image
    assert old() is None
    assert not preview.render(project, 40, 30)[1]['raster_cached']


def test_instanced_gltf_geometry_shares_decoded_texture(tmp_path):
    import trimesh
    from PIL import Image
    from trimesh.visual.material import PBRMaterial
    from trimesh.visual.texture import TextureVisuals
    from studio.scene import load_scene

    mesh = trimesh.Trimesh(vertices=[[0., 0., 0.], [1., 0., 0.], [0., 1., 0.]],
                           faces=[[0, 1, 2]], process=False)
    image = Image.fromarray(np.full((8, 8, 3), 180, np.uint8))
    mesh.visual = TextureVisuals(uv=[[0., 0.], [1., 0.], [0., 1.]],
                                material=PBRMaterial(baseColorTexture=image))
    source = trimesh.Scene()
    source.add_geometry(mesh, geom_name='shared', node_name='one')
    source.graph.update(frame_to='two', geometry='shared',
                        matrix=trimesh.transformations.translation_matrix([2., 0., 0.]))
    path = tmp_path / 'instanced.glb'
    path.write_bytes(source.export(file_type='glb'))
    loaded = load_scene(path, cpu=True)
    try:
        assert len(loaded.vertices) == 2
        assert loaded.textures[0] is loaded.textures[1]
        np.testing.assert_array_equal(loaded.textures[0], np.full((8, 8, 3), 180 / 255))
        assert not loaded.textures[0].flags.writeable
        # Geometry instances still keep their distinct transforms.
        assert abs(loaded.vertices[0, 0, 0] - loaded.vertices[1, 0, 0]) > 200
    finally:
        loaded.close()


def test_fast_device_failure_is_not_retried_or_cached():
    from studio.render import DeviceError
    from studio.services.preview import PreviewService
    from studio.session import DocumentSession

    class FailedDevice:
        def complete_frame(self, *args):
            raise DeviceError('Device context was lost')

    project = example()
    service = PreviewService()
    device = FailedDevice()
    try:
        with pytest.raises(DeviceError, match='context was lost'):
            service.render(DocumentSession(project).snapshot(), 48, 32, 0, threading.Event(), fast=True, gpu=device)
        assert not service.frame_entries
    finally:
        service.close()


def test_oversized_fast_calibration_is_released_and_still_renders_bokeh():
    project = example()
    project.preview['scene'] = 'Bokeh lights'
    preview = FastPreview(max_calibration_bytes=1024)
    (calibration, _), hit = preview.calibrate(project)
    buffer = weakref.ref(calibration[2])
    assert not hit
    del calibration
    assert buffer() is None

    image, report = preview.render(project, 48, 32)
    assert image.shape == (32, 48, 3) and np.isfinite(image).all()
    assert not report['cache_hit']
    assert not preview.calibrate(project)[1]


def test_fast_calibration_byte_limit_releases_older_transport():
    project = example()
    preview = FastPreview()
    (calibration, _), _ = preview.calibrate(project)
    preview.max_calibration_bytes = preview.calibration_bytes + 1024
    buffer = weakref.ref(calibration[2])
    del calibration

    project.surfaces[0].radius += 1
    preview.calibrate(project)
    assert buffer() is None
    assert preview.calibrate(project)[1]
