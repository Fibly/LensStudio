"""Alternate unchanged and experimental CUDA DLLs without replacing app binaries.

All timing covers completed GPU work, diagnostics and image readback. Images and
ray counts must match exactly. Use --count 1026 --sample 0 for complete factory
refinement, and --validate for state/cancellation/CPU checks at irregular sizes.
"""
import argparse
from contextlib import contextmanager
import ctypes
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import numpy as np


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
STATUS_KEYS = ('rays', 'valid', 'clipped', 'no_intersection', 'invalid_domain', 'backward',
               'singular', 'nonconvergence', 'tir', 'invalid_image', 'path', 'aim_path',
               'barrel_clipped', 'aim_ambiguous', 'numerical')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def telemetry():
    result = subprocess.run(
        ['nvidia-smi', '--query-gpu=name,driver_version,utilization.gpu,memory.used,'
         'temperature.gpu,clocks.sm,power.draw', '--format=csv,noheader'],
        capture_output=True, text=True, timeout=10, check=False,
    )
    return {'exit_code': result.returncode, 'gpu': result.stdout.strip()}


@contextmanager
def library_override(path):
    """Redirect this process only, for GPU construction or affected pytest runs."""
    original = ctypes.CDLL

    def load(name, *args, **kwargs):
        if Path(str(name)).name.lower() == 'lens_gpu.dll':
            name = str(Path(path).resolve())
        return original(name, *args, **kwargs)

    ctypes.CDLL = load
    try:
        yield
    finally:
        ctypes.CDLL = original


def make_gpu(path):
    from studio.render import GPU
    with library_override(path):
        return GPU()


def cases():
    from studio.model import example
    result = {}
    for name, lens, scene in [
        ('singlet', 'Studio singlet', 'Focus chart'),
        ('zoom', 'Zoom study', 'Focus chart'),
        ('gauss', 'Double Gauss study', 'Focus chart'),
        ('anamorphic', 'Anamorphic study', 'Focus chart'),
        ('gauss_depth', 'Double Gauss study', 'Depth study'),
        ('gauss_bokeh', 'Double Gauss study', 'Bokeh lights'),
        ('gauss_clipped', 'Double Gauss study', 'Focus chart'),
        ('gauss_weighted', 'Double Gauss study', 'Focus chart'),
    ]:
        p = example(lens)
        p.preview.update(scene=scene, mode='Physical reference')
        if scene != 'Focus chart':
            p.sensor_distance += 2.
        if name == 'gauss_clipped':
            p.surfaces[0].decenter = [3., 0., 0.]
        if name == 'gauss_weighted':
            p.physics.update(polarization=True, stokes=[1., .2, .1, 0.])
        result[name] = p
    return result


def completed_frame(gpu, p, width, height, sample, count):
    if count <= 256:
        return gpu.render_samples(p, width, height, sample, count)
    # The same public resident batches as progressive refinement, with exact
    # sample counts. Keep host accumulation/readback inside the timed interval.
    accumulator = np.zeros((height, width, 3), dtype=np.float64)
    completed = 0
    counts = {}
    stages = {}
    while completed < count:
        batch = min(192, count-completed)
        image, report = gpu.render_samples(p, width, height, sample+completed, batch)
        accumulator += image.astype(np.float64)*batch
        for key in STATUS_KEYS:
            if key in report:
                counts[key] = counts.get(key, 0) + report[key]
        for key, value in report.get('stage_ms', {}).items():
            stages[key] = stages.get(key, 0.) + value
        completed += batch
    return accumulator/count, {**report, **counts, 'stage_ms': stages}


def compare(a, b):
    image_a, report_a = a
    image_b, report_b = b
    keys = set(STATUS_KEYS) & (report_a.keys() | report_b.keys())
    counts = {key: [report_a.get(key), report_b.get(key)] for key in sorted(keys)}
    exact = np.array_equal(image_a, image_b)
    counts_equal = all(left == right for left, right in counts.values())
    result = {'bit_exact': bool(exact), 'diagnostics_equal': counts_equal,
              'max_absolute_error': float(np.max(np.abs(image_a-image_b))), 'counts': counts}
    if not exact or not counts_equal or not np.isfinite(image_b).all():
        raise AssertionError(json.dumps(result))
    return result


def validate(gpus):
    from studio.render import cpu_preview
    rows = []
    projects = cases()
    for name, p in projects.items():
        original = asdict(p)
        for width, height, sample, count in [(1, 1, 2, 1), (47, 31, 0, 6), (67, 43, 25, 5)]:
            frames = [gpu.render_samples(p, width, height, sample, count) for gpu in gpus]
            rows.append({'case': name, 'shape': [width, height], 'sample': sample,
                         'count': count, **compare(*frames)})
        # A separate CPU path supplies an independent transport and PDF check.
        expected = cpu_preview(p, 19, 13, 2)
        actual = gpus[1].render_samples(p, 19, 13, 2, 1)[0]
        np.testing.assert_allclose(actual, expected, rtol=3e-6, atol=1e-9)
        if asdict(p) != original:
            raise AssertionError('Rendering mutated its input project')
    p = projects['zoom'].clone()
    p.physics.update(thermal=True, temperature_C=45., mount_cte_per_K=1e-5)
    p.preview['scene'] = 'Bokeh lights'
    p.preview['bokeh_scene'] = {'grid_rotation_deg': [10., 20., 0.], 'camera_translation_mm': [20., 0., 0.]}
    for sample, count in [(2, 1), (25, 5)]:
        rows.append({'case': 'thermal_state', 'sample': sample, 'count': count,
                     **compare(*[gpu.render_samples(p, 47, 31, sample, count) for gpu in gpus])})
    for gpu in gpus:
        cancel = threading.Event()
        cancel.set()
        try:
            gpu.render_samples(p, 47, 31, 0, 6, cancel)
        except InterruptedError:
            pass
        else:
            raise AssertionError('A cancelled render completed')
    # A cancellation must leave the next reset and scene change independent.
    p.preview.update(scene='Focus chart', distance=1400.)
    rows.append({'case': 'after_cancel_and_scene_change',
                 **compare(*[gpu.render_samples(p, 53, 29, 9, 1) for gpu in gpus])})
    # Warm allocation growth ends after the largest shape has been visited.
    for gpu in gpus:
        gpu.render_samples(p, 67, 43, 0, 6)
        before = gpu.stats()
        for _ in range(12):
            gpu.render_samples(p, 47, 31, 0, 6)
        after = gpu.stats()
        if before != after:
            # Uploads may change with wavelength but buffers must stay bounded.
            if before['allocations'] != after['allocations']:
                raise AssertionError(f'New allocations after warmup: {before}, {after}')
    return rows


def benchmark(gpus, args, output):
    from studio.render import save_image
    rows = []
    for name, p in cases().items():
        if args.case and name not in args.case:
            continue
        for gpu in gpus:
            # Include every band and finish the shared independent importance
            # pilot before timing. Cold preparation is recorded separately.
            gpu.render_samples(p, args.width, args.height, 24, 6)
            gpu.render_samples(p, args.width, args.height, args.sample, min(6, args.count))
        times = [[], []]
        stages = [[], []]
        comparisons = []
        before_gpu = telemetry()
        for pair in range(args.pairs):
            results = {}
            for side in ([0, 1] if pair % 2 == 0 else [1, 0]):
                started = time.perf_counter()
                results[side] = completed_frame(gpus[side], p, args.width, args.height, args.sample, args.count)
                times[side].append((time.perf_counter()-started)*1000)
                stages[side].append(results[side][1].get('stage_ms', {}))
            comparisons.append(compare(results[0], results[1]))
            if pair == 0:
                save_image(output / f'{name}.png', results[1][0])
        medians = [float(np.median(values)) for values in times]
        row = {'case': name, 'width': args.width, 'height': args.height, 'sample': args.sample,
               'count': args.count, 'pairs': args.pairs, 'before_ms': times[0], 'after_ms': times[1],
               'before_median_ms': medians[0], 'after_median_ms': medians[1],
               'median_speedup': medians[0]/medians[1], 'comparisons': comparisons,
               'stages': stages, 'gpu_before': before_gpu, 'gpu_after': telemetry(),
               'tile_memory': [dict(gpu.tile_memory) for gpu in gpus]}
        rows.append(row)
        (output / 'partial-results.json').write_text(json.dumps(rows, indent=2) + '\n', encoding='utf-8')
        print(json.dumps({key: row[key] for key in ['case', 'before_median_ms', 'after_median_ms', 'median_speedup']}), flush=True)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--candidate-dll', type=Path, required=True)
    parser.add_argument('--baseline-dll', type=Path, default=ROOT / 'studio/lens_gpu.dll')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--pairs', type=int, default=12)
    parser.add_argument('--width', type=int, default=640)
    parser.add_argument('--height', type=int, default=427)
    parser.add_argument('--sample', type=int, default=24)
    parser.add_argument('--count', type=int, default=6)
    parser.add_argument('--case', action='append')
    parser.add_argument('--validate', action='store_true')
    args = parser.parse_args()
    if args.pairs < 1 or args.count < 1:
        parser.error('pairs and count must be positive')
    if args.case and set(args.case)-cases().keys():
        parser.error('unknown scene requested')
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    os.environ['LOCALAPPDATA'] = str(args.output / 'profile')
    watched = ['studio/render.py', 'studio/pupil_sampling.py', 'studio/optics.py', 'studio/_core.cp313-win_amd64.pyd',
               'native/gpu.cu', 'native/optics.h', 'native/intersections.h', 'studio/lens_gpu.dll',
               'studio/lens_scene.dll', 'studio/query.ptx']
    provenance = {'baseline': digest(args.baseline_dll), 'candidate': digest(args.candidate_dll),
                  'files_at_start': {name: digest(ROOT / name) for name in watched if (ROOT / name).is_file()},
                  'gpu_start': telemetry(), 'python': sys.version,
                  'timing': 'complete public resident batches and readback; warm importance pilot excluded',
                  'arguments': {key: str(value) if isinstance(value, Path) else value for key, value in vars(args).items()}}
    gpus = []
    try:
        for path in (args.baseline_dll, args.candidate_dll):
            gpus.append(make_gpu(path))
        if args.validate:
            provenance['validation'] = validate(gpus)
            print('state, CPU, partial-block, cancellation and allocation checks passed', flush=True)
        provenance['rows'] = benchmark(gpus, args, args.output)
    finally:
        for gpu in gpus:
            gpu.close()
        provenance['files_at_end'] = {name: digest(ROOT / name) for name in watched if (ROOT / name).is_file()}
        provenance['gpu_end'] = telemetry()
        (args.output / 'results.json').write_text(json.dumps(provenance, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
