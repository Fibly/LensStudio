import os,sys,time
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import numpy as np
import pytest
from PySide6.QtCore import Qt,QPointF,QEvent,QSettings
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication,QDoubleSpinBox,QFileDialog
from PySide6.QtTest import QTest


@pytest.fixture
def editor(tmp_path,monkeypatch):
    from studio.app import Window
    monkeypatch.setenv('LENSSTUDIO_SETTINGS_DIR',str(tmp_path/'settings'))
    monkeypatch.setenv('LOCALAPPDATA',str(tmp_path/'user'));monkeypatch.setenv('LENSSTUDIO_BACKEND','cpu')
    monkeypatch.setattr(sys,'argv',[*sys.argv,'--smoke'])
    monkeypatch.setattr(Window,'analyze',lambda self:None)
    QSettings.setDefaultFormat(QSettings.IniFormat);QSettings.setPath(QSettings.IniFormat,QSettings.UserScope,str(tmp_path/'settings'))
    app=QApplication.instance() or QApplication([]);w=Window();w.render_timer.stop();w.auto_timer.stop();w.show();app.processEvents()
    yield w
    w.dirty=False;w.close();deadline=time.monotonic()+10
    while not w.jobs.drained() or w.isVisible():
        app.processEvents()
        if time.monotonic()>deadline:raise AssertionError('Editor did not release its jobs')


def mouse(widget,kind,pos,modifiers=Qt.NoModifier):
    event=QMouseEvent(kind,QPointF(pos),QPointF(widget.mapToGlobal(pos.toPoint())),Qt.LeftButton if kind!=QEvent.MouseMove else Qt.NoButton,Qt.NoButton if kind==QEvent.MouseButtonRelease else Qt.LeftButton,modifiers)
    QApplication.sendEvent(widget,event)


def test_numeric_scrub_shift_has_no_jump_one_undo_and_escape_restores(editor):
    w=editor;spin=w.aperture;line=spin.lineEdit();start=QPointF(line.rect().center());initial=spin.value()
    mouse(line,QEvent.MouseButtonPress,start);mouse(line,QEvent.MouseMove,start+QPointF(20,0));ordinary=spin.value()
    mouse(line,QEvent.MouseMove,start+QPointF(20,0),Qt.ShiftModifier);assert spin.value()==ordinary
    mouse(line,QEvent.MouseMove,start+QPointF(40,0),Qt.ShiftModifier)
    assert spin.value()-ordinary==pytest.approx((ordinary-initial)*.1)
    mouse(line,QEvent.MouseButtonRelease,start+QPointF(40,0));assert len(w.undo_stack)==1
    w.undo();assert spin.value()==initial
    mouse(line,QEvent.MouseButtonPress,start);mouse(line,QEvent.MouseMove,start+QPointF(12,0));QTest.keyClick(line,Qt.Key_Escape)
    assert spin.value()==initial and not w.undo_stack and not w.interacting


def test_z_lock_and_explicit_axis_constraints(editor):
    w=editor;v=w.lens_view;QTest.keyClick(v,Qt.Key_G);assert v.gesture['axis']==2
    QTest.keyClick(v,Qt.Key_X);QTest.keyClicks(v,'1.25');QTest.keyClick(v,Qt.Key_Return)
    assert w.p.surfaces[0].decenter[0]==1.25 and len(w.undo_stack)==1
    w.commands['z_lock'].trigger();QTest.keyClick(v,Qt.Key_G);assert v.gesture['axis'] is None
    QTest.keyClick(v,Qt.Key_Escape);assert not w.interacting


def test_zoom_control_availability_follows_documents_without_changing_value(editor):
    from studio.model import example
    w=editor;p=example();p.zoom=.73;w.replace_document(p)
    assert not w.zoom.isEnabled() and not w.zoom_number.isEnabled() and w.p.zoom==.73
    p=example('Zoom study');w.replace_document(p);assert w.zoom.isEnabled() and w.zoom_number.isEnabled()
    w.replace_document(example());assert not w.zoom_number.isEnabled()


def test_help_search_and_context_registry_covers_numeric_fields(editor):
    from studio.ui.help import HelpDialog
    from studio.help_topics import TOPICS
    assert all(widget.property('help_topic') in TOPICS and widget.toolTip() for widget in editor.findChildren(QDoubleSpinBox))
    dialog=HelpDialog(editor);dialog.search.setText('desqueeze');assert dialog.list.count()>0
    dialog.search.setText('petzval');assert dialog.list.count()>0;dialog.close()


def test_bokeh_update_retains_the_selected_best_plane(editor,monkeypatch):
    import threading
    import studio.bokeh
    w=editor;preview=w.optical_previews;preview.selected_shift=1.25;captured=[];planes=[]
    monkeypatch.setattr(w.jobs,'submit',lambda revision,kind,worker:captured.append(worker))
    monkeypatch.setattr(studio.bokeh,'point_bundle',lambda *args,**kwargs:[])
    def image(project,bands,**kwargs):
        planes.append(kwargs.get('z',project.image_plane()))
        return np.ones((3,3,3)),{'bounds_mm':[-1,1,-1,1],'method':'fixture'}
    monkeypatch.setattr(studio.bokeh,'bundle_image',image)
    preview.request_bokeh();_,_,result=captured[-1](threading.Event())
    assert planes==[w.p.image_plane(),w.p.image_plane()+1.25] and result[1] is not None
    assert result[2]['focus_shift_mm']==1.25


def test_flare_frame_exposes_path_budget_and_automatic_sampling(editor):
    spin,form=editor.flare_panel.counts['path_budget'];label=form.labelForField(spin)
    assert spin.minimum()==1 and spin.maximum()==2048 and label.text()=='Path budget'
    assert 'flare_refinement' not in editor.flare_panel.counts
    assert not hasattr(editor, 'sampler') and editor.render_samples.minimum()==1


def test_focal_export_retains_raw_qualification_and_units(editor,tmp_path,monkeypatch):
    import json,threading
    preview=editor.optical_previews;preview.result={'reference_wavelength_um':.55,'rows':[{'field_deg':[1.,2.],'circle_shift_mm':-.2,'rms_shift_mm':-.1,'minimum_circle_diameter_mm':.03,'sensor_circle_diameter_mm':.1,'status':'unconverged','qualified':False}]}
    workers=[];monkeypatch.setattr(editor.jobs,'submit',lambda revision,kind,worker:workers.append(worker))
    for suffix in ('json','csv'):
        target=tmp_path/('focus.'+suffix);monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *args,t=target:(str(t),''));preview.export();workers[-1](threading.Event())
        text=target.read_text()
        if suffix=='json':assert json.loads(text)['result']['rows'][0]['qualified'] is False
        else:assert 'circle_focus_offset_mm' in text and 'unconverged,False' in text


def test_bokeh_refresh_resumes_after_an_optical_edit_while_blender_pauses(editor,monkeypatch):
    w=editor;calls=[]
    monkeypatch.setattr(w,'render_next',lambda:None)
    monkeypatch.setattr(w.optical_previews,'request_bokeh',lambda *args:calls.append(w.p.surfaces[0].radius) if not w.blender_preview_paused else None)
    w.set_blender_preview_paused(True);p=w.p.clone();p.surfaces[0].radius+=1;w.commit(p);QTest.qWait(300)
    assert not calls
    w.set_blender_preview_paused(False);QApplication.processEvents();assert calls==[p.surfaces[0].radius]


def test_help_is_available_from_a_modal_editor_parent(editor):
    from studio.ui.help import HelpDialog
    from PySide6.QtWidgets import QDialog
    parent=QDialog(editor);help_dialog=HelpDialog(parent);help_dialog.search.setText('desqueeze');assert help_dialog.list.count()>0;help_dialog.close();parent.close()


def test_scene_gizmo_shift_cancel_and_exact_pose_keeps_focus(editor):
    from studio.preview_state import transition
    w=editor;w.commit(transition(w.p,scene='Bokeh lights'));w.undo_stack.clear();focus=w.p.preview['distance'];controls=w.scene_controls
    controls.navigation.setCurrentText('Scene navigation');controls.targets.setCurrentText('Light grid');view=w.preview_image;point=controls.handles(view)[1][0]
    mouse(view,QEvent.MouseButtonPress,point);mouse(view,QEvent.MouseMove,point+QPointF(20,0));assert w.interaction_candidate.preview['bokeh_scene']['grid_translation_mm'][0]>0
    QTest.keyClick(view,Qt.Key_Escape);assert not w.interacting and 'bokeh_scene' not in w.p.preview and not w.undo_stack
    controls.numbers['grid_translation_mm',0].setValue(23.125)
    assert w.p.preview['bokeh_scene']['grid_translation_mm'][0]==23.125 and w.p.preview['distance']==focus


def test_desqueeze_pixel_coordinates_raw_export_and_stale_bokeh(editor,tmp_path,monkeypatch):
    import OpenEXR
    w=editor;q=w.p.clone();q.preview['desqueeze']=2.;w.commit(q)
    image=np.arange(5*7*3,dtype=np.float32).reshape(5,7,3)/100;w.publish_image(image,'render',w.render_generation);w.preview_image.show_array(image)
    rect=w.preview_image.image_rect();position=QPointF(rect.left()+2.5/7*rect.width(),rect.top()+3.5/5*rect.height())
    assert w.preview_image.pixel_at(position)['xy']==(2,3)
    target=tmp_path/'sensor.exr';monkeypatch.setattr(QFileDialog,'getSaveFileName',lambda *a:(str(target),'Linear EXR'))
    w.save_preview_image();deadline=time.monotonic()+5
    while any(kind.startswith('export') for kind in w.jobs.active):
        QApplication.processEvents()
        if time.monotonic()>deadline:raise AssertionError('Export did not finish')
    with OpenEXR.File(str(target)) as file:np.testing.assert_array_equal(file.channels()['RGB'].pixels,image)
    old=w.optical_previews.selection_generation;session=w.session.identity
    w.replace_document(w.p.clone());w.optical_previews.accept_bokeh((session,old,(image,None,{'method':'old'})))
    assert w.optical_previews.sensor_image.linear is None
