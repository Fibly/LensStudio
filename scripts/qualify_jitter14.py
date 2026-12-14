"""Read-only model qualification against calibration-selected non-ML baselines."""
import argparse
import copy
import json
import math
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))
import numpy as np
from studio.jitter_contract import JitterRequest
from studio.jitter_descriptor import family_name
from studio.jitter_model import Guidance
from studio.jitter_search import run
from studio.model import Project, example
from studio.optics import focal_lengths
from performance14_common import identity, sha, telemetry

METHODS = [('conventional', False, False), ('local', False, True), ('pretrained', True, False), ('hybrid', True, True)]
KINDS = ('ordinary', 'aspheric', 'anamorphic')


def independent_trials(rows,kind):
    selected=[row for row in rows if row['kind']==kind]
    families=[row.get('family') for row in selected]
    seed_sets=[{trial.get('seed') for trial in row['runs']} for row in selected]
    independent=len(set(families)-{None})
    complete=bool(independent>=3 and independent==len(families) and
                  all(len(seeds)>=3 and len(seeds)==len(row['runs']) and
                      all(isinstance(seed,int) and not isinstance(seed,bool) for seed in seeds)
                      for row,seeds in zip(selected,seed_sets)) and
                  all(seeds==seed_sets[0] for seeds in seed_sets) and
                  not any(row.get('family') in families for row in rows if row['kind']!=kind))
    return {'independent_families':independent,'trial_design_complete':complete}


def validate_calibration(calibration,models,corpus_hash,engine_identity,allowed_families=None):
    if calibration.get('split')!='calibration':raise ValueError('Held-out admission requires calibration evidence')
    if calibration.get('models')!=models:raise ValueError('The calibration describes a different model bundle')
    if calibration.get('corpus_sha256')!=corpus_hash:raise ValueError('The calibration describes a different corpus')
    if calibration.get('identity',{}).get('source_identity')!=engine_identity:raise ValueError('The calibration describes a different engine or qualification source')
    references=calibration.get('reference_by_family',{})
    if set(references)!=set(KINDS) or any(value not in ('conventional','local') for value in references.values()):
        raise ValueError('Calibration reference methods must be conventional or local for every family')
    if any(calibration.get('family_qualification',{}).get(kind,{}).get('trials',0)<9 for kind in KINDS):
        raise ValueError('Complete calibration trials are required before held-out admission')
    rows=calibration.get('families',[])
    if any(not independent_trials(rows,kind)['trial_design_complete'] for kind in KINDS):
        raise ValueError('Calibration requires three independent families per kind and three distinct paired seeds per family')
    if allowed_families is not None and any(row['family'] not in allowed_families for row in rows):
        raise ValueError('Calibration includes families outside the model calibration split')


def verified_points(report):
    points = [(h['elapsed_seconds'], h['verified_merit']) for h in report.get('verified_progress', [])
              if h.get('sampling_converged') and h.get('verified_merit') is not None and h.get('matched_merit') is not None]
    if report.get('apply_allowed') and report.get('verified_merit') is not None:
        points.append((report['elapsed_seconds'], report['verified_merit']))
    return points


def compare(baseline, guided):
    target = baseline.get('verified_merit')
    def reached(report):
        hits = [t for t, merit in verified_points(report) if target is not None and merit <= target + 1e-12]
        return min(hits) if hits else None
    a, b = reached(baseline), reached(guided)
    horizon = min(baseline['elapsed_seconds'], guided['elapsed_seconds'])
    def merit_at(report):
        values = [merit for elapsed, merit in verified_points(report) if elapsed <= horizon + 1e-9]
        return min(values) if values else None
    base, candidate = merit_at(baseline), merit_at(guided)
    return {'verified_speedup': a / b if a is not None and b is not None and b > 0 else 0.,
            'matched_time_seconds': horizon,
            'verified_merit_improvement': 1 - candidate / base if base is not None and base > 0 and candidate is not None else 0.,
            'reference_reached_seconds': a, 'guided_reached_seconds': b,
            'reference_matched_merit': base, 'guided_matched_merit': candidate}


def summarize(rows, references=None, *, admission=True):
    references = dict(references or {})
    if not references:
        for kind in KINDS:
            trials = [trial for row in rows if row['kind'] == kind for trial in row['runs']]
            def score(method):
                values = [t[method].get('verified_merit') for t in trials]
                return float(np.median([math.inf if v is None else v for v in values])) if values else math.inf
            references[kind] = min(('conventional', 'local'), key=score)
    qualification = {}
    all_comparisons = []
    for kind in KINDS:
        trials = [trial for row in rows if row['kind'] == kind for trial in row['runs']]
        design=independent_trials(rows,kind)
        comparisons = [compare(t[references[kind]], t['hybrid']) for t in trials]
        all_comparisons.extend(comparisons)
        speed = float(np.median([c['verified_speedup'] for c in comparisons])) if comparisons else 0.
        merit = float(np.median([c['verified_merit_improvement'] for c in comparisons])) if comparisons else 0.
        feasible = sum(bool(t[references[kind]].get('apply_allowed')) for t in trials)
        guided_feasible = sum(bool(t['hybrid'].get('apply_allowed')) for t in trials)
        active = sum(t['hybrid'].get('pretrained_ranked_proposals', 0) > 0 for t in trials)
        overhead = sum(bool((t['hybrid'].get('guidance_budget') or {}).get('target_passed',False)) for t in trials)
        qualification[kind] = {'trials': len(trials), **design, 'reference': references[kind], 'median_verified_speedup': speed,
                               'median_verified_merit_improvement': merit, 'reference_feasible': feasible,
                               'hybrid_feasible': guided_feasible, 'pretrained_active_trials': active,
                               'guidance_overhead_passed_trials':overhead,
                               'passed': bool(admission and design['trial_design_complete'] and active == len(trials) and overhead == len(trials) and speed >= 2 and merit >= .15 and guided_feasible >= feasible),
                               'comparisons': comparisons}
    pilot_speed = float(np.median([c['verified_speedup'] for c in all_comparisons])) if all_comparisons else 0.
    pilot_merit = float(np.median([c['verified_merit_improvement'] for c in all_comparisons])) if all_comparisons else 0.
    complete = all(q['trial_design_complete'] for q in qualification.values())
    expansion = complete and pilot_speed >= 1.1 and pilot_merit >= .05 and all(
        q['hybrid_feasible'] >= q['reference_feasible'] and q['pretrained_active_trials'] > 0 and q['guidance_overhead_passed_trials']==q['trials'] for q in qualification.values())
    return {'reference_by_family': references, 'family_qualification': qualification,
            'admitted_families': [kind for kind, q in qualification.items() if q['passed']],
            'pilot_median_verified_speedup': pilot_speed, 'pilot_median_matched_merit_improvement': pilot_merit,
            'expansion_allowed': bool(expansion)}


def qualify(corpus, model_path, output, *, split='calibration', families=9, seeds=3, calibration=None):
    if split not in ('calibration','test'):raise ValueError('Unknown qualification split')
    if not isinstance(families,int) or families<3 or families%3 or not isinstance(seeds,int) or seeds<1:
        raise ValueError('Use a positive multiple of three families and a positive seed count')
    if split=='test' and (families<9 or seeds<3):
        raise ValueError('Held-out admission requires nine independent families and three seeds')
    output = Path(output).resolve()
    model_path = Path(model_path).resolve()
    assets = (ROOT / 'studio/assets').resolve()
    if output == model_path or model_path in output.parents or output == assets or assets in output.parents:
        raise ValueError('Qualification output must be separate from all model bundles and installed assets')
    if split == 'test' and calibration is None:
        raise ValueError('Held-out qualification requires the frozen calibration reference selection')
    from scripts.model_staging import output_directory
    output=output_directory(output)
    output.mkdir(parents=True, exist_ok=True)
    os.environ['LOCALAPPDATA'] = str(output / 'profile/local')
    os.environ['LENSSTUDIO_SETTINGS_DIR'] = str(output / 'profile/settings')
    model = Guidance(model_path)
    model_hashes = {str(p.relative_to(model_path)): sha(p) for p in model_path.rglob('*') if p.is_file()}
    corpus_hash=sha(corpus)
    if model.metadata.get('corpus_sha256')!=corpus_hash:raise ValueError('The selected model was trained on a different corpus')
    runtime_identity=identity()
    groups=[set(model.metadata.get(key,[])) for key in ('training_families','calibration_families','held_out_families')]
    if any(not group for group in groups) or any(groups[i]&groups[j] for i,j in ((0,1),(0,2),(1,2))):
        raise ValueError('Model training, calibration and held-out families must be nonempty and disjoint')
    if split=='test':
        calibration=copy.deepcopy(calibration)
        validate_calibration(calibration,model_hashes,corpus_hash,runtime_identity['source_identity'],groups[1])
    allowed = set(model.metadata['calibration_families' if split == 'calibration' else 'held_out_families'])
    selected, counts = {}, dict.fromkeys(KINDS, 0)
    for line in Path(corpus).open():
        row = json.loads(line)
        if row['family'] not in allowed or row['family'] in selected or not all(row['mask'][i] for i in (0, 1, 3)):
            continue
        p = Project.from_dict(row['prescription'])
        kind = family_name(p)
        if counts[kind] >= max(1, families // 3):
            continue
        selected[row['family']] = row
        counts[kind] += 1
        if sum(counts.values()) >= families:
            break
    if any(counts[kind] < max(1, families // 3) for kind in KINDS):
        raise ValueError('The corpus lacks enough independently measured families for this protocol')
    rows = []
    with telemetry(output):
        for group, entry in selected.items():
            p = Project.from_dict(entry['prescription'])
            p.analysis['backend'] = 'cpu'
            p.wavelengths = [.5875618]
            distance = entry['condition']['distance']
            p.preview['distance'] = distance if np.isfinite(distance) else 3000.
            settings = {'preset': 'Quick', 'evaluations': 64, 'seconds': 15, 'sample_grid': 11, 'validation_grid': 31,
                        'local_learning': False, 'verification_interval': 12, 'experimental_guidance': True,
                        'constraints': {'min_edge_thickness_mm': .2, 'max_surface_slope': 1.2, 'max_asphere_departure_mm': .1},
                        'conditions': {'fields': [[0., 0.], [2., 1.]], 'wavelengths': p.wavelengths,
                                       'distances': ['infinity' if np.isinf(distance) else distance], 'zooms': [p.zoom]},
                        'goals': [{'type': 'rms_spot', 'target': 0., 'relation': 'max', 'tolerance': .02},
                                  {'type': 'focal_length', 'target': focal_lengths(p)[0], 'weight': .2, 'tolerance': 2.},
                                  {'type': 'transmission', 'target': .6, 'relation': 'min', 'weight': .1, 'tolerance': .1}]}
            row = {'family': group, 'kind': family_name(p), 'surfaces': len(p.surfaces), 'runs': []}
            for seed in range(42, 42 + seeds):
                trial = {'seed': seed}
                for name, guidance, local in METHODS:
                    report = run(JitterRequest.create(p, {**settings, 'seed': seed, 'guidance': guidance, 'local_models': local}), model_path=model_path if guidance else None).report
                    keys = ('status', 'apply_allowed', 'elapsed_seconds', 'evaluations', 'verified_merit', 'initial_verified_merit',
                            'pretrained_ranked_proposals', 'local_ranked_proposals', 'acquisition_seconds', 'guidance_abstentions',
                            'model_provenance', 'verified_progress', 'guidance_budget')
                    trial[name] = {key: report.get(key) for key in keys}
                row['runs'].append(trial)
            rows.append(row)
            (output / 'progress.json').write_text(json.dumps(rows, indent=2))
            print(f'{split} family {group} {row["kind"]} complete', flush=True)
    references = calibration['reference_by_family'] if calibration else None
    result = summarize(rows, references, admission=split == 'test')
    studies = []
    for name in ('Studio singlet', 'Achromatic doublet', 'Double Gauss study', 'Anamorphic study', 'Counterrotating anamorphic study', 'Zoom study'):
        p = example(name)
        settings = JitterRequest.create(p, {'goals': [{'type': 'rms_spot'}, {'type': 'distortion'}, {'type': 'chromatic_displacement'}], 'experimental_guidance': True}).settings
        covered, reason = model.coverage(p, settings)
        studies.append({'study': name, 'covered': covered, 'reason': reason})
    if model_hashes!={str(p.relative_to(model_path)):sha(p) for p in model_path.rglob('*') if p.is_file()}:raise ValueError('The model bundle changed during qualification')
    final_identity=identity()
    if final_identity['source_identity']!=runtime_identity['source_identity']:raise ValueError('The engine or qualification source changed during the run')
    if sha(corpus)!=corpus_hash:raise ValueError('The corpus changed during qualification')
    result.update(split=split, models=model_hashes, corpus_sha256=corpus_hash, identity=final_identity, families=rows,
                  study_coverage=studies, protocol='Same 64-evaluation/15-second budgets; all initialization/ranking/CPU verification charged; no local store. Merit compared at the common verified time horizon. Unreached targets count as zero speedup. Model files never modified.')
    (output / 'qualification.json').write_text(json.dumps(result, indent=2))
    print(json.dumps({k: v for k, v in result.items() if k in ('admitted_families', 'expansion_allowed', 'pilot_median_verified_speedup', 'pilot_median_matched_merit_improvement')}, indent=2), flush=True)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--corpus', type=Path, required=True)
    parser.add_argument('--model-dir', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--split', choices=('calibration', 'test'), default='calibration')
    parser.add_argument('--calibration', type=Path)
    args = parser.parse_args()
    qualify(args.corpus, args.model_dir, args.output, split=args.split,
            calibration=json.loads(args.calibration.read_text()) if args.calibration else None)


if __name__ == '__main__':
    main()
