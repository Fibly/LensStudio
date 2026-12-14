from .runtime import app_settings
import sys,json,copy,os
from pathlib import Path
import numpy as np
from PySide6.QtCore import Qt,QTimer,QPointF,Signal,QRectF,QSettings,QSize,QEvent
from PySide6.QtGui import QColor,QPainter,QPen
from PySide6.QtWidgets import QApplication,QMainWindow,QWidget,QVBoxLayout,QLabel,QPushButton,QSpinBox,QTabWidget,QTableWidget,QTableWidgetItem,QFileDialog,QMessageBox,QInputDialog,QPlainTextEdit,QDialog,QDialogButtonBox,QFormLayout,QScrollArea
from .model import Project,Surface
from .optics import autofocus
from .render import GPU
from .jobs import Jobs
from .chart import fitted_width
from .construction import move_selection, restructure

from .ui.theme import STYLE as STYLE, apply_theme, COLORS, SERIES
from .ui.controls import PrecisionSpin as QDoubleSpinBox
from .session import DocumentSession,ChangeCategory
from .preview_state import image_scene

def button(text,fn,primary=False):
    w=QPushButton(text);w.clicked.connect(fn)
    if primary:w.setObjectName('primary')
    return w

from .schematic import LensView as LensView

def surface_list(indices):
    """Surface numbers for a title: runs of three or more read "5 to 9"."""
    numbers=sorted({int(i)+1 for i in indices});parts=[];start=None
    for k,n in enumerate(numbers):
        if start is None:start=n
        if k+1==len(numbers) or numbers[k+1]!=n+1:
            parts+=[f'{start} to {n}'] if n-start>=2 else [str(v) for v in range(start,n+1)];start=None
    return ('Surface ' if len(numbers)==1 else 'Surfaces ')+', '.join(parts)

def numerical_note(report):
    """Rays that could not be traced numerically, as a count and a share of all traced rays."""
    failed=int(report.get('numerical',0) or 0)
    if not failed:return ''
    total=int(report.get('rays',0) or 0)
    return f' · {failed:,} of {total:,} rays could not be traced ({failed/total:.2%})' if total else f' · {failed:,} rays could not be traced'


class WorkspaceTabs(QTabWidget):
    def minimumSizeHint(self):return QSize(480,280)
    def sizeHint(self):return QSize(800,380)
    def addTab(self,widget,label):
        if label in ('Ray analysis','Field / pupil diagnostics','Wave optics'):
            scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(widget);widget=scroll
        return super().addTab(widget,label)

from .ui.image_view import ImageView  # noqa: F401  re-exported for panels and tests
from .ui.plots import safe_paint

ROUNDOFF_KEYS={'centroid_x_mm','centroid_y_mm','chief_x_mm','chief_y_mm','distortion_x_mm','distortion_y_mm','distortion_percent','distortion_vector_percent'}
def display_value(key,value):
    """Image positions and distortion below 1e-12 are floating-point roundoff
    on a symmetric axis; the table shows them as 0. Stored values are unchanged."""
    return 0. if key in ROUNDOFF_KEYS and isinstance(value,float) and abs(value)<1e-12 else value

class SpotView(QWidget):
    conditionSelected=Signal(int)
    def __init__(self):
        super().__init__();self.result=None;self.shared_extent=None;self.index=0;self.cells=[];self.setMinimumHeight(190);self.setMouseTracking(True);self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName('Linked spot diagrams');self.setAccessibleDescription('Spot intercepts share one scale. Select a field and wavelength diagram to link its numerical row and launch pupil. RMS sizes are in micrometres.')
    def mouseMoveEvent(self,event):
        for rect,index in self.cells:
            if rect.contains(event.position()):
                if getattr(self,'tip_index',None)!=index:
                    self.tip_index=index;row=self.result['rows'][index]
                    self.setToolTip(f'Field {row["field_deg"]:g}°'+(f', {row["field_y_deg"]:g}°' if row.get('field_y_deg') else '')+f' · {row["wavelength_um"]:.4g} µm · RMS {row["rms_mm"]*1000:.4g} µm'+('' if row.get('throughput_fraction',1)>=1 else f' · {row["throughput_fraction"]:.0%} transmitted'))
                break
    def mousePressEvent(self,event):
        for rect,index in self.cells:
            if rect.contains(event.position()):self.conditionSelected.emit(index);self.setFocus();break
    def keyPressEvent(self,event):
        if self.result and event.key() in (Qt.Key_Left,Qt.Key_Right):self.conditionSelected.emit(max(0,min(len(self.result['rows'])-1,self.index+(-1 if event.key()==Qt.Key_Left else 1))))
        else:super().keyPressEvent(event)
    def layout_grid(self):
        """Fields run down the rows and wavelengths across the columns."""
        a=self.result;count=len(a['spots']);waves=list(dict.fromkeys(r['wavelength_um'] for r in a['rows']))
        cols=len(waves) if 1<=len(waves)<=4 and count%len(waves)==0 else min(3,count)
        return waves,cols,(count+cols-1)//cols
    def refresh_height(self):
        from .ui.theme import scaled
        self.setMinimumHeight(scaled(150)*self.layout_grid()[2] if self.result and self.result.get('spots') else 190)
    @safe_paint
    def paintEvent(self,event):
        painter=QPainter(self);painter.setRenderHint(QPainter.Antialiasing);painter.fillRect(self.rect(),QColor(COLORS['surface.canvas']));a=self.result
        if not a or not a.get('spots'):
            self.cells=[]
            painter.setPen(QColor(COLORS['text.secondary']));painter.drawText(self.rect(),Qt.AlignCenter,'Run ray analysis (F5) to show spot diagrams.');return
        from .ui.plots import nice_ticks
        waves,cols,rows=self.layout_grid();w=self.width()/cols;h=self.height()/max(rows,1);self.cells=[]
        # One scale for every diagram, so spot sizes compare directly.
        extent=self.shared_extent if self.shared_extent is not None else max([np.max(np.hypot(*(s-s.mean(0)).T)) for s in a['spots'] if len(s)]+[.001])
        ticks=nice_ticks(0,extent,2);bar=float(ticks[1]) if len(ticks)>1 else extent*.5
        fm=painter.fontMetrics();label=f'{bar*1000:g} µm';line=fm.height()+4
        heading = fm.height() + 6
        widest=max((f'RMS {row["rms_mm"]*1000:.2f} µm' for row in a['rows']),key=fm.horizontalAdvance,default='')
        def fit(reserve):
            # Every cell shares one scale; the drawing stays clear of the title and the caption rows.
            radius=max(min((w-6)*.5-12,(h-6-heading-reserve)*.5-4),12.);return radius,radius/max(extent,1e-9)
        # The caption and scale bar share the bottom row when they fit; otherwise the bar gets its own row.
        radius,scale=fit(line+4);length=bar*scale
        one_row=8+fm.horizontalAdvance(widest)+12+fm.horizontalAdvance(label)+6+length+10<=w-6
        if not one_row:radius,scale=fit(2*line+4);length=bar*scale
        reserve=line+4 if one_row else 2*line+4
        for i,points in enumerate(a['spots']):
            cell=QRectF((i%cols)*w,(i//cols)*h,w,h).adjusted(3,3,-3,-3);self.cells.append((cell,i));row=a['rows'][i]
            color=QColor(SERIES[(waves.index(row['wavelength_um']) if row['wavelength_um'] in waves else i)%len(SERIES)])
            painter.setPen(QPen(QColor(COLORS['accent'] if i==self.index else COLORS['grid']),1));painter.setBrush(Qt.NoBrush);painter.drawRect(cell)
            center=QPointF(cell.center().x(),cell.top()+heading+(cell.height()-heading-reserve)/2)
            painter.setPen(QPen(QColor(COLORS['grid']),1))
            painter.drawLine(QPointF(center.x()-radius,center.y()),QPointF(center.x()+radius,center.y()));painter.drawLine(QPointF(center.x(),center.y()-radius),QPointF(center.x(),center.y()+radius))
            if len(points):
                painter.setPen(Qt.NoPen);painter.setBrush(color)
                for px,py in points-points.mean(0):painter.drawEllipse(QPointF(center.x()+px*scale,center.y()-py*scale),1.1,1.1)
            field=f'{row["field_deg"]:g}°' if not row.get('field_y_deg') else f'{row["field_deg"]:g}°, {row["field_y_deg"]:g}°'
            painter.setPen(QColor(COLORS['text.primary']));painter.drawText(QRectF(cell.left()+8,cell.top()+3,cell.width()-16,fm.height()),Qt.AlignLeft|Qt.AlignVCenter,fm.elidedText(f'{field} · {row["wavelength_um"]:.4g} µm',Qt.ElideRight,int(cell.width()-16)))
            show_bar=length + fm.horizontalAdvance(label) + 24 <= cell.width()
            x1=cell.right()-10;x0=x1-length;caption_row=QRectF(cell.left()+8,cell.bottom()-line-2,cell.width()-16,line)
            bar_y=caption_row.center().y() if one_row else caption_row.top()-line*.5
            room=(x0-6-fm.horizontalAdvance(label)-12-caption_row.left()) if one_row and show_bar else caption_row.width()
            # One decimal place in every cell, so values line up; the tooltip keeps four significant digits.
            microns=row["rms_mm"]*1000;value=f'{microns:.1f} µm' if abs(microns)>=10 else f'{microns:.2f} µm'
            # The fullest caption that fits; a narrow cell keeps at least the number.
            options=[f'RMS {value}'+('' if row.get('throughput_fraction',1)>=1 else f' · {row["throughput_fraction"]:.0%} transmitted'),f'RMS {value}',value]
            caption=next((text for text in options if fm.horizontalAdvance(text)<=room),value)
            painter.setPen(QColor(COLORS['text.secondary']));painter.drawText(QRectF(caption_row.left(),caption_row.top(),max(room,0.),line),Qt.AlignLeft|Qt.AlignVCenter,fm.elidedText(caption,Qt.ElideRight,int(max(room,0.))))
            if show_bar:
                painter.setPen(QPen(QColor(COLORS['scale_bar']),1.5));painter.drawLine(QPointF(x0,bar_y),QPointF(x1,bar_y));painter.drawLine(QPointF(x0,bar_y-3),QPointF(x0,bar_y+3));painter.drawLine(QPointF(x1,bar_y-3),QPointF(x1,bar_y+3))
                # The scale label sits to the left of its bar, on the same line.
                painter.setPen(QColor(COLORS['text.secondary']));painter.drawText(QRectF(x0-6-fm.horizontalAdvance(label)-2,bar_y-line*.5,fm.horizontalAdvance(label)+2,line),Qt.AlignRight|Qt.AlignVCenter,label)

def prewarm_modules():
    """Import heavy dependencies on a background thread after the window shows,
    so the first bokeh, flare or subject import does not pay for them."""
    import threading
    def work():
        for name in ('scipy.spatial','scipy.ndimage','scipy.optimize','trimesh'):
            try:__import__(name)
            except Exception:pass
    threading.Thread(target=work,name='LensStudio-prewarm',daemon=True).start()


from .window_preview import PreviewControl
from .window_files import FileCommands


class Window(PreviewControl, FileCommands, QMainWindow):
    @property
    def fast_mode(self):
        from .preview_state import is_fast
        return is_fast(self.p)
    @fast_mode.setter
    def fast_mode(self, value):
        self.p.preview['mode']='Fast preview' if value else 'Physical reference'
    def _set_project(self,value):
        self.session.project=value;self.session._update_identities()
    p=property(lambda self:self.session.project,_set_project)
    revision=property(lambda self:self._document_epoch+self.session.revision,lambda self,value:setattr(self.session,'revision',value-self._document_epoch))
    path=property(lambda self:self.session.path,lambda self,value:setattr(self.session,'path',value))
    dirty=property(lambda self:self.session.dirty,lambda self,value:setattr(self.session,'dirty',value))
    undo_stack=property(lambda self:self.session.undo_stack,lambda self,value:setattr(self.session,'undo_stack',value))
    redo_stack=property(lambda self:self.session.redo_stack,lambda self,value:setattr(self.session,'redo_stack',value))
    analysis_result=property(lambda self:self.session.results.get('analysis'),lambda self,value:self.session.results.__setitem__('analysis',value))
    wave_result=property(lambda self:self.session.results.get('wave'),lambda self,value:self.session.results.__setitem__('wave',value))
    def __init__(self):
        super().__init__()
        from .services.startup_file import StartupFileStore, factory_project
        self.startup_store = StartupFileStore();self.startup_workspace=None;self.startup_warning=None
        project = factory_project()
        if '--smoke' not in sys.argv:
            try:
                template = self.startup_store.load()
                if template is not None:project=template.project;self.startup_workspace=template.workspace
            except (ValueError, OSError) as error:
                self.startup_warning = str(error) + '\nFactory defaults were loaded. Use File > Defaults to save or reset the startup file.'
        # Analyses follow optical edits once the edits pause.
        self.wave_settings=None;self.analysis_timer=QTimer(self);self.analysis_timer.setSingleShot(True);self.analysis_timer.setInterval(500);self.analysis_timer.timeout.connect(self.refresh_analysis)
        self._document_epoch=0;self.session=DocumentSession(project);self.compatible_revisions={};self.save_callbacks={};self.setWindowTitle('Lens Studio');self.resize(1500,960);self.loading=False;self.candidate=None;self.sample=0;self.accum=None;self.render_busy=False;self.last_image=None;self.analysis_result=None
        from .runtime import user_directory
        from .recovery import RecoverySession
        self.recovery=RecoverySession(user_directory());self.autosave=self.recovery.path
        from .services.resources import NativeResources
        self.resources=NativeResources();self.mesh_scene=None;self.scene_path=None;self.retired_scenes=self.resources.scenes;self.retired_gpus=self.resources.gpus;self.render_job_id=None;self.render_generation=0;self.closing=False;self.blender_preview_paused=False
        self.aux_jobs=[];self.jobs=Jobs(self.job_done,self.job_failed,self.job_progress,self.job_finished,self.job_discarded)
        from .services.persistence import PersistenceService
        self.persistence=PersistenceService(self.persistence_done,self.persistence_failed)
        self.scene_job_id=None
        from .services.preview import PreviewService
        self.preview_service=PreviewService();self.fast_complete_generation=None;self.render_error_generation=None;self.draft_job_id=None;self.current_preview_report={}
        self.gpu=None
        try:
            if os.environ.get('LENSSTUDIO_BACKEND')=='cpu':raise RuntimeError('CPU forced by command line')
            self.gpu=GPU();self.backend='CUDA / NVIDIA'
        except Exception as e:
            if self.gpu:self.gpu.close()
            self.gpu=None;self.backend='GPU unavailable';self.backend_reason=str(e)
        self.interacting=False;self.interaction_generation=0;self.draft_pending=None;self.draft_busy=False;self.last_present=0.
        self.draft_timer=QTimer(self);self.draft_timer.setSingleShot(True);self.draft_timer.setTimerType(Qt.PreciseTimer);self.draft_timer.timeout.connect(self.render_draft)
        self.draft_next_start=0.
        self.session._update_identities();self.compatible_revisions[self.revision]=self.session.optical_fingerprint
        from .ui.controls import install_input_guard
        install_input_guard(QApplication.instance())
        self.build_ui()
        from .ui.documents import Documents
        self.documents=Documents(self)
        self.refresh();self.render_timer=QTimer(self);self.render_timer.timeout.connect(self.render_next);self.render_timer.start(1000)  # watchdog; results chain the next sample directly
        if self.p.preview.get('scene_path'):
            QTimer.singleShot(0, lambda:self.prepare_scene_change(self.p, lambda:self.refresh()))
        if self.startup_warning:
            QTimer.singleShot(500, lambda:self.report_error('Startup file could not be loaded', self.startup_warning))
        self.auto_timer=QTimer(self);self.auto_timer.timeout.connect(self.save_recovery);self.auto_timer.start(20000)
        if '--smoke' not in sys.argv and self.recovery.candidates():QTimer.singleShot(500,self.offer_recovery)
        if '--smoke' not in sys.argv:
            welcome=app_settings('Welcome')
            if self.startup_workspace is None and not welcome.value('seen',False,type=bool):
                welcome.setValue('seen',True);QTimer.singleShot(750,lambda:self.commands['workflow_guide'].trigger())
        # The first analysis waits until the first preview has been presented.
        QTimer.singleShot(1500,self.analyze_when_idle)
        QTimer.singleShot(300,prewarm_modules)
        if '--smoke' not in sys.argv:
            from .retention import prune_in_background
            QTimer.singleShot(5000,prune_in_background)
    def build_ui(self):
        from .ui.panels import build_ui
        build_ui(self)
    def showEvent(self,event):
        super().showEvent(event)
        if not getattr(self,'_shown_once',False):
            # Factory workspaces follow the window size class: at first show and on another monitor.
            self._shown_once=True;QTimer.singleShot(0,self.workspaces.adapt_size)
            handle=self.windowHandle()
            if handle is not None:handle.screenChanged.connect(lambda screen:QTimer.singleShot(0,self.workspaces.adapt_size))
    def event(self,event):
        from PySide6.QtCore import QEvent
        if event.type()==QEvent.DeferredDelete and hasattr(self,'lens_view'):
            # Deleting the window deletes the layout's focus pool: drain it first (see LensView.stop_focus).
            try:self.lens_view.stop_focus()
            except RuntimeError:pass
        if event.type()==QEvent.StatusTip:
            self._transient_status=True
            try:return super().event(event)
            finally:self._transient_status=False
        return super().event(event)
    def open_library(self):
        def show():
            from .ui.library import LibraryWindow
            if not hasattr(self,'library_window'):self.library_window=LibraryWindow(self)
            self.library_window.show();self.library_window.raise_();self.library_window.activateWindow()
        self.guard(show)
    def save_shape(self):
        self.open_library()
        if hasattr(self,'library_window'):self.library_window.save_shape()
    def insert_library_shape(self,library,identity,slot=None,pose=None):
        def apply():
            entry=library._entry(identity)
            profile=entry.get('shape_kind')=='profile'
            index=self.lens_view.index if profile else (self.lens_view.selection[-1]+1 if slot is None else slot)
            q,ids=library.insert_shape(self.p,identity,index,apply_profile=profile)
            if pose and not profile:
                from .transforms import transform_selection
                from .geometry import frames
                target=np.array(pose.get('world',[pose['transverse'] if self.lens_view.meridian_axis==0 else 0.,pose['transverse'] if self.lens_view.meridian_axis==1 else 0.,pose['z']]))
                delta=target-frames(q)[ids[0]][1]
                q=transform_selection(q,ids,'move',delta)
            self.commit(q);self.lens_view.selection=ids;self.select_surface(ids[0])
        self.guard(apply)
    def menuBar(self):
        # The menus live in the top bar beside the workspace tabs.
        return self.menu_bar if hasattr(self,'menu_bar') else super().menuBar()
    def switch_workspace(self,name):
        self.workspaces.switch(name)
    def reset_layout(self):
        self.workspaces.reset()
    def reset_all_workspaces(self):
        answer=QMessageBox.question(self,'Reset all workspaces','Restore every workspace to its factory layout? Added workspaces are removed.',QMessageBox.Yes|QMessageBox.Cancel,QMessageBox.Cancel)
        if answer==QMessageBox.Yes:self.workspaces.restore_factory()
    def before_area_rebuild(self):
        """The 3D camera survives moving the layout canvas to another area."""
        view=self.lens_view
        return view.navigation_snapshot() if view.view_3d and not view.auto_fit else None
    def after_area_rebuild(self,camera):
        if camera is None:return
        identity=self.session.identity
        self.lens_view.restore_navigation(camera)
        QTimer.singleShot(0,self,lambda:self.lens_view.restore_navigation(camera) if self.session.identity==identity and self.lens_view.view_3d and not self.closing else None)
    def expose_example(self):
        """A new example opens with display exposure set from its first image, as Auto does, so a
        slower lens does not open nearly black. The setting is part of creating the example: it
        leaves no Undo step."""
        self.expose_new_example=None
        # Any edit, undone or not, means the user has started: their history is left alone.
        if self.p.preview['scene']=='Flare bench' or self.undo_stack or self.session.redo_stack:return
        self.auto_exposure()
        self.session.undo_stack.clear();self.session.redo_stack.clear();self.session.seal();self.update_undo_actions()
    def update_undo_actions(self):
        """Undo is available for document history, and for layout history over area headers."""
        manager=getattr(self,'workspaces',None);workspace=manager.workspace() if manager and manager.workspaces else None
        self.commands['undo'].setEnabled(bool(self.undo_stack) or bool(workspace and workspace.undo))
        self.commands['redo'].setEnabled(bool(self.redo_stack) or bool(workspace and workspace.redo))
    def apply_interface_scale(self):
        """Fixed bar and header heights follow the interface scale and density."""
        from .ui.theme import size
        self.top_bar.setFixedHeight(size('top.bar.height'));self.lens_strip.setFixedHeight(size('lens.strip.height'))
        self.workspaces.store_states();self.workspaces.apply()
    def workspaces_changed(self):
        self.update_undo_actions()
        self.ui_events.preview_changed.emit()
    def reveal_editor(self,editor):
        return self.workspaces.reveal(editor)
    def reveal_image(self,mode='render'):
        # An Image area in that mode here, or the workspace that has one; other areas keep their mode.
        widget=self.workspaces.reveal('image',lambda state:state.get('mode','render')==mode)
        if widget is not None:return widget
        # No workspace shows this mode (for example compact layouts): add an area for it beside an image.
        manager=self.workspaces
        from .ui.areas import tree
        rects=tree.leaf_rects(manager.workspace().tree)
        if not rects:return None
        anchor=manager.find_area('image') or max(rects,key=lambda u:rects[u][2]*rects[u][3])
        new=manager.split(anchor,'h')
        if new is None:return None
        manager.set_editor(new,'image',{'mode':mode})
        return manager.all_areas().get(new)
    def reveal_analysis(self,kind):
        """An Analysis area of this type: an existing one, the focused Analysis area, or the Analyze workspace."""
        manager=self.workspaces
        widget=manager.reveal('analysis',lambda state:state.get('type','spots')==kind,message=False)
        if widget is None:
            focused=manager.focused_area()
            target=focused if focused is not None and focused.leaf.editor=='analysis' else None
            if target is None:
                uid=manager.find_area('analysis')
                target=manager.all_areas().get(uid) if uid else None
            if target is None:
                # No Analysis area here: the first workspace that has one shows this type.
                target=manager.reveal('analysis',message=False)
            if target is not None and target.bundle is not None:
                target.bundle.set_kind(kind);manager.focus(target.uid);return target
        return widget
    def reveal_properties(self,tab,section=None):
        widget=self.reveal_editor('properties')
        self.properties.show_tab(tab)
        return widget
    def open_global(self,key,page=None):
        from .ui.global_windows import open_window
        return open_window(self,key,page)
    def open_library_entry(self,identity):
        self.open_library()
        library=getattr(self,'library_window',None)
        if library is not None:
            lib=library.library;library.jobs.submit(library.generation,'open',lambda cancel:lib.open(identity))
    def show_analysis_report(self,kind):
        """Analyze menu reports: shown in an Analysis area of that type when one is open, else in a report window."""
        from .ui.analysis_editor import TYPES,run_source
        kinds=[k for k,t in TYPES.items() if t[1]==kind]
        if kind in self.analysis_hub.shown_sources():
            run_source(self,kind)
            uid=self.workspaces.find_area('analysis',lambda state:state.get('type') in kinds)
            if uid:self.workspaces.focus(uid)
        else:self.imaging_job(kind)
    def job_running(self,kind):
        """Whether a job of this kind is still queued or running."""
        from .jobs import base_kind
        return any(base_kind(k)==kind for k in self.jobs.active)
    def update_analyses(self):
        """Update every stale result shown in this workspace."""
        from .ui.analysis_editor import run_source
        hub=self.analysis_hub
        for source in sorted(hub.shown_sources()):
            if source=='analysis':self.analyze()
            elif hub.state(source)[0]!='updating' and (source!='wave' or self.wave_settings):run_source(self,source)
            elif source=='wave' and hub.state(source)[0]!='updating' and self.wave_field.count() and self.wave_wavelength.count():
                # A Wave optics area not yet calculated starts from its current sampling choices.
                self.run_wave({'field':list(self.wave_field.currentData()),'wavelength':float(self.wave_wavelength.currentData()),'grid':self.wave_grid.value(),'pixels':self.wave_pixels.value()})
            elif hub.state(source)[0]=='updating' and source!='wave' and hub.started_for.get(source)!=self.session.optical_fingerprint:
                hub.pending.add(source)
    def refresh_ui(self):
        if hasattr(self,'documents'):self.documents.refresh()
        self.browser.sync(self.p,self.lens_view.selection,self.lens_view.index,getattr(self,'sensor_selected',False))
        self.document_name.setText(self.p.name+(' · Unsaved' if self.dirty else ''))
        self.setWindowTitle(self.p.name+(' *' if self.dirty else '')+' - Lens Studio')
        self.update_undo_actions()
        self.commands['restore_snapshot'].setEnabled(bool(self.p.snapshots))
        surface=not getattr(self,'sensor_selected',False)
        if self.lens_view.sensor_selected != (not surface):
            self.lens_view.sensor_selected = not surface
            self.lens_view.update()
        for key in ('duplicate','delete','group','ungroup','reorder','set_stop','coating','move','rotate','scale'):
            self.commands[key].setEnabled(surface)
        for key in self.commands.actions:
            if key.startswith('insert_'):self.commands[key].setEnabled(surface)
        s=self.p.surfaces[self.lens_view.index]
        self.selection_description.setText(s.kind.title()+' · '+s.material+(' · '+s.group if s.group else '')+'\nAll distances in mm. Numerical values retain full precision.')
    def edit_imaging(self,name):
        from . import imaging_editors
        def work():
            q=getattr(imaging_editors,name)(self,self.p)
            if q is not None:self.commit(q)
        self.guard(work)
    def edit_mechanism(self,name):
        from .ui import mechanisms
        def work():
            q=getattr(mechanisms,name)(self,self.p)
            if q is not None:self.commit(q)
        self.guard(work)
    def edit_engineering(self,name):
        from .ui import engineering_tools
        def work():
            q=getattr(engineering_tools,name)(self,self.p)
            if q is not None:self.commit(q)
        self.guard(work)
    def physical_settings(self):
        from .ui.physical_settings import physical_settings
        def apply():
            q=physical_settings(self,self.p)
            if q is not None:self.commit(q)
        self.guard(apply)
    def open_runs(self):
        from .ui.analysis_runs import RunLibrary
        if not hasattr(self,'run_library'):self.run_library=RunLibrary(self)
        self.run_library.refresh();self.run_library.show();self.run_library.raise_()
    def resume_tolerances(self):
        path,_=QFileDialog.getOpenFileName(self,'Resume seeded tolerance trials','','JSON (*.json)')
        if path:self.imaging_job('monte_carlo',resume=path)
    def set_selected_stop(self):
        q=self.p.clone();q.stop_uid=q.surfaces[self.lens_view.index].uid;self.commit(q)
    def imaging_job(self,kind,resume=None):
        from .contracts import TaskRequest
        from .services.imaging import calculate
        import uuid
        snapshot=self.session.snapshot();settings={'analysis':self.p.analysis,'kind':kind,'resume':resume}
        request=TaskRequest(uuid.uuid4().hex,kind,snapshot,json.dumps(settings).encode(),self.p.analysis.get('backend','auto'))
        progress=self.jobs.progress_callback(self.revision,'imaging_report')
        self.statusBar().showMessage(kind.replace('_',' ')+' running; Edit > Cancel calculations to stop')
        # One job per report source: a newer request replaces the same source only,
        # so two different reports calculate side by side.
        running=self.__dict__.setdefault('imaging_jobs',{})
        if running.get(kind):self.jobs.cancel(running[kind])
        identity=self.jobs.submit(self.revision,'imaging_report',lambda cancel:calculate(request,cancel,progress),exclusive=False)
        running[kind]=f'imaging_report#{identity}'
        # The document a report belongs to: a failure after a switch settles only that document.
        owners=self.__dict__.setdefault('imaging_owners',{})
        for job in [job for job in owners if job not in running.values()]:owners.pop(job)
        owners[running[kind]]=self.session.identity
    def show_imaging_report(self,kind,result):
        from .imaging import jsonable
        # One window per report type: a new result replaces the open window of that type in place.
        reports=self.__dict__.setdefault('report_dialogs',{});previous=reports.get(kind)
        try:geometry=previous.geometry() if previous is not None and previous.isVisible() else None
        except RuntimeError:geometry=None
        if geometry is not None:previous.close()
        from .ui.reports import report_window,record_text
        dialog,layout=report_window(self,kind,result,record_text(result),self.p.analysis.get('reference_wavelength'),self.p)
        if geometry is not None:dialog.setGeometry(geometry)
        def save():
            path,_=QFileDialog.getSaveFileName(dialog,'Export numerical report',kind+'.json','JSON (*.json)')
            if path:
                from .storage import atomic_json
                from .analysis_runs import serial
                record=serial(jsonable(result));self.jobs.submit(-1,'report-export',lambda cancel:(atomic_json(path,record,cancel=cancel,indent=2),path)[1],exclusive=False)
        layout.addWidget(button('Export numerical record…',save));dialog.setAttribute(Qt.WA_DeleteOnClose);dialog.show();self.report_dialog=reports[kind]=dialog

    def fit_chart(self):
        def apply():
            p=self.p.clone();p.preview['chart_width_mm']=fitted_width(p);p.preview['chart_scale']=1.;self.commit(p)
        self.guard(apply)
    def construct(self,action,value=None):
        if action=='duplicate_place':
            from .transforms import complete_selection
            def duplicate():
                ids=complete_selection(self.p,self.lens_view.selection);q,note=restructure(self.p,'duplicate',ids)
                selected=list(range(ids[-1]+1,ids[-1]+1+len(ids)))
                self.lens_view.begin_transform('move',source=q,original=self.p.clone(),indices=selected)
            self.guard(duplicate);return
        if action=='palette_drop':
            def drop():
                q,note=restructure(self.p,'insert',self.lens_view.selection,slot=value['slot'],kind=value['kind'])
                ids=list(range(value['slot'],value['slot']+len(q.surfaces)-len(self.p.surfaces)))
                from .transforms import transform_selection
                from .geometry import frames
                pose=value['pose'];target=np.array(pose.get('world',[pose['transverse'] if self.lens_view.meridian_axis==0 else 0.,pose['transverse'] if self.lens_view.meridian_axis==1 else 0.,pose['z']]))
                delta=target-frames(q)[ids[0]][1]
                q=transform_selection(q,ids,'move',delta);self.commit(q);self.lens_view.selection=ids;self.select_surface(ids[0])
            self.guard(drop);return
        if action=='library_drop':
            from .library import Library
            self.insert_library_shape(Library(value['root']),value['id'],value.get('slot'),value.get('pose'));return
        if getattr(self,'sensor_selected',False):return
        if self.interacting:self.lens_view.cancel_gesture()
        def apply():
            ids=list(self.lens_view.selection)
            p,note=restructure(self.p,action,ids,slot=value if action=='reorder' else None,kind=value if action=='insert' else 'sphere')
            selected=ids
            if action=='delete':selected=[min(ids[0],len(p.surfaces)-1)]
            elif action in ('insert','duplicate'):
                count=len(p.surfaces)-len(self.p.surfaces);selected=list(range(ids[-1]+1,ids[-1]+1+count))
            elif action=='reorder':
                start=value-sum(i<value for i in ids);selected=list(range(start,start+len(ids)))
            self.commit(p);self.lens_view.selection=selected;self.select_surface(selected[0]);self.lens_view.ensure_visible(selected);self.statusBar().showMessage(note,12000)
        self.guard(apply)
    def zoom_changed(self,value):
        if self.loading:return
        if self.interacting:
            p=self.interaction_base.clone();p.zoom=value/1000
            # The precise field follows the slider during the drag.
            self.zoom_number.blockSignals(True);self.zoom_number.setValue(p.zoom);self.zoom_number.blockSignals(False)
            try:p.validate();self.lens_view.set_project(p);self.update_draft(p)
            except ValueError as exc:self.statusBar().showMessage(str(exc))
        else:self.edit_attr('zoom',value/1000)
    def motion_changed(self,name,value):
        if self.loading:return
        p=(self.interaction_base if self.interacting else self.p).clone()
        if name=='focus':p.motion['focus_factor']=value/1000
        else:p.motion['controls'][name]['value']=value/1000
        number=getattr(self,'motion_numbers',{}).get(name)
        if number is not None:number.blockSignals(True);number.setValue(value/1000);number.blockSignals(False)
        if self.interacting:
            try:p.validate();self.lens_view.set_project(p);self.update_draft(p)
            except ValueError as exc:self.statusBar().showMessage(f'{name}: rejected factor {value/1000:g}; {exc}. Keeping the last valid pose.')
        else:self.guard(lambda:self.commit(p,('motion',name)))
    def sync_motion_controls(self):
        controls=dict(self.p.motion.get('controls',{}))
        if any(law['control']=='focus' for law in self.p.motion.get('laws',[])):controls={'focus':{'label':'Imported focus factor','value':self.p.motion.get('focus_factor',0.)},**controls}
        if set(controls)!=set(self.motion_sliders):
            from .ui.inspector import rebuild_motion_controls
            rebuild_motion_controls(self,controls)
        from .ui.inspector import sync_motion_values
        sync_motion_values(self,controls)
        self.mechanism_controls.setVisible(bool(controls))
        self.sync_motion_findings()

    def set_motion_factor(self,name,value):
        if self.loading:return
        p=self.p.clone()
        if name=='focus':p.motion['focus_factor']=value
        else:p.motion['controls'][name]['value']=value
        self.guard(lambda:self.commit(p,('motion',name)))

    def sync_motion_findings(self):
        from .motion_validation import motion_signature,motion_range_report
        if not self.p.motion.get('laws'):
            self.motion_warning.hide();self.jobs.cancel('motion_diagnostics')
            self.motion_report=None;self.motion_report_request=None
            self.zoom.setToolTip('Zoom configuration factor; every candidate pose is validated.')
            for slider in self.motion_sliders.values():slider.setToolTip('Independent normalized factor; every candidate pose is validated.')
            return
        signature=motion_signature(self.p)
        report=getattr(self,'motion_report',None) or self.p.provenance.get('motion_validation',{})
        if report.get('signature')==signature:
            self.present_motion_findings(report);return
        self.motion_warning.setText('Checking motion travel… Each pose is validated before applying.');self.motion_warning.show()
        if getattr(self,'motion_report_request',None)==(self.revision,signature) and 'motion_diagnostics' in self.jobs.active:return
        p=self.p.clone();self.motion_report_request=(self.revision,signature)
        def work(cancel):
            if cancel.is_set():raise InterruptedError('Motion diagnostics cancelled')
            return motion_range_report(p)
        self.jobs.submit(self.revision,'motion_diagnostics',work)

    def present_motion_findings(self,report):
        self.motion_report=report
        notes=list(report['warnings'])
        if any(c['status']=='runtime_validation' for c in report['controls'].values()):notes.append('Rotary poses or linked parameters: full travel requires runtime validation.')
        self.motion_warning.setText('\n'.join(notes));self.motion_warning.setVisible(bool(notes))
        self.motion_warning.setToolTip(report['qualification'])
        for name,slider in {**self.motion_sliders,'zoom':self.zoom}.items():
            info=report['controls'].get(name,{})
            rows=info.get('current_invalid_intervals',info.get('invalid_intervals',[]))
            ranges='; '.join(f'{r["start"]:.5g} to {r["end"]:.5g}: {r["reason"]}' for r in rows)
            all_rows=info.get('across_zoom_invalid_intervals',[])
            across='; '.join(f'{r["start"]:.5g} to {r["end"]:.5g}' for r in all_rows)
            slider.setToolTip('Original normalized factor, unchanged. Every candidate pose is validated.'+('\nInvalid travel: '+ranges+' (current condition)' if rows else '\nNo nominal invalid travel in the current condition.' if info.get('status')=='exact_axial' else '')+('\nRestrictions across zoom configurations: '+across if all_rows else '')+'\n'+report['qualification'])
    def finish_zoom(self):
        candidate=self.interaction_candidate
        if getattr(self,'interaction_session',self.session.identity)!=self.session.identity:
            # The gesture started in another document: nothing of it applies here.
            if self.interacting:self.end_interaction()
            return
        if candidate is not None and candidate.to_dict()!=self.session._document:self.commit_interaction(candidate)
        elif self.interacting:self.cancel_interaction()
    def reconcile_scene(self,p):
        path=p.preview.get('scene_path')
        path=str(Path(path).resolve()) if path else None
        if path==self.scene_path and (not path or getattr(self.mesh_scene,'normalization_options',{})==p.preview.get('scene_normalization',{})):return
        from .scene import load_scene
        replacement=load_scene(path,p.preview.get('scene_normalization') or None) if path else None
        if self.mesh_scene:self.retired_scenes.append(self.mesh_scene)
        self.mesh_scene=replacement;self.scene_path=path
    def prepare_scene_change(self,p,apply):
        path=p.preview.get('scene_path');path=str(Path(path).resolve()) if path else None
        if not path or path==self.scene_path and getattr(self.mesh_scene,'normalization_options',{})==p.preview.get('scene_normalization',{}):return False
        revision=self.revision
        self.statusBar().showMessage('Loading subject in the background…')
        def work(cancel):
            from .scene import load_scene
            scene=load_scene(path,p.preview.get('scene_normalization') or None,cancel)
            if cancel.is_set():scene.close();raise InterruptedError('Subject loading cancelled')
            return path,scene,apply
        self.scene_job_id=self.jobs.submit(revision,'scene',work)
        return True
    def job_discarded(self,revision,kind,result):
        if kind=='scene' and isinstance(result,tuple) and len(result)==3:result[1].close()
    def release_retired(self):
        self.resources.collect(active=bool(self.jobs.pending))
    def commit(self,p,merge=None):
        """Publish an edit. During a canvas gesture an edit from elsewhere
        cancels the gesture first, so it is never silently discarded; during a
        field scrub it updates the live draft."""
        if self.interacting and self.lens_view.gesture and self.lens_view.gesture.get('kind') not in ('pan','navigation','box'):
            self.lens_view.cancel_gesture()
            if self.interacting:self.cancel_interaction()
        if self.interacting:
            p.validate()
            if not self.fast_mode or self.blender_preview_paused:self.lens_view.set_project(p)
            self.update_draft(p);return
        # Validation evaluates linked parameters, so it precedes the comparison and the stored document.
        p.validate()
        document=p.to_dict()
        if document==self.session._document:return
        if self.lens_view.gesture:self.lens_view.cancel_gesture()
        if self.prepare_scene_change(p,lambda:self.commit(p,merge)):return
        self.reconcile_scene(p)
        change=self.session.commit(p,merge,validated=True,document=document)
        if change:self.changed(change)
    def replace_document(self,p,path=None,dirty=False,recovered_from=None):
        p.validate();self.lens_view.cancel_gesture();self.cancel_interaction()
        if self.prepare_scene_change(p,lambda:self.replace_document(p,path,dirty,recovered_from)):return
        if hasattr(self,'documents'):
            self.documents.retire_tools(self.session)
            self.documents.discard_recovery(self.session)
        self.reconcile_scene(p);self.lens_view.view_scale=None;self.lens_view.auto_fit=True;change=self.session.replace(p,path,dirty);self.analysis_hub.clear();self.changed(change);self.dirty=dirty;self.refresh_ui()
        # A recovered document removes the autosave it came from once it is saved.
        self.session.restored_autosave=recovered_from
        self.ui_events.document_changed.emit()
    def confirm_unsaved(self,after_save=None):
        self.flush_pending_edit()
        if not self.dirty:return True
        answer=QMessageBox.question(self,'Unsaved design','Save changes to this design?',QMessageBox.Save|QMessageBox.Discard|QMessageBox.Cancel,QMessageBox.Save)
        if answer==QMessageBox.Cancel:return False
        if answer==QMessageBox.Save:self.save(on_saved=after_save);return False
        return answer==QMessageBox.Discard
    def cancel_calculations(self):
        self.flare_generation=getattr(self,'flare_generation',0)+1;self.flare_request=getattr(self,'flare_request',0)+1
        if getattr(self,'image_source',None)=='flare':self.invalidate_image()
        self.jobs.cancel();self.render_busy=False;self.render_job_id=None;self.analysis_timer.stop()
        for source,(state,note) in list(self.analysis_hub.states.items()):
            if state=='updating':self.analysis_hub.set_state(source,'stale','Calculation cancelled. Update to calculate again.')
        self.analysis_hub.started.clear();self.analysis_hub.pending.clear()
        self.statusBar().showMessage('Flare cancelled; use Flare to recalculate' if self.p.preview['scene']=='Flare bench' else 'Calculations cancelled; preview resumes automatically')
    def job_finished(self,identity,revision,kind,status):
        if kind=='draft' and identity==self.draft_job_id:
            self.draft_busy=False
            if self.interacting and self.draft_pending is not None:self.render_draft()
        if kind=='render' and identity==self.render_job_id:self.render_busy=False;self.render_job_id=None
        self.release_retired()
    def changed(self,change=None):
        # The session decides whether the document differs from its saved content.
        change=change or self.session.touch();self.end_interaction();self.lens_view.cancel_reorder()
        if not self.session.dirty and hasattr(self,'documents') and self.session in self.documents.recoveries:
            # Back at the saved content: an older autosave would only offer stale work after a crash.
            self.documents.discard_recovery(self.session)
        self.compatible_revisions[self.revision]=self.session.optical_fingerprint
        if len(self.compatible_revisions)>100:self.compatible_revisions.pop(next(iter(self.compatible_revisions)))
        optics=ChangeCategory.OPTICS in change.categories;scene=ChangeCategory.SCENE in change.categories
        if optics:
            # Exports, reports and comparisons work on their own snapshot and keep running.
            self.jobs.cancel(keep=self.SNAPSHOT_JOBS);self.render_busy=False;self.candidate=None;self.analysis_result=None;self.wave_result=None
            self.lens_view.inspected_paths=[];self.flare_panel.details.setText('Design changed; select a recalculated physical path.');self.session.results.pop('flare_inspection',None)
            # Ray analysis is quick, so it follows every optical change; wave optics
            # repeats with its last sampling when it has been calculated before.
            hub=self.analysis_hub
            hub.set_state('analysis','updating','Recalculating for the changed design.')
            hub.set_state('wave','updating' if self.wave_settings else 'stale','Recalculating with the last sampling.' if self.wave_settings else 'The design changed after this result was calculated.')
            for source in list(hub.reports):hub.changed.emit(source)
            if self.statusBar().currentMessage().startswith(('Tracing fields','Integrating and comparing')):self.statusBar().clearMessage()
            self.analysis_timer.start()
        if optics or scene:
            for kind in ('render','draft','flare','flare_fast','flare_refine','flare_physical','bokeh'):self.jobs.cancel(kind)
            self.restart_render()
        elif self.last_image is not None:self.image_revision=self.revision
        self.refresh(update_lens=optics);self.release_retired()
        if not (optics or scene):
            # Display-only edits retone the presented frames without copying or re-uploading them.
            exposure=self.p.preview.get('exposure',0)
            if self.last_image is not None and getattr(self,'presented_source',None) is not self.last_image:
                self.preview_image.show_array(self.last_image,normalize=self.image_source=='flare',exposure=exposure);self.presented_source=self.last_image
            if self.preview_image.linear is not None:self.preview_image.set_exposure(exposure)
        if hasattr(self,'bridge'):self.bridge.schedule(self.p,self.revision)
        revision=self.revision;self.flare_request=getattr(self,'flare_request',0)+1;request=self.flare_request
        if (optics or scene) and self.p.preview['scene']=='Flare bench':QTimer.singleShot(250,lambda:self.compute_flare() if revision==self.revision and request==self.flare_request else None)
    def refresh(self,update_lens=True):
        self.loading=True
        from .render_settings import output_dimensions, preview_dimensions, preview_scale
        ow, oh = output_dimensions(self.p); pw, ph = preview_dimensions(self.p)
        desqueeze = self.p.preview.get('desqueeze', 1.) if self.export_desqueezed.isChecked() else 1.
        final_width = round(ow * desqueeze)
        output = f'{final_width:,} × {oh:,}'
        scale = f'{preview_scale(self.p)}%'
        summary = f'Output {output} px  ·  Preview {pw:,} × {ph:,} px ({scale})'
        self.resolution_summary.setText(summary, f'{output} px  ·  Preview {scale}', f'{output} px', 'Output')
        self.resolution_summary.setToolTip(summary + '\nSet output resolution and preview scale in Properties > Render')
        if update_lens:self.lens_view.set_project(self.p);self.lens_view.update()
        else:
            self.lens_view.p=self.p
            if self.p.physics.get('thermal'):
                self.lens_view.layout_p.preview=copy.deepcopy(self.p.preview)
            else:self.lens_view.layout_p=self.p
            # The prescription is unchanged. Rebind its snapshot without emitting
            # dataChanged, which also replaces text in an open cell editor.
            self.table.model().project=self.p
        self.lens_view.index=min(self.lens_view.index,len(self.p.surfaces)-1);self.summary.setText(f'{len(self.p.surfaces)} surfaces · {self.p.sensor_width:g} × {self.p.sensor_height:g} mm sensor');self.summary.setToolTip(f'{self.p.name}, revision {self.revision}')
        if update_lens:
            # Scene and display edits cannot change these optical controls. In
            # particular, zoom availability evaluates five complete lens poses.
            self.sensor.setValue(self.p.sensor_distance);self.distance.setValue(self.p.preview['distance']);self.zoom.setValue(round(self.p.zoom*1000));self.aperture.setValue(self.p.surfaces[self.lens_view.index].aperture)
            for key,number in self.sensor_numbers.items():number.setValue(getattr(self.p,key))
            self.zoom_number.setValue(self.p.zoom)
            from .preview_state import zoom_available
            available=zoom_available(self.p)
            self.zoom.setEnabled(available);self.zoom_number.setEnabled(available)
            reason='Zoom factor changes configured optical motion.' if available else 'This lens has no active zoom configuration or zoom-driven motion.'
            self.zoom.setToolTip(reason);self.zoom_number.setToolTip(reason);self.zoom_note.setVisible(not available)
            enabled=[label for key,label in (('coatings','coatings'),('polarization','polarization'),('absorption','absorption'),('thermal','temperature'),('radiometry','radiometry')) if self.p.physics.get(key)]
            self.physics_summary.setText(('On: '+', '.join(enabled)) if enabled else 'All optional models are off.')
            self.table.blockSignals(True);self.table.model().set_project(self.p);self.table.blockSignals(False)
            self.analysis_panel.sync(self.p);self.sync_wave_controls()
            self.sync_motion_controls();self.sync_selection()
        else:
            self.refresh_ui()
            self.properties.title.setText(self.properties.breadcrumb(self.properties.current))
            self.design_details.sync()
        self.scene.setCurrentText(image_scene(self.p));self.image_exposure.setValue(self.p.preview.get('exposure',0))
        self.sync_preview_controls()
        self.chart_scale.setValue(self.p.preview.get('chart_scale',1.));self.chart_controls.setVisible(self.p.preview['scene']=='Focus chart' and self.mesh_scene is None);self.flare_scene_note.setVisible(self.p.preview['scene']=='Flare bench')
        self.render_section.sync()
        self.flare_panel.sync(self.p)
        defaults={'environment_strength':.15,'light_intensity':.85,'subject_scale':1.,'subject_x':0.,'subject_y':0.,'subject_rotation_y':0.}
        for key,number in self.scene_numbers.items():number.setValue(float(self.p.preview.get(key,defaults[key])))
        from .render_settings import reference_samples
        self.render_samples.setValue(reference_samples(self.p))

        flare=self.p.preview['scene']=='Flare bench';imported=bool(self.p.preview.get('scene_path'))
        from .render_settings import complete_frame_scene
        self.subject_group.setVisible(imported and not flare);self.lighting_group.setVisible(not flare);self.sampling_group.setVisible(not complete_frame_scene(self.p))
        self.loading=False
        if hasattr(self,'preview_tools'):
            self.preview_tools.sync()
        if hasattr(self,'lens_strip'):
            if update_lens:self.lens_strip.sync()
            else:self.lens_strip.sync_document()
        self.ui_events.preview_changed.emit()
    def set_preview_status(self,text,detail=''):
        self.preview_status.setText(text);self.preview_status.setToolTip(detail or text)
    def guard(self,fn):
        try:return fn()
        except Exception as e:
            from .ui.messages import describe_error
            if self.interacting or self.lens_view.gesture:
                # Never open a modal dialog under a held mouse button; keep the last valid draft.
                self.statusBar().showMessage(describe_error(e),8000);return None
            QMessageBox.warning(self,'Cannot apply change',describe_error(e));self.refresh()
    def flush_pending_edit(self):
        """Apply pending document fields, including cells and popped-out areas, before a command."""
        from PySide6.QtWidgets import QAbstractSpinBox,QLineEdit,QPlainTextEdit,QTextEdit
        focus=QApplication.focusWidget() or self.focusWidget()
        if focus is None:return
        top=QWidget.window(focus)
        if top is not self and top not in self.workspaces.area_windows:return
        widget=focus
        while widget is not None and not isinstance(widget,QAbstractSpinBox):widget=widget.parentWidget()
        if widget is not None:
            if widget.lineEdit().isModified():widget.interpretText()
        elif isinstance(focus,(QLineEdit,QPlainTextEdit,QTextEdit)):
            # FocusOut publishes delegate cells and provenance fields through their normal handlers.
            focus.clearFocus()
    def edit_analysis(self,k,v):
        if self.loading:return
        p=self.p.clone();p.analysis[k]=v;self.guard(lambda:self.commit(p,('analysis',k)))
    def show_analysis_conditions(self):
        """Fields, wavelengths and analysis conditions are edited in the inspector."""
        self.reveal_properties('analysis')
    def edit_attr(self,k,v):
        if self.loading:return
        p=self.p.clone();setattr(p,k,v);self.guard(lambda:self.commit(p,('attr',k)))
    def edit_preview(self,k,v):
        if self.loading:return
        from .preview_state import transition
        p=transition(self.p,scene=v) if k=='scene' else self.p.clone()
        if k!='scene':p.preview[k]=v
        self.guard(lambda:self.commit(p,None if k=='scene' else ('preview',k)))
    def select_sensor(self):
        """Canvas click on the sensor: the same context as choosing it in the browser."""
        self.sensor_selected=True;self.properties.show_tab('lens');self.selection_group.setEnabled(False)
        self.sync_selection();self.statusBar().showMessage('Sensor selected')
    def select_surface(self,index):
        leaving_sensor = self.sensor_selected
        self.sensor_selected=False;self.selection_group.setEnabled(True)
        self.lens_view.index=index;self.lens_view.update();self.sync_selection()
        if leaving_sensor:
            self.properties.show_tab('element' if 'element' in self.properties.applicable else 'surface')
    def sync_selection(self,p=None):
        p=self.p if p is None else p
        old=self.loading;self.loading=True;i=self.lens_view.index;s=p.surfaces[i]
        # The fields follow p, which is the live draft during a gesture (a duplicate can add surfaces).
        try:
            self.position.setValue(p.positions()[i]);self.sensor.setValue(p.sensor_distance)
            self.aperture.setValue(s.aperture);self.radius.setValue(s.radius);self.radius.setEnabled(s.kind in ('sphere','asphere','cylinder'));self.spacing.setValue(s.thickness);self.spacing.setEnabled(i<len(p.surfaces)-1)
            names=list(p.materials)
            if [self.glass.itemText(j) for j in range(self.glass.count())]!=names:self.glass.clear();self.glass.addItems(names)
            self.glass.setCurrentText(s.material);self.selection_group.setTitle(surface_list(self.lens_view.selection))
            self.table.blockSignals(True);self.table.clearSelection()
            from PySide6.QtCore import QItemSelectionModel
            for row in self.lens_view.selection:self.table.selectionModel().select(self.table.model().index(row,0),QItemSelectionModel.Select|QItemSelectionModel.Rows)
            column=max(0,self.table.currentColumn()) if self.table.currentRow()==i else 0
            self.table.selectionModel().setCurrentIndex(self.table.model().index(i,column),QItemSelectionModel.NoUpdate)
            from .ui.inspector import sync_surface_inspector
            sync_surface_inspector(self,s,p)
        finally:
            self.table.blockSignals(False);self.loading=old
        if not self.interacting:
            self.refresh_ui()  # titles and command state refresh once the gesture ends
            from .ui.properties import sync_properties
            sync_properties(self)
        elif getattr(self,'element_tab',None) is not None and self.properties.current=='element':
            # Properties follows the drag: the Element tab shows the live draft.
            self.element_tab.sync(p)
        self.session.selection=tuple(p.surfaces[row].uid for row in self.lens_view.selection);self.session.sensor_selected=getattr(self,'sensor_selected',False)
    # Per-surface values edit only the active surface when several are selected;
    # pose and aperture edits apply to the whole selection as a group.
    PER_SURFACE=('radius','thickness','material','kind','conic')
    def edited_surfaces(self,key):
        return [self.lens_view.index] if key in self.PER_SURFACE else list(self.lens_view.selection)
    def edit_surface(self,key,value):
        if self.loading or getattr(self,'sensor_selected',False):return
        p=self.p.clone();targets=self.edited_surfaces(key)
        for i in targets:setattr(p.surfaces[i],key,value)
        self.guard(lambda:self.commit(p,('surface',key,tuple(p.surfaces[i].uid for i in targets))))
    def edit_surface_pose(self,key,axis,value):
        if self.loading or getattr(self,'sensor_selected',False):return
        p=self.p.clone()
        for index in self.lens_view.selection:getattr(p.surfaces[index],key)[axis]=value
        self.guard(lambda:self.commit(p,('pose',key,axis,tuple(self.lens_view.selection))))
    def edit_coefficient(self,index,value):
        if self.loading or getattr(self,'sensor_selected',False):return
        p=self.p.clone();active=self.lens_view.index
        p.surfaces[active].coefficients[index]=value
        self.guard(lambda:self.commit(p,('coefficient',index,p.surfaces[active].uid)))
    def edit_position(self,value):
        if self.loading or getattr(self,'sensor_selected',False):return
        self.guard(lambda:self.commit(move_selection(self.p,self.lens_view.selection,value-self.p.positions()[self.lens_view.index]),('position',tuple(self.lens_view.selection))))
    def set_aperture(self,value):
        if self.loading:return
        self.edit_surface('aperture',value)
    def move_surface(self,index,delta):
        self.guard(lambda:self.commit(move_selection(self.p,[index],delta)))
    def table_changed(self,row,column):
        if self.loading:return
        def apply():
            p=self.p.clone();s=p.surfaces[row];v=self.table.item(row,column).text()
            if 6<=column<=9 or column>=12:s.coefficients[column-6 if column<12 else column-8]=float(v)
            else:setattr(s,['kind','radius','thickness','aperture','material','conic','','','','','angle','group'][column],v if column in (0,4,11) else float(v))
            self.commit(p)
        self.guard(apply)
    def add_surface(self):
        self.construct('insert','plane')
    def delete_surface(self):
        self.construct('delete',None)
    def undo(self):
        if self.workspaces.pointer_over_chrome():self.workspaces.undo_layout();return
        # Undo during a gesture only cancels the gesture.
        if self.lens_view.gesture and self.lens_view.gesture.get('kind') not in ('pan','navigation'):self.lens_view.cancel_gesture();self.cancel_interaction() if self.interacting else None;return
        if self.interacting:self.cancel_interaction();return
        self.flush_pending_edit()
        if self.undo_stack:
            def apply():
                p=Project.from_dict(self.undo_stack[-1])
                if self.prepare_scene_change(p,apply):return
                self.reconcile_scene(p);self.changed(self.session.undo())
            self.guard(apply)
    def redo(self):
        if self.workspaces.pointer_over_chrome():self.workspaces.redo_layout();return
        if self.lens_view.gesture and self.lens_view.gesture.get('kind') not in ('pan','navigation'):self.lens_view.cancel_gesture();self.cancel_interaction() if self.interacting else None;return
        if self.interacting:self.cancel_interaction();return
        self.flush_pending_edit()
        if self.redo_stack:
            def apply():
                p=Project.from_dict(self.redo_stack[-1])
                if self.prepare_scene_change(p,apply):return
                self.reconcile_scene(p);self.changed(self.session.redo())
            self.guard(apply)
    def focus(self):self.guard(lambda:self.commit(autofocus(self.p,self.p.preview['distance'])))


    def snapshot(self):
        name,ok=QInputDialog.getText(self,'Save named snapshot','Name')
        if ok and name:
            p=self.p.clone();d=p.to_dict();d['snapshots']={};p.snapshots[name]=d;self.commit(p)
    def restore_snapshot(self):
        if not self.p.snapshots:self.statusBar().showMessage('This design has no saved snapshots.');return
        name,ok=QInputDialog.getItem(self,'Restore snapshot','Design',list(self.p.snapshots),0,False)
        if ok and name in self.p.snapshots:
            def apply():
                p=Project.from_dict(self.p.snapshots[name]);p.snapshots=copy.deepcopy(self.p.snapshots);self.commit(p)
            self.guard(apply)
    def _edit_with(self,name):
        from . import editing
        def apply():
            p=getattr(editing,name)(self,self.p)
            if p is not None:self.commit(p)
        self.guard(apply)
    def materials(self):self._edit_with('materials')
    def configurations(self):self._edit_with('configurations')
    def settings(self):self.show_analysis_conditions()
    def render_settings(self):self._edit_with('render_settings')
    def aperture_stop(self):
        from .optics import pupil_info,set_f_number
        def apply():
            p=self.p.clone();stops=[i for i,s in enumerate(p.surfaces) if s.kind=='stop']
            if not stops:
                choices=[i for i,s in enumerate(p.surfaces) if s.material=='Air' and i<len(p.surfaces)-1 and s.thickness>0]
                labels=['In front of the first surface']+[f'After surface {i+1}' for i in choices]
                label,ok=QInputDialog.getItem(self,'Aperture stop and f-number','Stop location',labels,0,False)
                if not ok:return
                if label==labels[0]:
                    p.surfaces.insert(0,Surface(0,10,p.surfaces[0].aperture,'Air','stop'))
                    for group in p.focusing.get('groups',[]):group['surfaces']=[j+1 for j in group['surfaces']]
                else:
                    i=choices[labels.index(label)-1];gap=p.surfaces[i].thickness;p.surfaces[i].thickness=gap/2;p.surfaces.insert(i+1,Surface(0,gap/2,min(p.surfaces[i].aperture,p.surfaces[i+1].aperture),'Air','stop',group=p.surfaces[i].group))
                    for group in p.focusing.get('groups',[]):
                        includes=min(group['surfaces'])<=i<max(group['surfaces']);group['surfaces']=[j+1 if j>i else j for j in group['surfaces']]
                        if includes:group['surfaces'].append(i+1);group['surfaces'].sort()
            info=pupil_info(p);current=info.get('f_number_xy',[None])[0]
            if current is None:raise ValueError('Cannot determine a finite entrance pupil for this stop.')
            value,ok=QInputDialog.getDouble(self,'Physical aperture','Stop f-number X (paraxial; other clear apertures may clip)',current,.1,256,3)
            # OK on the unchanged (rounded) value must not move the stop.
            if ok and value!=round(current,3):self.commit(set_f_number(p,value))
            # A newly inserted stop is kept even when its f-number is accepted unchanged.
            elif ok and not stops:self.commit(p)
        self.guard(apply)
    def compare_designs(self):
        if self.candidate:before=self.p.clone();after=self.candidate[0].clone()
        elif self.undo_stack:before=Project.from_dict(self.undo_stack[-1]);after=self.p.clone()
        else:self.statusBar().showMessage('Edit a design or solve a candidate before comparing');return
        from .services.comparisons import calculate
        first,last=DocumentSession(before).snapshot(calculation_only=True),DocumentSession(after).snapshot(calculation_only=True);scene=self.mesh_scene
        self.jobs.submit(self.revision,'comparison',lambda cancel:calculate(first,last,cancel,scene))
    def coating(self):
        idx=self.lens_view.index
        from .editing import table_dialog
        def parse(rows):
            values=[]
            for wavelength,fraction in rows:
                if not str(wavelength).strip() and not str(fraction).strip():continue
                w,f=float(wavelength),float(fraction)
                if not (w>0 and 0<=f<=1):raise ValueError('Wavelengths must be positive and reflectance between 0 and 1')
                values.append([w,f])
            values.sort()
            q=self.p.clone();q.surfaces[idx].reflectance=values;return q
        rows=[[w,f] for w,f in self.p.surfaces[idx].reflectance]
        p=table_dialog(self,'Surface reflectance',['Wavelength (µm)','Reflectance (0 to 1)'],rows,parse,'Leave the table empty to use Fresnel reflection from the refractive indices.')
        if p is not None:self.guard(lambda:self.commit(p))
    def refresh_analysis(self):
        if self.closing:return
        self.analyze_when_idle()
        if self.wave_settings:self.run_wave({**self.wave_settings,'pixels':int(self.p.analysis.get('wave_pixels',65))})
        # Slow analyses shown with Automatic on follow the change too, once per source.
        from .ui.analysis_editor import run_source
        for source in sorted(self.analysis_hub.auto_sources()):
            if self.analysis_hub.state(source)[0]!='updating':run_source(self,source)
            else:self.analysis_hub.pending.add(source)
    def analyze_when_idle(self,attempt=0):
        if self.closing:return
        if attempt<20 and (self.render_busy or self.interacting or any(k in self.jobs.active for k in ('render','draft','flare_fast'))):
            QTimer.singleShot(250,lambda:self.analyze_when_idle(attempt+1));return
        self.automatic_analysis=True
        try:self.analyze()
        finally:self.automatic_analysis=False
    def analyze(self):
        """An explicit request brings the ray analysis panel forward; automatic
        refreshes leave the current panel in place."""
        if self.closing:return
        if not getattr(self,'automatic_analysis',False):
            uid=self.workspaces.find_area('analysis',lambda state:state.get('type','spots') in ('spots','distortion','field_curvature','lateral_color','transmission','pupil_map','ray_table'))
            if uid:self.workspaces.focus(uid)
        self.analysis_hub.set_state('analysis','updating','Tracing fields and wavelengths')
        import uuid
        from .contracts import TaskRequest
        request=TaskRequest(uuid.uuid4().hex,'spots',self.session.snapshot(),json.dumps({'grid':int(self.p.analysis.get('pupil_grid',25))}).encode(),self.p.analysis.get('backend','auto'));self.statusBar().showMessage('Tracing fields and wavelengths…')
        def work(cancel):
            from .analysis_runs import save_run
            from .services.calculations import calculate
            result=calculate(request,cancel)
            if result.completion.value=='done':
                result.data['run_path']=str(save_run(request.snapshot.project(),'spots',request.settings,result.data,cancel=cancel))
                # Every refresh is kept as a run; the count stays bounded during long sessions, not only at launch.
                from .retention import prune
                try:prune(only='analysis-runs')
                except Exception:
                    import logging
                    logging.getLogger('LensStudio').exception('Run retention failed')
            return result
        self.jobs.submit(self.revision,'analysis',work)
    def wave(self):
        """Calculate with the sampling chosen in the Wave optics panel."""
        self.reveal_analysis('wave')
        if not self.wave_field.count() or not self.wave_wavelength.count():self.statusBar().showMessage('Add a field and a wavelength in the Analysis tab first.');return
        self.run_wave({'field':list(self.wave_field.currentData()),'wavelength':float(self.wave_wavelength.currentData()),'grid':self.wave_grid.value(),'pixels':self.wave_pixels.value()})
    def sync_wave_controls(self):
        self.wave_pixels.blockSignals(True);self.wave_pixels.setValue(int(self.p.analysis.get('wave_pixels',65)));self.wave_pixels.blockSignals(False)
        # Fields are the analysis X/Y pairs; a Y-only field is calculated at its own angle.
        from .optics import field_specs,field_xy
        for combo,values,unit in [(self.wave_field,[field_xy(f) for f in field_specs(self.p)],'°'),(self.wave_wavelength,self.p.wavelengths,' µm')]:
            current=combo.currentData();combo.blockSignals(True);combo.clear()
            for value in values:
                data=tuple(float(v) for v in value) if combo is self.wave_field else float(value)
                combo.addItem((', '.join(f'{v:g}' for v in data) if combo is self.wave_field else f'{data:g}')+unit,data)
            index=next((i for i in range(combo.count()) if combo.itemData(i)==current),-1);combo.setCurrentIndex(index if index>=0 else 0);combo.blockSignals(False)
    def run_wave(self,settings):
        from .contracts import TaskRequest
        from .services.calculations import paired_wave
        import uuid
        from .optics import field_specs,field_xy
        if field_xy(settings['field']) not in [field_xy(f) for f in field_specs(self.p)] or settings['wavelength'] not in self.p.wavelengths:
            self.wave_settings=None
            self.analysis_hub.set_state('wave','stale','The field or wavelength of this result was removed. Choose them in Properties > Analysis and Update.')
            return
        self.wave_settings=dict(settings);self.analysis_hub.set_state('wave','updating','Integrating two pupil samplings');request=TaskRequest(uuid.uuid4().hex,'monochromatic_wave',self.session.snapshot(),json.dumps(settings).encode(),self.p.analysis.get('backend','auto'))
        self.statusBar().showMessage('Integrating and comparing two pupil samplings…');self.jobs.submit(self.revision,'wave',lambda cancel:paired_wave(request,cancel))
    def optimize(self):
        return self.open_optimizer('Local least squares')
    def open_optimizer(self,method):
        """The Optimizer editor in the current workspace or the Optimize workspace."""
        from .ui.optimize_window import show
        widget=self.reveal_editor('optimizer')
        if widget is None:return show(self,method)
        from .ui.editors import optimizer_page
        page=optimizer_page(self)
        return page.open_method(method,embedded=True)
    def patent_dialog(self):
        d=QDialog(self);d.setWindowTitle('Design details');d.resize(640,420);layout=QFormLayout(d);widgets={}
        from PySide6.QtWidgets import QLineEdit
        for key,label in [('design_family','Design family'),('patent','Patent number / link'),('source','Source / provenance'),('designer','Designer'),('notes','Design notes')]:
            w=QPlainTextEdit(str(self.p.provenance.get(key,''))) if key=='notes' else QLineEdit(str(self.p.provenance.get(key,'')));widgets[key]=w;layout.addRow(label,w)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);buttons.accepted.connect(d.accept);buttons.rejected.connect(d.reject);layout.addRow(buttons)
        try:
            if d.exec():
                p=self.p.clone();p.provenance.update({k:(w.toPlainText() if isinstance(w,QPlainTextEdit) else w.text()) for k,w in widgets.items()});self.commit(p)
        finally:
            from .ui.dialogs import delete_dialog
            delete_dialog(d)
    def jitter_dialog(self):
        return self.open_optimizer('Jitter search')

    def reference_manifest(self):
        from .editing import table_dialog
        paths,_=QFileDialog.getOpenFileNames(self,'Select native reference prescriptions','','Native lenses (*.lens)')
        if not paths:return
        rows=[]
        for path in paths:
            p=Project.load(path);rows.append([path,p.provenance.get('design_family',''),p.provenance.get('source',''),'no','no'])
        def parse(rows):
            records=[]
            for path,family,source,verified,altered in rows:
                if not family or not source:raise ValueError('Each reference needs a source citation and design/patent family')
                if verified.lower() not in ('yes','no') or altered.lower() not in ('yes','no'):raise ValueError('Review columns must be yes or no')
                records.append({'path':path,'family':family,'source':source,'verified_prescription':verified.lower()=='yes','altered':altered.lower()=='yes'})
            return {'schema':1,'records':records}
        manifest=table_dialog(self,'Review real-lens references',['Native path','Design / patent family','Source citation','Complete prescription reviewed?','Altered prescription?'],rows,parse,'Review the original source, complete surfaces, units, stop, glass model and saved operating conditions. Unreviewed or altered entries are rejected during training. Screening thresholds remain editable in the saved manifest.')
        if manifest is not None:
            path,_=QFileDialog.getSaveFileName(self,'Save reviewed manifest','reference-manifest.json','JSON (*.json)')
            if path:Path(path).write_text(json.dumps(manifest,indent=2),encoding='utf8')
    def train_references(self):
        from .reference_library import train_library
        manifest,_=QFileDialog.getOpenFileName(self,'Reviewed reference manifest','','JSON (*.json)')
        if not manifest:return
        output,_=QFileDialog.getSaveFileName(self,'Save private reference model','reference-model.json','JSON (*.json)')
        if not output:return
        def work(cancel):
            result=train_library(manifest,cancel)
            if cancel.is_set():raise InterruptedError('Training cancelled')
            Path(output).write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf8')
            return output,result
        self.jobs.submit(self.revision,'reference_training',work)
    def focus_dialog(self):
        from .design import focus_optimize
        d=QDialog(self);d.setWindowTitle('Focus groups');d.resize(750,440);layout=QVBoxLayout(d);layout.addWidget(QLabel('Define up to five sections. Surface numbers are one-based.\nEach section moves as a rigid axial group; the sensor plane stays fixed.'))
        table=QTableWidget(5,5);table.setHorizontalHeaderLabels(['Group name','First surface','Last surface','Min travel mm','Max travel mm']);groups=self.p.focusing.get('groups') or [{'name':'Whole lens','surfaces':list(range(len(self.p.surfaces))),'travel':[-20,5]}]
        def populate(items):
            table.clearContents()
            for i,g in enumerate(items):
                for j,v in enumerate([g['name'],min(g['surfaces'])+1,max(g['surfaces'])+1,*g['travel']]):table.setItem(i,j,QTableWidgetItem(str(v)))
        populate(groups);layout.addWidget(table)
        def partition():
            from .design import suggest_focus_groups
            populate(suggest_focus_groups(self.p))
        layout.addWidget(button('Suggest focus groups',partition));form=QFormLayout();near=QDoubleSpinBox();near.setRange(50,100000);near.setValue(500);far=QDoubleSpinBox();far.setRange(100,1e9);far.setValue(1000000);samples=QSpinBox();samples.setRange(2,20);samples.setValue(5);form.addRow('Near subject distance (mm)',near);form.addRow('Far subject distance (mm)',far);form.addRow('Solved focus positions',samples);layout.addLayout(form)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);buttons.button(QDialogButtonBox.Ok).setText('Solve focusing motion');buttons.accepted.connect(d.accept);buttons.rejected.connect(d.reject);layout.addWidget(buttons)
        def apply():
            groups=[]
            for i in range(5):
                if not table.item(i,0) or not table.item(i,0).text().strip():continue
                values=[table.item(i,j).text() for j in range(5)];groups.append({'name':values[0],'surfaces':list(range(int(values[1])-1,int(values[2]))),'travel':[float(values[3]),float(values[4])]})
            if near.value()>=far.value():raise ValueError('Near distance must be smaller than far distance')
            p=self.p.clone();p.focusing={'enabled':True,'groups':groups,'samples':[]};p.validate();self.commit(p);distances=1/np.linspace(1/far.value(),1/near.value(),samples.value());self.statusBar().showMessage('Solving floating focus groups…');self.jobs.submit(self.revision,'focus_groups',lambda c:focus_optimize(p,distances,cancel=c))
        from .ui.inline_editors import finish
        finish(self,d,on_accept=lambda:self.guard(apply))
    def queue_path_table(self,metrics):
        """The path table follows flare frames at most four times a second; repainting
        it on every frame while the light is dragged costs several milliseconds."""
        import time
        self.pending_path_metrics=(self.session.identity,metrics)
        def show():
            identity,latest=self.pending_path_metrics
            # A queued update belongs to the document that produced it.
            if identity==self.session.identity:self.flare_panel.table.set_metrics(latest);self.path_table_shown=time.monotonic()
        if not hasattr(self,'path_table_timer'):
            self.path_table_timer=QTimer(self);self.path_table_timer.setSingleShot(True);self.path_table_timer.setInterval(250);self.path_table_timer.timeout.connect(show)
        # A different set of paths is shown at once, so row actions match the rows;
        # only energy updates for the same paths are coalesced.
        structural=tuple(tuple(m['path']) for m in metrics)!=self.flare_panel.table.model().paths
        if structural or getattr(self,'path_table_shown',0)<time.monotonic()-.25:
            self.path_table_timer.stop();show()
        elif not self.path_table_timer.isActive():self.path_table_timer.start()
    def isolate_ghost(self,row,column):
        if hasattr(self,'ghost_metrics') and row<len(self.ghost_metrics):
            self.flare_tools.select(row)
            metric=self.ghost_metrics[row];path=tuple(metric['path']);snapshot=self.session.snapshot(calculation_only=True);wavelength=self.p.analysis.get('reference_wavelength',.5875618)
            from .services.flare_inspection import inspect
            self.jobs.submit(self.revision,'flare_inspection',lambda cancel:(metric,inspect(snapshot,path,wavelength,cancel)))
    def offer_candidate(self,title,message,candidate,revision):
        """A finished search is offered without blocking the window, so it never
        interrupts an edit in progress. Applying is refused after further edits."""
        box=QMessageBox(QMessageBox.Question,title,message,QMessageBox.Apply|QMessageBox.Discard,self)
        box.setAttribute(Qt.WA_DeleteOnClose);box.setWindowModality(Qt.NonModal)
        def chosen(button):
            if box.standardButton(button)!=QMessageBox.Apply or self.closing:return
            if revision!=self.revision:self.statusBar().showMessage('The design changed after this search; the candidate was not applied.',10000);return
            self.guard(lambda:self.commit(candidate))
        box.buttonClicked.connect(chosen);box.show();self.candidate_box=box
        return box
    def report_error(self,title,message,details=None):
        """Non-modal and persistent: a failed save or export must stay visible
        without interrupting an edit in progress."""
        if isinstance(message,BaseException):
            # A failure passed directly is described in plain words; its own text goes to the details.
            from .errors import plain_message
            details=details or str(message);message=plain_message(message)
        elif details is None and getattr(message,'details',None) not in (None,str(message)):
            # A background failure keeps its technical text under Show details.
            details=message.details
        box=QMessageBox(QMessageBox.Warning,title,message,QMessageBox.Ok,self)
        box.setAttribute(Qt.WA_DeleteOnClose);box.setWindowModality(Qt.NonModal)
        if details:box.setDetailedText(details)
        box.show();self._transient_status=True
        try:self.statusBar().showMessage(message,15000)
        finally:self._transient_status=False
        if hasattr(self,'activity'):self.activity.log(message,level='error')
        return box
    def job_done(self,revision,kind,result):
        from .contracts import TaskResult
        from .jobs import base_kind
        kind=base_kind(kind);provenance=None;fingerprint=None;origin=revision
        if isinstance(result,TaskResult):
            if result.request.snapshot.session_id!=self.session.identity:return
            fingerprint=getattr(result.request.snapshot,'optical_fingerprint',None)
            if result.completion.value!='done':
                if kind=='imaging_report':
                    source=result.request.kind
                    if result.completion.value=='cancelled':self.analysis_hub.set_state(source,'','')
                    else:self.analysis_hub.failed(source,result.error or result.completion.value)
                elif kind in ('analysis','wave') and not self.job_running(kind):
                    # No newer calculation of this kind is running: the area leaves Updating.
                    if result.completion.value=='cancelled':
                        if self.analysis_hub.state(kind)[0]=='updating':self.analysis_hub.set_state(kind,'stale','Calculation cancelled. Update to calculate again.')
                    else:self.analysis_hub.failed(kind,result.error or result.completion.value)
                if revision==self.revision:
                    from .ui.activity import kind_label
                    self.statusBar().showMessage(kind_label(kind)+(' failed: '+result.error if result.error else ' '+result.completion.value))
                return
            provenance=result.provenance;result=result.data
        if self.blender_preview_paused and kind in ('render','draft','flare','flare_fast','flare_refine','flare_physical','bokeh'):return
        if kind=='scene':
            path,scene,apply=result
            if revision!=self.revision or self.closing:scene.close();return
            previous=self.mesh_scene;previous_path=self.scene_path
            document=(self.p,self.path,self.dirty,self.revision,list(self.undo_stack),list(self.redo_stack))
            self.mesh_scene=scene;self.scene_path=path
            try:
                apply()
                adopted=self.p.preview.get('scene_path')
                if not adopted or str(Path(adopted).resolve())!=path:raise RuntimeError('Subject change did not adopt its document')
            except Exception:
                self.mesh_scene=previous;self.scene_path=previous_path;scene.close()
                self.p,self.path,self.dirty,self.revision,self.undo_stack,self.redo_stack=document
                self.jobs.cancel();self.restart_render();self.refresh()
                raise
            if previous:self.retired_scenes.append(previous)
            self.release_retired();self.statusBar().showMessage('Imported '+Path(path).name+' | '+scene.backend)
            return
        if kind=='doctor':self.show_imaging_report('installation_doctor',result);return
        if kind == 'startup-save':self.statusBar().showMessage('Startup file saved. Future launches and new designs will use this project and workspace.',10000);return
        if kind in ('report-export','export'):
            path = result.get('path', result) if isinstance(result, dict) else result
            self.statusBar().showMessage('Exported '+Path(str(path)).name,10000);return
        # Explicitly requested reports describe their own snapshot and are shown even after further edits.
        if kind=='imaging_report':
            title,data,path=result;self.last_analysis_run=path
            shown=title in self.analysis_hub.shown_sources()
            if fingerprint is not None:self.analysis_hub.report(title,data,revision,fingerprint)
            elif revision==self.revision or self.compatible_revisions.get(revision)==self.session.optical_fingerprint:self.analysis_hub.report(title,data)
            else:self.analysis_hub.report(title,data,revision,self.compatible_revisions.get(revision))
            if title in self.analysis_hub.pending:
                # An automatic update arrived while this ran: calculate the current design now.
                self.analysis_hub.pending.discard(title)
                from .ui.analysis_editor import run_source
                run_source(self,title)
            if not shown:self.show_imaging_report(title,data)
            self.statusBar().showMessage('Analysis saved to History > Runs',6000);return
        if kind=='batch':self.show_imaging_report('batch_results',result);return
        if kind=='comparison':
            from .ui.comparisons import show
            show(self,result);return
        if revision!=self.revision:
            # Compatible when calculated for the same optics: the task's own fingerprint, or the revision map.
            same=fingerprint==self.session.optical_fingerprint if fingerprint is not None else self.compatible_revisions.get(revision)==self.session.optical_fingerprint
            compatible=kind in ('analysis','wave','imaging_report','motion_diagnostics','bokeh','focal_surface') and same
            frame_report={}
            if kind=='render' and isinstance(result,tuple) and len(result)>1 and isinstance(result[1],tuple):
                frame_report=result[1][1]
            elif kind=='flare_physical' and isinstance(result,tuple) and len(result)>1 and len(result[1])>4:
                frame_report=result[1][4]
            if frame_report.get('complete'):
                source=frame_report.get('generation',{})
                compatible=bool(source.get('scene_fingerprint') and source.get('session_id')==self.session.identity
                                and source['scene_fingerprint']==self.session.scene_fingerprint)
            if not compatible:return
            revision=self.revision
        if kind in ('analysis','wave'):
            self.analysis_hub.record_origin(kind,origin,fingerprint if fingerprint is not None else self.session.optical_fingerprint)
        if provenance is not None:self.session.results[kind+'_provenance']=provenance
        if kind=='flare_inspection':
            metric,report=result;self.lens_view.inspected_paths=report['paths_mm'];self.lens_view.update();self.flare_panel.details.setText('Path '+str(report['path'])+f' · relative sensor energy {metric["energy"]:.9g} · {metric["valid_rays"]} image rays\n'+json.dumps(report['diagnostics'])+'\n'+'; '.join(report['model_warnings']));self.session.results['flare_inspection']=report;return
        if kind=='motion_diagnostics':
            if self.closing:return
            self.present_motion_findings(result);return
        if kind=='focal_surface':
            _,data,path=result;self.session.results['focal_surface']=data
            self.optical_previews.accept_surface(data);return
        if kind=='bokeh':
            self.optical_previews.accept_bokeh(result);return
        if kind=='draft':
            generation,(image,failed_gpu,reason)=result
            if reason and failed_gpu is not None and failed_gpu is self.gpu:self.retire_gpu(failed_gpu,reason)
            # Show any draft newer than the last one shown in this gesture.
            if self.interacting and getattr(self,'interaction_start',0)<=generation and generation>getattr(self,'draft_shown_generation',-1):
                self.draft_shown_generation=generation
                if isinstance(image,tuple):
                    image,metrics,report=image;self.flare_tools.accept(metrics,report)
                    if report.get('estimator')=='device_motion_flare':
                        self.preview_image.badge='Live draft'
                if isinstance(image,np.ndarray) and image.dtype==np.float32 and image.flags.owndata:image.setflags(write=False)  # worker frame, owned here
                self.preview_image.show_array(image,normalize=self.p.preview['scene']=='Flare bench',exposure=self.p.preview.get('exposure',0));self.preview_status.setText('Draft · refining on release')
            return
        if kind in ('flare_fast','flare_refine','flare_physical'):
            generation,payload=result
            if generation!=getattr(self,'flare_generation',0):return
            if kind=='flare_physical' and len(payload)>4 and payload[4].get('complete'):
                image,metrics,failed_gpu,reason,report=payload
                if reason and failed_gpu is not None and failed_gpu is self.gpu:self.retire_gpu(failed_gpu,reason)
                self.present_complete_frame(image,report,generation,source='flare',metrics=metrics)
                return
            if kind in ('flare_fast','flare_refine'):
                image,metrics,cache=payload;self.current_preview_report=cache
                if isinstance(image,np.ndarray) and image.dtype==np.float32:image.setflags(write=False)  # cached frames are immutable
                note=f'{cache["paths"]} reflection paths · '+('refined' if cache['refinement_levels'] else 'refining')
                detail=f'Fast flare: {cache["paths"]} paths, pupil grid {cache["grid"]}, '+(f'refined {cache["refinement_levels"]} levels' if cache['refinement_levels'] else 'interactive sampling')
                if kind=='flare_fast':self.schedule_flare_refinement(generation)
                levels=int(self.p.preview.get('flare_refinement',2));refined=cache['refinement_levels']>=levels
                self.flare_panel.set_progress(f'Fast · {cache["paths"]} paths · '+('complete' if refined else 'refining…'),1 if refined else None,1)
            else:
                image,metrics,failed_gpu,reason=payload[:4];report=payload[4] if len(payload)>4 else {}
                if self.flare_pass:
                    previous_report=self.current_preview_report
                    report={**report,**{key:previous_report.get(key,0)+report.get(key,0) for key in ('rays','valid','numerical','barrel_clipped','clipped','tir')}}
                report['qualified']=False if report.get('numerical',0) or report.get('model_warnings') else None;report['sampling_qualified']=None;report['completion']='done' if self.flare_pass+1>=int(self.p.preview.get('flare_passes',16)) else 'incomplete';self.current_preview_report=report
                if reason and failed_gpu is not None and failed_gpu is self.gpu:self.retire_gpu(failed_gpu,reason)
                # In-place FP64 accumulation; each published mean is a new float32 frame.
                previous=self.flare_mean if self.flare_accum is not None else None
                if self.flare_accum is None:self.flare_accum=image.astype(np.float64)
                else:np.add(self.flare_accum,image,out=self.flare_accum)
                self.flare_pass+=1;image=np.empty(image.shape,np.float32);np.multiply(self.flare_accum,1/self.flare_pass,out=image,casting='unsafe');image.setflags(write=False);self.flare_mean=image
                difference=float(np.abs(image-previous).sum(dtype=np.float64)/max(image.sum(dtype=np.float64),1e-20)) if previous is not None else float('nan')
                note=f'Pass {self.flare_pass} of {self.p.preview.get("flare_passes",16)}'
                import time
                passes=int(self.p.preview.get('flare_passes',16));left=(time.monotonic()-getattr(self,'flare_started',time.monotonic()))/self.flare_pass*(passes-self.flare_pass)
                self.flare_panel.set_progress(f'Final · pass {self.flare_pass} of {passes}'+(f' · about {left:.0f} s remaining' if self.flare_pass<passes and left>=1 else ' · complete' if self.flare_pass>=passes else ''),self.flare_pass,passes)
                detail=f'Final flare: reflection order {self.p.preview.get("reflection_order",2)}, pass {self.flare_pass} of {self.p.preview.get("flare_passes",16)}, relative image change {difference:.3g}'
                if self.flare_pass<int(self.p.preview.get('flare_passes',16)):QTimer.singleShot(0,lambda:self.next_flare_pass(generation) if generation==self.flare_generation and revision==self.revision else None)
            self.ghost_metrics=metrics
            if self.p.preview['scene']=='Flare bench':
                self.publish_image(image,'flare',generation);self.preview_image.badge=''
                self.preview_image.show_array(image,True,exposure=self.p.preview.get('exposure',0));self.presented_source=self.last_image
            self.queue_path_table(metrics)
            self.flare_tools.accept(metrics,self.current_preview_report)
            if self.current_preview_report.get('model_warnings'):note+=' · '+' · '.join(self.current_preview_report['model_warnings'])
            note+=numerical_note(self.current_preview_report)
            self.set_preview_status(note,detail);return
        if kind=='render':
            generation,result,failed_gpu,reason=result
            if reason and failed_gpu is not None and failed_gpu is self.gpu:self.retire_gpu(failed_gpu,reason)
            if generation!=getattr(self,'render_generation',0):return
            report={}
            if isinstance(result,tuple):result,report=result
            self.present_complete_frame(result,report,generation)
        elif kind=='analysis':
            self.analysis_result=result;self.analysis_hub.states['analysis']=('','');self.analysis_hub.changed.emit('analysis')
            if hasattr(self,'lens_strip'):self.lens_strip.sync_metrics()
            self.statusBar().showMessage('Ray analysis complete')
        elif kind=='wave':
            self.wave_result=result;self.analysis_hub.states['wave']=('','');self.analysis_hub.changed.emit('wave')
            self.statusBar().showMessage('Wave analysis complete')
        elif kind=='flare':
            image,metrics=result;self.ghost_metrics=metrics;self.flare_panel.table.set_metrics(metrics)
            if self.p.preview['scene']=='Flare bench':self.preview_image.show_array(image,True);self.publish_image(image,'flare',getattr(self,'flare_generation',0));self.set_preview_status(f'{len(metrics)} reflection paths','Relative irradiance of every enabled reflection path')
            self.statusBar().showMessage(f'Flare calculated: {len(metrics)} reflection paths')
        elif kind=='optimize':
            candidate,report=result;self.optimization_report=report;message=f'{report["message"]}\nAchieved EFL X/Y: {report["achieved_focal_mm"]}\nAll operand tolerances met: {report["target_met"]}\nCost: {report["cost"]:.6g}\nApply this candidate?'
            failed=[r for r in report.get('targets',[]) if not r['met']]
            if failed:message+='\n\nFailed targets:\n'+'\n'.join(f"{r['type']}: {r['value']:.6g}; target {r['target']:.6g}; zoom {r['zoom']:g}; object {r['distance_mm']:g} mm" for r in failed)
            self.offer_candidate('Optimization candidate',message,candidate,revision)
        elif kind in ('jitter','focus_groups'):
            candidate,report=result;self.candidate=(candidate,report)
            if kind=='jitter':message=f'Score {report["initial_score"]:.6g} → {report["best_score"]:.6g}\nAccepted steps: {report["accepted_steps"]}\nAdded aspheres: {sum(s.kind=="asphere" for s in candidate.surfaces)-sum(s.kind=="asphere" for s in self.p.surfaces)}\nML-ranked proposals: {report["surrogate_ranked_proposals"]}'
            else:message='Sensor plane kept at %.6g mm\n'%report['sensor_plane_mm']+'\n'.join(f'{s["distance_mm"]:g} mm: '+' · '.join(f'{name}: {value:.6g} mm' for name,value in s['offsets'].items()) for s in report['samples'])
            message+='\n\nApply this candidate? The current design remains available through Undo.'
            self.offer_candidate('Design candidate',message,candidate,revision)
            self.statusBar().showMessage('Design search finished')
        elif kind=='reference_training':
            path,library=result
            QMessageBox.information(self,'Reference model saved',f'{len(library["entries"])} qualified references; {len(library["rejected"])} rejected; {len(library["priors"])} usable topology priors.\nSaved locally: {path}\nThis model is used by the legacy randomized search API. Rejection reasons and held-out families are in the JSON report.')
    def job_progress(self,revision,kind,message):
        from .ui.activity import kind_label
        if revision==self.revision:
            self._transient_status=True
            try:self.statusBar().showMessage(kind_label(kind)+': '+message)
            finally:self._transient_status=False
    def job_failed(self,revision,kind,error):
        from .jobs import base_kind
        full=kind;kind=base_kind(kind)
        if kind=='startup-save':self.report_error('Startup file could not be saved',error);return
        if kind in ('export','report-export'):self.report_error('Export failed',error);return
        if kind=='imaging_report':
            # Settled whatever the revision: the area showing it must not stay Updating.
            running=self.__dict__.get('imaging_jobs',{})
            source=next((s for s,k in running.items() if k==full),None)
            owner=self.__dict__.get('imaging_owners',{}).pop(full,self.session.identity)
            if source is not None:
                running.pop(source,None)
                if owner==self.session.identity:self.analysis_hub.pending.discard(source);self.analysis_hub.failed(source,error)
        if kind in ('analysis','wave') and revision!=self.revision and not self.job_running(kind):
            if self.analysis_hub.state(kind)[0]=='updating':self.analysis_hub.failed(kind,error)
        if revision!=self.revision:return
        if kind in ('analysis','wave'):self.analysis_hub.failed(kind,error)
        if kind in ('render','draft','flare_fast','flare_refine','flare','flare_physical'):
            if kind=='render':self.render_busy=False;self.render_error_generation=getattr(self,'render_generation',0)
            if kind.startswith('flare'):self.flare_error_generation=getattr(self,'flare_generation',0)
            image=self.preview_image
            kind_of=getattr(error,'category',None)
            category='Numerical/aiming failure' if kind_of in ('numerical','aiming','blocked') or kind_of is None and any(word in error.lower() for word in ('aim','numerical','non-finite','singular')) else 'Preview failed'
            retained = not image.image_size().isEmpty()
            image.badge = category + (' · last valid image retained' if retained else '')
            image.update()
            device = kind_of == 'device'
            self.preview_feedback('Rendering unavailable' if device else category, retry=not device)
            self.set_preview_status(str(error), getattr(error, 'details', '') or str(error))
            if kind.startswith('flare'):
                self.flare_panel.set_progress('Failed: '+error,0,1)
                self.flare_panel.progress_bar.hide();self.flare_panel.stop.setEnabled(False)
        from .ui.activity import kind_label
        self.statusBar().showMessage(kind_label(kind)+' failed: '+error)
    def bridge_dialog(self):
        from .bridge import Bridge
        if not hasattr(self,'bridge'):self.bridge=Bridge(self)
        self.bridge.show_setup()
    def changeEvent(self,event):
        super().changeEvent(event)
        # Rendering paused while minimised continues when the window is restored.
        if event.type()==QEvent.WindowStateChange and not self.isMinimized() and getattr(self,'render_paused_hidden',False):
            QTimer.singleShot(0,self.resume_hidden_render)
    def closeEvent(self,event):
        if self.closing:
            library_jobs=self.library_window.jobs if hasattr(self,'library_window') else None
            # The layout's focus estimate runs in its own pool; deleting that pool while it runs would wait with the interpreter locked.
            focus_pool=getattr(getattr(self,'lens_view',None),'focus_pool',None)
            if focus_pool is not None:self.lens_view.focus_closed=True;self.lens_view.focus_queued=None
            documents=getattr(self,'documents',None)
            if documents is not None and documents.retired_tools:documents.collect_tools()
            retiring=documents is not None and bool(documents.retired_tools)
            if retiring or not self.jobs.drained() or not self.persistence.jobs.drained() or library_jobs and not library_jobs.drained() or any(not jobs.drained() for jobs in self.aux_jobs) or focus_pool is not None and not focus_pool.waitForDone(0):
                event.ignore();QTimer.singleShot(25,self.close);return
            # Qt holds the queued comparison callback outside Python's GC.
            # Release its closure after the last live job has drained.
            if getattr(self, 'comparison_connection', None) is not None:
                self.jobs.signals.terminal.disconnect(self.comparison_connection)
                self.comparison_connection = None
            self.jobs.close()
            self.persistence.jobs.close()
            if library_jobs:library_jobs.close()
            for jobs in self.aux_jobs:jobs.close()
            if hasattr(self,'bridge'):self.bridge.close()
            self.preview_service.close()
            if self.mesh_scene:self.mesh_scene.close()
            self.release_retired()
            if self.gpu:self.gpu.close()
            # Global windows close with the main window, so the application can finish.
            for owned in [*self.__dict__.get('global_windows',{}).values(),getattr(self,'library_window',None),getattr(self,'help_dialog',None)]:
                try:
                    if owned is not None:owned.close()
                except RuntimeError:pass
            self.documents.close_recoveries();self.shutdown_complete=True;event.accept();return
        self.flush_pending_edit()
        if '--smoke' not in sys.argv and not self.documents.confirm_close(self.close):event.ignore();return
        if '--smoke' not in sys.argv and self.dirty:
            self.dirty=False
            try:self.autosave.unlink(missing_ok=True)
            except OSError:pass
        if '--smoke' not in sys.argv:
            self.workspaces.save()
        self.workspaces.close()
        self.draft_timer.stop();self.closing=True;self.flare_generation=getattr(self,'flare_generation',0)+1;self.flare_request=getattr(self,'flare_request',0)+1;self.save_recovery();self.render_timer.stop();self.auto_timer.stop();self.setEnabled(False);self.jobs.begin_close()
        self.persistence.jobs.closing=True
        for jobs in self.aux_jobs:jobs.begin_close()
        if hasattr(self,'library_window'):self.library_window.setEnabled(False);self.library_window.catalog_generation+=1;self.library_window.jobs.begin_close()
        self.statusBar().showMessage('Closing Lens Studio. Waiting for calculations to finish.')
        event.ignore();QTimer.singleShot(0,self.close)

def main():
    validation_flag=next((flag for flag in ('--defaults16-validate','--help15-validate','--navigation10-validate','--stability9-validate','--preview8-validate') if flag in sys.argv),'--preview8-validate')
    validating=validation_flag in sys.argv
    if validating:
        if '--smoke' not in sys.argv:sys.argv.append('--smoke')
        os.environ.setdefault('LENSSTUDIO_GRAPHICS','vulkan');Window.analyze=lambda self:None
    if validating:
        if validation_flag=='--defaults16-validate':
            profile=Path(sys.argv[sys.argv.index(validation_flag)+1]).resolve()/'profile'
            os.environ['LOCALAPPDATA']=str(profile/'local')
            os.environ['LENSSTUDIO_SETTINGS_DIR']=str(profile/'settings')
        settings=Path(sys.argv[sys.argv.index(validation_flag)+1]).resolve()/'settings'
        settings.mkdir(parents=True,exist_ok=True)
        # Validation never reads the user's own preferences (glass opacity, layouts).
        os.environ.setdefault('LENSSTUDIO_SETTINGS_DIR',str(settings))
        QSettings.setDefaultFormat(QSettings.IniFormat);QSettings.setPath(QSettings.IniFormat,QSettings.UserScope,str(settings))
    app=QApplication(sys.argv);apply_theme(app)
    from .ui.graphics import preflight
    preflight(app)
    w=Window()
    if validation_flag=='--help15-validate':w.setAttribute(Qt.WA_DontShowOnScreen,True)
    w.show()
    if '--startup-worker' in sys.argv:
        from .startup import ready
        QTimer.singleShot(750,lambda:ready(w))
    if validating:
        output=sys.argv[sys.argv.index(validation_flag)+1]
        if validation_flag=='--defaults16-validate':
            from .validation_defaults16 import run
            run(w,app,output);return
        if validation_flag=='--help15-validate':
            from .validation_help15 import run
            run(w,app,output);return
        if validation_flag=='--navigation10-validate':
            from .validation_navigation10 import run
            run(w,app,output);return
        if validation_flag=='--stability9-validate':
            from .validation_stability9 import run
            run(w,app,output);return
        from .validation_preview8 import run
        run(w,app,output,performance='--quick' not in sys.argv);return
    if '--smoke' in sys.argv:
        def capture():
            from .runtime import user_directory
            output=Path(sys.argv[sys.argv.index('--smoke-output')+1]) if '--smoke-output' in sys.argv else user_directory()/'smoke.png'
            output.parent.mkdir(parents=True,exist_ok=True)
            if not w.grab().save(str(output)):raise OSError('Cannot save UI capture: '+str(output))
            w.close()
        QTimer.singleShot(6000,capture)
    sys.exit(app.exec())
if __name__=='__main__':main()
