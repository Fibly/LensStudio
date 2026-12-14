"""Owned Windows UI, startup, and image readback checks for render defaults."""
import json
from pathlib import Path
import threading
import time
import sys

import numpy as np
from PySide6.QtCore import QEventLoop, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QFileDialog


def run(window, app, directory):
    from .app import Window
    from .model import example
    from .render_settings import output_dimensions, preview_dimensions, export_preset
    from .services.export_queue import render_export
    from .session import DocumentSession
    from .startup import build_identity
    from .ui.graphics import backend

    out = Path(directory).resolve()
    out.mkdir(parents=True, exist_ok=True)
    report = {'build': build_identity(), 'graphics': backend(), 'compute': window.backend,
              'checks': {}, 'exports': [], 'passed': False,
              'scope': 'Owned Windows UI and exported-pixel readback on this host. Sampling convergence, calibrated color, clean-machine installation and external hardware are not qualified.'}
    reopened = None
    ui_errors = []
    old_excepthook = sys.excepthook
    sys.excepthook = lambda kind, error, trace: ui_errors.append(str(error))

    def until(predicate, seconds=90):
        deadline = time.monotonic() + seconds
        while not predicate():
            app.processEvents(QEventLoop.AllEvents, 10)
            if time.monotonic() > deadline:
                raise RuntimeError('Render defaults validation timeout')
            time.sleep(.002)
        app.processEvents()

    def stop(w):
        w.render_timer.stop()
        w.auto_timer.stop()
        w.draft_timer.stop()
        w.jobs.cancel()
        until(w.jobs.drained)

    def capture(widget, name):
        app.processEvents()
        assert widget.grab().save(str(out / name))

    def choose_file(w, command, path):
        original = QFileDialog.getSaveFileName
        try:
            QFileDialog.getSaveFileName = lambda *args, **kwargs: (str(path), '')
            w.commands[command].trigger()
        finally:
            QFileDialog.getSaveFileName = original
        # Full 1920 px integration can exceed the UI interaction timeout.
        until(lambda: w.jobs.drained(), seconds=600 if command == 'export_image' else 90)
        assert path.exists(), w.statusBar().currentMessage()

    def read_exr(path):
        import OpenEXR
        with OpenEXR.File(str(path)) as image:
            pixels = image.channels()['RGB'].pixels.copy()
        assert np.isfinite(pixels).all() and pixels.max() > 0
        return pixels

    try:
        stop(window)
        window.resize(1440, 960)
        assert output_dimensions(window.p) == (1280, 853)
        assert preview_dimensions(window.p) == (640, 427)
        assert window.p.preview['render_samples'] == 1024
        capture(window, 'factory-overview.png')

        # Render settings are in Properties > Render; each field applies as it is entered.
        window.commands['render_settings'].trigger()
        app.processEvents()
        section = window.render_section
        assert window.properties.current == 'render' and section.isVisibleTo(window)
        field = section.output_width
        field.setFocus()
        field.selectAll()
        QTest.keyClicks(field, '1920')
        QTest.keyClick(field, Qt.Key_Tab)
        app.processEvents()
        assert (section.output_width.value(), section.output_height.value()) == (1920, 1280)
        section.scale.setValue(25)
        window.render_samples.setValue(4)
        app.processEvents()
        capture(window.properties, 'render-settings.png')
        assert output_dimensions(window.p) == (1920, 1280)
        assert preview_dimensions(window.p) == (480, 320)
        report['checks']['typed_linked_dimensions_and_apply'] = True
        stop(window)
        window.render_next()
        until(lambda: window.last_image is not None and window.image_generation == window.render_generation)
        assert window.last_image.shape == (320, 480, 3)
        capture(window, 'preview-resolution.png')
        from PIL import Image
        preview_path = out / 'saved-preview.png'
        choose_file(window, 'save_image', preview_path)
        with Image.open(preview_path) as image:
            assert image.size == (480, 320)
        full_path = out / 'full-reference.exr'
        choose_file(window, 'export_image', full_path)
        pixels = read_exr(full_path)
        assert pixels.shape == (1280, 1920, 3)
        metadata = json.loads(full_path.with_suffix('.exr.json').read_text())
        # Built-in scenes integrate a full frame on the GPU. Sample counts
        # apply only to imported geometry, regardless of saved legacy values.
        diagnostics = metadata['diagnostics']
        assert diagnostics['frames'] == 1 and diagnostics['backend'] == 'CUDA / OptiX'
        assert 'samples' not in diagnostics and 'requested_samples' not in diagnostics
        report['exports'].append({'file': full_path.name, 'size': metadata['export_size_px'], 'diagnostics': diagnostics})
        report['checks']['preview_save_and_completed_output_export'] = True

        from . import frame
        project = example()
        project.preview.update(output_long_edge=48, render_samples=1024, adaptive_sampling=False, exposure=6.)
        target = out / 'reference.exr'
        result = render_export(DocumentSession(project).snapshot(), target, export_preset(project), threading.Event())
        actual = read_exr(target)
        expected, reference = frame.render_frame(frame.prepare(project, 48, 32, 'regular'), window.gpu)
        np.testing.assert_allclose(actual, expected, rtol=2e-6, atol=1e-8)
        diagnostics = result['metadata']['diagnostics']
        assert diagnostics['backend'] == reference['backend'] and diagnostics['frames'] == 1
        assert result['metadata']['linear_EXR_exposure_applied'] is False
        report['exports'].append({'file': target.name, 'size': result['metadata']['export_size_px'], 'diagnostics': diagnostics})
        report['checks']['gpu_linear_frame_pixels'] = True

        project.preview.update(render_samples=4, desqueeze=2.)
        project.analysis['backend'] = 'cpu'
        desqueezed = out / 'desqueezed.png'
        result = render_export(DocumentSession(project).snapshot(), desqueezed,
                               export_preset(project, desqueezed=True), threading.Event())
        with Image.open(desqueezed) as image:
            assert image.size == (96, 32)
        assert result['metadata']['desqueeze_applied'] == 2.
        report['checks']['desqueezed_pixel_readback'] = True

        stop(window)
        import trimesh
        source = out / 'startup-subject.glb'
        source.write_bytes(trimesh.creation.box().export(file_type='glb'))
        template = example('Saved startup validation')
        template.preview.update(output_long_edge=1920, render_samples=2048,
                                scene_path=str(source), mode='Physical reference')
        window.replace_document(template, dirty=False)
        until(lambda: window.mesh_scene is not None)
        stop(window)
        window.switch_workspace('Design')
        app.processEvents()
        window.layout_mode.setCurrentText('3D')
        window.lens_view.fit_view()
        camera = window.lens_view.capture_camera()
        camera.pitch, camera.yaw = 28., -37.
        window.lens_view.apply_camera(camera)
        expected_camera = window.lens_view.navigation_snapshot()
        window.commands['save_startup'].trigger()
        until(window.jobs.drained)
        assert window.startup_store.path.exists()
        source.unlink()
        window.dirty = False
        window.commands['new'].trigger()
        until(lambda: window.mesh_scene is not None and window.jobs.drained())
        assert window.p.name == template.name and Path(window.p.preview['scene_path']).exists()
        assert not window.dirty and window.path is None and not window.undo_stack
        assert window.workspaces.current == 'Design' and window.layout_mode.currentText() == '3D'
        assert window.lens_view.orbit == [28., -37.]
        np.testing.assert_allclose(window.lens_view.navigation_snapshot()['target'], expected_camera['target'], atol=1e-12)
        window.commands['new_tab'].trigger()
        until(lambda: window.mesh_scene is not None and window.jobs.drained())
        assert len(window.documents.sessions) == 2 and window.p.preview['render_samples'] == 2048
        capture(window, 'saved-startup.png')
        report['checks']['startup_commands_workspace_and_bundled_asset'] = True

        old_args = sys.argv
        sys.argv = [old_args[0]]
        try:
            reopened = Window()
        finally:
            sys.argv = old_args
        reopened.show()
        until(lambda: reopened.mesh_scene is not None)
        stop(reopened)
        assert reopened.p.name == template.name and reopened.p.preview['render_samples'] == 2048
        assert reopened.workspaces.current == 'Design' and reopened.layout_mode.currentText() == '3D'
        np.testing.assert_allclose(reopened.lens_view.orbit, [28., -37.], atol=1e-12)
        np.testing.assert_allclose(reopened.lens_view.navigation_snapshot()['target'], expected_camera['target'], atol=1e-12)
        reopened.dirty = False
        reopened.close()
        until(lambda: not reopened.isVisible())
        window.commands['reset_startup'].trigger()
        until(window.jobs.drained)
        assert not window.startup_store.path.exists()
        assert window.p.preview['render_samples'] == 1024 and window.workspaces.current == 'Layout'
        assert len(window.documents.sessions) == 2
        window.commands['new'].trigger()
        assert window.p.preview['render_samples'] == 1024 and window.p.name == 'Studio singlet'
        report['checks']['normal_window_startup_and_permanent_factory_reset'] = True
        capture(window, 'factory-reset.png')
        assert not ui_errors, ui_errors
        report['passed'] = True
    except Exception:
        import traceback
        report['error'] = traceback.format_exc()
        raise
    finally:
        report['ui_errors'] = ui_errors
        (out / 'defaults.json').write_text(json.dumps(report, indent=2), encoding='utf8')
        for w in (reopened, window):
            if w is not None:
                w.dirty = False
                w.close()
                until(lambda: not w.isVisible())
        sys.excepthook = old_excepthook
