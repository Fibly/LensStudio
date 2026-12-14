"""Optimizer timing and result fingerprint for iteration 0.13.

Solves the Double Gauss study for a focal-length target with six radius
variables and a fixed evaluation budget, recording wall time, evaluations and a
hash of the final prescription so a speedup can be checked against an
unchanged result.

Usage::

    python scripts/benchmark_optimizer13.py [--compare previous.json] [--output result.json]
"""
import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path)
    parser.add_argument('--compare', type=Path)
    parser.add_argument('--budget', type=int, default=60)
    args = parser.parse_args()
    from studio.model import example
    from studio.optics import focal_lengths
    from studio.optimize import solve
    p = example('Double Gauss study')
    p.optimization['evaluation_budget'] = args.budget
    target = focal_lengths(p)[0] * 1.03
    variables = []
    for index in (0, 2, 4, 7, 9, 11):
        radius = p.surfaces[index].radius
        lower, upper = sorted((radius * .8, radius * 1.2))
        variables.append({'surface': index, 'property': 'radius', 'lower': lower, 'upper': upper})
    began = time.perf_counter()
    candidate, report = solve(p, variables, target)
    elapsed = time.perf_counter() - began
    radii = [round(candidate.surfaces[v['surface']].radius, 12) for v in variables]
    row = {'seconds': round(elapsed, 3), 'evaluations': report['evaluations'], 'cost': report['cost'],
           'search_cost': report.get('search_cost', report['cost']), 'check_grid': report.get('check_grid'),
           'check_evaluations': report.get('check_evaluations', 0),
           'radii': radii, 'result': hashlib.sha256(json.dumps(radii).encode()).hexdigest()[:16]}
    line = (f"optimizer: {row['seconds']} s, {row['evaluations']} search evaluations, search cost {row['search_cost']:.9g}, "
            f"{row['check_evaluations']} checks at grid {row['check_grid']}, cost {row['cost']:.9g}, result {row['result']}")
    if args.compare and args.compare.exists():
        before = json.loads(args.compare.read_text(encoding='utf-8'))
        line += f" | before {before['seconds']} s, result {'identical' if before['result'] == row['result'] else 'different'}"
    print(line)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(row, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
