"""Regressions from the 2026-10-15 sweep of every menu command."""
import os
import types
from pathlib import Path

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
from PySide6.QtWidgets import QApplication, QComboBox, QSpinBox

from studio.model import Project, Surface

EXAMPLES = Path(__file__).resolve().parents[1] / 'examples'


def app():
    return QApplication.instance() or QApplication([])


def test_accepting_a_new_stop_keeps_it(monkeypatch):
    app()
    from PySide6.QtWidgets import QInputDialog
    from studio.app import Window
    p = Project.load(EXAMPLES / 'Studio singlet.lens')
    assert not any(s.kind == 'stop' for s in p.surfaces)
    commits = []
    monkeypatch.setattr(QInputDialog, 'getItem', lambda parent, title, label, items, *a, **k: (items[0], True))
    monkeypatch.setattr(QInputDialog, 'getDouble', lambda parent, title, label, value, *a, **k: (round(value, 3), True))
    Window.aperture_stop(types.SimpleNamespace(p=p, guard=lambda fn: fn(), commit=commits.append))
    assert len(commits) == 1 and sum(s.kind == 'stop' for s in commits[0].surfaces) == 1


def test_zoom_configurations_ignore_search_limits(monkeypatch):
    import studio.editing as editing
    p = Project.load(EXAMPLES / 'Studio singlet.lens')
    p.jitter = {**p.jitter, 'max_surface_slope': 1e-6}
    monkeypatch.setattr(editing, 'table_dialog', lambda parent, title, headers, rows, parse, *a, **k: parse(rows))
    assert editing.configurations(None, p) is not None


def test_deleting_a_complete_moving_element_removes_its_law():
    from studio.construction import restructure
    p = Project.load(EXAMPLES / 'counterrotating-anamorphic-study.lens')
    laws = len(p.motion['laws'])
    q, _ = restructure(p, 'delete', [0, 1])
    q.validate()
    assert len(q.surfaces) == len(p.surfaces) - 2 and len(q.motion['laws']) == laws - 1


def test_wave_field_choices_are_the_analysis_fields():
    app()
    from studio.app import Window
    from studio.optics import field_specs
    p = Project.load(EXAMPLES / 'Geiser-Sasian-triplet.lens')
    w = types.SimpleNamespace(p=p, wave_pixels=QSpinBox(), wave_field=QComboBox(), wave_wavelength=QComboBox())
    w.wave_pixels.setRange(17, 1025)
    Window.sync_wave_controls(w)
    assert [w.wave_field.itemData(i) for i in range(w.wave_field.count())] == [(f['x'], f['y']) for f in field_specs(p)]


def test_plot_copy_uses_the_sample_under_the_menu():
    app()
    from PySide6.QtCore import QPoint, QPointF
    from studio.ui.diagnostics import NumericalPlot
    plot = NumericalPlot('Audit', curves=[('Curve', np.array([[0., 1.], [1., 2.]]))])
    plot.resize(400, 300); plot.show(); app().processEvents()
    assert plot.sample_points
    plot.setToolTip('')
    nearest = min(plot.sample_points, key=lambda pair: (pair[0] - QPointF(40, 40)).manhattanLength())[1]
    assert nearest['curve'] == 'Curve'
    plot.close()


def test_agf_exports_materials_from_transformed_designs():
    from studio.exchange import compatibility
    p = Project.load(EXAMPLES / 'counterrotating-anamorphic-study.lens')
    assert compatibility(p, 'agf') == []
    assert compatibility(p, 'zmx')


def test_wave_fields_accept_an_omitted_y():
    app()
    from studio.app import Window
    p = Project.load(EXAMPLES / 'Studio singlet.lens')
    p.analysis['fields'] = [{'x': 5.0, 'weight': 1.}]
    w = types.SimpleNamespace(p=p, wave_pixels=QSpinBox(), wave_field=QComboBox(), wave_wavelength=QComboBox())
    w.wave_pixels.setRange(17, 1025)
    Window.sync_wave_controls(w)
    assert w.wave_field.itemData(0) == (5.0, 0.0)


def test_deleting_moved_surfaces_removes_their_motion_limits():
    from studio.construction import restructure
    p = Project.load(EXAMPLES / 'counterrotating-anamorphic-study.lens')
    limits = [{'control': 'front_corrector', 'type': 'rotation', 'min': -90., 'max': 90.},
              {'control': 'rear_corrector', 'type': 'rotation', 'min': -90., 'max': 90.}]
    p.constraints = {**p.constraints, 'motion_limits': limits}
    q, _ = restructure(p, 'delete', [0, 1, 2, 3])
    assert [law['control'] for law in q.motion['laws']] == ['rear_corrector', 'rear_corrector']
    assert q.constraints['motion_limits'] == [limits[1]]
    r, _ = restructure(p, 'delete', [0, 1])
    assert r.constraints['motion_limits'] == limits
