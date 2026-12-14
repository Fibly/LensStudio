"""Read saved Jitter geometry separately from permission to resume or apply it."""
from dataclasses import dataclass
import copy
import json
import math
from pathlib import Path

from .model import DOCUMENT_LIMIT


@dataclass
class SavedRun:
    path: Path
    data: dict

    @property
    def checkpoint(self):
        return self.data.get('report', {}).get('checkpoint', {}) if 'report' in self.data else self.data

    @property
    def request(self):
        return self.checkpoint.get('request', {})

    @property
    def settings(self):
        return copy.deepcopy(self.request.get('settings', {}))

    @property
    def candidate_options(self):
        if 'report' in self.data:
            report = self.data['report']
            options = [{'project': self.data['candidate'], 'verified': bool(report.get('apply_allowed')),
                        'label': 'Best candidate', 'merit': report.get('best_merit')}]
            options.extend({**item, 'label': f'Pareto {i + 1}'}
                           for i, item in enumerate(report.get('pareto_candidates', [])))
            return options
        records = [r for r in self.checkpoint.get('records', [])
                   if isinstance(r.get('project'), dict)
                   and isinstance(r.get('data', {}).get('merit'), (int, float))
                   and math.isfinite(r['data']['merit'])]
        if records:
            best = min(records, key=lambda r: r['data']['merit'])
            return [{'project': best['project'], 'verified': bool(best.get('verified')),
                     'label': 'Best measured candidate', 'merit': best['data']['merit']}]
        project = self.request.get('source_project', self.request.get('project'))
        return [{'project': project, 'verified': False, 'label': 'Starting design'}] if project else []

    @property
    def name(self):
        return self.candidate_options[0]['project'].get('name', 'Untitled design')

    @property
    def remaining(self):
        settings = self.request.get('settings', {})
        return (max(0, int(settings.get('evaluations', 0)) - int(self.checkpoint.get('evaluations', 0))),
                max(0., float(settings.get('seconds', 0)) - float(self.checkpoint.get('elapsed_seconds', 0))))

    def resume_problem(self, engine_id=None):
        if not self.request:
            return 'This result has no checkpoint. Use its candidate as a new starting design.'
        from .jitter_search import engine_identity
        from .optical_layout import ABI_VERSION
        if self.checkpoint.get('native_abi') != ABI_VERSION or self.checkpoint.get('engine_id') != (
                engine_identity() if engine_id is None else engine_id):
            return 'The engine changed. Use the candidate as a new start and measure it again.'
        if self.data.get('report', {}).get('apply_allowed'):
            return 'This run finished with a verified result. Use the candidate as a new start to search further with a fresh budget.'
        evaluations, seconds = self.remaining
        if evaluations <= 0 or seconds <= 0:
            return 'The saved budget is exhausted. Use the candidate as a new start with a fresh budget.'
        return None


def load_saved_run(path):
    path = Path(path)
    if path.stat().st_size > DOCUMENT_LIMIT:
        raise ValueError('The saved Jitter file is larger than 64 MiB.')
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(data, dict):
        raise ValueError('This file is not a Jitter checkpoint or exported result.')
    if 'report' in data:
        if not isinstance(data.get('candidate'), dict) or not isinstance(data['report'], dict):
            raise ValueError('This file has no saved Jitter candidate.')
    elif not isinstance(data.get('request'), dict) or not isinstance(data.get('records'), list):
        raise ValueError('This file is not a Jitter checkpoint or exported result.')
    saved = SavedRun(path, data)
    # A damaged budget record could otherwise offer an unlimited resume.
    used = (saved.checkpoint.get('evaluations', 0), saved.checkpoint.get('elapsed_seconds', 0))
    if any(isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0
           for value in used):
        raise ValueError('This saved Jitter run has an invalid evaluation count or elapsed time.')
    # Reject malformed list entries before a picker selection can disturb its current row.
    if not saved.candidate_options or any(not isinstance(c.get('project'), dict)
                                          for c in saved.candidate_options):
        raise ValueError('This file has no saved Jitter candidate.')
    saved.remaining
    return saved


def recent_saved_runs(root, limit=100):
    root = Path(root)
    stamps = {}
    for folder in ('jitter-checkpoints', 'jitter-results'):
        for p in (root / folder).glob('*.json'):
            try:
                stamps[p] = p.stat().st_mtime_ns
            except OSError:
                continue  # removed while listing
    paths = sorted(stamps, key=lambda p: (stamps[p], p.parent.name == 'jitter-results'), reverse=True)
    runs = []
    seen = set()
    for path in paths[:limit]:
        try:
            saved = load_saved_run(path)
            # One execution saves its checkpoint and its result under the same file
            # name; the picker shows its latest save. Separate executions of the same
            # request keep their own rows, so a later paused run never hides a result.
            key = path.stem
            if key in seen:
                continue
            seen.add(key)
            runs.append(saved)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
            # Browse can still show the specific error for an individually selected file.
            continue
    return runs
