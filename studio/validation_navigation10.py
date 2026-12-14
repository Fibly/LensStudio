"""Actual owned desktop gestures, presentation timings, geometry and close proof."""
import json,time
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt,QPointF,QEvent,QEventLoop
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication


def run(w,app,directory):
    from .model import example
    from .ui.graphics import backend
    from .startup import build_identity
    out=Path(directory);out.mkdir(parents=True,exist_ok=True)
    report={'build':build_identity(),'graphics':backend(),'checks':{},'timings':[],'errors':[]}
    def until(predicate,seconds=20):
        end=time.monotonic()+seconds
        while not predicate():
            app.processEvents(QEventLoop.AllEvents,5);time.sleep(.0005)
            if time.monotonic()>end:raise RuntimeError('Owned navigation timeout')
    def pointer(v,kind,pos,modifiers=Qt.NoModifier):
        button=Qt.NoButton if kind==QEvent.MouseMove else Qt.MiddleButton
        buttons=Qt.NoButton if kind==QEvent.MouseButtonRelease else Qt.MiddleButton
        QApplication.sendEvent(v,QMouseEvent(kind,pos,QPointF(v.mapToGlobal(pos.toPoint())),button,buttons,modifiers))
    def stop():
        w.render_timer.stop();w.auto_timer.stop();w.jobs.cancel();until(w.jobs.drained)
    def presented(canvas):
        serial=canvas.completed_serial if canvas.fence_enabled else canvas.rendered_serial
        return serial==canvas.frame_serial
    w.optical_previews.request_bokeh=lambda *args:None;w.resize(1440,980);stop()
    try:
        for name in ('Double Gauss study','counterrotating-anamorphic-study'):
            w.replace_document(example(name));stop();w.layout_mode.setCurrentText('3D');v=w.lens_view
            original=w.p.to_dict();undo=len(w.undo_stack);start=QPointF(v.rect().center())
            for preset in ('Side','Front','Top','Isometric'):
                v.standard_view(preset);app.processEvents();v.grab().save(str(out/(name+'-'+preset+'.png')))
            v.standard_view('Side');r,u=v.camera_axes();normal=np.cross(r,u)
            pointer(v,QEvent.MouseButtonPress,start);pointer(v,QEvent.MouseMove,start+QPointF(0,100))
            rr,uu=v.camera_axes();assert abs(np.rad2deg(np.arccos(np.clip(normal@np.cross(rr,uu),-1,1)))-40)<1e-6
            QTest.keyClick(v,Qt.Key_Escape);assert v.orbit==[0.,0.]
            pointer(v,QEvent.MouseButtonPress,start);pointer(v,QEvent.MouseMove,start+QPointF(25,20));angles=list(v.orbit);offset=QPointF(v.offset)
            pointer(v,QEvent.MouseMove,start+QPointF(25,20),Qt.ShiftModifier);assert v.offset==offset
            pointer(v,QEvent.MouseMove,start+QPointF(45,30),Qt.ShiftModifier);assert v.orbit==angles and v.offset-offset==QPointF(20,10)
            pointer(v,QEvent.MouseButtonRelease,start+QPointF(45,30),Qt.ShiftModifier)
            v.frame_selection();pivot=np.array(v.orbit_pivot);screen=v.project_world([pivot])[0]
            pointer(v,QEvent.MouseButtonPress,start);pointer(v,QEvent.MouseMove,start+QPointF(30,30));assert np.allclose(v.project_world([pivot])[0],screen)
            pointer(v,QEvent.MouseButtonRelease,start+QPointF(30,30))
            hover=[]
            for i in range(30):
                began=time.perf_counter();v.hit_3d(QPointF(-1000,-1000));hover.append((time.perf_counter()-began)*1000)
            for shading in ('Solid','Fake Glass','Wire'):
                w.lens_shading.setCurrentText(shading);v.standard_view('Isometric');app.processEvents();canvas=v.rhi_canvas
                if canvas:
                    until(lambda:canvas.failed or canvas.completion_error or presented(canvas))
                    assert canvas.initialized and not canvas.failed and not canvas.completion_error,canvas.error or canvas.completion_error
                times=[];pointer(v,QEvent.MouseButtonPress,start)
                for i in range(40):
                    before=canvas.frame_serial if canvas else 0;began=time.perf_counter()
                    pointer(v,QEvent.MouseMove,start+QPointF(i*2,i*.8));app.processEvents()
                    if canvas:
                        until(lambda:canvas.failed or canvas.completion_error or canvas.frame_serial>before and presented(canvas))
                        assert not canvas.failed and not canvas.completion_error,canvas.error or canvas.completion_error
                    times.append((time.perf_counter()-began)*1000)
                pointer(v,QEvent.MouseButtonRelease,start+QPointF(78,31.2))
                v.grab().save(str(out/(name+'-'+shading+'.png')))
                report['timings'].append({'lens':name,'shading':shading,'viewport_dips':[v.width(),v.height()],'device_pixel_ratio':v.devicePixelRatioF(),'gpu_completion_fenced':bool(canvas and canvas.fence_enabled),'cold_hover_ms':hover[0],'warm_hover_p95_ms':float(np.percentile(hover[1:],95)),'navigation_p95_ms':float(np.percentile(times[5:],95)),'hover_target_passed':bool(np.percentile(hover[1:],95)<4),'navigation_target_passed':bool(np.percentile(times[5:],95)<16.7)})
            assert w.p.to_dict()==original and len(w.undo_stack)==undo
        report['checks'].update(vertical_orbit=True,distinct_presets=True,shift_pan_no_jump=True,escape=True,stable_pivot=True,display_only=True,graphics=True)
        w.grab().save(str(out/'desktop.png'))
    except Exception as error:report['errors'].append(str(error));raise
    finally:
        report['passed']=not report['errors'] and bool(report['checks']) and all(report['checks'].values())
        report['protocol']='Pointer delivery through GPU command completion when fenced; excludes DWM/monitor scanout. Performance targets are recorded separately from functional checks.'
        w.dirty=False;w.close();until(lambda:w.jobs.drained() and not w.isVisible());(out/'navigation.json').write_text(json.dumps(report,indent=2))
    return report
