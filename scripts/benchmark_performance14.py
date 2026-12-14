"""Sequential source-bound throughput and interaction benchmarks."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

from performance14_common import ROOT, identity, telemetry


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--source', type=Path, default=ROOT)
    parser.add_argument('--interaction', action='store_true')
    parser.add_argument('--runs', type=int, default=3)
    parser.add_argument('--graphics', choices=('cpu', 'vulkan', 'd3d11'), default='d3d11')
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    source = args.source.resolve()
    initial = identity(source)
    (out / 'identity.json').write_text(json.dumps(initial, indent=2))
    env = {**os.environ, 'TEMP': str(ROOT / '.test-tmp'), 'TMP': str(ROOT / '.test-tmp'),
           'QT_QPA_PLATFORM': 'windows', 'LENSSTUDIO_GRAPHICS': args.graphics,
           'LENSSTUDIO_PRESENTATION_FENCE': '1'}
    commands = []
    for index in range(args.runs):
        for name, script, extra in [('jitter', 'benchmark_jitter13.py', []),
                                     ('optimizer', 'benchmark_optimizer13.py', []),
                                     ('flare', 'benchmark_flare12.py', ['--frames', '40'])]:
            commands.append((f'{name}-{index}', script, extra))
    if args.interaction:
        commands.append(('interaction', 'measure_interaction12.py', []))
    if '--budget-mode' in (source / 'scripts/benchmark_jitter13.py').read_text():
        for index in range(args.runs):
            commands.append((f'jitter-presets-{index}', 'benchmark_jitter13.py', ['--budget-mode', 'preset']))
    results = {}
    with telemetry(out):
        for name, script, extra in commands:
            print(name, flush=True)
            with (out / (name + '.log')).open('w') as log:
                result = subprocess.run([sys.executable, str(source / 'scripts' / script), *extra,
                                         '--output', str(out / (name + '.json'))], cwd=source, env=env,
                                        stdout=log, stderr=subprocess.STDOUT)
            results[name] = result.returncode
            if result.returncode:
                print((out / (name + '.log')).read_text()[-4000:], flush=True)
                break
    (out / 'commands.json').write_text(json.dumps(results, indent=2))
    return int(any(results.values()))


if __name__ == '__main__':
    raise SystemExit(main())
