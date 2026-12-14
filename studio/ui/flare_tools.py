"""Flare overlays on the image preview: path outlines, the source image marker and
the light direction dial. The controls are in the flare panel beside the image."""
from .theme import COLORS
import numpy as np
from PySide6.QtCore import Qt,QObject,QEvent,QPointF,QRectF
from PySide6.QtGui import QColor,QPen,QPainter,QPainterPath
from ..keymap import MotionAccumulator


class FlareTools(QObject):
    def __init__(self,window):
        super().__init__(window);self.window=window;self.metrics=[];self.report={};self.selected=None;self.gesture=None;self.paths={}
        self.views=(window.preview_image,)
        window.preview_image.flare_controls=self
        for view in self.views:view.overlay=self.paint;view.installEventFilter(self)
        panel=window.flare_panel
        for key,callback in [('fit_selected',lambda:self.fit(True)),('fit_all',lambda:self.fit(False)),('isolate',self.isolate),('all',lambda:window.compute_flare())]:
            panel.buttons[key].clicked.connect(callback)
        panel.recalculate.clicked.connect(lambda:window.compute_flare());panel.stop.clicked.connect(window.stop_flare)
        self.show_bounds=panel.show_bounds;self.show_bounds.toggled.connect(lambda value:[view.update() for view in self.views])
        self.label=panel.summary
    def active(self,view):return self.window.p.preview['scene']=='Flare bench'
    def compass(self,view):return QPointF(view.width()-62.,70.)
    def sensor_point(self,view,point):
        rect=view.image_rect();p=self.window.p
        return QPointF(rect.left()+(.5-point[0]/p.sensor_width)*rect.width(),rect.top()+(.5+point[1]/p.sensor_height)*rect.height())
    def bounds_rect(self,view,bounds):return QRectF(self.sensor_point(view,[bounds[1],bounds[2]]),self.sensor_point(view,[bounds[0],bounds[3]])).normalized()
    def accept(self,metrics,report):
        self.metrics=metrics;self.report=report;self.paths.clear()
        if self.selected is not None and self.selected>=len(metrics):self.selected=None
        source=report.get('source',{})
        status={'on_sensor':'The source image is on the sensor.','off_sensor':'The source image falls outside the sensor.','blocked':'The optics block the direct path to the sensor.','numerical_failure':'The direct path could not be traced.'}.get(source.get('status'),'')
        self.label.setText(f'{len(metrics)} reflection paths');self.window.flare_panel.set_source(status)
        for view in self.views:view.update()
    def select(self,index):
        if not 0<=index<len(self.metrics):return
        self.selected=index;self.window.flare_panel.table.selectRow(index)
        for view in self.views:view.update()
    def isolate(self):
        if self.selected is not None:self.window.compute_flare([tuple(self.metrics[self.selected]['path'])])
    def fit(self,selected):
        items=[self.metrics[self.selected]] if selected and self.selected is not None else self.metrics if not selected else []
        bounds=[m['bounds_mm'] for m in items if m.get('bounds_mm') is not None]
        if not bounds:return
        bounds=np.asarray(bounds);box=[bounds[:,0].min(),bounds[:,1].max(),bounds[:,2].min(),bounds[:,3].max()]
        for view in self.views:
            if view.image_size().isEmpty():continue
            rect=self.bounds_rect(view,box);scale=min((view.width()-80)/max(rect.width(),1.),(view.height()-100)/max(rect.height(),1.))*.9
            zoom=view.zoom or view.image_rect().height()/view.image_size().height()*view.devicePixelRatioF()
            view.set_zoom(zoom*scale);view.pan+=QPointF(view.width()/2,view.height()/2)-self.bounds_rect(view,box).center();view.update()
    def paint(self,view,painter):
        if not self.active(view):return
        painter.save();painter.setRenderHint(QPainter.Antialiasing)
        rect=view.image_rect();p=self.window.p
        key=(rect.x(),rect.y(),rect.width(),rect.height(),p.sensor_width,p.sensor_height,self.selected,
             self.show_bounds.isChecked(),view.show_centroids,view.show_selection,view.width(),view.height())
        cached=self.paths.get(view)
        if cached is None or cached[0]!=key:
            regular=QPainterPath();selection=QPainterPath();label=None
            # Hoist Qt calls out of the loop over thousands of live ghosts.
            left,top,width,height=rect.left(),rect.top(),rect.width(),rect.height()
            visible=QRectF(view.rect()).adjusted(-3,-3,3,3)
            show_bounds=self.show_bounds.isChecked()
            def point(x,y):return QPointF(left+(.5-x/p.sensor_width)*width,top+(.5+y/p.sensor_height)*height)
            for index,metric in enumerate(self.metrics):
                selected=view.show_selection and index==self.selected;path=selection if selected else regular
                bounds=metric.get('bounds_mm');centroid=metric.get('centroid_mm')
                if bounds is not None and (selected or show_bounds):path.addRect(QRectF(point(bounds[1],bounds[2]),point(bounds[0],bounds[3])).normalized())
                if centroid is not None and (selected or view.show_centroids):
                    position=point(*centroid)
                    if view.show_centroids and visible.contains(position):path.addEllipse(position,3,3)
                    if selected:label=(position,'Path '+' · '.join(str(surface+1) for surface in metric['path']))
            cached=(key,regular,selection,label);self.paths[view]=cached
        painter.setBrush(Qt.NoBrush);painter.setPen(QPen(QColor(COLORS['flare_outline']),1));painter.drawPath(cached[1])
        painter.setPen(QPen(QColor(COLORS['selection']),2));painter.drawPath(cached[2])
        if cached[3] is not None:painter.drawText(cached[3][0]+QPointF(6,-5),cached[3][1])
        if view.show_dial:self.paint_dial(view,painter)
        if view.show_source:self.paint_source(view,painter)
        painter.restore()

    def paint_dial(self,view,painter):
        center=self.compass(view);project=self.window.interaction_candidate if self.window.interacting and self.window.interaction_candidate is not None else self.window.p;preview=project.preview
        from .theme import scaled
        painter.setBrush(QColor(COLORS['compass_fill']));painter.setPen(QPen(QColor(COLORS['selection']),1));painter.drawEllipse(center,scaled(37),scaled(37))
        direction=np.arctan([preview.get('light_x',.1),preview.get('light_y',.05)])
        tip=center+QPointF(direction[0]*45,-direction[1]*45);painter.drawLine(tip,center)
        painter.drawLine(center,center+QPointF(5,-5));painter.drawLine(center,center+QPointF(-5,-5));painter.drawEllipse(tip,4,4);painter.drawText(center+QPointF(-48,51),'Light direction')
    def paint_source(self,view,painter):
        source=self.report.get('source',{})
        xy=source.get('sensor_xy_mm')
        painter.setPen(QPen(QColor(COLORS['selection']),1))
        if xy is not None:
            point=self.sensor_point(view,xy);point=QPointF(float(np.clip(point.x(),10,view.width()-10)),float(np.clip(point.y(),38,view.height()-10)))
            painter.setPen(QPen(QColor(COLORS['selection']),2));painter.drawLine(point+QPointF(-7,0),point+QPointF(7,0));painter.drawLine(point+QPointF(0,-7),point+QPointF(0,7));painter.drawText(point+QPointF(9,-7),'Source image' if source.get('status')=='on_sensor' else 'Source image off sensor →')
        elif source.get('status')=='blocked':painter.drawText(12,view.height()-12,'The optics block the direct path to the sensor')
    def eventFilter(self,view,event):
        if not self.active(view):return False
        kind=event.type();w=self.window
        if kind==QEvent.MouseButtonPress and self.gesture:
            self.gesture=None
            if w.interacting:w.cancel_interaction()
            return True
        if kind==QEvent.MouseButtonPress and event.button()==Qt.LeftButton:
            if not view.show_overlays or not view.show_dial:return False
            offset=event.position()-self.compass(view)
            # The hit area is the compass circle and its tip, not a wide diamond.
            if (offset.x()**2+offset.y()**2)**.5<50:
                view.setFocus(Qt.MouseFocusReason)
                self.gesture={'start':event.position(),'project':w.p.clone(),'x':MotionAccumulator(),'y':MotionAccumulator(),'active':False};return True
            hits=[]
            for index,metric in enumerate(self.metrics):
                if metric.get('bounds_mm') is not None:
                    rect=self.bounds_rect(view,metric['bounds_mm'])
                    if rect.adjusted(-4,-4,4,4).contains(event.position()):hits.append((rect.width()*rect.height(),index))
            if hits:self.select(min(hits)[1]);return True
        if kind==QEvent.MouseMove and self.gesture:
            g=self.gesture;delta=event.position()-g['start']
            if not event.buttons()&Qt.LeftButton:
                self.gesture=None
                if g['active']:w.finish_zoom()
                return True
            if not g['active']:
                if delta.manhattanLength()<=4:return True
                g['active']=True;w.begin_interaction()
            fine=bool(event.modifiers()&Qt.ShiftModifier)
            if fine:
                # Shift: fine adjustment relative to the press position.
                angles=np.arctan([g['project'].preview.get('light_x',.1),g['project'].preview.get('light_y',.05)])+np.array([g['x'].update(delta.x(),True),-g['y'].update(delta.y(),True)])/45
            else:
                # The tip follows the pointer: 45 px on the compass is one radian.
                aim=event.position()-self.compass(view);angles=np.array([aim.x(),-aim.y()])/45
            angles=np.clip(angles,-1.3,1.3)
            if event.modifiers()&Qt.ControlModifier:angles=np.deg2rad(np.round(np.rad2deg(angles)))
            q=g['project'].clone();q.preview['light_x'],q.preview['light_y']=np.tan(angles).tolist();w.update_draft(q);view.update();return True
        if kind==QEvent.MouseButtonRelease and self.gesture:
            active=self.gesture['active'];self.gesture=None
            if active:w.finish_zoom()
            return True
        if kind==QEvent.KeyPress and event.key()==Qt.Key_Escape and self.gesture:
            active=self.gesture['active'];self.gesture=None
            if active:w.cancel_interaction()
            return True
        if kind in (QEvent.FocusOut,QEvent.WindowDeactivate,QEvent.Hide) and self.gesture:
            active=self.gesture['active'];self.gesture=None
            if active:w.cancel_interaction()
        return False
