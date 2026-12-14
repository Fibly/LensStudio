"""Measure delivered editor flare drafts with a moving light, including UI work."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time

import numpy as np


def measure(window, elements, duration, variant):
    from PySide6.QtCore import QPoint, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from scripts.benchmark_device_frames import stress_lens

    def pump(seconds, done=lambda: False):
        end = time.perf_counter() + seconds
        while time.perf_counter() < end:
            QApplication.processEvents()
            if done():
                return True
            time.sleep(.0005)
        return False

    project = stress_lens(elements)
    if variant == 'aspheres':
        for index, sign in ((2, 1.), (-3, -1.)):
            s = project.surfaces[index]
            s.kind = 'asphere'
            s.coefficients[:2] = [sign * 2e-7, -sign * 1e-10]
            s.tilt[1] = sign * .15
    if variant == 'polarized':
        project.physics['polarization'] = True
    project.preview.update(scene='Flare bench', mode='Physical reference',
                           output_long_edge=320, preview_scale=50)
    window.resize(*((1120, 720) if elements == 20 else (1500, 950)))
    window.commit(project)
    window.analysis_timer.stop()
    window.render_timer.stop()
    window.jobs.cancel()
    QApplication.processEvents()
    window.preview_service.draft(project, 160, 107, threading.Event(), gpu=window.gpu, prepare=True)
    view = window.preview_image
    start = window.flare_tools.compass(view).toPoint()
    original = window.p.preview['light_x']
    QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(view, start + QPoint(7, -3))
    if not pump(5, lambda: window.interacting and 'Draft' in window.preview_status.text()):
        raise RuntimeError(window.preview_status.text())
    stamps = []
    last = window.draft_shown_generation
    begin = time.perf_counter()
    while (dt := time.perf_counter() - begin) < duration:
        point = start + QPoint(round(5 + 4 * np.sin(dt * 11)), round(4 * np.sin(dt * 8)))
        QTest.mouseMove(view, point)
        pump(.006)
        if window.draft_shown_generation != last:
            last = window.draft_shown_generation
            stamps.append(time.perf_counter() - begin)
    paths = len(window.flare_tools.metrics)
    estimator = window.flare_tools.report['estimator']
    QTest.keyClick(view, Qt.Key_Escape)
    pump(.08)
    if window.interacting or window.p.preview['light_x'] != original:
        raise RuntimeError('Escape did not restore the original light')
    if paths != elements * (2 * elements - 1) or len(stamps) < 2:
        raise RuntimeError(f'Expected all two-reflection paths and multiple updates, got {paths} and {len(stamps)}')
    median, p95 = np.percentile(np.diff(stamps) * 1000, [50, 95])
    return dict(elements=elements, variant=variant, paths=paths, estimator=estimator,
                duration=duration, updates_per_second=len(stamps) / duration,
                median_ms=median, p95_ms=p95, presented_seconds=stamps)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    parser.add_argument('--seconds', type=float, default=4.)
    options = parser.parse_args()
    with tempfile.TemporaryDirectory() as settings:
        os.environ.update(QT_QPA_PLATFORM='offscreen', LENSSTUDIO_SETTINGS_DIR=settings, LOCALAPPDATA=settings)
        sys.argv.append('--smoke')
        from PySide6.QtWidgets import QApplication, QMessageBox
        from studio.app import Window
        from studio.ui.theme import apply_theme

        app = QApplication([])
        apply_theme(app)
        window = Window()
        window.analyze = lambda: None
        window.show()
        window.render_timer.stop()
        window.auto_timer.stop()
        window.jobs.cancel()
        app.processEvents()
        cases = [(20, 'standard'), (24, 'standard'), (32, 'standard'),
                 (20, 'aspheres'), (24, 'polarized'), (32, 'polarized')]
        results = []
        try:
            for count, variant in cases:
                row = measure(window, count, options.seconds, variant)
                results.append(row)
                print(count, variant, row['estimator'], round(row['updates_per_second'], 2),
                      'updates/s, p95', round(row['p95_ms'], 2), 'ms', flush=True)
            options.output.write_text(json.dumps(results, indent=2), encoding='utf-8')
        finally:
            window.jobs.cancel()
            QMessageBox.question = lambda *args: QMessageBox.Discard
            window.close()
            end = time.perf_counter() + 5
            while time.perf_counter() < end and not getattr(window, 'shutdown_complete', False):
                app.processEvents()
                time.sleep(.001)


if __name__ == '__main__':
    main()
