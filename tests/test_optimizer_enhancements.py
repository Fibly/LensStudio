"""Optimizer search, matched measurements and the editor review path."""
import math
import time
from types import SimpleNamespace

import numpy as np
import pytest

from studio import optimize
from studio.jitter_contract import JitterRequest, condition_rows
from studio.model import example
from test_preview8_ui import editor as editor


def test_static_zooms_share_work_without_dropping_conditions(monkeypatch):
    calls = []
    original = optimize.analyze

    def counted(q, *args, **kwargs):
        calls.append((q.zoom, kwargs['mappings']))
        return original(q, *args, **kwargs)

    monkeypatch.setattr(optimize, 'analyze', counted)
    p = example()
    p.analysis['backend'] = 'cpu'
    _, rows = optimize.merit(p, [{'type': 'rms_spot'}], n=7)
    assert [row['zoom'] for row in rows] == [0., 1.]
    assert calls == [(0., False)]
    p.surfaces[0].group = 'front'
    p.configurations[1]['groups']['front'] = .5
    _, rows = optimize.merit(p, [{'type': 'distortion'}], n=7)
    assert calls[1:] == [(0., True), (1., True)]
    assert rows[0]['value'] != rows[1]['value']


def test_dense_check_rejects_a_coarse_improvement(monkeypatch):
    p = example()
    p.optimization.update(evaluation_budget=8, operands=[{'type': 'rms_spot'}])
    original = p.sensor_distance
    checks = []

    def measured(q, ops, cancel, n=None):
        if n is not None:
            checks.append((q.analysis['backend'], n))
        error = q.sensor_distance - original + (0. if n else .5)
        return np.array([error]), [{'met': abs(error) < .1}]

    monkeypatch.setattr(optimize, 'merit', measured)
    q, report = optimize.solve(p, [dict(property='sensor_distance', lower=48., upper=50.)], 50.)
    assert report['search_cost'] < report['initial_search_cost']
    assert checks == [('cpu', 31), ('cpu', 31)]
    assert report['cost'] == report['initial_cost'] == 0.
    assert not report['improved'] and q.to_dict() == p.to_dict()


def test_multistart_preserves_budget_and_cost_units():
    p = example()
    p.optimization.update(evaluation_budget=10, multistart=2,
                          operands=[dict(type='sensor_distance', target=49.)])
    progress = []
    q, report = optimize.solve(p, [dict(property='sensor_distance', lower=48., upper=50.)], 50.,
                               progress=lambda i, cost: progress.append(cost))
    assert [r['best_cost'] for r in report['history']] == progress
    assert {r['start'] for r in report['history']} == {1, 2}
    assert report['cost'] == progress[-1] == pytest.approx((q.sensor_distance - 49.) ** 2)
    assert len(progress) <= 10 and report['check_evaluations'] == 0


def test_jitter_uses_design_conjugate_and_bounds_the_condition_product():
    p = example()
    p.analysis['conjugate'] = 'infinity'
    assert math.isinf(next(condition_rows({}, p))['distance'])
    assert next(condition_rows({'conditions': {'distances': [500.]}}, p))['distance'] == 500.
    with pytest.raises(ValueError, match='8192'):
        next(condition_rows({'conditions': {'controls': {str(i): [0., 1.] for i in range(30)}}}, p))


def test_quick_uses_measured_cpu_time_for_validation(monkeypatch):
    import studio.jitter_search as search
    clock = [0.]
    monkeypatch.setattr(search, 'time', SimpleNamespace(monotonic=lambda: clock[0], perf_counter=lambda: clock[0]))

    class Timed:
        def __init__(self, *args):
            pass

        def __call__(self, project, grid, *, independent=False):
            # A slow first search trace must not be extrapolated to both CPU grids.
            clock[0] += .5 if not independent else .25
            return {'merit': 1., 'residual': [1.], 'objectives': [{'value': 1., 'normalized_error': 1.}]}

    monkeypatch.setattr(search, 'Evaluator', Timed)
    request = JitterRequest.create(example(), dict(preset='Quick', guidance=False, local_models=False,
                                                   local_learning=False, goals=[{'type': 'rms_spot'}]))
    report = search.run(request).report
    assert len(report['checkpoint']['records']) > 1
    assert report['apply_allowed'] and report['elapsed_seconds'] <= 15.


def test_local_bounds_focus_and_candidate_settings(editor):
    from PySide6.QtWidgets import QApplication
    bench = editor.optimize()
    QApplication.processEvents()
    bench.radii_button.click()
    bench.radii_button.click()
    assert len(bench.references) == 2
    bench.variables.item(0, 1).setText('52')
    bench.run_button.click()
    assert not bench.jobs.pending
    assert 'current value' in bench.status.text() and bench.variables.currentColumn() == 1
    bench.variables.item(0, 1).setText('45')
    bench.count.setValue(12)
    bench.target.setValue(55.)
    bench.run_button.click()
    deadline = time.monotonic() + 15.
    while bench.jobs.pending:
        QApplication.processEvents()
        time.sleep(.005)
        assert time.monotonic() < deadline
    assert bench.accept_button.isEnabled(), bench.status.text()
    assert bench.run_tabs.currentWidget() is bench.outcomes
    assert bench.changes.rowCount() == 2 and editor.candidate[0] is bench.candidate
    bench.count.setValue(bench.count.value() + 1)
    assert not bench.accept_button.isEnabled() and not bench.compare_button.isEnabled()
    assert editor.candidate is None


def test_custom_goals_and_jitter_error_recovery(editor):
    from PySide6.QtWidgets import QApplication
    bench = editor.optimize()
    p = editor.p.clone()
    p.optimization['operands'] = [{'type': 'sensor_distance', 'target': 49.}]
    editor.commit(p)
    bench.sync_from_document()
    assert bench.target_row.isHidden() and 'Sensor gap' in bench.goal_summary.text()
    jitter = editor.jitter_dialog()
    jitter.tabs.setCurrentIndex(2)
    jitter.goals.item(0, 1).setText('invalid')
    jitter.run_button.click()
    QApplication.processEvents()
    assert jitter.tabs.currentIndex() == 0 and jitter.goals.currentColumn() == 1
    assert 'row 1' in jitter.status.text() and not jitter.jobs.pending
    jitter.goals.item(0, 1).setText('0')
    assert jitter.settings()['goals'][0]['target'] == 0.
