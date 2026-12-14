"""Regression coverage for stale publications and interrupted editor workflows."""
import importlib.util
import os
from pathlib import Path
import sys
import threading
import time
import types

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from studio import exchange
from studio.app import Window
from studio.jobs import Jobs
from studio.library import Library
from studio.model import example
from studio.storage import export_destination


def pump_until(app, predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while not predicate() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.001)
    assert predicate(), 'Timed out waiting for the owned workflow'


@pytest.fixture
def window(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path/'user'))
    monkeypatch.setenv('LENSSTUDIO_BACKEND', 'cpu')
    monkeypatch.setattr(sys, 'argv', [*sys.argv, '--smoke'])
    # These tests cover publication, not image rendering or startup analysis.
    monkeypatch.setattr(Window, 'analyze', lambda self: None)
    monkeypatch.setattr(Window, 'render_next', lambda self: None)
    monkeypatch.setattr(QMessageBox, 'warning', lambda *args: QMessageBox.Ok)
    app = QApplication.instance() or QApplication([])
    w = Window()
    w.auto_timer.stop(); w.render_timer.stop(); w.draft_timer.stop()
    yield app, w
    w.dirty = False
    w.close()
    pump_until(app, lambda: w.recovery.closed)
    w.deleteLater(); app.processEvents()


class SceneResource:
    backend = 'CPU fixture'

    def __init__(self):
        self.closed = False

    def close(self):
        self.closed = True


def test_document_replacement_cancels_old_modal_transform(window, tmp_path):
    _, w = window
    v = w.lens_view
    v.begin_transform('move', start=QPointF(0, 0))
    v.gesture['axis'] = 0; v.gesture['numeric'] = '3'
    v.transform_motion(QPointF(0, 0), Qt.NoModifier)
    new = example(); new.name = 'New document'; new.surfaces[0].radius = 70
    w.replace_document(new, tmp_path/'new.lens')
    assert not v.gesture and not w.interacting
    assert w.p.name == 'New document' and w.p.surfaces[0].radius == 70
    assert not w.undo_stack


@pytest.mark.parametrize('kind', ['optimize', 'jitter', 'focus_groups'])
def test_nested_candidate_confirmation_cannot_apply_stale_design(window, monkeypatch, kind):
    _, w = window
    old = example(); old.name = 'Old candidate'
    new = example(); new.name = 'New accepted candidate'
    reports = {
        'optimize': {'message': 'Test', 'achieved_focal_mm': [50, 50], 'target_met': True, 'cost': 0, 'targets': []},
        'jitter': {'initial_score': 1, 'best_score': 0, 'accepted_steps': 1, 'surrogate_ranked_proposals': 0},
        'focus_groups': {'sensor_plane_mm': 50, 'samples': []},
    }
    # The candidate is offered without blocking; an edit made while it is open
    # makes Apply refuse the stale candidate.
    w.job_done(w.revision, kind, (old, reports[kind]))
    box = w.candidate_box
    assert box.isVisible() and not box.isModal()
    w.commit(new)
    box.button(QMessageBox.Apply).click()
    assert w.p.name == 'New accepted candidate'
    assert len(w.undo_stack) == 1


def test_superseded_configuration_export_cannot_overwrite_new_files(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    entered = threading.Event(); release = threading.Event(); completed = []
    real_write = exchange.write_zmx
    def block_old(p, path):
        if p.name == 'Old export' and not entered.is_set():
            entered.set()
            if not release.wait(3): raise TimeoutError('Probe worker was not released')
        real_write(p, path)
    monkeypatch.setattr(exchange, 'write_zmx', block_old)
    jobs = Jobs(lambda revision, *args: completed.append(revision), lambda *args: pytest.fail(str(args)))
    old = example(); old.name = 'Old export'
    new = example(); new.name = 'New export'
    target = tmp_path/'export.zmx'
    try:
        jobs.submit(1, 'export', lambda cancel: exchange.write_zmx_configurations(old, target, cancel))
        assert entered.wait(2)
        jobs.submit(2, 'export', lambda cancel: exchange.write_zmx_configurations(new, target, cancel))
        pump_until(app, lambda: 2 in completed)
        release.set()
        pump_until(app, lambda: not jobs.pending)
        assert 'NAME New export' in (tmp_path/'export-01.zmx').read_text()
        assert not list(tmp_path.glob('.ls-export-stage-*'))
    finally:
        release.set(); jobs.close()


def test_export_publish_failure_restores_entire_previous_set(tmp_path, monkeypatch):
    a = tmp_path/'a.txt'; b = tmp_path/'b.txt'
    a.write_bytes(b'original A'); b.write_bytes(b'original B')
    original_replace = os.replace
    def fail_second_publish(source, destination):
        source = Path(source)
        if source.name == 'b.txt' and source.parent.name.startswith('.ls-export-stage-'):
            raise OSError('Injected second-file publication failure')
        return original_replace(source, destination)
    monkeypatch.setattr(os, 'replace', fail_second_publish)
    with pytest.raises(OSError, match='second-file'):
        with export_destination(a) as staged:
            staged.write_bytes(b'new A'); staged.with_name('b.txt').write_bytes(b'new B')
    assert a.read_bytes() == b'original A' and b.read_bytes() == b'original B'
    assert not list(tmp_path.glob('.ls-export-stage-*'))


def test_missing_catalog_invalidates_cached_entry_lookup(tmp_path):
    lib = Library(tmp_path)
    entry = lib.save_project(example(), 'Previous entry')
    assert lib.open(entry['id']).surfaces
    lib.catalog.unlink()
    assert lib.entries() == []
    with pytest.raises(ValueError, match='not found'):
        lib.open(entry['id'])


def test_async_scene_load_keeps_document_until_published_and_supports_undo_redo(window, tmp_path, monkeypatch):
    app, w = window
    entered = threading.Event(); release = threading.Event(); scenes = []
    def load(path,*args,**kwargs):
        scene = SceneResource(); scenes.append(scene)
        if len(scenes) == 1:
            entered.set()
            if not release.wait(3): raise TimeoutError('Scene worker was not released')
        return scene
    monkeypatch.setattr('studio.scene.load_scene', load)
    original = w.p.to_dict()
    new = w.p.clone(); new.name = 'Scene document'; new.preview['scene_path'] = str(tmp_path/'scene.glb')
    try:
        w.commit(new)
        assert entered.wait(2)
        assert w.p.to_dict() == original and not w.undo_stack and w.mesh_scene is None
        release.set(); pump_until(app, lambda: not w.jobs.pending)
        assert w.p.name == 'Scene document' and w.mesh_scene is scenes[0]
        assert len(w.undo_stack) == 1 and not scenes[0].closed
        w.undo()
        assert w.p.to_dict() == original and w.mesh_scene is None and scenes[0].closed
        w.redo(); pump_until(app, lambda: not w.jobs.pending)
        assert w.p.name == 'Scene document' and w.mesh_scene is scenes[1]
        assert not scenes[1].closed and len(w.undo_stack) == 1
    finally:
        release.set()


def test_failed_async_scene_load_preserves_document_and_history(window, tmp_path, monkeypatch):
    app, w = window
    original = w.p.to_dict()
    def fail(path): raise ValueError('Injected invalid glTF')
    monkeypatch.setattr('studio.scene.load_scene', fail)
    new = w.p.clone(); new.name = 'Rejected scene'; new.preview['scene_path'] = str(tmp_path/'invalid.glb')
    w.replace_document(new, tmp_path/'new.lens')
    pump_until(app, lambda: not w.jobs.pending)
    assert w.p.to_dict() == original and w.path is None and not w.undo_stack
    assert w.mesh_scene is None and w.scene_path is None


def test_edit_while_scene_load_runs_discards_and_closes_old_resource(window, tmp_path, monkeypatch):
    app, w = window
    entered = threading.Event(); release = threading.Event(); scene = SceneResource()
    def load(path,*args,**kwargs):
        entered.set()
        if not release.wait(3): raise TimeoutError('Scene worker was not released')
        return scene
    monkeypatch.setattr('studio.scene.load_scene', load)
    pending = w.p.clone(); pending.preview['scene_path'] = str(tmp_path/'old.glb')
    try:
        w.commit(pending); assert entered.wait(2)
        latest = w.p.clone(); latest.name = 'Latest edit'; w.commit(latest)
        release.set(); pump_until(app, lambda: not w.jobs.pending)
        assert w.p.name == 'Latest edit' and w.mesh_scene is None and scene.closed
    finally:
        release.set()


def test_scene_handoff_rejects_callback_that_does_not_adopt_document(window, tmp_path):
    _, w = window
    previous = SceneResource(); current = SceneResource()
    w.mesh_scene = previous; w.scene_path = str(tmp_path/'previous.glb')
    with pytest.raises(RuntimeError, match='adopt'):
        w.job_done(w.revision, 'scene', (str(tmp_path/'next.glb'), current, lambda: None))
    assert w.mesh_scene is previous and not previous.closed and current.closed


@pytest.mark.parametrize('action', ['undo', 'redo'])
def test_scene_history_publication_failure_restores_document_and_history(window, tmp_path, monkeypatch, action):
    app, w = window
    previous = SceneResource(); loaded = SceneResource()
    w.p.preview['scene_path'] = str(tmp_path/'previous.glb')
    w.mesh_scene = previous; w.scene_path = w.p.preview['scene_path']
    current = w.p.to_dict()
    revision = w.revision; dirty = w.dirty
    target = w.p.clone(); target.name = 'History target'; target.preview['scene_path'] = str(tmp_path/'target.glb')
    stack = w.undo_stack if action == 'undo' else w.redo_stack
    stack.append(target.to_dict())
    undo = list(w.undo_stack); redo = list(w.redo_stack)
    monkeypatch.setattr('studio.scene.load_scene', lambda path, *args, **kwargs: loaded)
    refresh = w.refresh; attempts = []
    def fail_first_presentation():
        if not attempts:
            attempts.append(True)
            raise OSError('Injected document presentation failure')
        return refresh()
    monkeypatch.setattr(w, 'refresh', fail_first_presentation)
    getattr(w, action)(); pump_until(app, lambda: not w.jobs.pending)
    assert w.p.to_dict() == current
    assert w.undo_stack == undo and w.redo_stack == redo
    assert w.revision == revision and w.dirty == dirty
    assert w.mesh_scene is previous and not previous.closed and loaded.closed


def test_jobs_close_disposes_completed_scene_waiting_for_ui_signal():
    app = QApplication.instance() or QApplication([])
    scene = SceneResource(); published = []; failures = []
    jobs = Jobs(lambda *args: published.append(args), lambda *args: failures.append(args),
                discarded=lambda revision, kind, result: Window.job_discarded(None, revision, kind, result))
    jobs.submit(0, 'scene', lambda cancel: ('scene.glb', scene, lambda: None))
    assert jobs.pool.waitForDone(2000)
    # Completion is queued on the GUI thread, which has not processed it yet.
    jobs.close(); app.processEvents()
    assert scene.closed and not jobs.pending and not jobs.active
    assert not published and not failures
    assert jobs.submit(0, 'scene', lambda cancel: None) is None


@pytest.fixture
def companion(tmp_path, monkeypatch):
    bpy = types.ModuleType('bpy')
    bpy.types = types.SimpleNamespace(PropertyGroup=type('PropertyGroup', (), {}), Operator=type('Operator', (), {}), Panel=type('Panel', (), {}), Object=object)
    bpy.data = types.SimpleNamespace(cameras=types.SimpleNamespace(remove=lambda value: None), texts=types.SimpleNamespace(remove=lambda value: None))
    props = types.ModuleType('bpy.props')
    for name in ('StringProperty', 'IntProperty', 'BoolProperty', 'PointerProperty'):
        setattr(props, name, lambda **kwargs: None)
    monkeypatch.setitem(sys.modules, 'bpy', bpy); monkeypatch.setitem(sys.modules, 'bpy.props', props)
    path = Path(__file__).resolve().parents[1]/'blender_addon/lens_studio_bridge/__init__.py'
    spec = importlib.util.spec_from_file_location('workflow_companion_fixture', path)
    bridge = importlib.util.module_from_spec(spec); spec.loader.exec_module(bridge)
    class CameraData(dict):
        def copy(self): return CameraData(self)
    class Camera(dict):
        type = 'CAMERA'
        def __init__(self, identity):
            super().__init__(lens_studio_identifier=identity)
            self.data = CameraData({'zoom01 idx': 1, 'zoom01 min': 10., 'zoom01 max': 10.})
        def update_tag(self): pass
    addon = types.ModuleType('lens_sim')
    addon.LensSim_Camera = None; addon.LensSim_MaxLenses = 3; addon.LensSim_MaxAsphereSurfaces = 0
    addon.force_build_lens_system = lambda: None
    addon.is_LensSimCameraCheckOnly = lambda camera: True
    addon.prop_exists = lambda *args, **kwargs: True
    addon.get_user_lenses_path = lambda: str(tmp_path)
    addon.get_lenses_items = lambda: None
    addon.set_prop = lambda name, value, cam: cam.data.__setitem__(name, value)
    addon.get_prop = lambda *args, **kwargs: None
    addon.compile_osl_shader = lambda: None
    monkeypatch.setitem(sys.modules, 'lens_sim', addon)
    return bridge, bpy, addon, Camera


@pytest.mark.parametrize('failure', ['get_lenses_items', 'compile_osl_shader'])
def test_bridge_failure_restores_receiving_camera_and_previous_preset(companion, tmp_path, monkeypatch, failure):
    bridge, _, addon, Camera = companion
    camera = Camera('fixture'); original = camera.data
    target = tmp_path/'Lens Studio fixture.txt'; target.write_bytes(b'Previous compatible preset')
    def fail(): raise RuntimeError('Injected bridge failure')
    monkeypatch.setattr(addon, failure, fail)
    with pytest.raises(RuntimeError, match='Injected bridge'):
        bridge.apply_state({'protocol': 1, 'surface_count': 2, 'values': {'lens name': 'New design', 'r1': 99}}, camera)
    assert camera.data is original and target.read_bytes() == b'Previous compatible preset'
    assert camera['lens_studio_identifier'] == 'fixture' and addon.LensSim_Camera is None


def test_bridge_static_payload_neutralizes_old_receiver_motion(companion):
    bridge, _, _, Camera = companion
    camera = Camera('motion')
    bridge.apply_state({'protocol': 1, 'surface_count': 2, 'values': {'lens name': 'Static design', 'r1': 50, 'd1': 2}}, camera)
    assert camera.data['zoom01 idx'] == 0 and camera.data['zoom01 min'] == 0 and camera.data['zoom01 max'] == 0
    assert camera.data['d1'] == 2 and camera.data['lens studio design'] == 'Static design'


def test_bridge_same_revision_is_applied_when_receiver_selection_changes(companion):
    bridge, bpy, _, Camera = companion
    first = Camera('first'); second = Camera('second')
    settings = types.SimpleNamespace(camera=first, status='')
    bpy.context = types.SimpleNamespace(scene=types.SimpleNamespace(lens_studio=settings))
    state = {'protocol': 1, 'revision': 4, 'surface_count': 2, 'values': {'lens name': 'Selected design', 'r1': 50}}
    bridge._queue.put(state); bridge._tick()
    settings.camera = second; bridge._queue.put(state); bridge._tick()
    assert first.data['lens studio design'] == 'Selected design'
    assert second.data['lens studio design'] == 'Selected design' and bridge._last == 4


def test_companion_reports_viewport_changes_without_new_lens_revision(companion):
    bridge, bpy, addon, Camera = companion
    camera = Camera('rendered'); other = Camera('other')
    settings = types.SimpleNamespace(camera=camera, status='')
    space = types.SimpleNamespace(shading=types.SimpleNamespace(type='SOLID'), use_local_camera=False, camera=other)
    area = types.SimpleNamespace(type='VIEW_3D', spaces=types.SimpleNamespace(active=space))
    window = types.SimpleNamespace(scene=types.SimpleNamespace(camera=camera), screen=types.SimpleNamespace(areas=[area]))
    bpy.context = types.SimpleNamespace(scene=types.SimpleNamespace(lens_studio=settings), window_manager=types.SimpleNamespace(windows=[window]))
    bridge._tick(); assert not bridge._status_snapshot['viewport_rendered']
    space.shading.type = 'RENDERED'; bridge._tick()
    assert bridge._status_snapshot['viewport_rendered'] and bridge._last == -1
    space.use_local_camera = True; bridge._tick(); assert not bridge._status_snapshot['viewport_rendered']
    space.camera = camera; bridge._tick(); assert bridge._status_snapshot['viewport_rendered']
    addon.is_LensSimCameraCheckOnly = lambda camera: False
    bridge._tick(); assert not bridge._status_snapshot['viewport_rendered']


def test_companion_network_uses_snapshot_and_sends_disconnect(companion):
    bridge, bpy, _, _ = companion
    from studio.bridge import StateServer
    server = StateServer()
    # Any Blender context access from the HTTP thread would fail this test.
    class NoRNA:
        def __getattr__(self, name):raise AssertionError('RNA access on HTTP thread')
    bpy.context = NoRNA()
    bridge._status_snapshot = {'status':'Applied','applied_revision':3,'viewport_rendered':True,'connected':True}
    bridge._status_time = time.monotonic()  # a fresh main-thread report
    worker = threading.Thread(target=bridge._network, args=(server.server.server_port,server.token))
    try:
        worker.start(); deadline = time.monotonic()+2
        while not server.rendered_viewport_active() and time.monotonic()<deadline:time.sleep(.01)
        assert server.rendered_viewport_active()
        bridge._stop.set(); worker.join(3)
        assert not worker.is_alive() and not server.rendered_viewport_active()
    finally:
        bridge._stop.set(); worker.join(3); server.close()
