import os,sys
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
from PySide6.QtWidgets import QApplication,QDialog,QDialogButtonBox
from PySide6.QtCore import QTimer
from studio.app import Window
from studio.model import Project

def test_edit_undo_redo_save_reopen_and_structured_material_form(tmp_path):
    from studio.editing import materials
    if '--smoke' not in sys.argv:sys.argv.append('--smoke')
    app=QApplication.instance() or QApplication([]);window=Window();window.autosave=tmp_path/'test.autosave';window.render_timer.stop();window.auto_timer.stop()
    try:
        old=window.p.sensor_distance;p=window.p.clone();p.sensor_distance+=2;window.commit(p)
        window.undo();assert window.p.sensor_distance==old
        window.redo();assert window.p.sensor_distance==old+2
        target=tmp_path/'design.lens';window.p.save(target);q=Project.load(target);assert q.to_dict()==window.p.to_dict()
        # The glass catalog opens inline in Properties > Lens; Apply without edits changes nothing.
        before=window.p.to_dict();history=len(window.undo_stack)
        assert materials(window,window.p) is None
        editor=window.properties.editors['lens']
        assert editor.dialog.windowTitle()=='Glass catalog' and editor.isVisibleTo(window)
        editor.dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click();app.processEvents()
        assert window.p.to_dict()==before and len(window.undo_stack)==history and 'lens' not in window.properties.editors
        # Outside the main window the editor runs as a dialog and returns the edited project.
        def accept():
            for dialog in app.topLevelWidgets():
                if isinstance(dialog,QDialog) and dialog.isVisible() and dialog.windowTitle()=='Glass catalog':
                    dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.Ok).click()
        QTimer.singleShot(20,accept);q=materials(None,window.p);assert q.to_dict()==window.p.to_dict()
    finally:window.close();app.processEvents()
