"""Resumable, staged paired-fidelity curriculum; acceptance studies never train."""
import argparse
import json
import os
from pathlib import Path
import sys
import time
from concurrent.futures import ProcessPoolExecutor

os.environ['OPENBLAS_NUM_THREADS'] = '1'
os.environ['OMP_NUM_THREADS'] = '1'
os.environ['MKL_NUM_THREADS'] = '1'
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))
import numpy as np
from studio.jitter_descriptor import HEADS, descriptor
from studio.model import Project, Surface, Material
from train_jitter10 import split_family, measure

FLOORS = np.array([.002, 1., 1., .05, .05, .2, .01, .01, .5, .5, .5, .004, .2, 1.])
_bases = {}


def convergence_labels(tiers):
    mask = np.zeros(len(HEADS), bool)
    delta = None
    if '31' in tiers:
        fine = np.asarray(tiers['31'], float)
        if '21' in tiers:
            medium = np.asarray(tiers['21'], float)
            mask = np.isfinite(fine) & np.isfinite(medium) & (abs(fine - medium) <= .15 * np.maximum(abs(fine), FLOORS))
        if '11' in tiers:
            delta = (fine - np.asarray(tiers['11'], float)).tolist()
        mask[-1] = bool(np.isfinite(fine[-1]))
    return mask.tolist(), delta


def base_family(group):
    rng = np.random.default_rng(140719231 + group)
    kind = group % 3
    count = 1 + (group // 3) % 16
    if count == 16 and group % 4 < 2:
        count = 15  # Leave one interface slot for an explicit stop.
    radius = float(rng.uniform(3., 18.))
    focal = float(rng.uniform(45., 200.) + count * 5)
    p = Project(name=f'Independent curriculum family {group}', materials={'Air': Material('Air', coefficients=[1.])})
    p.analysis['backend'] = 'cpu'
    p.wavelengths = [.4861327, .5875618, .6562725]
    fractions = rng.uniform(.4, 1., count)
    if count > 2:
        fractions[count // 2] *= -.3
    fractions /= fractions.sum()
    for index in range(count):
        name = f'Generated glass {index}'
        nd = float(rng.uniform(1.47, 1.84))
        p.materials[name] = Material.from_abbe(name, nd, float(rng.uniform(22., 82.)))
        power = fractions[index] / focal / (nd - 1)
        bend = float(rng.uniform(.3, .7))
        shape = 'asphere' if kind == 1 and index % 3 == 0 else 'cylinder' if kind == 2 and index % 3 == 0 else 'sphere'
        angle = float(rng.uniform(-85., 85.)) if shape == 'cylinder' else 0.
        a = Surface(float(1 / (power * bend)), float(rng.uniform(1.5, 6.)), radius, name, shape, angle=angle, group=f'E{index}')
        b = Surface(float(-1 / (power * (1 - bend))), float(rng.uniform(.3, 10.)), radius, 'Air', shape, angle=angle, group=f'E{index}')
        if shape == 'asphere':
            for surface in (a, b):
                surface.conic = float(rng.uniform(-1.5, .5))
                surface.coefficients = [float(rng.uniform(-.0005, .0005) / radius ** (3 + 2 * k)) for k in range(12)]
        if group % 4 == 1 and index % 3 == 1:
            b.kind, b.radius = 'plane', 0.
        p.surfaces.extend([a, b])
    if group % 4 == 2 and count > 1:
        # Three real interfaces: glass A -> glass B replaces the air-separated pair.
        p.surfaces[1].material = p.surfaces[2].material
        p.surfaces[1].thickness = p.surfaces[2].thickness
        del p.surfaces[2]
        for surface in p.surfaces[:3]:
            surface.group = 'Cemented0'
    p.surfaces[-1].thickness = 0.
    if group % 4 != 3:
        stop_index = 0 if group % 4 < 2 else max(1, len(p.surfaces) // 2)
        gap = max(.4, radius * .2)
        stop = Surface(0., gap if stop_index == 0 else .4, radius * float(rng.uniform(.55, .95)), 'Air', 'stop')
        if stop_index and p.surfaces[stop_index - 1].material != 'Air':
            stop_index = 0  # A stop is never inserted into glass.
        p.surfaces.insert(stop_index, stop)
        p.stop_uid = stop.uid
    p.sensor_distance = focal
    if count > 1:
        p.configurations[1]['groups'] = {p.surfaces[-1].group: float(rng.uniform(-2., 2.))}
    from studio.optics import autofocus
    try:
        p = autofocus(p, 3000.)
    except ValueError:
        pass  # Physically invalid generated families are retained as failures.
    return p


def prescription(index):
    group = index % 192
    if group not in _bases:
        _bases[group] = base_family(group)
    p = _bases[group].clone()
    rng = np.random.default_rng(140943200 + index)
    scale = max(s.aperture for s in p.surfaces)
    for surface in p.surfaces:
        if surface.radius:
            surface.radius *= float(rng.uniform(.85, 1.15))
        surface.thickness *= float(rng.uniform(.9, 1.1))
        surface.aperture *= float(rng.uniform(.8, 1.))
    if index % 11 == 0:
        groups = {s.group for s in p.surfaces if s.group}
        for group_name in sorted(groups):
            shift = [float(rng.normal(0, .005 * scale)), float(rng.normal(0, .005 * scale)), 0.]
            tilt = [float(rng.normal(0, .08)), float(rng.normal(0, .08)), 0.]
            for surface in p.surfaces:
                if surface.group == group_name:
                    surface.decenter, surface.tilt = shift.copy(), tilt.copy()
    p.sensor_distance *= float(rng.uniform(.96, 1.04))
    distance = float('inf') if index % 13 == 0 else float(rng.uniform(700., 10000.))
    condition = {'field': rng.uniform(-12., 12., 2).tolist(), 'wavelength': float(rng.choice(p.wavelengths)),
                 'distance': distance, 'zoom': float(rng.uniform(0., 1.)), 'source_direction': [.1, .05], 'controls': {}}
    p.zoom = condition['zoom']
    if np.isfinite(distance):
        p.preview['distance'] = distance
    p.analysis['conjugate'] = 'infinity' if np.isinf(distance) else 'finite'
    return p, condition, group


def record(index):
    began = time.perf_counter()
    p, condition, group = prescription(index)
    origin = 'generated perturbation'
    if index % 32 == 0:
        from studio.jitter_contract import JitterRequest
        from studio.jitter_search import run
        try:
            settings = {'evaluations': 16, 'seconds': 15, 'guidance': False, 'local_models': False, 'local_learning': False,
                        'verification_interval': 0, 'conditions': {'fields': [[0., 0.]], 'wavelengths': [condition['wavelength']],
                        'distances': ['infinity' if np.isinf(condition['distance']) else condition['distance']], 'zooms': [p.zoom]},
                        'goals': [{'type': 'rms_spot', 'target': 0., 'tolerance': .05}],
                        'constraints': {'min_edge_thickness_mm': .2, 'max_surface_slope': 1.2, 'max_asphere_departure_mm': .1}}
            result = run(JitterRequest.create(p, settings))
            history = result.report.get('checkpoint', {}).get('records', [])
            if history:
                p = Project.from_dict(history[-1]['project'])
                origin = 'measured conventional search trajectory'
        except ValueError:
            pass
    tiers, reason, failure = {}, '', None
    from studio.design import manufacturing_check
    try:
        p.validate()
        manufacturing_check(p, {'min_edge_thickness_mm': .2, 'min_air_gap_mm': .05,
                                'max_surface_slope': 1.2, 'max_asphere_departure_mm': .1})
        for grid in (11, 21, 31):
            tiers[str(grid)] = measure(p, condition, grid).tolist()
    except ValueError as error:
        reason = str(error)
        failure = 'numerical' if any(v in reason.lower() for v in ('numerical', 'aim', 'singular', 'nonfinite', 'unresolved', 'nonconverged')) else 'infeasible'
    mask, delta = convergence_labels(tiers)
    values = tiers.get('31', [0.] * len(HEADS))
    if failure == 'infeasible':
        values[-1] = 0.
        mask[-1] = True
    elif failure:
        mask[-1] = False
    try:
        vector = descriptor(p, condition).tolist()
    except ValueError:
        vector = [0.] * (32 * 41 + 11)
        mask = [False] * len(HEADS)
        failure = 'numerical'
    return {'record': index, 'family': group, 'split': split_family(group), 'descriptor': vector, 'metrics': values,
            'mask': mask, 'delta_mask': [bool(v and delta is not None) for v in mask], 'converged': all(mask[:-1]),
            'reason': reason, 'failure_kind': failure, 'origin': origin, 'grids': [11, 21, 31], 'tiers': tiers,
            'metric_delta': delta, 'seconds': time.perf_counter() - began, 'condition': condition, 'prescription': p.to_dict()}


def resume_count(corpus):
    """Recover only an interrupted final write, preserving its original bytes."""
    done = 0
    if not corpus.exists():return done
    offset = 0
    with corpus.open('rb') as stream:
        for line in stream:
            try:row = json.loads(line)
            except json.JSONDecodeError as error:
                if line.endswith(b'\n') or stream.read(1):raise ValueError('A completed corpus record is corrupt') from error
                (corpus.parent / f'interrupted-tail-{time.time_ns()}.bin').write_bytes(line)
                with corpus.open('r+b') as repair:repair.truncate(offset)
                return done
            if row['record'] != done or row['split'] != split_family(row['family']):
                raise ValueError('Corpus record order or family split is corrupt')
            done += 1
            offset += len(line)
    if offset and not line.endswith(b'\n'):
        with corpus.open('ab') as stream:stream.write(b'\n')
    return done


def generate(output, count, workers):
    output = Path(output).resolve()
    assets = (ROOT / 'studio/assets').resolve()
    if output == assets or assets in output.parents:
        raise ValueError('Training must use a staging directory outside installed assets')
    output.mkdir(parents=True, exist_ok=True)
    os.environ['LOCALAPPDATA'] = str(output / 'profile/local')
    os.environ['LENSSTUDIO_SETTINGS_DIR'] = str(output / 'profile/settings')
    from performance14_common import sha
    sources = [Path(__file__), ROOT / 'scripts/train_jitter10.py', *sorted((ROOT / 'studio').rglob('*.py')),
               *sorted((ROOT / 'studio').glob('*.pyd')), ROOT / 'studio/lens_gpu.dll', ROOT / 'studio/lens_scene.dll', ROOT / 'studio/query.ptx']
    contract = {'schema': 1, 'generator': 'independent-paired-v4', 'sources': {str(p.relative_to(ROOT)): sha(p) for p in sources},
                'families': 192, 'split': '0-95 train; 96-143 calibration; 144-191 held out', 'grids': [11, 21, 31],
                'private_and_acceptance_training': False}
    manifest = output / 'generation.json'
    if manifest.exists() and json.loads(manifest.read_text()) != contract:
        raise ValueError('Resume requires the same generator and physical engine; start a new staging directory')
    manifest.write_text(json.dumps(contract, indent=2))
    corpus = output / 'paired.jsonl'
    done = resume_count(corpus)
    if done > count:raise ValueError('A completed corpus cannot be silently truncated')
    if done == count:return corpus
    begin = time.monotonic()
    from studio.storage import atomic_json
    run_path = output / f'generation-run-{time.time_ns()}.json'
    execution = {'workers': workers, 'numerical_threads_per_worker': 1,
                 'thread_environment': {k: os.environ[k] for k in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS')},
                 'start_record': done, 'requested_records': count, 'completed_records': done,
                 'generation_manifest_sha256': sha(manifest), 'started_unix': time.time(), 'status': 'running'}
    atomic_json(run_path, execution, indent=2)
    try:
        with ProcessPoolExecutor(max_workers=workers) as pool, corpus.open('a', encoding='utf8') as stream:
            for ordinal, row in enumerate(pool.map(record, range(done, count), chunksize=4), done + 1):
                stream.write(json.dumps(row, separators=(',', ':'), allow_nan=True) + '\n')
                execution['completed_records'] = ordinal
                if ordinal % 100 == 0 or ordinal == count:
                    stream.flush()
                    print(f'Paired {ordinal}/{count}: {(ordinal-done)/max(.001,time.monotonic()-begin):.1f} records/s', flush=True)
    finally:
        execution.update(status='complete' if execution['completed_records'] == count else 'interrupted',
                         elapsed_seconds=time.monotonic()-begin, finished_unix=time.time(), corpus_sha256=sha(corpus))
        atomic_json(run_path, execution, indent=2)
    return corpus


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--records', type=int, default=5000)
    parser.add_argument('--workers', type=int, default=4)
    parser.add_argument('--generate-only', action='store_true')
    parser.add_argument('--train-only', action='store_true', help='Train a completed corpus, retaining its original engine provenance.')
    args = parser.parse_args()
    args.output = args.output.resolve()
    assets = (ROOT/'studio/assets').resolve()
    if args.output == assets or assets in args.output.parents:parser.error('Training must use a versioned staging directory')
    if args.records < 1 or not 1 <= args.workers <= 4:
        parser.error('Positive record count and one to four CPU workers required')
    if args.generate_only and args.train_only:parser.error('Choose generation or training, not both')
    corpus = args.output / 'paired.jsonl' if args.train_only else generate(args.output, args.records, args.workers)
    if args.train_only and (not (args.output/'generation.json').is_file() or not corpus.is_file() or sum(1 for _ in corpus.open())!=args.records):
        parser.error('Training requires a complete source-bound corpus with the requested record count')
    if not args.generate_only:
        if any((args.output/folder/'metadata.json').exists() for folder in ('models','fidelity')):
            parser.error('Models already exist; retain them and train into a fresh campaign directory')
        from train_jitter10_models import train
        train(corpus, args.output / 'models', 25, export_candidates=True)
        train(corpus, args.output / 'fidelity', 25, delta=True)


if __name__ == '__main__':
    main()
