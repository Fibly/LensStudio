"""Matched complete-frame comparison of host and resident adaptive meshes."""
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


def cases():
    from studio.model import example
    from studio.library import lenssim_folders
    from studio.importing import import_project
    result = [(name, example(name)) for name in ('Zoom study', 'Double Gauss study')]
    folders = lenssim_folders()
    folder = next((p for p in folders if '5.2' in str(p)), folders[0])
    for name in ('18-200mm f3.5 Samsung ED OIS.txt', '24mm f1.8 Sigma EX DG Aspherical Macro.txt'):
        result.append((name, import_project(folder / name).project))
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--gpu-dll', type=Path, required=True)
    parser.add_argument('--baseline-dll', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--pairs', type=int, default=12)
    parser.add_argument('--grid', type=int, default=33)
    parser.add_argument('--levels', type=int, default=2)
    parser.add_argument('--path-batch', type=int)
    parser.add_argument('--baseline-python',type=Path)
    parser.add_argument('--validate', action='store_true')
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    with library_override(args.gpu_dll):
        if args.validate:
            import pytest
            raise SystemExit(pytest.main(['tests/test_adaptive_resident21.py', '-q', '-x']))
    from studio.render import GPU
    from studio.flare_preview import PhysicalFlarePreview
    with library_override(args.baseline_dll or args.gpu_dll):
        first=GPU()
    with library_override(args.gpu_dll):
        gpus=[first,GPU()]
    records = []
    baseline=PhysicalFlarePreview
    if args.baseline_python:
        import importlib.util
        spec=importlib.util.spec_from_file_location('studio._adaptive_baseline',args.baseline_python)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        from studio import flare_preview
        module._SOURCE_WORKER=flare_preview._SOURCE_WORKER
        baseline=module.PhysicalFlarePreview
    before = identity()
    try:
        with telemetry(args.output):
            for number, (name, p) in enumerate(cases()):
                previews = [baseline(), PhysicalFlarePreview()]
                samples = [[], []]
                checks = []
                for frame in range(args.pairs + 1):
                    p.preview['light_x'] = .1 + .0005 * frame
                    results = {}
                    for mode in ([0, 1] if frame % 2 else [1, 0]):
                        started = time.perf_counter()
                        image, metrics, report = previews[mode].render(
                            p, 1280, 720, gpus[mode], grid=args.grid, refinement=args.levels, resident=bool(mode),
                            path_batch_override=args.path_batch if mode else None)
                        elapsed = 1000 * (time.perf_counter() - started)
                        if frame:
                            samples[mode].append(elapsed)
                        results[mode] = image, metrics, report
                    a, b = results[0][0], results[1][0]
                    energy = abs(a.sum((0, 1), dtype=float) - b.sum((0, 1), dtype=float)) / np.maximum(a.sum((0, 1), dtype=float), 1e-30)
                    l1 = float(abs(a.astype(float) - b).sum() / max(a.sum(dtype=float), 1e-30))
                    old, new = results[0][2], results[1][2]
                    passed = bool(energy.max() < .02 and l1 < .05 and new['adaptive_device_states'] and
                                  old['adaptive_split_triangles'] == new['adaptive_split_triangles'] and
                                  old['adaptive_traced_rays'] == new['adaptive_traced_rays'] and old['triangles'] == new['triangles'])
                    checks.append({'frame': frame, 'rgb_energy_error': energy.tolist(), 'normalized_l1': l1,
                                   'passed': passed, 'split_triangles': new['adaptive_split_triangles'],
                                   'adaptive_rays': new['adaptive_traced_rays'], 'triangles': new['triangles'],
                                   'resident': new['resident_accumulation'], 'fallback': new['fallback_reason']})
                    print(name, frame, 'matched', passed, flush=True)
                    if not passed:
                        raise RuntimeError(f'Adaptive parity failed: {checks[-1]}')
                row = {'lens': name, 'pairs': args.pairs, 'checks': checks, 'elapsed_ms': samples,
                       'host_median_ms': float(np.median(samples[0])), 'resident_median_ms': float(np.median(samples[1])),
                       'host_p95_ms': float(np.percentile(samples[0], 95)), 'resident_p95_ms': float(np.percentile(samples[1], 95)),
                       'paired_median_speedup': float(np.median(np.array(samples[0]) / samples[1])),
                       'report': new, 'device': gpus[1].telemetry()}
                ratios=np.asarray(samples[0])/samples[1]
                rng=np.random.default_rng(21841)
                bootstrap=np.median(ratios[rng.integers(0,len(ratios),(10000,len(ratios)))],axis=1)
                row['paired_median_speedup_95pct_interval']=np.quantile(bootstrap,[.025,.975]).tolist()
                records.append(row)
                np.savez_compressed(args.output / f'images-{number}.npz', host=a, resident=b)
                (args.output / 'partial.json').write_text(json.dumps(records, indent=2))
    finally:
        for gpu in gpus:gpu.close()
    result = {'identity': before, 'identity_unchanged': identity()['source_identity'] == before['source_identity'],
              'gpu_dll': str(args.gpu_dll.resolve()), 'gpu_sha256': hashlib.sha256(args.gpu_dll.read_bytes()).hexdigest(),
              'baseline_gpu_sha256':hashlib.sha256((args.baseline_dll or args.gpu_dll).read_bytes()).hexdigest(),
              'width': 1280, 'height': 720, 'grid': args.grid, 'refinement': args.levels,
              'resident_path_batch_override': args.path_batch,
              'baseline_python_sha256':hashlib.sha256(args.baseline_python.read_bytes()).hexdigest() if args.baseline_python else None,
              'scope': 'Complete adaptive render calls, all second-order paths and bands, raw pixels and readback. Shared workstation telemetry retained; desktop presentation is a separate gate.',
              'cases': records}
    (args.output / 'probe.json').write_text(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
