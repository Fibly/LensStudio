"""Regressions for the 2026-10-18 tester reports: Jitter search range and moving whole elements."""
import os
import sys
import time

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication

from studio.model import example


def pump(seconds=0.0, until=None):
    app = QApplication.instance()
    deadline = time.monotonic() + seconds
    while True:
        app.processEvents()
        if until is not None and until():
            return True
        if time.monotonic() >= deadline:
            return until is None
        time.sleep(.005)


def test_moving_the_whole_lens_changes_the_sensor_gap():
    from studio.editor_interaction import axial_move
    p = example('Double Gauss study')
    q = axial_move(p, list(range(len(p.surfaces))), [0., 0., 5.])
    assert q.sensor_distance == pytest.approx(p.sensor_distance - 5.)
    assert [s.thickness for s in q.surfaces] == [s.thickness for s in p.surfaces]
    assert not any(any(s.decenter) for s in q.surfaces)


def test_moving_one_element_changes_only_its_neighbouring_gaps():
    from studio.editor_interaction import axial_move
    p = example('Double Gauss study')
    q = axial_move(p, [2, 3], [0., 0., .1])
    changed = [i for i, (a, b) in enumerate(zip(p.surfaces, q.surfaces)) if a.thickness != b.thickness]
    assert changed == [1, 3]
    assert q.surfaces[2].thickness == p.surfaces[2].thickness and q.sensor_distance == p.sensor_distance


def test_sideways_moves_and_transformed_designs_keep_poses():
    from studio.editor_interaction import axial_move
    p = example('Double Gauss study')
    assert axial_move(p, [2, 3], [0., 1., 0.]) is None
    assert axial_move(example('Counterrotating anamorphic study'), [0, 1], [0., 0., 1.]) is None


def test_surface_titles_compress_runs():
    from studio.app import surface_list
    assert surface_list(range(16)) == 'Surfaces 1 to 16'
    assert surface_list([0, 1, 4, 5, 6, 9]) == 'Surfaces 1, 2, 5 to 7, 10'
    assert surface_list([3]) == 'Surface 4'


@pytest.fixture
def desktop(monkeypatch):
    monkeypatch.setenv('LENSSTUDIO_BACKEND', 'cpu')
    QApplication.instance() or QApplication([])
    if '--smoke' not in sys.argv:
        sys.argv.append('--smoke')
    from studio.app import Window
    w = Window(); w.auto_timer.stop(); w.render_timer.stop(); w.show(); pump(.2)
    yield w
    w.dirty = False; w.close(); pump(5, lambda: not w.isVisible())


def test_search_range_sets_radius_and_spacing_bounds(desktop):
    from studio.ui.jitter import JitterWorkbench
    w = desktop
    w.jitter_dialog(); pump(.3)
    page = next(x for x in QApplication.allWidgets() if isinstance(x, JitterWorkbench))
    page.range_fields['radius_fraction'].setValue(40)
    page.apply_search_range()
    row = next(i for i, ref in enumerate(page.references) if ref['property'] == 'radius')
    entry = next(e for e in page.catalog if e['reference'] == page.references[row])
    lower, upper = float(page.variables.item(row, 1).text()), float(page.variables.item(row, 2).text())
    assert lower == pytest.approx(entry['value'] - abs(entry['value']) * .4)
    assert upper == pytest.approx(entry['value'] + abs(entry['value']) * .4)
    page.close()


def test_a_linked_boundary_spacing_uses_the_pose_move():
    from studio.editor_interaction import axial_move
    p = example('Double Gauss study')
    # The gap before surfaces 3 and 4 follows another gap, so a spacing edit cannot move them.
    p.links = [{'target': {'surface_uid': p.surfaces[1].uid, 'property': 'thickness'}, 'expression': 't',
                'inputs': {'t': {'surface_uid': p.surfaces[5].uid, 'property': 'thickness'}}}]
    p.validate()
    assert axial_move(p, [2, 3], [0., 0., .1]) is None


def page(desktop):
    from studio.ui.jitter import JitterWorkbench
    desktop.jitter_dialog(); pump(.3)
    return next(x for x in QApplication.allWidgets() if isinstance(x, JitterWorkbench) and x.window is desktop)


def test_search_range_round_trips_with_settings(desktop):
    p = page(desktop)
    p.range_fields['radius_fraction'].setValue(40)
    settings = p.settings()
    assert settings['radius_fraction'] == pytest.approx(.4)
    p.load_settings({**settings, 'radius_fraction': .25})
    assert p.range_fields['radius_fraction'].value() == pytest.approx(25)
    p.close()


def test_bounds_follow_the_current_document(desktop):
    from studio.jitter_registry import get_value
    w = desktop; p = page(w)
    row = next(i for i, ref in enumerate(p.references) if ref['property'] == 'radius')
    ref = p.references[row]
    q = w.p.clone(); surface = next(s for s in q.surfaces if s.uid == ref['surface_uid']); surface.radius *= 1.5; w.commit(q)
    p.apply_search_range()
    value = get_value(w.p, ref)
    assert float(p.variables.item(row, 1).text()) == pytest.approx(value - abs(value) * .1)
    p.close()


def test_added_inputs_use_the_search_range(desktop):
    w = desktop; p = page(w)
    p.range_fields['radius_fraction'].setValue(40)
    row = next(i for i, ref in enumerate(p.references) if ref['property'] == 'radius')
    ref = p.references[row]
    p.variables.removeRow(row); p.references.pop(row)
    index = next(i for i in range(p.variable_picker.count()) if p.variable_picker.itemData(i) and p.variable_picker.itemData(i)['reference'] == ref)
    p.variable_picker.setCurrentIndex(index); p.add_variable()
    entry = p.variable_picker.itemData(index)
    assert float(p.variables.item(p.variables.rowCount() - 1, 2).text()) == pytest.approx(entry['value'] + abs(entry['value']) * .4)
    p.close()


def test_front_moves_keep_the_pose_path_where_the_origin_matters():
    from studio.editor_interaction import axial_move
    p = example('Double Gauss study'); n = len(p.surfaces)
    q = p.clone(); q.barrel = {'enabled': True, 'visible': True, 'sections': [{'z_min': -5., 'z_max': 60., 'inner_radius': 30., 'outer_radius': 32.}]}
    assert axial_move(q, list(range(n)), [0., 0., 1.]) is None
    assert axial_move(q, [2, 3], [0., 0., .1]) is not None  # sections stay valid behind the origin


def test_typed_move_of_the_whole_lens_changes_the_sensor_gap_and_follows_on_screen(desktop):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w = desktop
    w.lens_view.layout_mode = '2D' if hasattr(w.lens_view, 'layout_mode') else None
    w.layout_mode.setCurrentText('YZ'); pump(.1)
    n = len(w.p.surfaces); gap = w.p.sensor_distance
    w.lens_view.selection = list(range(n)); w.lens_view.index = 0
    w.lens_view.setFocus(); start = w.lens_view.offset.x(); scale = w.lens_view.view_scale
    w.lens_view.begin_transform('move')
    QTest.keyClicks(w.lens_view, '2'); QTest.keyClick(w.lens_view, Qt.Key_Return); pump(.2)
    assert w.p.sensor_distance == pytest.approx(gap - 2.)
    assert not any(any(s.decenter) for s in w.p.surfaces)
    assert w.lens_view.offset.x() == pytest.approx(start)  # surface 1 stays the origin on screen


def test_search_bounds_are_plain_numbers_for_numpy_values(desktop):
    import numpy as np
    w = desktop; p = page(w)
    row = next(i for i, ref in enumerate(p.references) if ref['property'] == 'thickness')
    ref = p.references[row]
    q = w.p.clone(); surface = next(s for s in q.surfaces if s.uid == ref['surface_uid']); surface.thickness = np.float64(surface.thickness) * 1.2; w.commit(q)
    p.apply_search_range()
    float(p.variables.item(row, 1).text()); float(p.variables.item(row, 2).text())
    assert 'np.' not in p.variables.item(row, 1).text()
    p.close()


def test_switching_from_a_front_move_restores_the_view(desktop):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w = desktop
    w.layout_mode.setCurrentText('YZ'); pump(.1)
    n = len(w.p.surfaces); before = w.p.to_dict()
    w.lens_view.selection = list(range(n)); w.lens_view.index = 0; w.lens_view.setFocus()
    start = w.lens_view.offset.x()
    w.lens_view.begin_transform('move')
    QTest.keyClicks(w.lens_view, '5'); pump(.05)
    QTest.keyClick(w.lens_view, Qt.Key_R); QTest.keyClicks(w.lens_view, '0'); QTest.keyClick(w.lens_view, Qt.Key_Return); pump(.2)
    assert w.lens_view.offset.x() == pytest.approx(start)


def test_moving_surface_1_keeps_the_subject_distance():
    from studio.editor_interaction import axial_move
    p = example('Double Gauss study'); n = len(p.surfaces)
    q = axial_move(p, list(range(n)), [0., 0., 10.])
    assert q.preview['distance'] == p.preview['distance']
    assert q.sensor_distance == pytest.approx(p.sensor_distance - 10.)


def test_inputs_outside_their_bounds_are_not_counted_as_bound_hits(desktop):
    import types
    from studio.jitter_contract import JitterRequest
    from studio.jitter_registry import get_value
    w = desktop; p = page(w)
    settings = p.settings()
    variable = next(v for v in settings['variables'] if v['reference']['property'] == 'radius')
    value = get_value(w.p, variable['reference'])
    lower, upper = sorted((value * 3, value * 4))  # excludes the unchanged start
    settings['variables'] = [{**variable, 'lower': lower, 'upper': upper}]
    p.request = JitterRequest.create(w.p, settings)
    text = p.reach_summary(types.SimpleNamespace(candidate=lambda: w.p.clone()))
    assert 'No input reached a bound' in text and '1 input lies outside its bounds' in text
    p.close()


def test_spacing_moves_check_clearance_when_constraints_are_enabled(monkeypatch):
    import studio.geometry as geometry
    from studio.editor_interaction import axial_move
    checked = []
    def clearance(p, index, limit=0.):
        checked.append(index)
        if index == 3: raise ValueError('Sampled clearance is negative')
    monkeypatch.setattr(geometry, 'sampled_clearance', clearance)
    p = example('Double Gauss study')
    assert axial_move(p, [2, 3], [0., 0., .1]) is not None and checked == []  # constraints off
    p.constraints = {**p.constraints, 'enabled': True}
    with pytest.raises(ValueError, match='clearance'):
        axial_move(p, [2, 3], [0., 0., .1])
    assert checked[:4] == [0, 1, 2, 3]


def test_largest_change_counts_inputs_that_start_at_zero(desktop):
    import types
    from studio.jitter_contract import JitterRequest
    w = desktop; p = page(w)
    q = w.p.clone(); q.surfaces[0].decenter = [0., .2, 0.]
    settings = p.settings()
    settings['variables'] = [{'reference': {'surface_uid': w.p.surfaces[0].uid, 'property': 'decenter', 'axis': 1}, 'lower': -1., 'upper': 1.}]
    p.request = JitterRequest.create(w.p, settings)
    text = p.reach_summary(types.SimpleNamespace(candidate=lambda: q))
    assert '+0.2, 10% of its range' in text
    p.close()


def test_bound_hits_scale_with_tiny_ranges(desktop):
    import types
    from studio.jitter_contract import JitterRequest
    w = desktop; p = page(w)
    q = w.p.clone(); q.surfaces[0].kind = 'asphere'; w.commit(q)
    settings = p.settings()
    settings['variables'] = [{'reference': {'surface_uid': w.p.surfaces[0].uid, 'property': 'A11'}, 'lower': -1e-35, 'upper': 1e-35}]
    p.request = JitterRequest.create(w.p, settings)
    text = p.reach_summary(types.SimpleNamespace(candidate=lambda: w.p.clone()))
    assert 'No input reached a bound' in text and 'outside' not in text
    p.close()
