"""Exercise the actual Layout toolbar, pointer routing and undo stack."""
import numpy as np
import pytest
from PySide6.QtCore import Qt, QPoint, QPointF
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QToolButton

from studio.layout_handles import controls
from studio.solid_layout import lens_triangles
from test_designer_workspace import workspace


@pytest.fixture(autouse=True)
def isolated_editor_settings(tmp_path, monkeypatch):
    monkeypatch.setenv('LENSSTUDIO_SETTINGS_DIR', str(tmp_path / 'settings'))


@pytest.fixture
def builder(workspace):
    workspace.resize(1080, 700)
    workspace.layout_mode.setCurrentText('3D')
    QTest.qWait(50)
    return workspace, workspace.lens_view


def select_mode(window, mode):
    buttons = window.layout_handles.findChildren(QToolButton)
    button = next(button for button in buttons if button.text() == mode)
    assert button.isVisible()
    QTest.mouseClick(button, Qt.LeftButton)
    assert button.isChecked()


def test_move_handle_obeys_z_lock_projects_motion_and_cancels(builder):
    w, view = builder
    before = w.p.to_dict()
    assert list(controls(view)[1]) == [2]
    start = controls(view)[1][2].toPoint()
    QTest.mouseClick(view, Qt.LeftButton, pos=start)
    assert not w.interacting and not w.undo_stack
    QTest.mousePress(view, Qt.LeftButton, pos=start)
    QTest.mouseMove(view, start + QPoint(13, 1))
    assert w.interacting and view.gesture['axis'] == 2
    assert abs(controls(view)[1][2].x() - start.x() - 13) < 1
    QTest.keyClick(view, Qt.Key_Escape)
    QTest.mouseRelease(view, Qt.LeftButton, pos=start)
    assert not w.interacting and not w.undo_stack and w.p.to_dict() == before
    w.commands['z_lock'].trigger()
    assert set(controls(view)[1]) == {0, 1, 2}
    start = controls(view)[1][1].toPoint()
    end = start - QPoint(0, 10)
    QTest.mousePress(view, Qt.LeftButton, pos=start)
    QTest.mouseMove(view, end)
    QTest.mouseRelease(view, Qt.LeftButton, pos=end)
    assert len(w.undo_stack) == 1
    for surface in w.p.surfaces:
        assert surface.decenter == pytest.approx([0, 10 / (view.view_scale * view.camera_axes()[1][1]), 0])
    w.undo()
    assert w.p.to_dict() == before


@pytest.mark.parametrize('mode,axis', [('Rotate', 0), ('Scale', None)])
def test_direct_handles_edit_once_and_undo(builder, mode, axis):
    w, view = builder
    original = w.p.to_dict()
    select_mode(w, mode)
    start = controls(view)[1][axis].toPoint()
    assert view.hit(QPointF(start)) == ('handle', axis)
    end = start + QPoint(10, -14)
    QTest.mousePress(view, Qt.LeftButton, pos=start)
    QTest.mouseMove(view, end)
    assert view.gesture['valid'] and mode in view.gesture['hud']
    value = view.gesture['candidate'].to_dict()
    view.transform_motion(QPointF(end), Qt.ShiftModifier)
    assert view.gesture['candidate'].to_dict() == value
    assert controls(view)[1][axis] != QPointF(start)
    QTest.mouseRelease(view, Qt.LeftButton, pos=end)
    assert len(w.undo_stack) == 1
    if mode == 'Scale':
        assert w.p.surfaces[0].aperture > original['surfaces'][0]['aperture']
    else:
        assert w.p.surfaces[0].tilt[0] > 0
    w.undo()
    assert w.p.to_dict() == original


def test_handles_follow_selection_and_only_appear_in_editable_3d(builder):
    w, view = builder
    select_mode(w, 'Hide')
    assert not controls(view)[1]
    select_mode(w, 'Move')
    view.read_only = True
    assert not controls(view)[1]
    view.read_only = False
    edge = view.project_world(view.sensor_outline())[0:2].mean(axis=0)
    QTest.mouseClick(view, Qt.LeftButton, pos=QPointF(*edge).toPoint())
    assert w.sensor_selected
    assert all(not w.commands[key].isEnabled() for key in ('move','rotate','scale'))
    QTest.keyClick(view, Qt.Key_G)
    assert view.gesture is None
    assert not controls(view)[1]
    view.choose(0)
    assert w.commands['move'].isEnabled()
    assert controls(view)[1]
    w.layout_mode.setCurrentText('YZ')
    assert not w.layout_handles.isVisible() and not controls(view)[1]


def test_mesh_invalidation_for_material_and_view_changes(builder):
    w, view = builder
    original, owners = view.solid_mesh()
    normals = view.solid_normals
    view.orbit = [35., -20.]
    assert view.solid_mesh()[0] is original and view.solid_normals is normals
    changed = w.p.clone()
    changed.surfaces[0].material = 'Air'
    view.set_project(changed)
    triangles, changed_owners = view.solid_mesh()
    assert len(triangles) == len(original) - 64
    assert len(owners) - len(changed_owners) == 64
    expected = lens_triangles(changed)
    np.testing.assert_array_equal(triangles, expected[0])
    np.testing.assert_array_equal(changed_owners, expected[1])
