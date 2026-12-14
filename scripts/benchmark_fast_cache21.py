"""Compare warm CPU bokeh cache hits against a chosen historical source revision."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import platform
import subprocess
import sys
import time
import types

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np
from studio.fast_preview import FastPreview
from studio.model import example
from studio.optics import _core


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline', default='08864d8432704869b29a4a6f8414e55d0f886e24')
    parser.add_argument('--output', type=Path, default=ROOT / 'validation/companion21/cache-benchmark.json')
    args = parser.parse_args()
    revision = subprocess.run(['git', 'rev-parse', '--verify', args.baseline + '^{commit}'],
                              cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()
    source = subprocess.run(['git', 'show', revision + ':studio/fast_preview.py'],
                            cwd=ROOT, check=True, capture_output=True).stdout
    baseline = types.ModuleType('studio._companion_fast_baseline')
    baseline.__package__ = 'studio'
    exec(compile(source, revision + ':studio/fast_preview.py', 'exec'), baseline.__dict__)
    report = {
        'created_at': datetime.now(timezone.utc).isoformat(),
        'scope': 'CPU warm raster-cache hits only; current shared host, not isolated admission or whole-window measurements',
        'baseline_commit': revision,
        'baseline_module_sha256': hashlib.sha256(source).hexdigest(),
        'fixed_module_sha256': hashlib.sha256((ROOT / 'studio/fast_preview.py').read_bytes()).hexdigest(),
        'python': platform.python_version(),
        'platform': platform.platform(),
        'native_core_path': _core.__file__,
        'native_core_sha256': hashlib.sha256(Path(_core.__file__).read_bytes()).hexdigest(),
        'cases': [],
    }
    for name in ('Studio singlet', 'Double Gauss study'):
        project = example() if name == 'Studio singlet' else example(name)
        project.preview['scene'] = 'Bokeh lights'
        old, new = baseline.FastPreview(), FastPreview()
        expected, _ = old.render(project, 80, 53)
        actual, _ = new.render(project, 80, 53)
        np.testing.assert_array_equal(actual, expected)
        values = {'baseline': [], 'fixed': []}
        for block in range(8):
            order = [('baseline', old), ('fixed', new)]
            if block % 2:
                order.reverse()
            for label, cache in order:
                for _ in range(20):
                    start = time.perf_counter_ns()
                    _, diagnostics = cache.render(project, 80, 53)
                    elapsed = (time.perf_counter_ns() - start) / 1e6
                    if not diagnostics['raster_cached']:
                        raise AssertionError('This benchmark requires a warm raster-cache hit')
                    values[label].append(elapsed)
        summaries = {
            label: {'samples': len(samples), 'median_ms': float(np.median(samples)),
                    'p95_ms': float(np.percentile(samples, 95))}
            for label, samples in values.items()
        }
        case = {'name': project.name, 'resolution': [80, 53], 'pixel_equal': True, **summaries}
        case['median_speedup'] = summaries['baseline']['median_ms'] / summaries['fixed']['median_ms']
        report['cases'].append(case)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
