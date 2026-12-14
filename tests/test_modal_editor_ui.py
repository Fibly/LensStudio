import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QLineEdit
from test_designer_workspace import workspace as workspace


def test_numeric_transform_and_duplicate_have_one_undo_each(workspace):
    w=workspace;v=w.lens_view;before=w.p.to_dict();sensor=w.p.image_plane()
    QTest.keyClick(v,Qt.Key_G);QTest.keyClick(v,Qt.Key_X);QTest.keyClicks(v,'3');QTest.keyClick(v,Qt.Key_Return)
    assert len(w.undo_stack)==1 and w.p.surfaces[0].decenter[0]==3
    assert w.p.image_plane()==sensor
    w.undo();assert w.p.to_dict()==before
    QTest.keyClick(v,Qt.Key_D,Qt.ShiftModifier);assert v.gesture is not None
    QTest.keyClick(v,Qt.Key_Escape);assert w.p.to_dict()==before and not w.undo_stack
    QTest.keyClick(v,Qt.Key_D,Qt.ShiftModifier);QTest.keyClick(v,Qt.Key_Y);QTest.keyClicks(v,'2');QTest.keyClick(v,Qt.Key_Return)
    assert len(w.undo_stack)==1 and len(w.p.surfaces)==4
    assert len({s.uid for s in w.p.surfaces})==4
    w.undo();assert w.p.to_dict()==before


def test_document_replacement_cancels_previous_modal_transform(workspace,tmp_path):
    from studio.model import example
    w=workspace;v=w.lens_view
    QTest.keyClick(v,Qt.Key_G);QTest.keyClick(v,Qt.Key_X);QTest.keyClicks(v,'3')
    p=example();p.name='New document';p.surfaces[0].radius=70
    target=tmp_path/'new.lens';w.replace_document(p,target)
    QTest.keyClick(v,Qt.Key_Return)
    assert w.p.name=='New document' and w.p.surfaces[0].radius==70
    assert w.p.surfaces[0].decenter==[0,0,0] and not w.undo_stack
    assert w.path==target and v.gesture is None and not w.interacting


def test_editor_shortcuts_are_local_and_view_modes_share_geometry(workspace):
    from studio.geometry import frames
    w=workspace;v=w.lens_view;original=w.p.to_dict();poses=frames(w.p)
    for mode in ('XZ','3D','YZ'):
        v.set_view(mode);QApplication.processEvents();image=v.grab().toImage();assert not image.isNull()
        assert w.p.to_dict()==original
        for a,b in zip(poses,frames(v.p)):np.testing.assert_array_equal(a[1],b[1])
    field=QLineEdit(w);field.show();field.setFocus();QTest.keyClicks(field,'grs');assert field.text()=='grs' and v.gesture is None


def test_palette_insertion_uses_physical_pose_and_one_undo(workspace):
    from studio.geometry import frames
    w=workspace;before=w.p.to_dict()
    w.construct('palette_drop',{'kind':'element','slot':2,'pose':{'z':15.,'transverse':4.}})
    assert len(w.undo_stack)==1 and len(w.p.surfaces)==4
    np.testing.assert_allclose(frames(w.p)[2][1],[0,4,15])
    w.undo();assert w.p.to_dict()==before


def test_motion_slider_coalesces_into_one_undo(workspace):
    from studio.model import example
    w=workspace;w.commit(example('Counterrotating anamorphic study'));w.undo_stack.clear();before=w.p.to_dict()
    name=next(iter(w.motion_sliders));slider=w.motion_sliders[name]
    slider.sliderPressed.emit()
    for value in (250,500,750):slider.setValue(value)
    slider.sliderReleased.emit()
    assert len(w.undo_stack)==1 and w.p.motion['controls'][name]['value']==.75
    w.undo();assert w.p.to_dict()==before


def test_gltf_drag_draft_extracts_image_from_diagnostics(workspace,monkeypatch):
    import threading
    import studio.frame
    w=workspace;w.fast_mode=True;captured=[]
    scene,device=object(),object()
    monkeypatch.setattr(w,'mesh_scene',scene)
    monkeypatch.setattr(w,'gpu',device)
    def render_imported(p,subject,width,height,samples,gpu,cancel):
        assert subject is scene and gpu is device and samples==len(p.wavelengths)
        return np.zeros((height,width,3)),{'rays':width*height}
    monkeypatch.setattr(studio.frame,'render_imported',render_imported)
    monkeypatch.setattr(w.jobs,'submit',lambda revision,kind,worker:captured.append(worker) or 999)
    w.begin_interaction();w.update_draft(w.p);w.render_draft();generation,(image,failed,reason)=captured[-1](threading.Event())
    assert image.shape[2]==3 and np.isfinite(image).all()
