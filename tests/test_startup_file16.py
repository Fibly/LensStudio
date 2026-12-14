"""Startup templates survive source changes, failed writes, and factory reset."""
import json
import threading
import pytest

from studio.model import example
from studio.services.startup_file import StartupFileStore


def test_saved_startup_preserves_custom_project_settings_without_aliasing(tmp_path):
    store = StartupFileStore(tmp_path)
    project = example('Custom default')
    project.preview.update(render_samples=2048, output_long_edge=1920, preview_scale=25,
                           mode='Physical reference', chart_width_mm=723.5)
    workspace = {'version': 1, 'active': 'Render', 'view': {'layout_mode': 'XZ'}, 'states': {}}
    store.save(project, workspace)
    project.preview['render_samples'] = 3
    loaded = store.load()
    assert loaded.project.name == 'Custom default'
    assert loaded.project.preview['render_samples'] == 2048
    assert loaded.project.preview['chart_width_mm'] == 723.5
    assert loaded.project.preview['mode'] == 'Physical reference'
    assert loaded.workspace == workspace
    loaded.project.surfaces[0].radius = 75
    assert store.load().project.surfaces[0].radius == 50


def test_startup_bundles_local_gltf_dependencies_and_keeps_loaded_assets(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    buffer = source / 'mesh.bin'
    buffer.write_bytes(bytes(range(36)))
    scene = source / 'subject.gltf'
    scene.write_text(json.dumps({'asset': {'version': '2.0'}, 'buffers': [{'uri': 'mesh.bin', 'byteLength': 36}]}))
    project = example()
    project.preview.update(scene_path=str(scene), mode='Physical reference')
    store = StartupFileStore(tmp_path / 'defaults')
    store.save(project, {})
    scene.unlink()
    buffer.unlink()
    loaded = store.load()
    from pathlib import Path
    bundled_scene = Path(loaded.project.preview['scene_path'])
    dependency = json.loads(bundled_scene.read_text())['buffers'][0]['uri']
    assert (bundled_scene.parent / dependency).read_bytes() == bytes(range(36))
    store.save(example(), {})
    assert bundled_scene.exists()


def test_failed_startup_save_keeps_the_previous_complete_template(tmp_path):
    store = StartupFileStore(tmp_path)
    store.save(example('Previous default'), {'active': 'Design'})
    previous = store.path.read_bytes()
    broken = example()
    broken.preview['scene_path'] = str(tmp_path / 'missing.gltf')
    with pytest.raises(ValueError):
        store.save(broken, {})
    assert store.path.read_bytes() == previous
    assert store.load().project.name == 'Previous default'
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        store.save(example('Cancelled default'), {}, cancel)
    assert store.path.read_bytes() == previous


def test_corrupt_startup_is_reported_and_factory_reset_is_permanent(tmp_path):
    store = StartupFileStore(tmp_path)
    store.save(example(), {})
    store.path.write_bytes(b'broken file')
    with pytest.raises(ValueError):
        store.load()
    assert store.path.read_bytes() == b'broken file'
    store.reset()
    assert StartupFileStore(tmp_path).load() is None
