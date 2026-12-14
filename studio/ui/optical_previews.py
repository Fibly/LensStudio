"""Linked bokeh and focal-surface tools, outside the main window controller."""
from .theme import COLORS
import json
import uuid
import numpy as np
from PySide6.QtCore import Qt,QPointF,QRectF,Signal,QEvent
from PySide6.QtGui import QPainter,QColor,QPen,QPolygonF
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QPushButton,QTabWidget,QCheckBox,QFileDialog
from .controls import numeric
from .image_view import ImageView
_SELECTED_FOCUS=object()



def length(mm):
    """A sensor-scale length with sensible precision: µm below a millimetre, mm above."""
    microns=mm*1000
    if abs(microns)>=1000:return f'{mm:.2f} mm'
    return f'{microns:.0f} µm' if abs(microns)>=100 else f'{microns:.1f} µm' if abs(microns)>=10 else f'{microns:.2f} µm'

class FocalMap(QWidget):
    selected=Signal(int)
    def __init__(self,three_d=False):
        super().__init__();self.three_d=three_d;self.result=None;self.cells=[];self.index=0
        self.criterion='circle_shift_mm';self.relative=False;self.wavelength_index=None
        self.directional=False
        from ..camera import OrthographicCamera
        self.camera=OrthographicCamera(pitch=25.,yaw=90.);self.auto_fit=True;self.drag=None;self.setMinimumSize(250,200);self.setFocusPolicy(Qt.StrongFocus)
    def profile(self,row):
        if self.wavelength_index==-1:return row.get('polychromatic',row)
        if self.wavelength_index is None:return row
        profiles=row.get('wavelengths',[])
        return profiles[self.wavelength_index] if self.wavelength_index<len(profiles) else row
    def paintEvent(self,event):
        painter=QPainter(self);painter.fillRect(self.rect(),QColor(COLORS['surface.canvas']));self.cells=[]
        if not self.result:
            painter.setPen(QColor(COLORS['canvas_text']));painter.drawText(self.rect(),Qt.AlignCenter,'Calculate a focal surface');return
        result=self.result;rows=result['rows'];grid=result['grid']
        valid=[self.profile(r) for r in rows if self.criterion in self.profile(r)]
        values=[v[self.criterion] for v in valid]
        base=self.profile(rows[(grid*grid)//2]).get(self.criterion,0.) if self.relative else 0.
        scale=max([abs(v-base) for v in values]+[.001]);painter.setRenderHint(QPainter.Antialiasing)
        if not self.three_d:
            cellw=(self.width()-50)/grid;cellh=(self.height()-55)/grid
            for index,row in enumerate(rows):
                x,y=row['grid_xy'];rect=QRectF(35+x*cellw,25+(grid-y-1)*cellh,cellw,cellh)
                p=self.profile(row);value=p.get(self.criterion)
                color=QColor(COLORS['empty_cell']) if value is None else QColor.fromHsvF(.58 if value-base<0 else .08,min(abs(value-base)/scale,.95),.9)
                painter.fillRect(rect.adjusted(.5,.5,-.5,-.5),color);self.cells.append((rect,index))
                if index==self.index:painter.setPen(QPen(QColor(COLORS['highlight']),2));painter.drawRect(rect.adjusted(1,1,-1,-1))
                if self.directional and index==self.index and 'principal_axes' in p:
                    center=rect.center();axes=np.asarray(p['principal_axes'])
                    for axis,col in enumerate((COLORS['axis_1'],COLORS['axis_2'])):
                        direction=QPointF(axes[0,axis],-axes[1,axis])*min(cellw,cellh)*.4
                        painter.setPen(QPen(QColor(col),2));painter.drawLine(center-direction,center+direction);painter.drawText(center+direction,str(axis+1))
            painter.setPen(QColor(COLORS['canvas_text']));painter.drawText(12,self.height()-10,f'X/Y field · focus offset ±{scale*1000:.1f} µm')
        else:
            span=max(result['sensor_width_mm'],result['sensor_height_mm']);display=min(self.width(),self.height())*.65/span
            if self.auto_fit:self.camera.scale=display
            depth_gain=span*.3/scale
            def project(point):
                q=self.camera.project([point],[self.width(),self.height()])[0]
                return QPointF(*q),np.dot(point,self.camera.axes()[2])
            sx=result['sensor_width_mm']/2;sy=result['sensor_height_mm']/2
            sensor_depth=-base*depth_gain
            plane=QPolygonF([project(p)[0] for p in [(-sx,-sy,sensor_depth),(sx,-sy,sensor_depth),(sx,sy,sensor_depth),(-sx,sy,sensor_depth)]])
            painter.setBrush(QColor(COLORS['plane_fill']));painter.setPen(QPen(QColor(COLORS['plane_line']),1));painter.drawPolygon(plane)
            vertices={}
            for index,row in enumerate(rows):
                p=self.profile(row)
                if self.criterion not in p:continue
                xy=p.get('circle_center_mm',p.get('sensor_centroid_mm',[0,0]));value=p[self.criterion]-base
                q,depth=project([*xy,value*depth_gain]);vertices[tuple(row['grid_xy'])]=(q,depth,value,index)
                self.cells.append((QRectF(q.x()-6,q.y()-6,12,12),index))
            faces=[]
            for y in range(grid-1):
                for x in range(grid-1):
                    keys=[(x,y),(x+1,y),(x+1,y+1),(x,y+1)]
                    if all(k in vertices for k in keys):faces.append([vertices[k] for k in keys])
            for face in sorted(faces,key=lambda f:sum(v[1] for v in f)):
                value=sum(v[2] for v in face)/4;col=QColor.fromHsvF(.58 if value<0 else .08,min(abs(value)/scale,.9),.8)
                painter.setBrush(col);painter.setPen(QPen(QColor(COLORS['mesh_line']),.5));painter.drawPolygon(QPolygonF([v[0] for v in face]))
            if self.directional:
                for axis,col in enumerate((COLORS['axis_1'],COLORS['axis_2'])):
                    direction_vertices={}
                    for row in rows:
                        p=self.profile(row);shifts=p.get('principal_focus_shift_mm',[])
                        if len(shifts)!=2 or shifts[axis] is None or 'sensor_centroid_mm' not in p:continue
                        direction_vertices[tuple(row['grid_xy'])]=project([*p['sensor_centroid_mm'],(shifts[axis]-base)*depth_gain])[0]
                    painter.setPen(QPen(QColor(col),1.5,Qt.DashLine))
                    for (x,y),point in direction_vertices.items():
                        for adjacent in ((x+1,y),(x,y+1)):
                            if adjacent in direction_vertices:painter.drawLine(point,direction_vertices[adjacent])
                    painter.drawText(10,42+axis*17,f'Direction {axis+1} best focus')
            for q,depth,value,index in vertices.values():
                if index==self.index:painter.setBrush(QColor(COLORS['highlight']));painter.drawEllipse(q,4,4)
            painter.setPen(QColor(COLORS['canvas_text']));painter.drawText(10,20,f'Focal surface / flat sensor · depth magnification {depth_gain:.2g}×')
            painter.drawText(10,self.height()-10,'Middle-drag orbit · Shift+middle-drag pan · wheel zoom · F fit')
        if self.directional:
            row=self.profile(rows[self.index]);shifts=row.get('principal_focus_shift_mm',[])
            if len(shifts)==2:
                label=lambda value:'unavailable' if value is None else f'{value*1000:.1f} µm'
                painter.setPen(QColor(COLORS['canvas_text']));painter.drawText(12,20 if not self.three_d else self.height()-30,f'Spot axes 1: {label(shifts[0])} / 2: {label(shifts[1])} (sensor relative)')
    def mousePressEvent(self,event):
        if event.button()==Qt.MiddleButton and self.three_d:
            from ..camera import CameraGesture
            self.setFocus();self.auto_fit=False;self.drag=CameraGesture(self.camera,[event.position().x(),event.position().y()],bool(event.modifiers()&Qt.ShiftModifier));return
        if event.button()==Qt.LeftButton:
            for rect,index in self.cells:
                if rect.contains(event.position()):self.selected.emit(index);return
    def mouseMoveEvent(self,event):
        if self.drag:
            if not event.buttons()&Qt.MiddleButton:self.drag=None;return
            self.drag.move(self.camera,[event.position().x(),event.position().y()],bool(event.modifiers()&Qt.ShiftModifier));self.update()
    def mouseReleaseEvent(self,event):self.drag=None
    def wheelEvent(self,event):
        if not self.three_d:return super().wheelEvent(event)
        self.auto_fit=False;steps=event.pixelDelta().y()/40 if not event.pixelDelta().isNull() else event.angleDelta().y()/120
        self.camera.zoom(1.15**max(-100,min(100,steps)),[event.position().x(),event.position().y()],[self.width(),self.height()]);self.update();event.accept()
    def keyPressEvent(self,event):
        if event.key()==Qt.Key_Escape and self.drag:self.camera=self.drag.cancel();self.drag=None;self.update()
        elif event.key()==Qt.Key_F:
            self.camera.target[:]=0.;self.auto_fit=True;self.update()
        else:super().keyPressEvent(event)
    def event(self,event):
        if event.type() in (QEvent.UngrabMouse,QEvent.WindowDeactivate,QEvent.Hide,QEvent.FocusOut):self.drag=None
        return super().event(event)


class OpticalPreviews(QWidget):
    def __init__(self,window):
        super().__init__();self.window=window;self.result=None;self.selection_generation=0
        from .kit import flow_row,labelled,allow_narrow
        layout=QVBoxLayout(self)
        self.field_x=numeric(-88,88,'°',display=True,step=.5,default=0.);self.field_y=numeric(-88,88,'°',display=True,step=.5,default=0.);self.field_x.setAccessibleName('Bokeh field X');self.field_y.setAccessibleName('Bokeh field Y')
        self.wave=QComboBox();self.wave.addItems(['Geometric','Wave diffraction']);self.wave.setAccessibleName('Bokeh model')
        # Control rows continue on the next line in a narrow area.
        layout.addWidget(flow_row(labelled('Field X',self.field_x),labelled('Field Y',self.field_y),self.wave))
        self.sensor_image=ImageView();self.best_image=ImageView();images=QHBoxLayout();layout.addLayout(images)
        for title,image in [('At current sensor',self.sensor_image),('At selected best focus',self.best_image)]:
            column=QVBoxLayout();column.addWidget(QLabel(title));column.addWidget(image);images.addLayout(column)
        self.note=QLabel('Traced optical bokeh · select a field or calculate its focal surface.');self.note.setWordWrap(True);layout.addWidget(self.note)
        for spin in (self.field_x,self.field_y):spin.valueChanged.connect(self.field_changed)
        self.wave.currentIndexChanged.connect(lambda _:self.request_bokeh(getattr(self,'selected_shift',None)))
        buttons=[]
        for title,grid,n in [('Update bokeh',None,33),('Focal surface',9,25),('Refine surface',17,49)]:
            control=QPushButton(title);control.clicked.connect(lambda checked=False,g=grid,p=n:self.request_bokeh() if g is None else self.calculate(g,p));buttons.append(control)
        self.export_button=QPushButton('Export focus…');self.export_button.clicked.connect(self.export);self.export_button.setEnabled(False);buttons.append(self.export_button)
        layout.addWidget(flow_row(*buttons))
        self.criterion=QComboBox();self.criterion.setAccessibleName('Focus criterion');self.criterion.addItem('Minimum blur circle','circle_shift_mm');self.criterion.addItem('RMS best focus','rms_shift_mm')
        self.spectral=QComboBox();self.spectral.addItem('Reference wavelength',None);self.spectral.setAccessibleName('Focus map wavelength');self.spectral.setEnabled(False);self.spectral.setToolTip('Wavelength of the focus map. Available after a focal surface is calculated.');self.relative=QCheckBox('Relative to center focus');self.relative.setChecked(True)
        self.directional=QCheckBox('Directional focus');self.directional.setToolTip('Compare focus along the principal spot axes. For asymmetric lenses these are not fixed tangential and sagittal directions.')
        layout.addWidget(flow_row(self.criterion,self.spectral,self.relative,self.directional))
        self.limits_enabled=QCheckBox('Explicit field limits');self.limit_x=numeric(.01,88,'°',display=True);self.limit_y=numeric(.01,88,'°',display=True);self.limit_x.setValue(20);self.limit_y.setValue(15);self.limit_x.setAccessibleName('Field limit X');self.limit_y.setAccessibleName('Field limit Y')
        # The limits apply only when enabled.
        for field in (self.limit_x,self.limit_y):field.setEnabled(False);self.limits_enabled.toggled.connect(field.setEnabled)
        layout.addWidget(flow_row(self.limits_enabled,labelled('X',self.limit_x),labelled('Y',self.limit_y)))
        self.tabs=QTabWidget();layout.addWidget(self.tabs,1)
        self.maps=[FocalMap(),FocalMap(True)]
        for title,view in zip(('2D focus map','3D focal surface'),self.maps):view.selected.connect(self.select);self.tabs.addTab(view,title)
        for control in (self.criterion,self.spectral):control.currentIndexChanged.connect(self.update_maps)
        self.relative.toggled.connect(self.update_maps)
        self.directional.toggled.connect(self.update_maps)
        allow_narrow(self)

    def calculate(self,grid=9,n=25):
        from ..contracts import TaskRequest
        from ..services.imaging import calculate
        w=self.window;settings={'grid':grid,'pupil_grid':n,'convergence':n>=49}
        if self.limits_enabled.isChecked():settings['limits']=[self.limit_x.value(),self.limit_y.value()]
        request=TaskRequest(uuid.uuid4().hex,'focal_surface',w.session.snapshot(),json.dumps(settings).encode(),w.p.analysis.get('backend','auto'))
        self.note.setText('Tracing focal surface… Edit > Cancel calculations stops the analysis.')
        w.jobs.submit(w.revision,'focal_surface',lambda cancel:calculate(request,cancel,w.jobs.progress_callback(w.revision,'focal_surface')))

    def accept_surface(self,result):
        self.result=result;self.spectral.blockSignals(True);self.spectral.clear();self.spectral.addItem('Reference wavelength',None)
        for index,wave in enumerate(self.window.p.wavelengths):self.spectral.addItem(f'{wave:g} µm',index)
        self.spectral.addItem('Polychromatic RMS',-1);self.spectral.setEnabled(True);self.spectral.blockSignals(False)
        self.update_maps();self.select((result['grid']**2)//2)

    def update_maps(self,*args):
        self.export_button.setEnabled(self.result is not None)
        criterion=self.criterion.currentData();spectral=self.spectral.currentData()
        if spectral==-1:criterion='rms_shift_mm'
        for view in self.maps:
            view.result=self.result;view.criterion=criterion;view.relative=self.relative.isChecked();view.wavelength_index=spectral;view.directional=self.directional.isChecked();view.update()
        if self.result:self.select(self.maps[0].index)

    def export(self):
        if self.result is None:return
        path,_=QFileDialog.getSaveFileName(self,'Export focal-surface samples',self.window.p.name+'-focal-surface.json','Scientific JSON (*.json);;Focus samples CSV (*.csv)')
        if not path:return
        import copy
        data=copy.deepcopy(self.result);project=self.window.p.to_dict()
        def write(cancel):
            from ..storage import atomic_destination,atomic_json
            from pathlib import Path
            if Path(path).suffix.lower()=='.csv':
                import csv
                with atomic_destination(path,cancel) as temporary:
                    with open(temporary,'w',newline='',encoding='utf8') as stream:
                        writer=csv.writer(stream);writer.writerow(['field_x_deg','field_y_deg','circle_focus_offset_mm','rms_focus_offset_mm','minimum_circle_diameter_mm','sensor_circle_diameter_mm','reference_wavelength_um','status','qualified'])
                        for row in data['rows']:writer.writerow([*(row['field_deg'] or ['','']),*[row.get(key,'') for key in ('circle_shift_mm','rms_shift_mm','minimum_circle_diameter_mm','sensor_circle_diameter_mm')],data['reference_wavelength_um'],row['status'],row.get('qualified')])
            else:atomic_json(path,{'analysis':'focal_surface','prescription':project,'result':data},indent=2,cancel=cancel)
            return path
        self.window.jobs.submit(self.window.revision,'report-export',write)

    def field_changed(self,*args):
        self.selected_shift=None;self.selected_profile={};self.request_bokeh()

    def select(self,index):
        if not self.result:return
        row=self.result['rows'][index];profile=self.maps[0].profile(row)
        for view in self.maps:view.index=index;view.update()
        for spin,value in zip((self.field_x,self.field_y),row['field_deg'] or ()):spin.blockSignals(True);spin.setValue(value);spin.blockSignals(False)
        shift=profile.get(self.maps[0].criterion)
        if shift is None:
            self.selected_shift=None;self.selected_profile={};self.note.setText(row.get('error',profile.get('status','Unavailable focus')));self.best_image.linear=None;self.best_image.image=None;self.best_image.setText('Best focus unavailable');self.best_image.update();return
        self.selected_shift=shift;self.selected_profile=profile;self.request_bokeh(shift)

    def request_bokeh(self,shift=_SELECTED_FOCUS):
        from ..bokeh import bundle_image
        w=self.window
        if w.closing or w.blender_preview_paused:return
        if shift is _SELECTED_FOCUS:shift=getattr(self,'selected_shift',None)
        self.selection_generation+=1;generation=self.selection_generation;snapshot=w.session.snapshot(calculation_only=True);field=(self.field_x.value(),self.field_y.value());wave=self.wave.currentIndex();gpu=w.gpu
        def calculate(cancel):
            p=snapshot.project()
            if wave:
                from ..imaging import polychromatic_wave
                result=polychromatic_wave(p,field=field,n=p.analysis.get('pupil_grid',25),pixels=129,cancel=cancel)
                best=None;qualified=result.get('sampling_sufficient')
                if shift is not None:
                    from ..optics import wave_analysis
                    q=p.clone();q.sensor_distance+=shift;weights=np.asarray(p.analysis.get('wavelength_weights') or [1.]*len(p.wavelengths));weights=weights/weights.sum()
                    profiles=[wave_analysis(q,field,w,n=p.analysis.get('pupil_grid',25),pixels=129,cancel=cancel,distance=np.inf if p.analysis.get('conjugate')=='infinity' else p.preview['distance'],coordinates=result['coordinates_mm'],reference_center=result['center_mm']) for w in p.wavelengths]
                    from ..imaging import spectral_psf
                    best=spectral_psf(profiles,weights)[0];qualified=qualified and all(profile['sampling_sufficient'] for profile in profiles)
                half=float(result['coordinates_mm'][-1]);center=result['center_mm'];bounds=[center[0]-half,center[0]+half,center[1]-half,center[1]+half]
                return snapshot.session_id,generation,(result['psf'],best,{'method':'wave diffraction','sampling_qualified':qualified,'field_deg':field,'focus_shift_mm':shift,'bounds_mm':bounds})
            bands,cache_hit=w.preview_service.bokeh.trace(p,field,n=49,cancel=cancel,gpu=gpu)
            sensor,report=bundle_image(p,bands,gpu=gpu)
            best=None
            if shift is not None:best,_=bundle_image(p,bands,z=p.image_plane()+shift,bounds=report['bounds_mm'],gpu=gpu)
            report.update(field_deg=field,focus_shift_mm=shift,ray_cache_hit=cache_hit)
            return snapshot.session_id,generation,(sensor,best,report)
        w.jobs.submit(w.revision,'bokeh',calculate)

    def accept_bokeh(self,result):
        session,generation,(sensor,best,report)=result
        if session!=self.window.session.identity or generation!=self.selection_generation:return
        self.sensor_image.show_array(sensor,True)
        if best is not None:self.best_image.show_array(best,True)
        else:self.best_image.image=None;self.best_image.linear=None;self.best_image.setText('Select a focal-surface sample');self.best_image.update()
        self.window.lens_view.bokeh_inset=self.sensor_image.image
        self.window.lens_view.update()
        bounds=report.get('bounds_mm');scale=f' · {length(bounds[1]-bounds[0])} wide' if bounds else ''
        focus=report.get('focus_shift_mm');shift=f' · best focus {length(focus)} from the sensor' if focus is not None else ''
        # Plain names for the calculation; exports keep the full method description.
        method={'sampled geometric point-spread irradiance':'Geometric bokeh','traced finite luminous discs':'Bokeh of finite light discs'}.get(report['method'],report['method'][:1].upper()+report['method'][1:])
        self.note.setText(method+scale+shift+' · '+('converged' if report.get('sampling_qualified') else 'sampled estimate'))
        profile=getattr(self,'selected_profile',{}) if focus is not None else {}
        if profile:
            self.note.setText(self.note.text()+f'\nMinimum blur {length(profile["minimum_circle_diameter_mm"])} · sensor blur {length(profile["sensor_circle_diameter_mm"])} · {profile.get("status","sampled")}')
