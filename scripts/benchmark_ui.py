"""Same-host UI timing and deterministic engine/export fingerprints."""
import argparse
import hashlib
import json
import os
import statistics
import sys
import time
from pathlib import Path

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
sys.path.insert(0, os.environ.get('LENS_UI_BENCH_SOURCE', str(Path(__file__).resolve().parents[1])))
sys.argv.append('--smoke')
import numpy as np
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication
from studio.app import Window, STYLE, ImageView
from studio.model import example
from studio.optics import analyze
from studio.render import cpu_preview
from studio.imaging import jsonable
from studio import exchange


def median_ms(fn, count=40):
    for _ in range(5):
        fn()
    measurements = []
    for _ in range(count):
        start = time.perf_counter()
        fn()
        measurements.append((time.perf_counter() - start) * 1000)
    return statistics.median(measurements)


def digest(value):
    return hashlib.sha256(json.dumps(jsonable(value), sort_keys=True, allow_nan=True).encode()).hexdigest()


def run(output):
    app = QApplication.instance() or QApplication([])
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    window = Window()
    window.auto_timer.stop()
    window.render_timer.stop()
    window.resize(1500, 960)
    window.show()
    app.processEvents()
    window.jobs.cancel()
    window.jobs.pool.waitForDone()
    app.processEvents()
    target = QPixmap(800, 400)
    result = {'timings': {}, 'fingerprints': {}}
    output.parent.mkdir(parents=True, exist_ok=True)
    try:
        for name in ['Studio singlet', 'Double Gauss study', 'Zoom study']:
            p = example(name)
            window.p = p
            window.refresh()
            view = window.lens_view
            view.resize(800, 400)
            view.fit_view()
            result['timings'][name] = {
                'refresh_ms': median_ms(window.refresh),
                'schematic_paint_ms': median_ms(lambda: view.render(target)),
            }
            def edit_commit():
                candidate = window.p.clone()
                candidate.surfaces[0].radius += .0001
                window.commit(candidate)
            result['timings'][name]['edit_commit_ms'] = median_ms(edit_commit, 20)
            analysis = analyze(p, n=13)
            frame = cpu_preview(p, 80, 54, 0)
            csv = output.parent / (name.replace(' ', '-') + '.csv')
            zmx = csv.with_suffix('.zmx')
            exchange.write_csv(p, csv)
            exchange.write_zmx(p, zmx)
            result['fingerprints'][name] = {
                'analysis': digest(analysis),
                'cpu_image': hashlib.sha256(frame.tobytes()).hexdigest(),
                'csv': hashlib.sha256(csv.read_bytes()).hexdigest(),
                'zmx': hashlib.sha256(zmx.read_bytes()).hexdigest(),
            }
        image = ImageView()
        image.resize(800, 500)
        pixels = np.random.default_rng(12).random((400, 640, 3), dtype=np.float32)
        image_target = QPixmap(image.size())
        def present():
            image.show_array(pixels)
            image.render(image_target)
        result['timings']['image_presentation_ms'] = median_ms(present)
        output.write_text(json.dumps(result, indent=2), encoding='utf8')
        print(json.dumps(result, indent=2))
    finally:
        window.dirty = False
        window.close()
        app.processEvents()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    args, _ = parser.parse_known_args()
    run(args.output)
