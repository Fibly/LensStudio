"""The window uses saved startup settings and linked render controls."""
import sys
import time
import pytest
from PySide6.QtWidgets import QApplication

from studio.app import Window
from studio.model import example
from studio.ui.render_settings import RenderSettingsDialog


@pytest.fixture
def desktop(monkeypatch, tmp_path):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    monkeypatch.setenv('LENSSTUDIO_SETTINGS_DIR', str(tmp_path / 'settings'))
    monkeypatch.setenv('LENSSTUDIO_BACKEND', 'cpu')
    monkeypatch.setattr(sys, 'argv', [sys.argv[0], '--smoke'])
    app = QApplication.instance() or QApplication([])
    window = Window()
    window.render_timer.stop()
    window.auto_timer.stop()
    yield window
    window.dirty = False
    window.close()
    deadline = time.monotonic() + 5
    while not window.jobs.drained() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(.005)
    app.processEvents()


def test_linked_dimension_editing_updates_the_candidate_without_editing_source(desktop):
    original = desktop.p.to_dict()
    dialog = RenderSettingsDialog(desktop, desktop.p)
    dialog.output_width.setValue(1920)
    assert dialog.output_height.value() == 1280
    dialog.output_height.setValue(720)
    assert dialog.output_width.value() == 1080
    dialog.scale.setValue(25)
    assert '270 × 180' in dialog.summary.text()
    candidate = dialog.project()
    assert candidate.preview['output_long_edge'] == 1080
    assert candidate.preview['preview_scale'] == 25
    assert desktop.p.to_dict() == original
    dialog.close()


def test_unchanged_advanced_settings_keep_full_precision(desktop):
    desktop.p.preview['subject_scale'] = 1.123456789012345
    dialog = RenderSettingsDialog(desktop, desktop.p)
    candidate = dialog.project()
    assert candidate.preview['subject_scale'] == desktop.p.preview['subject_scale']
    dialog.controls['preview_scale'].setValue(30)
    assert dialog.project().preview['preview_scale'] == 30
    assert dialog.project().preview['subject_scale'] == desktop.p.preview['subject_scale']
    dialog.close()


def test_new_design_and_factory_reset_use_distinct_startup_templates(desktop):
    window = desktop
    project = example('Saved startup')
    project.preview.update(render_samples=2048, output_long_edge=1920, chart_width_mm=777.)
    window.switch_workspace('Design')
    workspace = window.workspaces.capture_startup()
    window.startup_store.save(project, workspace)
    window.new()
    assert window.p.name == 'Saved startup'
    assert window.p.preview['chart_width_mm'] == 777.
    assert window.workspaces.current == 'Design'
    assert window.path is None and not window.dirty and not window.undo_stack
    window.new_tab()
    assert len(window.documents.sessions) == 2
    assert window.p.preview['render_samples'] == 2048
    window.restore_factory_startup()
    assert window.p.name == 'Studio singlet'
    assert window.p.preview['render_samples'] == 1024
    assert window.workspaces.current == 'Layout'
    assert not window.startup_store.path.exists()
    assert len(window.documents.sessions) == 2
    window.new()
    assert window.p.name == 'Studio singlet'


def test_normal_launch_preserves_reference_mode_chart_size_and_workspace(desktop, monkeypatch):
    project = example('Launch template')
    project.preview.update(mode='Physical reference', render_samples=7, chart_width_mm=1234.)
    desktop.switch_workspace('Look')
    workspace = desktop.workspaces.capture_startup()
    desktop.startup_store.save(project, workspace)
    monkeypatch.setattr(sys, 'argv', [sys.argv[0]])
    reopened = Window()
    reopened.render_timer.stop()
    reopened.auto_timer.stop()
    try:
        assert reopened.p.name == 'Launch template'
        assert reopened.p.preview['mode'] == 'Physical reference'
        assert reopened.p.preview['chart_width_mm'] == 1234.
        assert reopened.workspaces.current == 'Look'
        assert reopened.path is None and not reopened.dirty
        assert reopened.commands['export_image'].isEnabled()
        assert not reopened.commands['save_image'].isEnabled()
    finally:
        reopened.dirty = False
        reopened.close()
        QApplication.processEvents()


def test_startup_preserves_3d_camera_selection_and_closing_last_tab(desktop):
    window = desktop
    window.layout_mode.setCurrentText('3D')
    window.lens_view.fit_view()
    camera = window.lens_view.capture_camera()
    camera.pitch, camera.yaw, camera.scale = 31., -43., 6.25
    window.lens_view.apply_camera(camera)
    window.lens_view.selection = [1]
    window.lens_view.index = 1
    workspace = window.workspaces.capture_startup()
    window.startup_store.save(window.p, workspace)
    window.documents.close_tab(0)
    assert len(window.documents.sessions) == 1
    assert window.layout_mode.currentText() == '3D'
    actual = window.lens_view.navigation_snapshot()
    expected = workspace['view']['camera_3d']
    assert actual['target'] == pytest.approx(expected['target'], abs=1e-12)
    for key in ('pitch', 'yaw', 'scale'):
        assert actual[key] == pytest.approx(expected[key])
    assert window.lens_view.selection == [1]
    assert window.path is None and not window.dirty
    window.restore_factory_startup()
    assert window.layout_mode.currentText() == 'YZ'
    assert window.lens_view.saved_3d_camera is None


def test_queue_preserves_legacy_dimensions_and_desqueeze_presets(desktop):
    from studio.ui.productivity import ExportQueue
    # Imported scenes still use the sample controls. Built-in subjects now
    # integrate a single frame even when loading an older sample-based preset.
    desktop.p.preview['scene_path'] = 'subject.glb'
    queue = ExportQueue(desktop)
    assert (queue.width_input.value(), queue.height_input.value()) == (1280, 853)
    assert queue.samples.value() == 1024
    queue.saved['Legacy'] = {'mode': 'reference', 'backend': 'cpu', 'width': 720,
                             'height': 400, 'samples': 17, 'desqueeze': 1.5}
    queue.load_preset('Legacy')
    preset = queue.preset()
    assert (preset['width'], preset['height'], preset['samples'], preset['desqueeze']) == (720, 400, 17, 1.5)
    assert not preset['balance_wavelengths']
    queue.width_input.setValue(1920)
    assert queue.height_input.value() == 1280
    assert queue.preset()['balance_wavelengths']
    desktop.p.preview['scene_path'] = ''
    queue.load_preset('Legacy')
    frame = queue.preset()
    assert (frame['width'], frame['height'], frame['desqueeze']) == (720, 400, 1.5)
    assert frame['frames'] == 1 and 'samples' not in frame
    queue.close()


def test_normal_startup_keeps_camera_target_after_docks_are_laid_out(desktop, monkeypatch):
    desktop.resize(1440, 960)
    desktop.show()
    desktop.switch_workspace('Design')
    QApplication.processEvents()
    desktop.layout_mode.setCurrentText('3D')
    camera = desktop.lens_view.capture_camera()
    camera.target[:] = [3., -7., 42.]
    camera.pitch, camera.yaw, camera.scale = 23., -37., 5.25
    desktop.lens_view.apply_camera(camera)
    expected = desktop.lens_view.navigation_snapshot()
    desktop.startup_store.save(desktop.p, desktop.workspaces.capture_startup())
    monkeypatch.setattr(sys, 'argv', [sys.argv[0]])
    reopened = Window()
    reopened.render_timer.stop()
    reopened.auto_timer.stop()
    reopened.show()
    QApplication.processEvents()
    try:
        actual = reopened.lens_view.navigation_snapshot()
        assert actual['target'] == pytest.approx(expected['target'], abs=1e-12)
        assert actual['scale'] == pytest.approx(expected['scale'])
    finally:
        reopened.dirty = False
        reopened.close()
        QApplication.processEvents()


def test_inspector_and_render_settings_show_the_same_default_sample_budget(desktop):
    # A project that does not store a sample count uses the factory budget in
    # both the inspector and Render settings.
    from studio.render_settings import reference_samples
    p = example('Studio singlet')
    p.preview.pop('render_samples', None)
    desktop.replace_document(p, dirty=False)
    desktop.refresh()
    assert desktop.render_samples.value() == reference_samples(desktop.p)
    assert RenderSettingsDialog(desktop, desktop.p).samples.value() == desktop.render_samples.value()
