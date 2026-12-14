"""Opening, saving, recovery and export commands of the document window."""
import time,copy
from pathlib import Path
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog,QMessageBox,QInputDialog
from .model import example,Project
from .optics import autofocus
from .chart import fitted_width
from . import exchange
from .session import DocumentSession


class FileCommands:
    def new(self):
        if not self.confirm_unsaved(self.new):return
        self.guard(lambda:self.use_startup())

    def new_tab(self):
        self.guard(lambda:self.use_startup(new_tab=True))

    def use_startup(self, new_tab=False, factory=False):
        from .services.startup_file import factory_project
        template = None
        if not factory:
            try:template = self.startup_store.load()
            except (ValueError, OSError) as error:
                self.report_error('Startup file could not be loaded', str(error) + '\nFactory defaults will be used.')
        project = template.project if template is not None else factory_project()
        def adopt():
            if new_tab:self.documents.add(project, dirty=False)
            else:self.replace_document(project, dirty=False)
            self.session.view_state.clear()
            if template is not None:self.workspaces.restore_startup(template.workspace)
            elif factory:self.workspaces.restore_factory()
            self.refresh()
        if new_tab:adopt()
        elif not self.prepare_scene_change(project, adopt):adopt()

    def save_startup_file(self):
        self.flush_pending_edit()
        snapshot = self.session.snapshot()
        workspace = self.workspaces.capture_startup()
        self.jobs.submit(self.revision, 'startup-save',
                         lambda cancel:self.startup_store.save(snapshot.project(), workspace, cancel),
                         exclusive=False, resource='io')
        self.statusBar().showMessage('Saving startup project and workspace…')

    def load_startup_file(self):
        if self.confirm_unsaved(self.load_startup_file):self.guard(lambda:self.use_startup())

    def restore_factory_startup(self):
        if not self.confirm_unsaved(self.restore_factory_startup):return
        def restore():
            if any(kind.split('#',1)[0]=='startup-save' for kind in self.jobs.active):
                self.statusBar().showMessage('Wait for the startup file save to finish before restoring defaults.')
                return
            try:self.startup_store.reset()
            except OSError as error:
                self.report_error('Factory startup could not be restored', error)
                return
            self.use_startup(factory=True)
            self.statusBar().showMessage('Factory startup restored for this session and future launches.',10000)
        self.guard(restore)

    def new_from_example(self):
        if not self.confirm_unsaved(self.new_from_example):return
        def create():
            p=example(self.examples.currentText())
            try:p=autofocus(p,p.preview['distance'])
            except ValueError:pass
            p.preview['chart_width_mm']=fitted_width(p)
            self.replace_document(p,dirty=True)
            # Display exposure follows the first image of the new example.
            self.expose_new_example=self.session.identity
        self.guard(create)
    def open(self):
        path,_=QFileDialog.getOpenFileName(self,'Open optical prescription','','Lens projects (*.lens *.lenspack *.json *.zmx *.txt)')
        if not path:return
        def load():self.persistence.open(self.revision,path);self.statusBar().showMessage('Opening '+Path(path).name+'…')
        if self.confirm_unsaved(load):load()
    def save(self,on_saved=None):
        self.flush_pending_edit()
        target=self.path
        if not target:
            path,_=QFileDialog.getSaveFileName(self,'Save project',self.p.name+'.lens','Lens Studio (*.lens)')
            if not path:return
            target=Path(path)
        snapshot=self.session.snapshot()
        if on_saved:self.save_callbacks[(snapshot.session_id,snapshot.revision)]=on_saved
        self.persistence.save(snapshot,target);self.statusBar().showMessage('Saving '+Path(target).name+'…')
    def save_as(self):
        self.flush_pending_edit()
        start=str(self.path) if self.path else self.p.name+'.lens'
        path,_=QFileDialog.getSaveFileName(self,'Save project as',start,'Lens Studio (*.lens)')
        if not path:return
        snapshot=self.session.snapshot();self.persistence.save(snapshot,Path(path));self.statusBar().showMessage('Saving '+Path(path).name+'…')
    def save_portable(self):
        self.flush_pending_edit()
        path,_=QFileDialog.getSaveFileName(self,'Save portable project',self.p.name+'.lenspack','Portable project (*.lenspack)')
        if path:self.persistence.save(self.session.snapshot(),path,portable=True);self.statusBar().showMessage('Saving portable project…')
    def persistence_done(self,revision,kind,result):
        if self.closing:return
        if kind=='open':
            if revision!=self.revision:self.statusBar().showMessage('Open finished after further edits; current design was preserved.');return
            path,imported=result
            def adopt(project):
                if revision!=self.revision:self.statusBar().showMessage('Current edits preserved; reopen the import to apply it.');return
                self.replace_document(project,path if path.suffix.lower()=='.lens' else None)
                self.statusBar().showMessage('Opened '+Path(str(path)).name)
            if path.suffix.lower() in ('.lens','.json','.lenspack'):adopt(imported.project)
            else:
                from .ui.import_review import ImportReview
                self.import_review_window=ImportReview(self,imported,adopt);self.import_review_window.show()
            return
        receipt=result
        if kind.startswith('save-'):
            current=self.documents.mark_saved(receipt)
            callback=self.save_callbacks.pop((receipt.snapshot.session_id,receipt.snapshot.revision),None)
            self.refresh_ui();self.statusBar().showMessage('Saved '+str(receipt.path)+(' · newer edits remain unsaved' if not current else ''))
            if current and callback:
                def continue_saved():
                    if self.closing:return
                    if self.session.identity==receipt.snapshot.session_id:
                        self.flush_pending_edit()
                        if not self.dirty:
                            callback()
                            return
                    self.statusBar().showMessage('Saved '+receipt.path.name+'. The current document changed; repeat the command to continue.',10000)
                QTimer.singleShot(0,continue_saved)
        elif kind.startswith('portable-'):self.statusBar().showMessage('Saved portable project '+str(receipt.path))
    def persistence_failed(self,revision,kind,error):
        identity=kind.split('-',1)[1] if '-' in kind else self.session.identity
        self.save_callbacks.pop((identity,revision),None)
        operation=kind.split('-')[0]
        self.report_error({'save':'Save failed','portable':'Save failed','open':'Open failed'}.get(operation,'File operation failed'),error)
    def export_reports(self):
        path,_=QFileDialog.getSaveFileName(self,'Export configuration and focus reports',self.p.name+'.pdf','PDF report set (*.pdf)')
        if path:
            p=self.p.clone();self.jobs.submit(self.revision,'export',lambda c:(exchange.write_report_set(p,path,c),path)[1],exclusive=False)
    def export_configurations(self):
        path,_=QFileDialog.getSaveFileName(self,'Export all zoom configurations',self.p.name+'.zmx','Zemax (*.zmx)')
        if path:
            p=self.p.clone()
            self.jobs.submit(self.revision,'export',lambda c:(exchange.write_zmx_configurations(p,path,c),path)[1],exclusive=False)
    def save_recovery(self):
        self.documents.recover()
    def offer_recovery(self):
        candidates=self.recovery.candidates()
        if not candidates:return
        chosen=candidates[0]
        if len(candidates)>1:
            labels=[]
            for path in candidates:
                try:label=Project.load(path).name
                except (ValueError,OSError,KeyError,TypeError):label='Unreadable recovery'
                labels.append(label+' ('+time.strftime('%Y-%m-%d %H:%M',time.localtime(path.stat().st_mtime))+')')
            label,ok=QInputDialog.getItem(self,'Recover work','Choose the session to recover',labels,0,False)
            if not ok:return
            chosen=candidates[labels.index(label)]
        try:name=Project.load(chosen).name
        except (ValueError,OSError,KeyError,TypeError):name='Unreadable recovery'
        saved=time.strftime('%Y-%m-%d %H:%M',time.localtime(chosen.stat().st_mtime))
        box=QMessageBox(QMessageBox.Question,'Recover work',f'"{name}" was not saved before Lens Studio closed. An autosave from {saved} is available.',QMessageBox.NoButton,self)
        restore=box.addButton('Restore',QMessageBox.AcceptRole);discard=box.addButton('Discard autosave',QMessageBox.DestructiveRole);box.addButton('Decide later',QMessageBox.RejectRole)
        try:
            box.exec()
            from shiboken6 import isValid
            if not isValid(box):return
            if box.clickedButton() is restore:
                # The old autosave is removed once the recovered document is saved.
                self.guard(lambda:self.replace_document(Project.load(chosen),dirty=True,recovered_from=chosen))
            elif box.clickedButton() is discard:
                try:chosen.unlink(missing_ok=True)
                except OSError as error:self.statusBar().showMessage('Autosave retained: '+str(error))
        finally:
            from .ui.dialogs import delete_dialog
            delete_dialog(box)
    def export(self):
        path,_=QFileDialog.getSaveFileName(self,'Export design',self.p.name,'Zemax (*.zmx);;Glass catalog (*.agf);;Lens Sim (*.txt);;SVG (*.svg);;PDF (*.pdf);;CSV (*.csv);;DXF (*.dxf);;STEP (*.step)')
        if not path:return
        p=self.p.clone();format=Path(path).suffix.lower()[1:];approximation=[]
        if format=='txt':p,approximation=exchange.approximate_lenssim_materials(p)
        report=exchange.conversion_report(p,'lenssim' if format=='txt' else format)
        report['warnings'] += [f'{r["material"]}: two-term Cauchy approximation; sampled maximum index error {r["sampled_max_index_error"]:.6g} over {r["wavelength_range_um"][0]:g} to {r["wavelength_range_um"][1]:g} µm' for r in approximation]
        if report['errors']:
            box=QMessageBox(QMessageBox.Warning,'Export not possible',f'This design cannot be exported as {format.upper()}.',QMessageBox.Ok,self);box.setDetailedText('\n'.join(report['errors']))
            try:box.exec()
            finally:
                from .ui.dialogs import delete_dialog
                delete_dialog(box)
            return
        if report['warnings']:
            box=QMessageBox(QMessageBox.Question,'Export with limitations',f'{len(report["warnings"])} parts of this design are approximated or not represented in {format.upper()}. Export anyway?',QMessageBox.Yes|QMessageBox.Cancel,self)
            box.setDetailedText('\n'.join(report['warnings']))
            try:
                if box.exec()!=QMessageBox.Yes:return
            finally:
                from .ui.dialogs import delete_dialog
                delete_dialog(box)
        from .services.exports import design
        # The export records the revision of the document it came from.
        import dataclasses
        snapshot=dataclasses.replace(DocumentSession(p).snapshot(),revision=self.revision)
        self.statusBar().showMessage('Exporting '+Path(path).name+'…');self.jobs.submit(self.revision,'export',lambda cancel:design(snapshot,path,approximation,cancel),exclusive=False)
    def export_image(self):
        self.flush_pending_edit()
        from .render_settings import export_preset
        desqueezed = bool(getattr(self, 'export_desqueezed', None) and self.export_desqueezed.isChecked())
        preset = export_preset(self.p, desqueezed=desqueezed)
        width, height = round(preset['width'] * preset['desqueeze']), preset['height']
        path, _ = QFileDialog.getSaveFileName(self, f'Export reference image ({width:,} × {height:,} px)',
                                             self.p.name + '.exr',
                                             'Linear EXR (*.exr);;Linear NumPy reference (*.npy);;PNG (*.png)')
        if not path:
            return
        snapshot = self.session.snapshot()
        from .services.export_queue import render_export
        unit = 'complete frames' if preset.get('work') == 'complete_frame' else 'samples'
        revision = self.revision
        progress = self.jobs.progress_callback(revision, 'export',
                                              lambda count, budget: f'{count:,}/{budget:,} {unit}')
        self.statusBar().showMessage(f'Rendering {width:,} × {height:,} px for export…')
        self.jobs.submit(revision, 'export',
                         lambda cancel: render_export(snapshot, path, preset, cancel, progress), exclusive=False)

    def save_preview_image(self):
        if self.last_image is None or self.image_revision!=self.revision or self.image_generation!=getattr(self,'render_generation' if self.image_source=='render' else 'flare_generation',0):return
        if self.current_preview_report.get('complete') and self.current_preview_report.get('numerical_qualified') is not True:return
        path,_=QFileDialog.getSaveFileName(self,'Save preview image','preview.exr','Linear EXR (*.exr);;Linear NumPy reference (*.npy);;PNG (*.png)')
        if path:
            from .services.persistence import save_render
            image=self.last_image.copy();exposure=self.p.preview.get('exposure',0)
            if getattr(self,'export_desqueezed',None) and self.export_desqueezed.isChecked():
                from .display import desqueeze_image
                image=desqueeze_image(image,self.p.preview.get('desqueeze',1.))
            metadata={'revision':self.image_revision,'source':self.image_source,'estimate':bool(self.current_preview_report.get('estimate')),'scientific_result':False,'display_exposure_EV':exposure,'linear_EXR_exposure_applied':False,'diagnostics':copy.deepcopy(self.current_preview_report),'prescription':self.p.to_dict()}
            metadata['desqueeze_applied']=self.p.preview.get('desqueeze',1.) if self.export_desqueezed.isChecked() else 1.
            metadata['export_size_px'] = [int(image.shape[1]), int(image.shape[0])]
            self.jobs.submit(self.revision,'export',lambda cancel:save_render(path,image,metadata,exposure,cancel),exclusive=False)
    def import_scene(self):
        path,_=QFileDialog.getOpenFileName(self,'Import subject','','glTF (*.glb *.gltf)')
        if not path:return
        from .ui.scene_settings import scene_options
        options=scene_options(self,self.p.preview.get('scene_normalization'))
        if options is None:return
        def load():
            p=self.p.clone();p.preview['scene_path']=str(Path(path).resolve());p.preview['scene_normalization']=options;self.commit(p)
        self.guard(load)
    def export_diagnostics(self):
        from .runtime import export_diagnostics
        path,_=QFileDialog.getSaveFileName(self,'Export diagnostics','LensStudio-diagnostics.zip','ZIP (*.zip)')
        if path:
            backend,reason=self.backend,getattr(self,'backend_reason',None)
            self.jobs.submit(-1,'report-export',lambda cancel:export_diagnostics(path,backend,reason,cancel),exclusive=False)
    def export_wave(self):
        if not getattr(self,'wave_result',None):self.statusBar().showMessage('Calculate wave optics first');return
        path,_=QFileDialog.getSaveFileName(self,'Export PSF and MTF tables','wave.csv','CSV (*.csv)')
        if not path:return
        from .services.exports import wave
        result=self.wave_result;provenance=self.session.results.get('wave_provenance',{})
        self.jobs.submit(-1,'report-export',lambda cancel:wave(path,result,provenance,cancel),exclusive=False)
