"""Bounded native alternatives at identical complete-path settings."""
import argparse
import json
from pathlib import Path
import sys
import time

import numpy as np
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from performance14_common import identity, telemetry


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--frames', type=int, default=12)
    parser.add_argument('--complex', action='store_true')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    from studio.model import example
    from studio.render import GPU
    from studio.flare_preview import PhysicalFlarePreview
    cases = [(name, example(name)) for name in ('Zoom study', 'Double Gauss study')]
    if args.complex:
        from studio.library import lenssim_folders
        from studio.importing import import_project
        folders = lenssim_folders()
        folder = next((p for p in folders if '5.2' in str(p)), folders[0])
        for name in ('18-200mm f3.5 Samsung ED OIS.txt', '24mm f1.8 Sigma EX DG Aspherical Macro.txt'):
            cases.append((name, import_project(folder / name).project))
    rows = []
    with telemetry(args.output):
        for name, p in cases:
            modes = [('default', 1, 2, True), ('independent', 1, 0, True), ('scatter', 0, 2, True),
                     ('compact', 2, 2, True), ('host_accumulation', 1, 2, False)]
            reference = None
            for mode, raster, transport, resident in modes:
                gpu = GPU(raster_mode=raster, transport_mode=transport)
                preview = PhysicalFlarePreview()
                times, reports = [], []
                try:
                    for frame in range(args.frames + 2):
                        q = p.clone()
                        q.preview['light_x'] = .1 + .001 * frame
                        started = time.perf_counter()
                        image, _, report = preview.render(q, 1280, 720, gpu, resident=resident)
                        if frame >= 2:
                            times.append((time.perf_counter() - started) * 1000)
                            reports.append(report['stage_timings'])
                    if reference is None:
                        reference = image.copy()
                    energy = abs(image.sum((0, 1)) - reference.sum((0, 1))) / np.maximum(reference.sum((0, 1)), 1e-30)
                    l1 = float(abs(image - reference).sum() / max(reference.sum(), 1e-30))
                    row = {'lens': name, 'mode': mode, 'p50_ms': float(np.median(times)), 'p95_ms': float(np.percentile(times, 95)),
                           'paths': report['paths'], 'rgb_energy_error': energy.tolist(), 'normalized_l1': l1,
                           'parity_passed': bool(energy.max() < .02 and l1 < .05), 'stages': reports,
                           'memory': gpu.telemetry(), 'transport': gpu.transport_stats(), 'tiles': gpu.tile_stats()}
                    rows.append(row)
                    print(name, mode, round(row['p95_ms'], 2), 'parity', row['parity_passed'], flush=True)
                finally:
                    gpu.close()
    (args.output / 'probe.json').write_text(json.dumps({'identity': identity(), 'cases': rows,
        'decision': 'No alternative is enabled by this probe. Admission needs repeated desktop improvement at matched quality; loaded GPU measurements do not establish an idle speedup.',
        'adaptive_refinement': 'Current refined path transfers full ray states and controls subdivision on the host. Native residency requires a separate interface; measure this contribution before a consequential transport rewrite.'}, indent=2))


if __name__ == '__main__':
    main()
