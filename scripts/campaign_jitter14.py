"""Staged calibration selection, conditional expansion and held-out admission."""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

for name in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS'):
    os.environ[name] = '1'

from performance14_common import ROOT, identity, sha
sys.path.insert(0,str(ROOT))
from train_jitter10_models import train
from qualify_jitter14 import qualify


def stage(corpus, output, trained=None):
    output.mkdir(parents=True, exist_ok=False)
    if trained is None:
        train(corpus, output / 'models', 25, export_candidates=True)
        train(corpus, output / 'fidelity', 25, delta=True)
    else:
        if json.loads((trained/'models/metadata.json').read_text())['corpus_sha256']!=sha(corpus):
            raise ValueError('The staged model was trained on a different corpus')
        shutil.copytree(trained/'models',output/'models')
        shutil.copytree(trained/'fidelity',output/'fidelity')
    results = {}
    for name in ('residual_mlp', 'boosted_trees'):
        folder = output / 'models/candidates' / name
        shutil.copytree(output / 'fidelity', folder / 'fidelity')
        results[name] = qualify(corpus, folder, output / 'calibration' / name)
    # Complete-family calibration searches alone select the architecture.
    selected = max(results, key=lambda name: (
        results[name]['expansion_allowed'],
        results[name]['pilot_median_matched_merit_improvement'],
        results[name]['pilot_median_verified_speedup']))
    decision = {'selected_architecture': selected, 'calibration': {name: {
        key: result[key] for key in ('expansion_allowed', 'pilot_median_verified_speedup',
                                    'pilot_median_matched_merit_improvement', 'reference_by_family')}
        for name, result in results.items()}, 'corpus_sha256': sha(corpus)}
    (output / 'selection.json').write_text(json.dumps(decision, indent=2))
    return output / 'models/candidates' / selected, results[selected]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--corpus', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--engine-source', type=Path, required=True,
                        help='Frozen generator/engine snapshot for a source-identical expansion.')
    parser.add_argument('--trained-stage', type=Path, help='Reuse separately completed pilot training without changing its models.')
    args = parser.parse_args()
    output = args.output.resolve()
    assets = ROOT / 'studio/assets'
    if output == assets or assets in output.parents:
        parser.error('Campaigns must write to a versioned staging directory')
    output.mkdir(parents=True, exist_ok=False)
    corpus = args.corpus.resolve()
    if sum(1 for _ in corpus.open()) != 5000:
        parser.error('The pilot must contain exactly 5,000 physical records')
    (output / 'identity.json').write_text(json.dumps(identity(), indent=2))
    model, calibration = stage(corpus, output / 'pilot-5000',args.trained_stage)
    expanded = bool(calibration['expansion_allowed'])
    if expanded:
        # Preserve the pilot corpus before extending its resumable journal.
        shutil.copy2(corpus, output / 'paired-pilot-5000.jsonl')
        subprocess.run([sys.executable, str(args.engine_source / 'scripts/train_jitter14.py'),
                        '--output', str(corpus.parent), '--records', '25000', '--workers', '4',
                        '--generate-only'], check=True)
        model, calibration = stage(corpus, output / 'expanded-25000')
    held_out = qualify(corpus, model, output / 'held-out', split='test', calibration=calibration)
    result = {'expanded_to_25000': expanded, 'expansion_reason': 'Pilot calibration passed both gates without reduced feasibility.' if expanded else
              'Pilot calibration did not pass both gates; stop expansion and retain calibration-selected measured search.',
              'selected_model': str(model), 'admitted_families': held_out['admitted_families'],
              'installed_model_changed': False, 'corpus_sha256': sha(corpus),
              'model_hashes': held_out['models'], 'runtime_identity': identity()['source_identity']}
    (output / 'campaign.json').write_text(json.dumps(result, indent=2))
    print(json.dumps(result, indent=2), flush=True)


if __name__ == '__main__':
    main()
