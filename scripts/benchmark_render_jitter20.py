"""Interleaved source-baseline comparisons at unchanged rendering/search budgets.

Copy the pre-change render.py, jitter_search.py and surrogate.py into a baseline
directory before editing. Results include source/binary hashes, rendered pixels,
CPU-verified merit and actual candidate movement; faster no-op runs cannot pass
as optimizer improvements. No pretrained family is admitted by this benchmark.
"""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def load_baseline(directory, name):
    path = directory / (name + '.py')
    spec = importlib.util.spec_from_file_location('studio._baseline20_' + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # The baseline uses the same native DLLs as the current source, allowing a
    # Python-only A/B without copying a runtime or changing the working source.
    module.__file__ = str(ROOT / 'studio' / path.name)
    return module


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def timed(call):
    start = time.perf_counter()
    value = call()
    return value, (time.perf_counter() - start)*1000


def rendering(before, output, pairs):
    from studio.model import example
    from studio.render import GPU, save_image

    rows = []
    for lens, physical in [('Studio singlet', False), ('Zoom study', False),
                           ('Double Gauss study', False), ('Double Gauss study', True)]:
        p = example(lens)
        p.physics['polarization'] = physical
        devices = [before.GPU(), GPU()]
        times = [[], []]
        exact = True
        max_error = 0.
        diagnostics_equal = True
        try:
            for gpu in devices:
                gpu.render_samples(p, 640, 427, 24, 6)
            for index in range(pairs):
                results = {}
                for side in ([0, 1] if index % 2 == 0 else [1, 0]):
                    results[side], elapsed = timed(lambda: devices[side].render_samples(p, 640, 427, 36+index*6, 6))
                    times[side].append(elapsed)
                a, b = results[0][0], results[1][0]
                exact &= np.array_equal(a, b)
                max_error = max(max_error, float(np.max(abs(a-b))))
                for key in ('rays', 'valid', 'numerical', 'clipped', 'barrel_clipped'):
                    diagnostics_equal &= results[0][1][key] == results[1][1][key]
                if index == 0:
                    save_image(output / (lens.replace(' ', '-') + ('-weighted' if physical else '') + '.png'), b)
        finally:
            for gpu in devices:
                gpu.close()
        medians = [float(np.median(values)) for values in times]
        rows.append({'lens': lens, 'polarization': physical, 'dimensions': [640, 427], 'samples': 6,
                     'pairs': pairs, 'before_median_ms': medians[0], 'after_median_ms': medians[1],
                     'speedup': medians[0]/medians[1], 'bit_exact': bool(exact),
                     'max_absolute_pixel_error': max_error, 'diagnostics_equal': diagnostics_equal,
                     'before_ms': times[0], 'after_ms': times[1]})
        print('render', lens, physical, json.dumps(rows[-1]), flush=True)
    return rows


def surrogate(before):
    from studio.surrogate import Surrogate

    rng = np.random.default_rng(42)
    points = rng.uniform(size=(96, 23))
    queries = rng.uniform(size=(32, 23))
    models = [before.Surrogate(), Surrogate()]
    for model in models:
        for point in points:
            model.add(point, float(np.sum(point**2)))
        if not model.fit():
            raise RuntimeError('The benchmark GP failed its holdout check')
    predictions = [model.predict(queries) for model in models]
    times = [[], []]
    for index in range(8):
        for side in ([0, 1] if index % 2 == 0 else [1, 0]):
            _, elapsed = timed(lambda: [models[side].predict(queries) for _ in range(200)])
            times[side].append(elapsed/200)
    medians = [float(np.median(values)) for values in times]
    row = {'training_points': 96, 'dimensions': 23, 'proposals': 32,
           'before_median_ms': medians[0], 'after_median_ms': medians[1],
           'speedup': medians[0]/medians[1],
           'mean_max_absolute_error': float(np.max(abs(predictions[0][0]-predictions[1][0]))),
           'uncertainty_max_absolute_error': float(np.max(abs(predictions[0][1]-predictions[1][1])))}
    print('gp', json.dumps(row), flush=True)
    return row


def search(before, before_gp, seeds):
    from studio.fingerprints import optical_fingerprint
    from studio.jitter_contract import JitterRequest
    from studio.jitter_search import run
    from studio.model import Material, example
    from studio.optics import focal_lengths
    from studio.jitter_metrics import Evaluator
    import studio.surrogate as current_gp

    # Time warm search separately from process/device startup. Initial native
    # loading otherwise also distorts the first run's validation reservation.
    warm = JitterRequest.create(example('Double Gauss study'), {
        'conditions': {'fields': [[0, 0]], 'wavelengths': [.5875618]},
        'goals': [{'type': 'rms_spot'}], 'local_learning': False})
    Evaluator(warm.settings)(warm.project(), warm.settings['sample_grid'])
    rows = []
    for mode in ('quick', 'balanced', 'material'):
        for index, seed in enumerate(seeds):
            p = example('Studio singlet' if mode == 'material' else 'Double Gauss study')
            settings = {'seed': seed, 'guidance': mode != 'quick', 'local_models': mode != 'quick',
                        'local_learning': False, 'seconds': 15. if mode == 'quick' else 60.,
                        'evaluations': 64 if mode == 'quick' else 128, 'preset': 'Quick' if mode == 'quick' else 'Balanced',
                        'conditions': {'fields': [[0, 0], [5, 0], [10, 0]], 'wavelengths': p.wavelengths},
                        'goals': [{'type': 'spot_circle', 'tolerance': .1}, {'type': 'coma_proxy', 'weight': .2},
                                  {'type': 'distortion', 'weight': .2},
                                  {'type': 'focal_length', 'target': focal_lengths(p)[0], 'tolerance': 5., 'weight': .2}]}
            if mode == 'material':
                p.analysis['backend'] = 'cpu'
                p.materials['Dense'] = Material('Dense', coefficients=[1.65])
                desired = p.clone()
                desired.surfaces[0].material = 'Dense'
                settings.update(evaluations=32, sample_grid=7, validation_grid=11, verification_interval=0,
                                conditions={'fields': [[0, 0]], 'wavelengths': [.5875618]},
                                variables=[{'reference': {'surface_uid': p.surfaces[0].uid, 'property': 'material'},
                                            'choices': ['Glass', 'Dense']}],
                                goals=[{'type': 'focal_length', 'target': focal_lengths(desired)[0], 'tolerance': 1.}])
            request = JitterRequest.create(p, settings)
            results = {}
            for side in ([0, 1] if index % 2 == 0 else [1, 0]):
                print('search start', mode, seed, 'before' if side == 0 else 'after', flush=True)
                current_class = current_gp.Surrogate
                try:
                    if side == 0:
                        current_gp.Surrogate = before_gp.Surrogate
                    result, elapsed = timed(lambda: (before.run if side == 0 else run)(request))
                finally:
                    current_gp.Surrogate = current_class
                report = result.report
                results['before' if side == 0 else 'after'] = {
                    'seconds': elapsed/1000, 'evaluations': report['evaluations'],
                    'physical_evaluations': report['physical_evaluations_this_run'],
                    'apply_allowed': report['apply_allowed'], 'initial_verified_merit': report['initial_verified_merit'],
                    'verified_merit': report['verified_merit'], 'candidate': optical_fingerprint(result.candidate()),
                    'candidate_changed': optical_fingerprint(result.candidate()) != optical_fingerprint(p),
                    'unique_search_designs': len({optical_fingerprint(p.from_dict(r['project'])) for r in report['checkpoint']['records']}),
                    'pretrained_ranked': report['pretrained_ranked_proposals'], 'local_ranked': report['local_ranked_proposals'],
                    'improvement_verified': report['final_validation'].get('improvement_verified', False)}
            row = {'mode': mode, 'seed': seed, **results}
            rows.append(row)
            print('jitter', json.dumps(row), flush=True)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline-dir', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seeds', nargs='+', type=int, default=[0, 7, 42])
    parser.add_argument('--pairs', type=int, default=12)
    parser.add_argument('--part', choices=('render', 'gp', 'jitter'), action='append')
    args = parser.parse_args()
    if args.pairs < 1:
        parser.error('--pairs must be positive')
    args.output.mkdir(parents=True, exist_ok=True)
    os.environ['LOCALAPPDATA'] = str(args.output.resolve() / 'profile' / 'local')
    os.environ['LENSSTUDIO_SETTINGS_DIR'] = str(args.output.resolve() / 'profile' / 'settings')
    names = {'render': 'render', 'gp': 'surrogate', 'jitter': 'jitter_search'}
    parts = args.part or list(names)
    result = {'sources': {name: {'before': digest(args.baseline_dir / (name+'.py')),
                                 'after': digest(ROOT / 'studio' / (name+'.py'))} for name in names.values()},
              'native': {path.name: digest(path) for path in (ROOT / 'studio').glob('*.dll')}}
    try:
        result['gpu'] = subprocess.check_output(['nvidia-smi', '--query-gpu=name,driver_version,utilization.gpu,memory.used',
                                                 '--format=csv,noheader'], text=True).strip()
    except (OSError, subprocess.CalledProcessError):
        result['gpu'] = 'Telemetry unavailable'
    for part in parts:
        module = load_baseline(args.baseline_dir, names[part])
        result[part] = rendering(module, args.output, args.pairs) if part == 'render' else surrogate(module) if part == 'gp' else search(module, load_baseline(args.baseline_dir, 'surrogate'), args.seeds)
        (args.output / 'results.json').write_text(json.dumps(result, indent=2), encoding='utf-8')
    if 'render' in result and not all(row['bit_exact'] and row['diagnostics_equal'] for row in result['render']):
        raise SystemExit('Reference rendering changed pixels or diagnostics')


if __name__ == '__main__':
    main()
