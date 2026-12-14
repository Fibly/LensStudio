"""Owned desktop-runtime checks, also executable from the frozen tester build."""
import json,time
from pathlib import Path
import numpy as np
from PySide6.QtCore import QEventLoop,Qt


def run(window,app,directory,*,performance=True):
    from .model import example
    from .ui.graphics import backend
    from .ui.help import HelpDialog
    from .focal_surface import calculate
    from .startup import build_identity
    out=Path(directory);out.mkdir(parents=True,exist_ok=True);w=window
    import os
    errors=[];report={'build':build_identity(),'graphics':backend(),'requested_graphics':os.environ.get('LENSSTUDIO_GRAPHICS'),'checks':{},'performance':[]}
    def until(predicate,seconds=30):
        end=time.monotonic()+seconds
        while not predicate():
            app.processEvents(QEventLoop.AllEvents,10);time.sleep(.001)
            if time.monotonic()>end:raise RuntimeError('Desktop validation timeout')
        app.processEvents()
    original_bokeh=w.optical_previews.request_bokeh;w.optical_previews.request_bokeh=lambda *args:None
    w.render_timer.stop();w.auto_timer.stop();w.jobs.cancel();until(w.jobs.drained)
    try:
        w.layout_mode.setCurrentText('3D');w.lens_view.fit_view();app.processEvents()
        w.lens_view.grab().save(str(out/'solid-3d.png'))
        from PySide6.QtTest import QTest
        view=w.lens_view;from PySide6.QtCore import QPoint
        orbit=list(view.orbit);point=QPoint(100,100)
        QTest.mousePress(view,Qt.MiddleButton,pos=point);QTest.mouseMove(view,point+QPoint(24,12));QTest.mouseRelease(view,Qt.MiddleButton,pos=point+QPoint(24,12));assert view.orbit!=orbit
        report['checks']['solid_orbit']=True
        from .preview_state import transition
        p=transition(w.p,scene='Depth study',fast=False);w.replace_document(p)
        w.open_flare();w.show_image_mode();assert w.p.preview['scene']=='Depth study' and not w.fast_mode
        w.commands['fast_mode'].trigger();assert w.fast_mode
        report['checks']['preview_restoration']=True
        w.jobs.cancel();until(w.jobs.drained)
        w.optical_previews.request_bokeh=original_bokeh
        p=example();p.analysis['backend']='cpu' if not w.gpu else 'cuda';w.replace_document(p)
        focal=calculate(p,grid=3,pupil_grid=17,limits=[5.,4.])
        # The bokeh view is an Image area in Bokeh mode, opened in its own window for the capture.
        area=w.reveal_image('bokeh');manager=w.workspaces;manager.pop_out(area.uid) if area is not None and area.uid in manager.view.areas else None
        from PySide6.QtWidgets import QWidget;holder=QWidget.window(w.optical_previews);holder.resize(1000,860);w.optical_previews.accept_surface(focal);w.optical_previews.tabs.setCurrentIndex(1);w.optical_previews.directional.setChecked(True)
        until(lambda:'bokeh' not in w.jobs.active)
        app.processEvents();holder.grab().save(str(out/'focal-surface.png'))
        (out/'focal-surface.json').write_text(json.dumps(focal,indent=2));report['checks']['focal_surface_and_linked_bokeh']=w.optical_previews.sensor_image.linear is not None and w.optical_previews.best_image.linear is not None
        help_dialog=HelpDialog(w);help_dialog.search.setText('desqueeze');help_dialog.show();app.processEvents();assert help_dialog.list.count()>0;help_dialog.grab().save(str(out/'help.png'));help_dialog.close()
        report['checks']['offline_help']=True
        for window in list(manager.area_windows):window.close()
        app.processEvents();w.optical_previews.request_bokeh=lambda *args:None
        completed=[None];canvas=w.preview_image.rhi_canvas;minimum_serial=[-1]
        def submitted():
            if w.last_image is not None and canvas.frame_completed(w.preview_image.display_frame,minimum_serial[0]):completed[0]=w.image_generation
        if canvas:canvas.frameSubmitted.connect(submitted)
        cases=[(name,example(name)) for name in ('Zoom study','Double Gauss study')]
        if performance and os.environ.get('LENSSTUDIO_STRESS_PRESETS')=='1':
            from .library import lenssim_folders
            from .importing import import_project
            import hashlib
            folders=lenssim_folders();folder=next((p for p in folders if '5.2' in str(p)),folders[0]);report['installed_presets']=[]
            for name in ('18-200mm f3.5 Samsung ED OIS.txt','70-210mm f2.8 Sigma APO Zoom.txt',
                         '24mm f2.8 1.332x Super wide-angle large aperture anamorphic lens.txt','24mm f1.8 Sigma EX DG Aspherical Macro.txt'):
                path=folder/name;began=time.perf_counter();p=import_project(path).project;cases.append((path.stem,p))
                report['installed_presets'].append({'name':name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'surfaces':len(p.surfaces),'import_ms':(time.perf_counter()-began)*1000})
        runs=max(1,min(10,int(os.environ.get('LENSSTUDIO_PERF_RUNS','1'))));frames=max(2,min(1000,int(os.environ.get('LENSSTUDIO_PERF_FRAMES','31'))))
        for run_index,(name,prescription) in [(r,c) for r in range(runs) for c in cases]:
            for compute in (tuple(os.environ.get('LENSSTUDIO_PERF_COMPUTE','cuda,optix').split(',')) if performance and w.gpu else ('cpu',)):
                p=prescription.clone();p.preview.update(scene='Flare bench',mode='Fast preview',flare_refinement=0,flare_backend=compute,flare_width=1280 if performance else 96,flare_height=720 if performance else 64)
                load_start=time.perf_counter();w.replace_document(p);w.layout_mode.setCurrentText('3D');document_load_ms=(time.perf_counter()-load_start)*1000
                times=[];solver_times=[];presentation_times=[]
                for index in range(frames if performance else 1):
                    q=w.p.clone();q.preview['light_x']=.1+index*.0007;completed[0]=None;minimum_serial[0]=canvas.frame_serial if canvas else -1;start=time.perf_counter();w.commit(q);w.compute_flare();generation=w.flare_generation
                    until(lambda:w.last_image is not None and w.image_generation==generation and (completed[0]==generation if canvas and not canvas.failed else True),seconds=60)
                    times.append((time.perf_counter()-start)*1000)
                    solver_times.append(w.current_preview_report.get('stage_timings',{}));presentation_times.append({'primary_ms':w.preview_image.last_present_ms,'inspector_ms':None,
                        'overlay_ms':getattr(w.preview_image,'last_overlay_ms',None),'rhi_prepare_ms':getattr(canvas,'last_prepare_ms',None),'rhi_commands_ms':getattr(canvas,'last_commands_ms',None),'linear_upload_bytes':getattr(canvas,'last_upload_bytes',0),
                        'gpu_completion_fenced':bool(canvas and canvas.fence_enabled),'gpu_completion_ms':getattr(canvas,'last_completion_ms',None),'completion_error':getattr(canvas,'completion_error',None)})
                    presentation_times[-1]['uploaded_frame_matches']=bool(canvas and canvas.frame_completed(w.preview_image.display_frame,minimum_serial[0]))
                    presentation_times[-1]['worker_pack_ms']=getattr(getattr(w.last_image,'display_frame',None),'preparation_ms',None)
                row={'lens':name,'backend':compute,'resolution':[p.preview['flare_width'],p.preview['flare_height']],'paths':w.current_preview_report.get('paths'),'grid':w.current_preview_report.get('grid'),'cold_ms':times[0],'warm_p50_ms':float(np.median(times[1:] or times)),'warm_p95_ms':float(np.percentile(times[1:] or times,95)),'frame_ms':times,'target_33ms_passed':bool(performance and np.percentile(times[1:],95)<=33)}
                row['solver_stage_ms']=solver_times;row['presentation_ms']=presentation_times;row['document_load_ms']=document_load_ms
                row['run']=run_index
                report['performance'].append(row);print(json.dumps({k:v for k,v in row.items() if k not in ('solver_stage_ms','presentation_ms','frame_ms')}),flush=True)
                w.grab().save(str(out/(name.replace(' ','-')+'-'+compute+'.png')))
        canvases=[child for child in w.findChildren(type(canvas))] if canvas else []
        report['rhi']=[{'initialized':child.initialized,'failed':child.failed,'error':child.error} for child in canvases if child.isVisible()]
        report['checks']['graphics']=all(not item['failed'] and item['initialized'] for item in report['rhi']) if canvas else backend()=='cpu'
        before=w.p.to_dict();w.set_blender_preview_paused(True);assert w.p.to_dict()==before and w.last_image is not None;w.set_blender_preview_paused(False)
        report['checks']['blender_pause_resume']=True
        from .services.resources import BUDGET
        report['gpu_scheduler']=BUDGET.gpu.stats()
        report['job_timings']=list(getattr(w.jobs,'timings',[]))
        if os.environ.get('LENSSTUDIO_ACCEPTANCE14')=='1':
            from .validation_performance14 import run as concurrent_acceptance
            report['concurrency_export']=concurrent_acceptance(w,app,out)
            report['checks']['concurrency_and_linear_export']=report['concurrency_export']['passed']
    except Exception as error:
        errors.append(str(error));raise
    finally:
        report['errors']=errors;report['passed']=not errors and all(report['checks'].values());(out/'desktop.json').write_text(json.dumps(report,indent=2))
        w.optical_previews.request_bokeh=lambda *args:None;w.dirty=False;w.close();until(lambda:w.jobs.drained() and not w.isVisible())
    return report
