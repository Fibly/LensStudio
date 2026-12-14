"""Screen sampling patterns on real FP64 lens integrals without changing the renderer.

This compares ray-count efficiency at 15 sensor locations, not whole-image or
native sampler speed. Reference means use two independent jittered 256x256 grids.
SciPy's Sobol candidate uses LMS+shift scrambling, not nested Owen scrambling.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys
import time

import numpy as np
from scipy.stats import qmc

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def patterns(name, count, pixels, seed):
    from studio.pupil_sampling import random_coordinates
    if name == 'sobol_lms_shift':
        points = [qmc.Sobol(2, scramble=True, bits=32, rng=seed*1000+pixel).random_base2(int(np.ceil(np.log2(count))))[:count]
                  for pixel in range(pixels)]
        return (np.stack(points, axis=1)*2**32+.5)/2**32
    step = 3 if name == 'current_r2_three_bands' else 1
    return np.stack([np.column_stack(random_coordinates(pixels, sample*step+1, offset=seed*pixels))
                     for sample in range(count)])


def reference_points(pixels, seed):
    rng = np.random.default_rng(seed)
    y, x = np.divmod(np.arange(65536), 256)
    return (np.stack([x, y], axis=1)[:, None, :] + rng.random((65536, pixels, 2)))/256


def evaluate(gpu, p, surfaces, origins, importance, points):
    from studio.pupil_sampling import domain
    from studio.render import scene_radiance
    values = []
    for start in range(0, len(points), 1024):
        block = points[start:start+1024]
        sensor = np.tile(origins, (len(block), 1))
        uv = block.reshape(-1, 2)
        directions, pdf = domain(surfaces).sample(sensor, uv[:, 0], uv[:, 1], importance)
        rays = gpu.trace_irradiance(p, surfaces, sensor, directions, float('nan'), .5875618, reverse=True)
        if np.any(~np.isin(rays[:, 9], [0, 1, 2])):
            raise RuntimeError('Sampling probe encountered a numerical ray failure')
        color, valid = scene_radiance(p, rays)
        factor = np.maximum(0., -directions[:, 2])/pdf*(surfaces[-1, 11]/surfaces[0, 10])**2
        values.append(np.where(valid[:, None], color*rays[:, 7, None]*factor[:, None], 0.).reshape(len(block), len(origins), 3))
    return np.concatenate(values)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    from studio.model import example
    from studio.optics import packed
    from studio.pupil_sampling import prepare_importance, importance_for, refine_importance
    from studio.render import GPU
    import scipy

    budgets = [8, 32, 128, 342]
    methods = ['current_r2_three_bands', 'r2_per_band', 'sobol_lms_shift']
    result = {'scipy': scipy.__version__, 'sample_budgets_per_band': budgets, 'trials': 8,
              'scope': '15 sensor points, one wavelength; equal rays, not equal wall time or image acceptance',
              'native': {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                         for p in (ROOT/'studio').iterdir() if p.suffix in ('.dll', '.pyd')}, 'cases': []}
    gpu = GPU()
    try:
        for lens, scene in [('Studio singlet', 'Focus chart'), ('Double Gauss study', 'Focus chart'),
                            ('Double Gauss study', 'Bokeh lights')]:
            p = example(lens)
            p.preview['scene'] = scene
            surfaces = packed(p, .5875618)
            prepare_importance(p, surfaces, .5875618, gpu=gpu)
            refine_importance(p, surfaces, .5875618, gpu=gpu)
            importance, _ = importance_for(p, surfaces)
            x, y = np.meshgrid(np.linspace(-.4, .4, 5)*p.sensor_width, np.linspace(-.35, .35, 3)*p.sensor_height)
            origins = np.column_stack([x.ravel(), y.ravel(), np.full(x.size, p.image_plane())])
            start = time.perf_counter()
            references = [evaluate(gpu, p, surfaces, origins, importance, reference_points(len(origins), seed)).mean(0)
                          for seed in (982451653, 961748941)]
            reference = np.mean(references, axis=0)
            norm = max(float(np.sqrt(np.mean(reference**2))), 1e-30)
            row = {'lens': lens, 'scene': scene, 'reference_samples_per_point': 131072,
                   'reference_replica_relative_rmse': float(np.sqrt(np.mean((references[0]-references[1])**2))/norm),
                   'relative_rmse': {}, 'mean_relative_rmse': {}}
            for method in methods:
                errors = []
                for seed in range(1, 9):
                    values = evaluate(gpu, p, surfaces, origins, importance, patterns(method, max(budgets), len(origins), seed))
                    errors.append([float(np.sqrt(np.mean((values[:budget].mean(0)-reference)**2))/norm) for budget in budgets])
                row['relative_rmse'][method] = errors
                row['mean_relative_rmse'][method] = np.mean(errors, axis=0).tolist()
            row['elapsed_seconds'] = time.perf_counter()-start
            result['cases'].append(row)
            args.output.write_text(json.dumps(result, indent=2), encoding='utf-8')
            print(json.dumps({k: v for k, v in row.items() if k != 'relative_rmse'}), flush=True)
    finally:
        gpu.close()


if __name__ == '__main__':
    main()
