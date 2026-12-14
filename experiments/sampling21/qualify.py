"""Whole-frame spectral sampler comparison with independent dense references.

All images cover the full sensor. Defaults are 96x64; --width 640 --height 427
measures quality and timing at normal preview size. No metric uses sparse pixels.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

METHODS = {'r2': ('r2', 32), 'per_band': ('r2_per_band', 32), 'sobol': ('sobol', 0),
           'guard32': ('sobol_guarded', 32), 'guard128': ('sobol_guarded', 128)}
BUDGETS = [3, 24, 96, 384, 768, 1026]


def cases():
    from studio.model import example
    from studio.optics import autofocus
    from studio.chart import fitted_width
    result = []
    for name, lens, scene in [('singlet_chart', 'Studio singlet', 'Focus chart'),
                              ('gauss_chart', 'Double Gauss study', 'Focus chart'),
                              ('anamorphic_chart', 'Anamorphic study', 'Focus chart'),
                              ('gauss_defocus', 'Double Gauss study', 'Depth study'),
                              ('gauss_bokeh', 'Double Gauss study', 'Bokeh lights'),
                              ('gauss_clipped', 'Double Gauss study', 'Focus chart'),
                              ('gauss_weighted', 'Double Gauss study', 'Focus chart'),
                              ('mesh', 'Zoom study', 'Focus chart')]:
        p = example(lens)
        p.preview.update(scene=scene, mode='Physical reference', distance=2000.)
        p = autofocus(p, 2000.)
        p.preview['chart_width_mm'] = fitted_width(p)
        if name == 'gauss_defocus': p.sensor_distance += 3.
        if name == 'gauss_bokeh':
            p.sensor_distance += 2.
            p.preview['bokeh_scene'] = {'radius_mm': 8., 'spacing_mm': 80.}
        if name == 'gauss_clipped':
            p.surfaces[0].decenter = [3., 0., 0.]
        if name == 'gauss_weighted': p.physics['polarization'] = True
        result.append((name, p))
    return result


def calibrate(gpu, p):
    from studio.optics import packed
    from studio.pupil_sampling import prepare_importance, refine_importance
    # Every sequence uses exactly the same completed pilot/proposal algorithm.
    for wavelength in p.wavelengths:
        s = packed(p, wavelength)
        prepare_importance(p, s, wavelength, gpu=gpu)
        refine_importance(p, s, wavelength, gpu=gpu)


def frames(gpu, p, width, height, budgets, mesh=None):
    accumulator = np.zeros((height, width, 3), dtype=float)
    completed = 0; elapsed = 0.; snapshots = {}
    for target in budgets:
        while completed < target:
            count = min(192, target-completed)
            start = time.perf_counter()
            if mesh is None:
                image, report = gpu.render_samples(p, width, height, completed, count)
            else:
                parts = [gpu.render_scene(p, mesh, width, height, index, diagnostics=True)
                         for index in range(completed, completed+count)]
                image = np.mean([item[0] for item in parts], axis=0)
                report = {'numerical': sum(item[1]['numerical'] for item in parts)}
            if report.get('numerical', 0): raise RuntimeError('Numerical transport failure')
            accumulator += image.astype(float)*count
            completed += count
            elapsed += time.perf_counter()-start
        snapshots[target] = (accumulator/target, elapsed)
    return snapshots


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--width', type=int, default=96)
    parser.add_argument('--height', type=int, default=64)
    parser.add_argument('--reference-per-band', type=int, default=4096)
    parser.add_argument('--trials', type=int, default=3)
    parser.add_argument('--case', action='append')
    parser.add_argument('--method', choices=list(METHODS), action='append')
    args = parser.parse_args()
    if not 1 <= args.trials <= 3:
        parser.error('--trials must be between 1 and 3')
    if min(args.width, args.height, args.reference_per_band) <= 0:
        parser.error('dimensions and reference samples must be positive')
    available = {name for name, _ in cases()}
    if args.case and set(args.case) - available:
        parser.error('unknown case: ' + ', '.join(sorted(set(args.case) - available)))
    args.output.mkdir(parents=True, exist_ok=True)
    os.environ['LOCALAPPDATA'] = str(args.output.resolve()/'profile'/'local')
    os.environ['LENSSTUDIO_SETTINGS_DIR'] = str(args.output.resolve()/'profile'/'settings')
    from studio.render import GPU, save_image
    from studio.scene import MeshScene
    gpu = GPU()
    if not getattr(gpu, 'sampling_supported', False):
        gpu.close()
        raise RuntimeError('Candidate native sampling support is required for this experiment')
    mesh = None
    selected = [(name, p) for name, p in cases() if not args.case or name in args.case]
    sources = ['native/image_sampling.h', 'native/gpu.cu', 'native/scene.cu', 'native/query.cu',
               'native/scene_params.h', 'studio/reference_sampling.py', 'studio/pupil_sampling.py', 'studio/render.py']
    result = {'quality_resolution': [args.width, args.height], 'trials': args.trials, 'budgets': BUDGETS,
              'reference_samples_per_band_per_replica': args.reference_per_band,
              'seeds': [0, 0x9e3779b9, 0x85ebca6b][:args.trials],
              'sha256': {name: hashlib.sha256((ROOT/name).read_bytes()).hexdigest() for name in sources},
              'native': {name: hashlib.sha256((ROOT/'studio'/name).read_bytes()).hexdigest()
                         for name in ('lens_gpu.dll', 'lens_scene.dll', 'query.ptx')}, 'cases': []}
    try:
        for case_name, base in selected:
            print('case', case_name, 'dense references', flush=True)
            if case_name == 'mesh':
                vertices = np.array([[[-400,-300,0],[400,-300,0],[400,300,0]],
                                     [[-400,-300,0],[400,300,0],[-400,300,0]]], float)
                mesh = MeshScene(vertices, np.array([[.8,.3,.1],[.1,.4,.9]]), np.zeros((2,3,2)), [None,None])
                if not mesh.handle: raise RuntimeError('OptiX scene unavailable: '+str(mesh.backend_reason))
            references = []
            for seed in (131071, 524287):
                p = base.clone(); p.preview.update(sample_sequence='sobol', sample_seed=seed, sample_prefix=0)
                calibrate(gpu, p)
                n = args.reference_per_band*len(p.wavelengths)
                references.append(frames(gpu, p, args.width, args.height, [n], mesh)[n][0])
            reference = np.mean(references, axis=0)
            scale = max(float(np.mean(reference**2)), 1e-30)
            reference_noise = float(np.mean((references[0]-references[1])**2)/4)
            row = {'case': case_name, 'source': base.to_dict(),
                   'reference_relative_rmse': float(np.sqrt(reference_noise/scale)), 'methods': {}}
            np.save(args.output/(case_name+'-reference.npy'), reference.astype(np.float32))
            save_image(args.output/(case_name+'-reference.png'), reference)
            early = {}
            for trial in range(args.trials):
                order = args.method or list(METHODS)
                order = list(order)
                if trial % 2: order.reverse()
                for method in order:
                    pattern, prefix = METHODS[method]
                    seed = [0, 0x9e3779b9, 0x85ebca6b][trial]
                    p = base.clone(); p.preview.update(sample_sequence=pattern, sample_prefix=prefix, sample_seed=seed)
                    calibrate(gpu, p)
                    sampled = frames(gpu, p, args.width, args.height, BUDGETS, mesh)
                    values = []
                    for count, (image, elapsed) in sampled.items():
                        mse = float(np.mean((image-reference)**2))
                        energy = abs(image.sum((0,1))-reference.sum((0,1)))/np.maximum(reference.sum((0,1)), 1e-30)
                        values.append({'samples': count, 'seconds': elapsed, 'relative_rmse': float(np.sqrt(mse/scale)),
                                       'relative_mse_corrected': (mse-reference_noise)/scale,
                                       'max_channel_energy_error': float(np.max(energy))})
                        if method in ('r2', 'guard32', 'guard128') and count <= 96:
                            key = (trial, count)
                            if key in early and not np.array_equal(early[key], image):
                                raise RuntimeError('Protected low-sample preview pixels changed')
                            early[key] = image.copy()
                    row['methods'].setdefault(method, []).append(values)
                    if trial == 0:
                        image = sampled[BUDGETS[-1]][0]
                        save_image(args.output/(case_name+'-'+method+'.png'), image)
                    print(case_name, trial, method, 'rmse', round(values[-1]['relative_rmse'], 5),
                          'seconds', round(values[-1]['seconds'], 3), flush=True)
            result['cases'].append(row)
            (args.output/'results.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
            if mesh is not None: mesh.close(); mesh = None
    finally:
        if mesh is not None: mesh.close()
        gpu.close()


if __name__ == '__main__': main()
