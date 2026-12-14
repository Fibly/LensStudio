"""Fixed-seed Jitter timing and result fingerprints for iteration 0.13.

Runs the Double Gauss study with the Quick budget (guidance off) and the
Balanced budget (guidance and local learning on) and records wall time plus a
hash of the chosen candidate, the Pareto set and the validation report.

Quick is deterministic for a fixed seed, so a speedup must leave its hashes
unchanged. Guidance is admitted within a time budget, so Balanced results vary
between runs; compare its verified merit instead.

Usage::

    python scripts/benchmark_jitter13.py --output .build-tmp/iteration13/jitter.json [--compare previous.json]
"""
import argparse
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

CASES = {
    'quick': {'preset': 'Quick', 'evaluations': 64, 'seconds': 600, 'guidance': False, 'local_models': False, 'local_learning': False},
    'balanced': {'preset': 'Balanced', 'evaluations': 256, 'seconds': 600, 'guidance': True, 'local_models': True, 'local_learning': True},
}


VOLATILE = ('second', '_ms', 'fraction', 'target_passed', 'request_id', 'contract_key', 'skipped_rankings')


def stable(value):
    """Drop wall-clock fields and identifiers derived from them; guidance
    budgets are time-based, so these vary between identical runs."""
    if isinstance(value, dict):
        return {k: stable(v) for k, v in value.items() if not any(token in k for token in VOLATILE)}
    if isinstance(value, list):
        return [stable(v) for v in value]
    return value


def fingerprint(value, uids=None):
    """Hash with per-process surface identities replaced by their order."""
    text = json.dumps(value, sort_keys=True, default=str)
    for index, uid in enumerate(uids or []):
        text = text.replace(uid, f'surface-{index}')
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def run_case(name, overrides):
    from studio.model import example
    from studio.optics import focal_lengths
    from studio.jitter_contract import JitterRequest
    from studio.jitter_search import run
    p = example('Double Gauss study')
    settings = {**overrides, 'seed': 42,
                'conditions': {'fields': [[0, 0], [5, 0], [10, 0]], 'wavelengths': p.wavelengths, 'zooms': [p.zoom]},
                'goals': [{'type': 'spot_circle', 'target': 0, 'tolerance': .1}, {'type': 'coma_proxy', 'target': 0, 'weight': .2},
                          {'type': 'distortion', 'target': 0, 'weight': .2}, {'type': 'focal_length', 'target': focal_lengths(p)[0], 'tolerance': 5, 'weight': .2}]}
    request = JitterRequest.create(p, settings)
    began = time.perf_counter()
    result = run(request)
    elapsed = time.perf_counter() - began
    report = result.report
    candidate = result.candidate().to_dict()
    pareto = report.get('pareto_candidates', [])
    validation = stable({k: v for k, v in report.items() if k not in ('checkpoint', 'pareto_candidates')})
    uids = [s.uid for s in p.surfaces] + [s.uid for s in result.candidate().surfaces if s.uid not in {q.uid for q in p.surfaces}]
    return {'seconds': round(elapsed, 3), 'evaluations': report.get('evaluations'),
            'physical_evaluations':report.get('physical_evaluations_this_run'),
            'cache_hits':report.get('evaluation_cache_hits_this_run'),
            'budget':{k:request.settings[k] for k in ('preset','evaluations','seconds')},
            'candidate': fingerprint(candidate, uids), 'pareto': fingerprint(pareto, uids), 'report': fingerprint(validation, uids),
            'initial_verified_merit': report.get('initial_verified_merit'), 'verified_merit': report.get('verified_merit'),
            'guided_rankings': report.get('pretrained_ranked_proposals'), 'local_rankings': report.get('local_ranked_proposals')}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--compare', type=Path)
    parser.add_argument('--case', action='append', choices=sorted(CASES))
    parser.add_argument('--budget-mode', choices=('evaluations', 'preset'), default='evaluations',
                        help='Use evaluation-limited parity runs or the actual Quick/Balanced time limits.')
    args = parser.parse_args()
    # Local learning writes to the profile; keep each run independent of earlier runs.
    profile = Path(tempfile.mkdtemp(prefix='lensstudio-jitter13-'))
    os.environ['LOCALAPPDATA'] = str(profile / 'local')
    os.environ['LENSSTUDIO_SETTINGS_DIR'] = str(profile / 'settings')
    cases = {name: dict(settings) for name, settings in CASES.items()}
    if args.budget_mode == 'preset':
        # Let the request contract supply both preset limits; never silently
        # replace a real time budget with the 600-second parity allowance.
        for settings in cases.values():
            settings.pop('seconds')
            settings.pop('evaluations')
    results = {name: run_case(name, cases[name]) for name in (args.case or sorted(CASES))}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(results, indent=2), encoding='utf-8')
    for name, row in results.items():
        line = f"{name}: {row['seconds']} s, {row['evaluations']} evaluations, candidate {row['candidate']}, pareto {row['pareto']}, report {row['report']}"
        if args.compare and args.compare.exists():
            before = json.loads(args.compare.read_text(encoding='utf-8')).get(name)
            if before:
                same = all(before[k] == row[k] for k in ('candidate', 'pareto', 'report'))
                line += f" | before {before['seconds']} s, results {'identical' if same else 'different'}"
        line += f" | verified merit {row['verified_merit']}"
        print(line)


if __name__ == '__main__':
    main()
