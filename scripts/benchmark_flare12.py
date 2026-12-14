"""Warm flare frame timing for the 0.12 polish pass.

Renders complete order-2 flare at 1280 x 720 for the bundled studies with a
slightly different light direction each frame (as during a compass drag), so
neither the frame nor the source cache can hit. Prints median and p95 of the
whole frame and of each recorded stage.

    python scripts/benchmark_flare12.py [--frames 20] [--lens "Double Gauss study"]
"""
import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--frames', type=int, default=20)
    parser.add_argument('--lens', action='append')
    parser.add_argument('--output')
    args = parser.parse_args()
    from studio.model import example
    from studio.render import GPU
    from studio.flare_preview import PhysicalFlarePreview
    gpu = GPU()
    results = {}
    for name in args.lens or ['Zoom study', 'Double Gauss study']:
        p = example(name)
        p.preview['scene'] = 'Flare bench'
        preview = PhysicalFlarePreview()
        times, stages = [], {}
        for frame in range(args.frames + 3):
            p.preview['light_x'] = .1 + .001 * frame
            began = time.perf_counter()
            image, metrics, report = preview.render(p, 1280, 720, gpu)
            elapsed = (time.perf_counter() - began) * 1000
            if frame < 3:
                continue
            times.append(elapsed)
            for key, value in report['stage_timings'].items():
                stages.setdefault(key, []).append(value)
        results[name] = {
            'paths': report['paths'],
            'median_ms': float(np.median(times)), 'p95_ms': float(np.percentile(times, 95)),
            'stages_median_ms': {k: round(float(np.median(v)), 3) for k, v in stages.items()},
            'energy_sum': float(image.sum()),
        }
        print(name, json.dumps(results[name], indent=1))
    gpu.close()
    if args.output:
        Path(args.output).write_text(json.dumps(results, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
