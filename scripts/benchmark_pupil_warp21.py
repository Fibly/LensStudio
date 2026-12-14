"""Screen marginal/conditional pupil inversion against preserved dense frames.

The experimental DLL contains a context-local mode and seed setter. No sampler
or binary is installed. References come from the completed sampling21 campaign;
promotion requires independent fresh references and CPU/OptiX integration too.
"""
import argparse
import ctypes
import json
import os
from pathlib import Path
import sys
import time

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))
from benchmark_render_speed21 import digest, make_gpu, telemetry  # noqa: E402
from experiments.sampling21.qualify import calibrate, frames  # noqa: E402


def configure(gpu, mode, seed):
    setter = gpu.lib.reference_warp_experiment_gpu
    setter.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint]
    setter.restype = ctypes.c_int
    with gpu.lock:
        code = setter(gpu.handle, mode, seed)
    if code:
        raise RuntimeError(f'Experimental warp configuration failed: {code}')


class GuardedGPU:
    def __init__(self, gpu, seed, prefix):
        self.gpu, self.seed, self.prefix = gpu, seed, prefix

    def render_samples(self, p, width, height, sample, count):
        # A recorded snapshot separates the two intervals exactly.
        if sample < self.prefix < sample+count:
            raise ValueError('Split a guarded batch at the protected prefix')
        configure(self.gpu, int(sample >= self.prefix), self.seed)
        return self.gpu.render_samples(p, width, height, sample, count)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate-dll', type=Path, required=True)
    parser.add_argument('--baseline-dll', type=Path, default=ROOT/'studio/lens_gpu.dll',
                        help='Preserved original runtime; candidate flat mode is not a throughput baseline')
    parser.add_argument('--references', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--case', action='append')
    parser.add_argument('--trials', type=int, choices=[1, 2, 3], default=3)
    parser.add_argument('--guarded', action='store_true')
    parser.add_argument('--prefix', type=int, choices=[24, 96], default=24)
    parser.add_argument('--guard-only', action='store_true')
    args = parser.parse_args()
    if args.guard_only and not args.guarded:
        parser.error('--guard-only requires --guarded')
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    os.environ['LOCALAPPDATA'] = str(args.output / 'profile')
    os.environ['LENSSTUDIO_SETTINGS_DIR'] = str(args.output / 'settings')
    from studio.model import Project
    from studio.render import save_image

    saved = json.loads((args.references / 'results.json').read_text(encoding='utf-8'))
    if args.case and set(args.case)-{row['case'] for row in saved['cases']}:
        parser.error('unknown reference scene requested')
    width, height = saved['quality_resolution']
    budgets = [3, 24, 96, 384, 768, 1026]
    seeds = [0, 0x9e3779b9, 0x85ebca6b][:args.trials]
    result = {'dimensions': [width, height], 'budgets': budgets, 'seeds': seeds,
              'gpu_start': telemetry(), 'candidate_sha256': digest(args.candidate_dll),
              'baseline_sha256': digest(args.baseline_dll),
              'timing_scope': 'Original-runtime A/B uses factory seed zero. Randomized mode ratios share the candidate kernel and cannot establish application throughput.',
              'reference_results_sha256': digest(args.references / 'results.json'),
              'reference_scope': 'Reused dense Sobol-family references; comparative screen, not absolute optical truth',
              'cases': []}
    if result['baseline_sha256'] == result['candidate_sha256']:
        parser.error('Use a distinct preserved original runtime for the throughput baseline')
    gpu = make_gpu(args.candidate_dll)
    baseline = None
    try:
        baseline = make_gpu(args.baseline_dll)
        for source in saved['cases']:
            name = source['case']
            if name == 'mesh' or (args.case and name not in args.case):
                continue
            p = Project.from_dict(source['source'])
            original = p.to_dict()
            reference_path = args.references / (name+'-reference.npy')
            reference = np.load(reference_path).astype(np.float64)
            if reference.shape != (height, width, 3) or not np.isfinite(reference).all():
                raise RuntimeError('Reference image shape or values are invalid')
            scale = max(float(np.mean(reference**2)), 1e-30)
            reference_noise = source['reference_relative_rmse']**2 * scale
            reference_energy = reference.sum(axis=(0, 1))
            configure(gpu, 0, 0)
            started = time.perf_counter()
            calibrate(gpu, p)
            guarded_name = f'guard{args.prefix}'
            methods = {'flat': []}
            if not args.guard_only:
                methods['conditional'] = []
            if args.guarded:
                methods[guarded_name] = []
            row = {'case': name, 'source': source['source'], 'reference_sha256': digest(reference_path),
                   'reference_relative_rmse': source['reference_relative_rmse'],
                   'calibration_ms': (time.perf_counter()-started)*1000, 'methods': methods}
            original_before = frames(baseline, p, width, height, budgets)
            for trial, seed in enumerate(seeds):
                order = [(0, 'flat')]
                if not args.guard_only:
                    order.append((1, 'conditional'))
                if args.guarded:
                    order.append((1, guarded_name))
                if trial % 2:
                    order.reverse()
                early = {}
                for mode, method in order:
                    configure(gpu, mode, seed)
                    snapshots = frames(GuardedGPU(gpu, seed, args.prefix) if method == guarded_name else gpu,
                                       p, width, height, budgets)
                    if trial == 0 and method == 'flat':
                        for budget in budgets:
                            np.testing.assert_array_equal(snapshots[budget][0], original_before[budget][0])
                    early[method] = {budget: snapshots[budget][0] for budget in budgets if budget <= args.prefix}
                    metrics = []
                    for samples, (image, elapsed) in snapshots.items():
                        mse = float(np.mean((image-reference)**2))
                        energy = image.sum(axis=(0, 1))
                        metrics.append({'samples': samples, 'seconds': elapsed,
                                        'relative_rmse': float(np.sqrt(mse/scale)),
                                        'relative_mse_corrected': max(0., mse-reference_noise)/scale,
                                        'max_channel_energy_error': float(np.max(np.abs(energy-reference_energy)/np.maximum(np.abs(reference_energy), 1e-30)))})
                    row['methods'][method].append(metrics)
                    if trial == 0:
                        save_image(args.output / f'{name}-{method}.png', snapshots[1026][0])
                        save_image(args.output / f'{name}-{method}-early.png', snapshots[24][0])
                if p.to_dict() != original:
                    raise AssertionError('Warp experiment modified its project')
                if args.guarded:
                    for budget in budgets:
                        if budget > args.prefix:
                            continue
                        if not np.array_equal(early['flat'][budget], early[guarded_name][budget]):
                            raise AssertionError('The protected early preview changed')
            row['ratios'] = []
            for method in list(methods)[1:]:
                for index, budget in enumerate(budgets):
                    errors = [float(np.mean([trial[index]['relative_rmse'] for trial in row['methods'][label]]))
                              for label in ('flat', method)]
                    times = [float(np.median([trial[index]['seconds'] for trial in row['methods'][label]]))
                             for label in ('flat', method)]
                    row['ratios'].append({'method': method, 'samples': budget, 'rmse_ratio': errors[1]/errors[0],
                                          'time_ratio_within_candidate': times[1]/times[0]})
            original_after = frames(baseline, p, width, height, budgets)
            row['original_runtime_comparison'] = []
            for index, budget in enumerate(budgets):
                np.testing.assert_array_equal(original_before[budget][0], original_after[budget][0])
                original_error = float(np.sqrt(np.mean((original_before[budget][0]-reference)**2)/scale))
                original_time = float(np.median([original_before[budget][1], original_after[budget][1]]))
                for method in list(methods)[1:]:
                    factory = methods[method][0][index]
                    row['original_runtime_comparison'].append({'method': method, 'samples': budget,
                        'original_seconds': original_time, 'candidate_seconds': factory['seconds'],
                        'time_ratio': factory['seconds']/original_time,
                        'rmse_ratio': factory['relative_rmse']/original_error})
            result['cases'].append(row)
            print(json.dumps({'case': name, 'ratios': row['ratios']}), flush=True)
            (args.output / 'partial-results.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    finally:
        gpu.close()
        if baseline is not None:
            baseline.close()
        result['gpu_end'] = telemetry()
        (args.output / 'results.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
