"""Owned native desktop acceptance, available in source and frozen builds."""
import hashlib,json,time
from pathlib import Path
import numpy as np
from PySide6.QtCore import QEvent,QEventLoop,QPointF,Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


def run(window,app,directory):
    from .model import example
    from .ui.graphics import backend,RhiCanvas
    from .ui.jitter import JitterWorkbench
    from .ui.help import HelpDialog
    from .services.persistence import save_render
    from .startup import build_identity
    out=Path(directory);out.mkdir(parents=True,exist_ok=True);w=window
    report={'build':build_identity(),'graphics':backend(),'compute':w.backend,'checks':{},'errors':[]}
    def until(predicate,seconds=30):
        deadline=time.monotonic()+seconds
        while not predicate():
            app.processEvents(QEventLoop.AllEvents,10);time.sleep(.001)
            if time.monotonic()>deadline:raise RuntimeError('Desktop acceptance timeout')
        app.processEvents()
    def mouse(widget,kind,pos,modifiers=Qt.NoModifier):
        event=QMouseEvent(kind,QPointF(pos),QPointF(widget.mapToGlobal(pos.toPoint())),Qt.LeftButton if kind!=QEvent.MouseMove else Qt.NoButton,Qt.NoButton if kind==QEvent.MouseButtonRelease else Qt.LeftButton,modifiers)
        QApplication.sendEvent(widget,event)
    def stop():
        w.render_timer.stop();w.auto_timer.stop();w.jobs.cancel();until(w.jobs.drained)
    w.optical_previews.request_bokeh=lambda *args:None
    stop()
    try:
        p=example('Double Gauss study');p.analysis['backend']='cpu';w.replace_document(p);stop()
        w.layout_mode.setCurrentText('3D');view=w.lens_view;view.fit_view();app.processEvents()
        original=w.p.to_dict();hashes={};hit=None
        for mode in ('Solid','Fake Glass','Wire'):
            w.lens_shading.setCurrentText(mode);view.update();app.processEvents()
            if view.rhi_canvas:until(lambda:view.rhi_canvas.failed or view.rhi_canvas.rendered_serial==view.rhi_canvas.frame_serial)
            capture=view.grab();path=out/(mode.lower().replace(' ','-')+'.png');assert capture.save(str(path));hashes[mode]=hashlib.sha256(path.read_bytes()).hexdigest()
            if mode=='Fake Glass':
                triangles,_=view.solid_mesh()
                for point in view.project_world(triangles.mean(1))[::17]:
                    kind,index=view.hit_3d(QPointF(*point))
                    if kind=='surface':hit=index;QTest.mouseClick(view,Qt.LeftButton,pos=QPointF(*point).toPoint());break
                assert hit is not None and hit in view.selection
                assert view.glass_opacity==w.glass_opacity.value()/100
                for opacity in (10,70):w.glass_opacity.setValue(opacity);assert view.glass_opacity==opacity/100
                w.glass_opacity.setValue(25)
        assert len(set(hashes.values()))==3 and w.p.to_dict()==original
        report['checks']['glass_geometry_selection_display_only']=True;report['captures']=hashes
        w.lens_shading.setCurrentText('Fake Glass');view.update();app.processEvents();view.grab().save(str(out/'fake-glass-selected.png'))
        # Entry retains the typed binary value; rendering the text never edits it.
        spin=w.aperture;spin.setValue(.3);line=spin.lineEdit();line.setFocus();app.processEvents();assert spin.text().strip().startswith('0.3')
        exact=.12345678901234567;line.selectAll();QTest.keyClicks(line,str(exact));QTest.keyClick(line,Qt.Key_Return);assert spin.value()==exact
        # A focused field edits text; scrubbing starts from an unfocused field (0.13 behaviour).
        line.clearFocus();w.lens_view.setFocus();app.processEvents()
        stop();initial=spin.value();undo_count=len(w.undo_stack);point=QPointF(line.rect().center())
        mouse(line,QEvent.MouseButtonPress,point);mouse(line,QEvent.MouseMove,point+QPointF(20,0));ordinary=spin.value()
        # On a real display the field recentres the pointer after each move, so
        # later moves are increments from the press point; offscreen they are absolute.
        recentre=bool(spin._scrub and spin._scrub.get('recentre'))
        def at(offset,previous):return point+QPointF(offset-previous if recentre else offset,0)
        # Holding Shift mid-drag re-snaps to the finer grid: no more than half a coarse grid step, never a jump.
        coarse=float((spin.step_size() if spin.adaptive else spin.singleStep()) and spin.scrub_resolution(spin.step_size() if spin.adaptive else spin.singleStep(),False))
        mouse(line,QEvent.MouseMove,at(20,20),Qt.ShiftModifier);assert abs(spin.value()-ordinary)<=coarse/2+1e-12,(spin.value(),ordinary)
        # Shift scrubs ten times finer and lands on the fine scrub grid (0.13 behaviour).
        from decimal import Decimal,ROUND_HALF_EVEN
        base=spin.step_size() if spin.adaptive else spin.singleStep();grid=spin.scrub_resolution(base,True)
        expected=float(((Decimal(repr(float(initial)))+Decimal(22)*Decimal(repr(float(base)))/Decimal(8))/grid).to_integral_value(rounding=ROUND_HALF_EVEN)*grid)
        mouse(line,QEvent.MouseMove,at(40,20),Qt.ShiftModifier);assert abs(spin.value()-expected)<1e-12,(spin.value(),expected)
        mouse(line,QEvent.MouseButtonRelease,point+QPointF(40,0));assert len(w.undo_stack)==undo_count+1;w.undo();assert spin.value()==initial
        mouse(line,QEvent.MouseButtonPress,point);mouse(line,QEvent.MouseMove,point+QPointF(12,0));QTest.keyClick(line,Qt.Key_Escape);assert spin.value()==initial and not w.interacting
        report['checks']['numeric_entry_shift_undo_escape']=True
        # Restore a valid prescription and exercise the modeless optimizer jobs.
        p=example();p.analysis['backend']='cpu';w.replace_document(p);stop();workbench=JitterWorkbench(w);workbench.show()
        settings=workbench.settings();settings.update(evaluations=12,seconds=30,guidance=False,local_models=False,sample_grid=7,validation_grid=25,
                conditions={'fields':[[0,0]],'wavelengths':[.5875618]},goals=[{'type':'rms_spot','target':0,'tolerance':.1}]);workbench.load_settings(settings)
        before=w.p.to_dict();workbench.start();until(lambda:workbench.result is not None and workbench.jobs.drained())
        assert workbench.result.report['apply_allowed'],workbench.result.report['status']
        workbench.grab().save(str(out/'jitter-workbench.png'));(out/'jitter-result.json').write_text(json.dumps(workbench.result.to_dict(),indent=2))
        workbench.help();app.processEvents();assert workbench.help_dialog.list.count()>0;workbench.help_dialog.close()
        workbench.apply_candidate();assert len(w.undo_stack)==1;w.undo();assert w.p.to_dict()==before
        report['checks']['workbench_run_help_apply_undo']=True
        workbench.start();workbench.jobs.cancel('jitter9');until(workbench.jobs.drained);assert not workbench.apply_button.isEnabled()
        report['checks']['workbench_cancel']=True
        # Exercise the visible run controls in the same frozen UI testers receive.
        settings.update(evaluations=256,seconds=30,sample_grid=11,validation_grid=31,local_learning=False)
        workbench.load_settings(settings);workbench.tabs.setCurrentIndex(4);workbench.activateWindow()
        workbench.run_button.setFocus();app.processEvents();QTest.keyClick(workbench.run_button,Qt.Key_Tab)
        assert QApplication.focusWidget() is workbench.saved_button,'Tab did not skip unavailable run controls'
        report['checks']['workbench_run_keyboard_focus']=True
        def pause_when_measured(revision,kind,message):
            if workbench.run_state=='running' and workbench.progress_bar.value()>=6:
                QTest.mouseClick(workbench.cancel_button,Qt.LeftButton)
                assert workbench.run_state=='pausing' and not workbench.resume_button.isEnabled()
                workbench.grab().save(str(out/'jitter-pausing.png'))
        workbench.jobs.signals.progress.connect(pause_when_measured)
        try:
            QTest.keyClick(workbench.run_button,Qt.Key_Space)
            until(lambda:workbench.run_state=='paused' and not workbench.jobs.pending)
        finally:workbench.jobs.signals.progress.disconnect(pause_when_measured)
        assert workbench.resume_button.isEnabled() and not workbench.apply_button.isEnabled()
        request_id,checkpoint=workbench.request.request_id,workbench.checkpoint
        assert checkpoint.is_file() and w.p.to_dict()==before
        workbench.grab().save(str(out/'jitter-paused.png'));workbench.evaluations.setValue(512)
        QTest.mouseClick(workbench.resume_button,Qt.LeftButton)
        assert workbench.request.request_id==request_id and workbench.checkpoint==checkpoint and workbench.evaluations.value()==256
        until(lambda:workbench.result is not None and not workbench.jobs.pending)
        assert workbench.result.report['apply_allowed'] and not workbench.resume_button.isEnabled()
        report['checks']['workbench_pause_resume_original_budget']=True
        for width,height in ((1060,780),(680,640)):
            workbench.resize(width,height);app.processEvents();app.processEvents()
            for button in (workbench.run_button,workbench.cancel_button,workbench.resume_button,workbench.saved_button,
                           workbench.apply_button,workbench.compare_button,workbench.continue_button,workbench.export_button):
                assert button.visibleRegion().boundingRect()==button.rect(),button.text()
            assert workbench.grab().save(str(out/f'jitter-controls-{width}.png'))
        report['checks']['workbench_large_and_constrained_controls']=True
        blocked=out/'checkpoint-is-directory';blocked.mkdir(exist_ok=True);workbench.evaluations.setValue(8)
        workbench.start(checkpoint_path=blocked);until(lambda:workbench.run_state=='failed' and not workbench.jobs.pending)
        assert workbench.run_button.isEnabled() and not workbench.resume_button.isEnabled() and not workbench.apply_button.isEnabled()
        assert workbench.status.text() and workbench.run_hint.text() and w.p.to_dict()==before
        workbench.grab().save(str(out/'jitter-failed.png'));QTest.keyClick(workbench.run_button,Qt.Key_Space)
        until(lambda:workbench.result is not None and not workbench.jobs.pending)
        assert workbench.result.report['apply_allowed'] and w.p.to_dict()==before
        report['checks']['workbench_checkpoint_failure_recovery']=True
        from .runtime import user_directory
        from .ui.jitter_saved import SavedRunsDialog
        picker=SavedRunsDialog(workbench,user_directory());picker.setModal(True);picker.show();app.processEvents()
        assert picker.table.rowCount()>0 and not picker.resume_button.isEnabled() and picker.start_button.isDefault()
        picker.grab().save(str(out/'jitter-saved-runs.png'));QTest.keyClick(picker,Qt.Key_Escape);assert not picker.isVisible()
        from .ui.dialogs import delete_dialog
        delete_dialog(picker);workbench.activateWindow();workbench.saved_button.setFocus();app.processEvents()
        assert workbench.saved_button.hasFocus()
        report['checks']['workbench_saved_runs_escape_and_focus']=True
        workbench.close();stop()
        help_dialog=HelpDialog(w);help_dialog.search.setText('jitter');help_dialog.show();app.processEvents();assert help_dialog.list.count()>0;help_dialog.grab().save(str(out/'optimizer-help.png'));help_dialog.close()
        report['checks']['optimizer_searchable_help']=True
        linear=np.linspace(0,7,8*12*3,dtype=np.float32).reshape(8,12,3)
        save_render(out/'linear-reference.npy',linear,{'raw':True,'desqueeze_applied':1.},exposure=4)
        np.testing.assert_array_equal(np.load(out/'linear-reference.npy',allow_pickle=False),linear)
        w.preview_image.show_array(linear);w.last_image=linear.copy();w.job_failed(w.revision,'render','Numerical aiming failure')
        submitted=w.jobs.identity;w.render_next();w.render_next();assert w.jobs.identity==submitted and np.array_equal(w.preview_image.linear,linear)
        report['checks']['raw_export_last_valid_no_retry_loop']=True
        w.set_blender_preview_paused(True);assert np.array_equal(w.last_image,linear);w.set_blender_preview_paused(False);report['checks']['blender_pause_resume']=True
        visible=[c for c in w.findChildren(RhiCanvas) if c.isVisible()]
        report['rhi']=[{'initialized':c.initialized,'failed':c.failed,'error':c.error,'serial':c.rendered_serial} for c in visible]
        report['checks']['graphics']=backend()=='cpu' or bool(visible) and all(c.initialized and not c.failed for c in visible)
        w.grab().save(str(out/'desktop.png'))
    except Exception as error:
        report['errors'].append(str(error));raise
    finally:
        report['passed']=not report['errors'] and all(report['checks'].values());(out/'desktop.json').write_text(json.dumps(report,indent=2))
        w.dirty=False;w.close();until(lambda:w.jobs.drained() and all(job.drained() for job in w.aux_jobs) and not w.isVisible())
    return report
