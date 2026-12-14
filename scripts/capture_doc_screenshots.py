"""Regenerate the workspace screenshots used by the documentation.

Renders the real desktop window off screen with the CPU canvas and GPU
image renderer. Use the default Double Gauss study for the README.

Usage::

    python scripts/capture_doc_screenshots.py [--output docs/images]
    python scripts/capture_doc_screenshots.py --review OUT

--review captures every workspace, Flare on and off, each inspector tab, the
1080×700 and 1280×720 window sizes and the main tool windows into OUT.
"""
import argparse
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, default=ROOT / 'docs' / 'images')
    parser.add_argument('--lens', default='Double Gauss study')
    parser.add_argument('--exposure', type=float, default=None, help='display exposure in EV; by default the example keeps its own')
    parser.add_argument('--review', type=Path, help='capture the interface review set into this folder')
    args = parser.parse_args()
    profile = Path(tempfile.mkdtemp(prefix='lensstudio-screens-'))
    os.environ['LOCALAPPDATA'] = str(profile / 'local')
    os.environ['LENSSTUDIO_SETTINGS_DIR'] = str(profile / 'settings')
    os.environ['LENSSTUDIO_GRAPHICS'] = 'cpu'
    (profile / 'settings').mkdir(parents=True, exist_ok=True)
    sys.argv.append('--smoke')  # suppresses first-run dialogs and recovery prompts

    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication
    from studio.ui.theme import apply_theme
    app = QApplication(sys.argv)
    apply_theme(app)
    from studio.app import Window
    w = Window()
    w.setAttribute(Qt.WA_DontShowOnScreen, True)
    w.resize(1500, 960)
    w.show()

    def pump(seconds, until=None):
        deadline = time.perf_counter() + seconds
        while time.perf_counter() < deadline:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.005)
        return False

    def settle(seconds=60):
        pump(.5)
        if not pump(seconds, lambda: not w.render_busy and not w.jobs.pending):
            raise TimeoutError('Waited for calculations before capturing the workspace.')
        pump(.5)

    def finish():
        w.dirty = False
        w.close()
        if not pump(30, lambda: getattr(w, 'shutdown_complete', False)):
            raise TimeoutError('Editor workers did not drain after capture.')
        w.deleteLater()
        from PySide6.QtCore import QEvent
        app.sendPostedEvents(None, QEvent.DeferredDelete)

    w.examples.setCurrentText(args.lens)
    w.new_from_example()
    # Examples carry a measured display exposure, so the screenshots show what a user sees.
    if args.exposure is not None:
        w.image_exposure.setValue(args.exposure)
    w.dirty = False
    settle()
    args.output.mkdir(parents=True, exist_ok=True)

    def save(image, name):
        if not image.save(str(args.output / name)):
            raise OSError(f'Could not save {name}')
        print('wrote', args.output / name, image.width(), 'x', image.height())

    if args.review:
        review(w, app, args.review, pump, settle)
        finish()
        return
    if w.gpu is None or w.preview_image.linear is None:
        raise RuntimeError('The README needs a completed GPU preview. Check the driver and build.')
    w.switch_workspace('Layout')
    w.layout_mode.setCurrentText('3D')
    w.lens_view.orbit = [18., -38.]
    w.lens_view.fit_view()
    settle()
    save(w.grab(), 'studio-layout.png')
    w.layout_mode.setCurrentText('YZ')
    for workspace, name in [('Layout', 'layout.png'), ('Design', 'design.png'), ('Look', 'look.png'), ('Analyze', 'analyze.png'),
                            ('Optimize', 'optimize.png')]:
        w.switch_workspace(workspace)
        if workspace == 'Analyze':
            w.analyze()
            w.update_analyses()
        settle()
        save(w.grab(), name)

    # Analysis conditions are edited in Properties > Analysis.
    w.show_analysis_conditions()
    pump(.5)
    save(w.properties.grab(), 'imaging.png')
    finish()


def review(w, app, out, pump, settle):
    from PySide6.QtCore import QTimer
    out.mkdir(parents=True, exist_ok=True)

    def save(widget, name):
        widget.grab().save(str(out / (name + '.png')))
        print('wrote', out / (name + '.png'))

    def window(name, trigger):
        def grab():
            target = app.activeModalWidget() or next(
                (x for x in reversed(app.topLevelWidgets()) if x.isVisible() and x is not w and x.windowTitle()), None)
            if target is None:
                print('no window for', name)
                return
            pump(.4)
            save(target, name)
            target.close()
        QTimer.singleShot(1200, grab)
        trigger()
        pump(1.8)

    w.resize(1600, 1000)
    for workspace in w.workspaces.names():
        w.switch_workspace(workspace)
        if workspace == 'Analyze':
            w.analyze()
        settle()
        save(w, 'workspace-' + workspace.lower())
    w.switch_workspace('Layout')
    w.open_flare()
    settle()
    save(w, 'flare-on')
    save(w.properties, 'flare-properties')
    w.show_image_mode()
    settle()
    save(w, 'flare-off')
    from studio.ui.properties import TABS
    for key, title, _ in TABS:
        w.properties.show_tab(key)
        pump(.3)
        save(w.properties, 'properties-' + key)
    for key in ('library', 'preferences', 'history', 'export', 'blender', 'activity'):
        opened = w.open_global(key)
        pump(.6)
        save(opened, 'window-' + key)
        opened.close()
    for size in ((1080, 700), (1280, 720)):
        w.resize(*size)
        pump(1.5)
        save(w, f'window-{size[0]}x{size[1]}')
    w.resize(1600, 1000)
    pump(.5)
    for key in ('help', 'shortcuts'):
        window('command-' + key, w.commands[key].trigger)


if __name__ == '__main__':
    main()
