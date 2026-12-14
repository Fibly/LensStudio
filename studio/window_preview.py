"""Live drafts, complete frames and sampled imported-scene rendering."""
import time
import numpy as np
from PySide6.QtCore import QTimer
from .render import balanced_sample_budget
from .chart import preview_dimensions

DRAFT_MAX_HZ=45.

class PreviewControl:
    PREVIEW_JOBS=('render','draft','flare','flare_fast','flare_refine','flare_physical','bokeh')
    SNAPSHOT_JOBS=('export','report-export','imaging_report','comparison','batch','reference_training','doctor','scene','startup-save')
    def _preview_state(self):
        keys=('last_image','image_revision','image_source','image_generation','sample','accum','current_preview_report',
              'fast_complete_generation','render_generation','flare_generation','flare_request','flare_accum','flare_mean','flare_pass','render_error_generation')
        keys += ('frame_complete_generation', 'flare_complete_generation', 'flare_stopped_generation', 'flare_error_generation')
        state={key:getattr(self,key) for key in keys if hasattr(self,key)}
        state['revision']=self.revision;state['badge']=self.preview_image.badge;state['status']=self.preview_status.text()
        state['can_save']=self.save_image_button.isEnabled()
        state['feedback']=(self.preview_image.text(), not self.preview_retry.isHidden(), self.preview_status.toolTip())
        return state
    def begin_interaction(self):
        """Start a live gesture. The current image stays on screen until the
        first draft arrives, and is restored if the gesture changes nothing."""
        if self.interacting:return
        self.interaction_restore=self._preview_state()
        self.interacting=True;self.interaction_generation+=1;self.interaction_start=self.interaction_generation;self.draft_shown_generation=self.interaction_generation-1
        self.lens_view.live_drafts=True
        self.interaction_base=self.p.clone();self.interaction_candidate=None
        # A gesture belongs to the document it started in.
        self.interaction_session=self.session.identity
        self.jobs.cancel('render');self.render_busy=False;self.render_job_id=None;self.render_generation=getattr(self,'render_generation',0)+1
        self.draft_next_start=0.
        for kind in ('flare','flare_fast','flare_refine','flare_physical','bokeh'):self.jobs.cancel(kind)
        self.flare_generation=getattr(self,'flare_generation',0)+1;self.flare_request=getattr(self,'flare_request',0)+1
    def update_draft(self,p):
        """Queue the newest candidate. A running draft is never cancelled: it
        finishes and the newest pending candidate is drawn next, so continuous
        input cannot starve the preview."""
        if not self.interacting:self.begin_interaction()
        # Candidates are replaced, never mutated, so the copy for the worker is
        # taken when a draft starts rather than on every move.
        self.interaction_generation+=1;self.interaction_candidate=p;self.draft_pending=(self.interaction_generation,p)
        self.schedule_draft()
        # The inspector follows the gesture at up to 20 Hz, always ending on the newest candidate.
        timer=getattr(self,'draft_sync_timer',None)
        if timer is None:
            timer=self.draft_sync_timer=QTimer(self);timer.setSingleShot(True);timer.setInterval(50);timer.timeout.connect(self._sync_draft_inspector)
        if timer.isActive():self.draft_sync_waiting=True
        else:self.draft_sync_waiting=False;self.sync_selection(p);timer.start()
    def _sync_draft_inspector(self):
        if self.interacting and getattr(self,'draft_sync_waiting',False) and self.interaction_candidate is not None:
            self.draft_sync_waiting=False;self.sync_selection(self.interaction_candidate);self.draft_sync_timer.start()
    def schedule_draft(self):
        if self.blender_preview_paused or not self.interacting or self.draft_busy or self.draft_pending is None:return
        import math
        delay=max(0,math.ceil((self.draft_next_start-time.monotonic())*1000))
        if not self.draft_timer.isActive():self.draft_timer.start(delay)
    def render_draft(self):
        if self.blender_preview_paused or not self.interacting or self.draft_busy or self.draft_pending is None:return
        if time.monotonic()<self.draft_next_start:self.schedule_draft();return
        self.draft_next_start=time.monotonic()+1/DRAFT_MAX_HZ
        generation,p=self.draft_pending;p=p.clone()
        # Fast numeric scrubs update the layout once per dispatched draft; canvas
        # gestures already update it while handling their motion.
        self.draft_pending=None;gpu=self.gpu;scene=self.mesh_scene;self.draft_busy=True;fast=self.fast_mode
        # Bound live work independently from output resolution. Finishing
        # the gesture always submits the full configured image.
        edge=320
        if p.preview['scene']=='Flare bench':
            edge=192 if len(p.surfaces)>8 else 320
        elif p.preview['scene']=='Bokeh lights':
            edge=192
        width,height=preview_dimensions(p,min(max(preview_dimensions(p)),edge))
        diagnostics=p.preview['scene']=='Flare bench';service=self.preview_service
        def work(cancel):
            return generation,service.draft(p,width,height,cancel,fast=fast,gpu=gpu,scene=scene,diagnostics=diagnostics,prepare=True)
        self.draft_job_id=self.jobs.submit(self.revision,'draft',work)
        if self.fast_mode and not self.lens_view.gesture:self.lens_view.set_project(p)
    def end_interaction(self):
        # An ended gesture has no candidate left to commit.
        self.interacting=False;self.interaction_candidate=None;self.interaction_generation+=1;self.draft_pending=None;self.draft_timer.stop();self.jobs.cancel('draft')
        self.lens_view.live_drafts=False
        if getattr(self,'draft_sync_timer',None) is not None:self.draft_sync_timer.stop();self.draft_sync_waiting=False
    def commit_interaction(self,p):
        self.interaction_restore=None;self.end_interaction();self.guard(lambda:self.commit(p))
    def cancel_interaction(self):
        restore=getattr(self,'interaction_restore',None);shown=getattr(self,'draft_shown_generation',0)>=getattr(self,'interaction_start',1)
        self.interaction_restore=None;self.end_interaction();self.refresh()
        if restore is not None and restore['revision']==self.revision and (not shown or restore.get('last_image') is not None):
            # Nothing changed: keep accumulated samples and the converged image.
            for key,value in restore.items():
                if key not in ('revision','badge','status','can_save','feedback'):setattr(self,key,value)
            self.render_busy=False;self.render_job_id=None
            self.save_image_button.setEnabled(restore['can_save']);self.commands['save_image'].setEnabled(restore['can_save'])
            if shown and self.last_image is not None:
                # The moving overlay belongs to the discarded candidate.
                # Put back the same ghosts and source marker as the image.
                if self.image_source=='flare':
                    self.flare_tools.accept(self.ghost_metrics,self.current_preview_report)
                self.preview_image.show_array(self.last_image,normalize=self.image_source=='flare',exposure=self.p.preview.get('exposure',0))
            self.preview_image.badge=restore['badge']
            placeholder, retry, detail = restore['feedback']
            self.preview_feedback(placeholder, retry)
            self.set_preview_status(restore['status'], detail)
            self.preview_image.update()
            self.resume_preview()
            return
        self.restart_render()
        if self.p.preview['scene']=='Flare bench':self.compute_flare()
    def resume_preview(self,restart_flare=False):
        """Continue whichever preview refinement was interrupted."""
        if self.closing or self.blender_preview_paused:return
        if self.p.preview['scene']=='Flare bench':
            generation=getattr(self,'flare_generation',0)
            if not restart_flare and getattr(self,'flare_stopped_generation',None)==generation:return
            if not restart_flare and getattr(self,'flare_error_generation',None)==generation:return
            pending=any(kind in getattr(self.jobs,'active',{}) for kind in ('flare_fast','flare_refine','flare_physical'))
            if not pending and (restart_flare or self.last_image is None or getattr(self,'flare_complete_generation',None)!=generation):self.compute_flare(getattr(self,'flare_selected',None))
        else:QTimer.singleShot(0,self.render_next)
    def present_render(self):
        now=time.monotonic()
        if self.sample==1 or self.sample>=balanced_sample_budget(self.p) or now-self.last_present>=1/30:
            self.preview_image.show_array(self.last_image,exposure=self.p.preview.get('exposure',0));self.last_present=now;self.presented_source=self.last_image
            self.current_preview_report.setdefault('stage_ms',{})['presentation_cpu']=self.preview_image.last_present_ms
    def invalidate_image(self):
        self.last_image=None;self.image_revision=None;self.image_source=None;self.image_generation=None
        self.save_image_button.setEnabled(False);self.commands['save_image'].setEnabled(False)
        self.preview_image.badge='Paused · Blender Rendered viewport' if self.blender_preview_paused else 'Updating · previous image';self.preview_image.update()
        self.preview_feedback('Rendering current design…')

    def preview_feedback(self, placeholder, retry=False):
        """Keep empty canvas, header badge and retry action in sync."""
        if self.preview_image.image_size().isEmpty():
            self.preview_image.setText(placeholder)
        self.preview_retry.setVisible(retry)
        area = self.workspaces.bundle_area('image.render')
        if area is not None:
            area.refresh_status()

    def restart_preview(self):
        if self.p.preview['scene'] == 'Flare bench':
            self.compute_flare(getattr(self, 'flare_selected', None))
        else:
            self.restart_render()
    def publish_image(self,image,source,generation):
        # Published frames are immutable; presentation shares them without copying.
        if isinstance(image,np.ndarray) and image.dtype==np.float32:image.setflags(write=False)
        self.last_image=image;self.image_revision=self.revision;self.image_source=source;self.image_generation=generation
        self.save_image_button.setEnabled(True);self.commands['save_image'].setEnabled(True)
    def present_complete_frame(self,image,report,generation,*,source='render',metrics=None):
        """Accept one immutable frame without sample averaging or changing qualification."""
        if report.get('complete') is not True:raise RuntimeError('The requested frame did not complete')
        self.current_preview_report=report
        label='Fast' if report.get('quality')=='fast' else 'Final'
        resolved=report.get('numerical_qualified') is True
        note=label+' · '+('complete' if resolved else 'accuracy unresolved')
        detail=f'{report.get("rays",0):,} traced rays · {report.get("elapsed_ms",0):.0f} ms'
        detail+='\nBackend: '+str(report.get('backend','unknown'))
        detail+='\nPixel response: '+str(report.get('pixel_response') or 'pixel-area average')
        if report.get('sample_count'):detail+=f"\n{report['sample_count']:,} samples across all wavelengths"
        if report.get('frame_cache_hit'):detail+='\nReused the unchanged validated frame.'
        if report.get('fallback_reason'):detail+='\n'+str(report['fallback_reason'])
        if not resolved:
            detail+='\nTransport or integration remains unresolved. '+('Use Final to refine more closely.' if label=='Fast' else 'Final has reached its current accuracy limit. Export is disabled.')
            limits=report.get('unresolved') or {}
            pending=[str(name).replace('_',' ')+': '+str(count) for name,count in limits.items() if count]
            if pending:detail+='\nUnresolved: '+', '.join(pending)
        if source=='flare':
            self.flare_complete_generation=generation;self.flare_pass=1
            self.ghost_metrics=metrics or []
            self.flare_panel.set_progress(note,1,1)
            self.queue_path_table(self.ghost_metrics)
            self.flare_tools.accept(self.ghost_metrics,report)
            self.publish_image(image,'flare',generation)
            self.preview_image.show_array(image,True,exposure=self.p.preview.get('exposure',0))
            self.presented_source=self.last_image
        else:
            self.frame_complete_generation=generation
            if report.get('quality')=='fast':self.fast_complete_generation=generation
            self.render_busy=False;self.render_job_id=None;self.sample=report.get('sample_count',1);self.accum=None
            self.publish_image(image,'render',generation);self.present_render()
            if getattr(self,'expose_new_example',None)==self.session.identity:self.expose_example()
        if not resolved:
            self.save_image_button.setEnabled(False);self.commands['save_image'].setEnabled(False)
        self.preview_image.badge=''
        self.preview_feedback('')
        self.set_preview_status(note,detail)
    def set_blender_preview_paused(self,paused):
        if self.closing or paused==self.blender_preview_paused:return
        self.blender_preview_paused=paused
        if paused:
            self._blender_resume_timer=self.render_timer.isActive()
            self._blender_pause_image=(self.revision,self.preview_image.badge,self.preview_status.text())
            self.render_timer.stop();self.draft_timer.stop()
            for kind in ('render','draft','flare','flare_fast','flare_refine','flare_physical','bokeh'):self.jobs.cancel(kind)
            self.render_busy=False;self.render_job_id=None;self.draft_busy=False;self.draft_job_id=None
            self.show_blender_pause()
        else:
            revision,badge,status=self._blender_pause_image
            self.preview_image.badge=badge if revision==self.revision else 'Updating · previous image'
            self.preview_status.setText(status if revision==self.revision else 'Updating current design…');self.preview_image.update()
            if self._blender_resume_timer:self.render_timer.start(1000)
            if self.interacting:self.schedule_draft();return
            if hasattr(self,'optical_previews'):QTimer.singleShot(0,self.optical_previews.request_bokeh)
            if self.p.preview['scene']=='Flare bench' and hasattr(self,'_paused_flare_request'):
                selected=self._paused_flare_request;del self._paused_flare_request;self.compute_flare(selected)
            else:self.resume_preview(restart_flare=revision!=self.revision)
            self.statusBar().showMessage('Blender preview pause ended. Local preview resumed.',5000)
    def show_blender_pause(self):
        self.preview_image.badge='Paused · Blender Rendered viewport';self.preview_image.update()
        self.preview_status.setText('Preview paused while the connected Blender viewport is Rendered')
        self.preview_feedback('Preview paused while Blender is rendering.')
    def stop_render(self):
        """Cancel current work; keep the last completed image visible."""
        self.jobs.cancel('render');self.render_busy=False;self.render_job_id=None
        self.render_stopped_generation=getattr(self,'render_generation',0)
        self.preview_image.badge = 'Stopped'
        self.preview_image.update()
        self.preview_feedback('Image stopped', retry=True)
        from .render_settings import complete_frame_scene
        self.preview_status.setText('Stopped. Restart image to calculate again.' if complete_frame_scene(self.p)
                                   else f'Stopped at {self.sample} samples. Restart image to continue.')
    def resume_hidden_render(self):
        if getattr(self,'render_paused_hidden',False):self.render_next()
    def restart_render(self):
        self.render_stopped_generation=None
        self.jobs.cancel('render');self.render_busy=False;self.render_job_id=None;self.sample=0;self.accum=None;self.current_preview_report={}
        self.render_generation=getattr(self,'render_generation',0)+1;self.invalidate_image()
        self.frame_complete_generation=None
        self.preview_status.setText('Updating current design…');self.render_error_generation=None
        if self.blender_preview_paused:self.show_blender_pause()
        elif hasattr(self,'render_timer'):QTimer.singleShot(0,self.render_next)
    def toggle_fast_mode(self):
        """Fast quality; content (image or flare) is unchanged."""
        from .preview_state import transition
        if self.p.preview.get('mode')!='Fast preview' or self.p.preview.get('scene_path'):self.commit(transition(self.p,fast=True))
        self.sync_preview_controls()
    def select_reference_mode(self):
        from .preview_state import transition
        if self.p.preview.get('mode')!='Physical reference':self.commit(transition(self.p,fast=False))
        self.sync_preview_controls()
    def show_image_mode(self):
        from .preview_state import transition
        if self.p.preview['scene']=='Flare bench':self.commit(transition(self.p,flare=False))
        self.sync_preview_controls()
    def open_flare(self):
        """Flare is a mode of the image preview: the frame is shown there once and
        its settings and paths are in the inspector's Flare section."""
        from .preview_state import transition
        if self.p.preview['scene']=='Flare bench':self.sync_preview_controls();return
        self.commit(transition(self.p,flare=True))
        # The flare frame shows in an Image area; its settings and paths are in Properties > Flare.
        if not self.workspaces.editor_visible('image.render'):self.reveal_image('render')
        from .ui.areas import tree
        if self.workspaces.find_area('properties') or any(
                key == 'properties' for leaf in tree.leaves(self.workspaces.workspace().tree) for key, _ in leaf.tabs):
            self.reveal_properties('flare')
        self.compute_flare()
        self.sync_preview_controls()
    def auto_exposure(self):
        """Display exposure that maps the bright end of the image near white."""
        image=self.preview_image.linear
        if image is None:self.statusBar().showMessage('No image to measure yet.',4000);return
        luminance=image[...,:3].mean(axis=-1) if image.ndim==3 else image
        values=luminance[np.isfinite(luminance)&(luminance>0)]
        if not values.size:self.statusBar().showMessage('The image has no light to measure.',4000);return
        # The 99.5th percentile lands at 1.5 linear before the display tone curve.
        # Whole third stops, computed in double precision so the value is exactly n/3.
        ev=min(32.,max(-32.,round(float(np.log2(1.5/float(np.percentile(values,99.5))))*3)/3))
        self.image_exposure.setValue(ev)
    def sync_preview_controls(self):
        flare=self.p.preview['scene']=='Flare bench';fast=self.p.preview.get('mode','Fast preview')=='Fast preview' and not (self.p.preview.get('scene_path') and not flare)
        for key,checked in [('show_image',not flare),('flare',flare),('fast_mode',fast),('reference_mode',not fast)]:
            self.commands[key].blockSignals(True);self.commands[key].setChecked(checked);self.commands[key].blockSignals(False)
        # An imported scene renders with Reference only.
        self.commands['fast_mode'].setEnabled(flare or not self.p.preview.get('scene_path'))
    def render_next(self):
        if self.closing or self.blender_preview_paused or self.interacting or self.p.preview['scene']=='Flare bench':return
        # No Image area shows the render: wait until one does (the view's shown signal resumes).
        # A minimised window keeps its widgets visible, so its state is checked too.
        if not self.preview_image.isVisible() or self.preview_image.window().isMinimized():self.render_paused_hidden=True;return
        self.render_paused_hidden=False
        if getattr(self,'render_stopped_generation',None)==getattr(self,'render_generation',0):return
        if self.render_busy or self.sample>=balanced_sample_budget(self.p):return
        generation=getattr(self,'render_generation',0)
        if getattr(self,'frame_complete_generation',None)==generation:return
        if self.render_error_generation==generation:return
        fast=self.fast_mode and self.mesh_scene is None
        if fast and self.fast_complete_generation==generation:return
        p=self.p.clone();width,height=preview_dimensions(p);sample=self.sample;scene=self.mesh_scene;gpu=self.gpu
        snapshot=self.session.snapshot(calculation_only=True)
        self.render_busy=True
        self.preview_feedback('Rendering current design…')
        self.preview_status.setText('Calculating '+('Fast' if fast else 'Final')+' image…')
        def work(cancel):
            frame,failed,reason=self.preview_service.render(snapshot,width,height,sample,cancel,fast=fast,gpu=gpu,scene=scene)
            if isinstance(frame,tuple) and frame[1].get('complete'):
                from .display import prepare_preview
                frame=prepare_preview(frame)
            return generation,frame,failed,reason
        self.render_job_id=self.jobs.submit(self.revision,'render',work)
    def compute_flare(self,selected=None):
        if self.closing:return
        if isinstance(selected,bool):selected=None
        if self.blender_preview_paused:self._paused_flare_request=selected;self.show_blender_pause();return
        self.flare_request=getattr(self,'flare_request',0)+1
        p=self.p.clone();self.flare_generation=getattr(self,'flare_generation',0)+1;generation=self.flare_generation
        for kind in ('flare_fast','flare_refine','flare_physical'):self.jobs.cancel(kind)
        revision=self.revision;session=self.session.identity
        self.invalidate_image();self.flare_accum=None;self.flare_mean=None;self.flare_pass=0;self.flare_selected=selected;self.preview_status.setText('Preparing flare preview…')
        self.flare_complete_generation=None;self.flare_stopped_generation=None;self.flare_error_generation=None
        import time
        self.flare_started=time.monotonic();self.flare_panel.stop.setEnabled(True)
        fast=p.preview['mode']=='Fast preview'
        self.flare_panel.set_progress(('Fast' if fast else 'Final')+' · calculating reflection paths…')
        gpu=self.gpu
        snapshot=self.session.snapshot(calculation_only=True)
        def render(cancel):
            from .services.preview import flare_metrics
            result,failed,reason=self.preview_service.render(snapshot,*preview_dimensions(p),0,cancel,
                                                             fast=fast,gpu=gpu,selected=selected)
            image,report=result
            report['generation']={**report.get('generation',{}),'session_id':session,'revision':revision,'request':generation}
            if cancel.is_set():raise InterruptedError('Flare calculation cancelled')
            from .display import prepare_preview
            image,metrics,report=prepare_preview((image,flare_metrics(report),report))
            return generation,(image,metrics,failed,reason,report)
        self.jobs.submit(revision,'flare_physical',render)
    def stop_flare(self):
        """Cancel flare work and retain the last completed image on screen."""
        # A queued start from a recent edit is withdrawn as well as running work.
        self.flare_generation=getattr(self,'flare_generation',0)+1;self.flare_request=getattr(self,'flare_request',0)+1
        for kind in ('flare','flare_fast','flare_refine','flare_physical'):self.jobs.cancel(kind)
        self.flare_stopped_generation=self.flare_generation
        self.preview_image.badge = 'Stopped'
        self.preview_image.update()
        self.preview_feedback('Flare stopped', retry=True)
        self.set_preview_status('Flare stopped. Restart image to recalculate.')
        self.flare_panel.set_progress('Stopped. Recalculate to try again.',0,1)
        self.flare_panel.progress_bar.hide();self.flare_panel.stop.setEnabled(False)
    def schedule_flare_refinement(self,generation):
        """Compatibility entry: the selected Fast tolerance now completes in one frame."""
        return
    def next_flare_pass(self,generation):
        if self.closing or self.blender_preview_paused or generation!=getattr(self,'flare_generation',0):return
        self.compute_flare(getattr(self,'flare_selected',None))
    def retire_gpu(self,gpu,reason):
        """A device failure disables rendering. Workers holding the
        old context finish before it is released."""
        self.gpu=None;self.backend='GPU unavailable';self.backend_reason=reason;self.retired_gpus.append(gpu)
