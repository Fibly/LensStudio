"""Measure complete adaptive flare images against retained dense ray bins.

The independent estimator uses the same physical transport, so this establishes
engineering image accuracy rather than independent optical ground truth.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from benchmark_render_speed21 import library_override
from performance14_common import identity, telemetry


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--gpu-dll', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--runs', type=int, default=3)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    from studio.flare_preview import PhysicalFlarePreview
    from studio.model import example
    from studio.render import GPU
    before = identity()
    rows = []
    references = []
    with library_override(args.gpu_dll):
        gpu = GPU()
    try:
        with telemetry(args.output):
            for name, light in [('Zoom study', .1), ('Double Gauss study', .1), ('Double Gauss study', .35)]:
                path = ROOT / 'validation/preview8/dense-final' / (name.replace(' ', '-') + f'-{light}-reference.npy')
                reference = np.load(path, allow_pickle=False).astype(float)
                references.append({'file': str(path.relative_to(ROOT)), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest()})
                p = example(name)
                p.preview.update(light_x=light, light_y=.05)
                for grid, levels in [(17, 0), (17, 1), (25, 1), (33, 1), (33, 2), (49, 1), (65, 2)]:
                    times = []
                    for run in range(args.runs + 1):
                        # A fresh renderer prevents a completed-frame cache hit.
                        started = time.perf_counter()
                        image, _, report = PhysicalFlarePreview().render(p, 1280, 720, gpu, grid=grid, refinement=levels)
                        elapsed = 1000 * (time.perf_counter() - started)
                        if run:
                            times.append(elapsed)
                    # Exact area averaging matches the physical dense-bin grid.
                    reduced = image.reshape(180, 4, 320, 4, 3).mean((1, 3), dtype=float)
                    energy = abs(reduced.sum((0, 1)) - reference.sum((0, 1))) / np.maximum(reference.sum((0, 1)), 1e-30)
                    l1 = float(abs(reduced-reference).sum() / max(reference.sum(), 1e-30))
                    row = {'lens': name, 'light_x': light, 'grid': grid, 'refinement': levels,
                           'elapsed_ms': times, 'median_ms': float(np.median(times)), 'p95_ms': float(np.percentile(times, 95)),
                           'rgb_energy_error': energy.tolist(), 'normalized_l1': l1,
                           'accuracy_passed': bool(energy.max() < .02 and l1 < .05),
                           'time_passed': bool(np.percentile(times, 95) <= 33), 'report': report}
                    rows.append(row)
                    print(name, light, grid, levels, round(row['median_ms'], 2), 'ms',
                          'energy', round(float(energy.max()), 5), 'L1', round(l1, 5), 'accuracy', row['accuracy_passed'], flush=True)
                    (args.output / 'progress.json').write_text(json.dumps(rows, indent=2))
                    if (grid, levels) in ((17, 0), (33, 2), (65, 2)):
                        np.save(args.output / f'{name.replace(" ", "-")}-{light}-{grid}-{levels}.npy', reduced)
    finally:
        gpu.close()
    if identity()['source_identity'] != before['source_identity']:
        raise RuntimeError('Engine or qualification source changed during measurement')
    result = {'identity': before, 'gpu_dll': str(args.gpu_dll.resolve()),
              'gpu_sha256': hashlib.sha256(args.gpu_dll.read_bytes()).hexdigest(), 'references': references,
              'resolution': [1280, 720], 'comparison_resolution': [320, 180], 'warm_runs': args.runs,
              'scope': 'Complete render, all second-order paths and bands, diagnostics and readback; area averaged against two-seed dense Sobol physical-ray bins. Shared host telemetry retained; presentation and independent physical validation are separate.',
              'cases': rows}
    (args.output / 'quality.json').write_text(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
