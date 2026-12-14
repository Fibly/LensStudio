"""Real pointer regressions for the reported uncontrollable 3D inspection."""
import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import numpy as np
import pytest
from PySide6.QtCore import Qt,QPointF,QEvent
from PySide6.QtGui import QMouseEvent,QWheelEvent
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest


@pytest.fixture
def view(monkeypatch):
    monkeypatch.setenv('LENSSTUDIO_GRAPHICS','cpu')
    from studio.schematic import LensView
    from studio.model import example
    app=QApplication.instance() or QApplication([])
    v=LensView();v.resize(800,500);v.set_project(example('Double Gauss study'))
    v.set_view('3D');v.orbit=[0.,0.];v.fit_view();v.show();app.processEvents()
    yield v
    v.close();v.deleteLater();app.processEvents()


def pointer(v,kind,point,modifiers=Qt.NoModifier):
    button=Qt.NoButton if kind==QEvent.MouseMove else Qt.MiddleButton
    buttons=Qt.NoButton if kind==QEvent.MouseButtonRelease else Qt.MiddleButton
    QApplication.sendEvent(v,QMouseEvent(kind,QPointF(point),QPointF(v.mapToGlobal(point.toPoint())),button,buttons,modifiers))


def test_vertical_drag_tilts_instead_of_rolling(view):
    right,up=view.camera_axes();normal=np.cross(right,up);start=QPointF(400,250)
    pointer(view,QEvent.MouseButtonPress,start)
    pointer(view,QEvent.MouseMove,start+QPointF(0,100))
    r,u=view.camera_axes();n=np.cross(r,u)
    assert np.rad2deg(np.arccos(np.clip(n@normal,-1,1)))==pytest.approx(40)
    assert r==pytest.approx(right)
    assert np.dot(u,[0,1,0])>0
    pointer(view,QEvent.MouseButtonRelease,start+QPointF(0,100))


def test_orbit_escape_restores_camera_and_never_edits(view):
    source=view.p.to_dict();offset=QPointF(view.offset);angles=list(view.orbit);scale=view.view_scale
    commits=[];view.committed.connect(commits.append);start=QPointF(400,250)
    pointer(view,QEvent.MouseButtonPress,start);pointer(view,QEvent.MouseMove,start+QPointF(50,40))
    QTest.keyClick(view,Qt.Key_Escape)
    assert view.orbit==pytest.approx(angles) and view.offset==offset and view.view_scale==scale
    assert not view.gesture and view.p.to_dict()==source and commits==[]


def test_shift_changes_orbit_to_pan_without_a_jump(view):
    start=QPointF(400,250);point=start+QPointF(25,20)
    pointer(view,QEvent.MouseButtonPress,start);pointer(view,QEvent.MouseMove,point)
    angles=list(view.orbit);offset=QPointF(view.offset)
    pointer(view,QEvent.MouseMove,point,Qt.ShiftModifier)
    assert view.orbit==pytest.approx(angles) and view.offset==offset
    pointer(view,QEvent.MouseMove,point+QPointF(30,10),Qt.ShiftModifier)
    assert view.orbit==pytest.approx(angles)
    assert view.offset-offset==QPointF(30,10)
    pointer(view,QEvent.MouseButtonRelease,point+QPointF(30,10),Qt.ShiftModifier)


def test_orbit_keeps_target_fixed_and_extreme_drag_upright(view):
    view.frame_selection();pivot=np.array(view.orbit_pivot);screen=view.project_world([pivot])[0]
    start=QPointF(400,250);pointer(view,QEvent.MouseButtonPress,start)
    pointer(view,QEvent.MouseMove,start+QPointF(10000,10000))
    assert view.project_world([pivot])[0]==pytest.approx(screen)
    right,up=view.camera_axes();assert np.dot(up,[0,1,0])>0
    assert abs(view.orbit[0])<=89.5
    assert np.linalg.det(np.array([right,up,np.cross(right,up)]))==pytest.approx(1)
    pointer(view,QEvent.MouseButtonRelease,start+QPointF(10000,10000))


def test_standard_views_are_distinct_and_have_defined_screen_axes(view):
    expected={'Side':([0,0,1],[0,1,0]),'Front':([1,0,0],[0,1,0]),'Top':([1,0,0],[0,0,1])}
    for name,(right,up) in expected.items():
        view.standard_view(name);r,u=view.camera_axes()
        assert r==pytest.approx(right) and u==pytest.approx(up)


def test_wheel_keeps_the_world_point_under_pointer(view):
    camera=view.capture_camera();point=QPointF(220,125);world=camera.unproject([point.x(),point.y()],[view.width(),view.height()])
    event=QWheelEvent(point,QPointF(view.mapToGlobal(point.toPoint())),__import__('PySide6.QtCore',fromlist=['QPoint']).QPoint(),__import__('PySide6.QtCore',fromlist=['QPoint']).QPoint(0,120),Qt.NoButton,Qt.NoModifier,Qt.NoScrollPhase,False)
    QApplication.sendEvent(view,event)
    assert view.project_world([world])[0]==pytest.approx([point.x(),point.y()])


def test_focal_map_uses_the_same_camera_and_escape(view):
    from studio.ui.optical_previews import FocalMap
    f=FocalMap(True);f.resize(400,300);before=f.camera.state();start=QPointF(200,150)
    pointer(f,QEvent.MouseButtonPress,start);pointer(f,QEvent.MouseMove,start+QPointF(20,30))
    assert f.camera.pitch==pytest.approx(before['pitch']+12)
    QTest.keyClick(f,Qt.Key_Escape);assert f.camera.state()==before
    f.close()


def test_shared_frame_preserves_raw_pixels_and_independent_display_controls(view):
    from studio.ui.image_view import ImageView
    first=ImageView();second=ImageView();raw=np.arange(48,dtype=np.float32).reshape(4,4,3)
    first.show_array(raw,True,1.);second.show_shared_frame(first)
    assert second.linear is first.linear and not second.linear.flags.writeable
    assert second.image.cacheKey()==first.image.cacheKey()
    raw[:]=0.;assert second.linear.max()==47.
    second.set_exposure(-1.);assert second.image.cacheKey()!=first.image.cacheKey() and first.exposure==1.
    assert second.linear is first.linear
    first.close();second.close()


def test_repaint_during_document_camera_reset_initializes_scale(view,monkeypatch):
    import sys
    errors=[]
    monkeypatch.setattr(sys,'excepthook',lambda *args:errors.append(args))
    view.view_scale=None
    frame=view.grab()
    assert not frame.isNull() and not errors
    assert view.view_scale is not None and np.isfinite(view.view_scale) and view.view_scale>0
