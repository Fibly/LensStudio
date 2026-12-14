import os
import sys
import time
from pathlib import Path
import numpy as np
import pytest
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt,QPoint
from PySide6.QtTest import QTest
from studio.app import Window,STYLE
from studio.model import example,Project,Surface
from studio.chart import pixels,sample_chart,fitted_width,preview_dimensions
from studio.render import GPU,cpu_preview


@pytest.fixture
def workspace(tmp_path):
    app=QApplication.instance() or QApplication([])
    if app.styleSheet()!=STYLE:app.setStyleSheet(STYLE)  # restyling every open test window is slow
    if '--smoke' not in sys.argv:sys.argv.append('--smoke')
    w=Window();w.autosave=tmp_path/'recovery';w.auto_timer.stop();w.render_timer.stop();w.show();app.processEvents()
    yield w
    w.dirty=False;w.close();app.processEvents()


def plane_project():
    p=example();p.surfaces=[Surface(0,10,5,'Air','plane') for _ in range(4)];p.sensor_distance=20
    return p


def drag(view,kind,dx=0,dy=0,release=True):
    # Profile handles are available in surface mode.
    if kind!='sensor':view.surface_edit=True
    start=view.handles()[kind].toPoint();end=start+QPoint(dx,dy)
    QTest.mousePress(view,Qt.LeftButton,pos=start);QTest.mouseMove(view,end,10)
    if release:QTest.mouseRelease(view,Qt.LeftButton,pos=end)
    return end


def test_actual_drag_commits_once_and_undo_restores_neighbors(workspace):
    w=workspace;w.replace_document(plane_project());v=w.lens_view;v.fit_view();v.choose(1)
    before=w.p.to_dict();x=round(v.view_scale*2);drag(v,'position',dx=x)
    assert len(w.undo_stack)==1
    assert w.p.positions()[1]==pytest.approx(10+x/v.view_scale)
    assert w.p.positions()[2:]==[20,30] and w.p.image_plane()==50
    w.undo();assert w.p.to_dict()==before
    w.redo();assert w.p.positions()[1]>10


def test_escape_and_invalid_release_leave_no_design_history(workspace):
    w=workspace;w.replace_document(plane_project());v=w.lens_view;v.fit_view();v.choose(1);before=w.p.to_dict()
    drag(v,'aperture',dy=-10,release=False);assert w.interacting
    QTest.keyClick(v,Qt.Key_Escape)
    assert not w.interacting and w.p.to_dict()==before and not w.undo_stack
    drag(v,'position',dx=round(v.view_scale*25))
    assert w.p.to_dict()==before and not w.undo_stack


def test_draft_never_becomes_exportable_and_old_generation_is_ignored(workspace):
    w=workspace;w.begin_interaction();p=w.p.clone();p.sensor_distance+=1;w.update_draft(p)
    generation=w.interaction_generation;w.job_done(w.revision,'draft',(generation,(np.ones((4,6,3)),None,None)))
    assert w.preview_image.image is not None and w.last_image is None
    assert not w.save_image_button.isEnabled()
    w.cancel_interaction();w.job_done(w.revision,'draft',(generation,(np.zeros((4,6,3)),None,None)))
    assert w.preview_image.image is not None and w.last_image is None
    assert w.preview_image.badge.startswith('Updating') and not w.save_image_button.isEnabled()


def test_curvature_aperture_and_sensor_handles_change_their_parameters(workspace):
    w=workspace;v=w.lens_view;v.fit_view();before=w.p.surfaces[0].radius
    drag(v,'curvature',dx=5);assert w.p.surfaces[0].radius!=before
    a=w.p.surfaces[0].aperture;drag(v,'aperture',dy=-5);assert w.p.surfaces[0].aperture>a
    z=w.p.image_plane();drag(v,'sensor',dx=5);assert w.p.image_plane()>z
    assert len(w.undo_stack)==3


def test_layout_remains_balanced_and_schematic_in_frame(workspace):
    w=workspace;w.resize(1280,800);QApplication.processEvents();w.switch_workspace('Layout');QApplication.processEvents();w.lens_view.fit_view()
    v=w.lens_view
    for point in v.handles().values():assert v.rect().contains(point.toPoint())
    # The lens, image and Properties are all shown in the Layout workspace at laptop size.
    assert v.isVisible() and w.preview_image.isVisible() and w.properties.isVisible()
    assert w.properties.width()>=240 and v.width()>=480
    origin=v.offset;start=QPoint(100,100)
    QTest.mousePress(v,Qt.MiddleButton,pos=start);QTest.mouseMove(v,start+QPoint(30,20));QTest.mouseRelease(v,Qt.MiddleButton,pos=start+QPoint(30,20))
    assert v.offset.x()==pytest.approx(origin.x()+30) and v.offset.y()==pytest.approx(origin.y()+20)
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtCore import QPointF
    cursor=QPointF(200,150);world=(cursor-v.offset)/v.view_scale
    event=QWheelEvent(cursor,cursor,QPoint(),QPoint(0,120),Qt.NoButton,Qt.NoModifier,Qt.NoScrollPhase,False)
    QApplication.sendEvent(v,event)
    np.testing.assert_allclose([(cursor.x()-v.offset.x())/v.view_scale,(cursor.y()-v.offset.y())/v.view_scale],[world.x(),world.y()])


def test_generated_chart_is_lossless_and_decoded_once():
    data=(Path(__file__).parents[1]/'studio/assets/focus-chart.webp').read_bytes()
    from scripts.generate_focus_target import target
    from PIL import Image
    import io
    np.testing.assert_array_equal(np.asarray(Image.open(io.BytesIO(data)).convert('RGB')), target())
    assert pixels() is pixels() and pixels().shape==(1728,3072,3)
    # Four distinct corners preserve chart orientation and map exactly to pixel centers.
    a=pixels();colors=sample_chart(np.array([-600,600,-600,600]),np.array([337.5,337.5,-337.5,-337.5]),1200)
    np.testing.assert_allclose(colors,[a[0,0],a[0,-1],a[-1,0],a[-1,-1]],atol=1e-7)
    np.testing.assert_allclose(sample_chart(np.array([1201]),np.array([0]),1200),.025)


@pytest.mark.gpu
def test_chart_cpu_cuda_agree_and_reuse_texture():
    p=example();p.preview['chart_width_mm']=fitted_width(p)
    gpu=GPU()
    try:
        for sample in [0,1,2,5]:
            cpu=cpu_preview(p,160,107,sample);cuda=gpu.render(p,160,107,sample)
            np.testing.assert_allclose(cpu,cuda,atol=2e-6,rtol=0)
        count=gpu.stats()['allocations'];gpu.render(p,160,107,6)
        assert gpu.stats()['allocations']==count
        assert cuda.max()>.1 and np.isfinite(cuda).all()
    finally:gpu.close()


def test_chart_size_persists_without_refitting_on_optical_edit(tmp_path):
    p=example();p.preview['chart_width_mm']=fitted_width(p);p.preview['chart_scale']=1.2
    width=p.preview['chart_width_mm'];p.surfaces[0].radius+=1;p.preview['distance']=3000
    path=tmp_path/'chart.lens';p.save(path);q=Project.load(path)
    assert q.preview['chart_width_mm']==width and q.preview['chart_scale']==1.2
    assert preview_dimensions(q)==(640,427)


@pytest.mark.gpu
def test_live_draft_worker_finishes_without_committing(workspace):
    w=workspace;before=w.p.to_dict();w.begin_interaction()
    # The first draft also builds the OptiX scene. Check its delivery, then
    # time the next gesture update on the initialized device.
    for offsets, timeout in [([.05], 30), ([.1,.2,.3], 5)]:
        for offset in offsets:
            p=w.p.clone();p.sensor_distance+=offset;w.update_draft(p)
        w.render_draft();deadline=time.monotonic()+timeout
        while (w.draft_busy or w.draft_pending is not None) and time.monotonic()<deadline:
            QApplication.processEvents();time.sleep(.002)
        assert not w.draft_busy and w.preview_image.image is not None
        assert w.draft_shown_generation == w.interaction_generation
        assert w.p.to_dict()==before and not w.undo_stack and not w.save_image_button.isEnabled()
        assert 'Draft' in w.preview_status.text()
    w.cancel_interaction()


def test_construction_commands_and_selection_remain_synchronized(workspace):
    w=workspace;w.replace_document(plane_project());w.lens_view.choose(1);w.construct('insert','element')
    assert len(w.p.surfaces)==6 and w.p.surfaces[2].material!='Air'
    w.lens_view.choose(2);w.lens_view.choose(3,True);w.construct('duplicate')
    assert len(w.p.surfaces)==8 and w.lens_view.selection==[4,5]
    w.construct('delete');assert len(w.p.surfaces)==6
    w.undo();assert len(w.p.surfaces)==8
    w.lens_view.choose(2);assert w.radius.value()==w.p.surfaces[2].radius
    assert [index.row() for index in w.table.selectionModel().selectedRows()]==[2]
    w.replace_document(plane_project());w.lens_view.choose(1);w.construct('reorder',4)
    assert w.lens_view.selection==[3]


def test_display_conversion_preserves_source_and_matches_previous_curve(workspace):
    a=np.random.default_rng(9).random((31,47,3))*8-.5;original=a.copy()
    expected=(np.clip(np.maximum(a,0)/(1+np.maximum(a,0)),0,1)**(1/2.2)*255).astype(np.uint8)
    workspace.preview_image.show_array(a);image=workspace.preview_image.image
    raw=np.frombuffer(image.constBits(),dtype=np.uint8).reshape(image.height(),image.bytesPerLine())[:,:image.width()*3].reshape(a.shape)
    assert np.max(abs(raw.astype(int)-expected.astype(int)))<=1
    np.testing.assert_array_equal(a,original)
