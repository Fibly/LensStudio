import math
import numpy as np
from PySide6.QtCore import Qt,QPointF,Signal,QRectF,QEvent,QObject,QRunnable,QThreadPool
from PySide6.QtGui import QColor,QPainter,QPen,QPainterPath,QTransform
from PySide6.QtWidgets import QWidget,QMenu
from .optics import trace_segments
from . import exchange
from .construction import move_selection
from .ui.theme import COLORS,lens_color
from .editor_interaction import Editing
from .layout_3d import Layout3D
from .layout_handles import hit_handle
from .transforms import complete_selection

ZOOM_STEP=1.15


def wheel_steps(event):
    """Notches of vertical wheel motion; precise touchpads report pixels."""
    pixels=event.pixelDelta()
    if not pixels.isNull():return pixels.y()/40.
    return event.angleDelta().y()/120.


class SectionGeometry(QWidget):
    selected=Signal(int)
    moved=Signal(int,float)
    def __init__(self):super().__init__();self.p=None;self.index=0;self.scale=1.;self.setMinimumHeight(210);self.drag=None
    def set_project(self,p):
        self.p=p;self.layout_p=p
        if p.physics.get('thermal'):
            from .physical_models import preview_project
            self.layout_p,self.layout_warnings=preview_project(p)
        q=self.layout_p;self.section_segments();self.section_positions=q.positions()
        from .geometry import frames
        transforms=frames(q)
        self.layout_origins=np.asarray([origin for _,origin in transforms])
        self.handle_selection=None
        axis=getattr(self,'meridian_axis',1)
        key=(axis,tuple((tuple(r.ravel()),tuple(o)) for r,o in transforms),tuple(self.section_positions),tuple((s.kind,s.radius,s.aperture,s.conic,tuple(s.coefficients),s.angle) for s in q.surfaces))
        if key==getattr(self,'curve_key',None):return
        self.curve_key=key
        self.section_curves=[]
        for z,s,(rotation,origin) in zip(self.section_positions,q.surfaces,transforms):
            y=np.linspace(-s.aperture,s.aperture,90)
            try:
                xy=np.zeros((len(y),2));xy[:,axis]=y
                local=np.column_stack([xy,exchange.surface_sag(s,xy[:,0],xy[:,1])])
                world=local@rotation.T+origin;xs=world[:,2];y=world[:,axis]
            except ValueError:xs=None
            self.section_curves.append((y,xs))
    def section_segments(self):
        if not self.p:return []
        p=self.layout_p
        key=(str(p.assemblies),str(p.motion),str(p.physics),getattr(self,'meridian_axis',1),tuple((tuple(s.decenter),tuple(s.tilt)) for s in p.surfaces),tuple(p.positions()),p.image_plane(),tuple((s.kind,s.radius,s.aperture,s.aperture_unbounded,s.conic,tuple(s.coefficients),s.angle,s.material,tuple(map(tuple,s.reflectance))) for s in p.surfaces),
             tuple((k,m.formula,tuple(m.coefficients),tuple(m.wavelength_range),m.index_offset,m.dispersion_offset,str(m.thermooptic)) for k,m in p.materials.items()))
        if key!=getattr(self,'segment_key',None):
            origins=np.zeros((7,3));origins[:,getattr(self,'meridian_axis',1)]=np.linspace(-p.surfaces[0].aperture*.8,p.surfaces[0].aperture*.8,7);origins[:,2]=p.positions()[0]-5
            self.segments=trace_segments(p,origins,np.tile([0.,0.,1.],(7,1)));self.segment_key=key
        return self.segments

    def section_paths(self):
        key=(self.curve_key,self.segment_key,tuple(s.material for s in self.layout_p.surfaces))
        if key==getattr(self,'path_key',None):return
        def path(xs,ys):
            result=QPainterPath(QPointF(float(xs[0]),float(ys[0])))
            for x,y in zip(xs[1:],ys[1:]):result.lineTo(float(x),float(y))
            return result
        self.curve_paths=[None if xs is None else path(xs,ys) for ys,xs in self.section_curves]
        self.glass_paths=[];self.glass_owners=[]
        for i,s in enumerate(self.layout_p.surfaces[:-1]):
            if s.material=='Air' or self.curve_paths[i] is None or self.curve_paths[i+1] is None:continue
            y,x=self.section_curves[i];yy,xx=self.section_curves[i+1]
            fill=path(np.concatenate([x,xx[::-1]]),np.concatenate([y,yy[::-1]]))
            fill.closeSubpath();self.glass_paths.append(fill);self.glass_owners.append(i)
        self.ray_paths=[]
        for coordinates in self.segments:
            points=np.asarray([v for v in coordinates if np.isfinite(v).all()])
            if len(points)>1:self.ray_paths.append(path(points[:,2],points[:,getattr(self,'meridian_axis',1)]))
        self.path_key=key
class _FocusSignals(QObject):
    ready=Signal(object,object)


class _FocusWorker(QRunnable):
    """The viewport focus estimate traces a few hundred rays; during a
    gesture it runs here so the canvas keeps up with the pointer."""
    def __init__(self,key,project,signals):
        super().__init__();self.key=key;self.project=project;self.signals=signals
    def run(self):
        from .focus_visual import focus_visual
        try:result=focus_visual(self.project,preview=True)
        except (ValueError,RuntimeError,ZeroDivisionError,OverflowError):result={'valid':False}
        try:self.signals.ready.emit(self.key,result)
        except RuntimeError:pass  # the view was destroyed while the estimate ran


DRAG_THRESHOLD=4


class LensView(Editing,Layout3D,SectionGeometry):
    draft=Signal(object)
    committed=Signal(object)
    cancelled=Signal()
    message=Signal(str)
    command=Signal(str,object)
    gesture_started=Signal()
    view_changed=Signal(str)
    sensorSelected=Signal()

    def __init__(self):
        super().__init__();self.selection=[0];self.offset=QPointF(60,180);self.view_scale=None
        self.gesture=None;self.hover=None;self.reorder=False;self.insertion=0;self.error='';self.auto_fit=True
        from .keymap import Keymap
        self.keymap=Keymap();self.meridian_axis=1;self.view_3d=False;self.orbit=[15.,-15.];self.surface_edit=False;self.box_pending=False;self.drop_ghost=None
        self.handle_pending=None;self.body_pending=None
        self.handle_mode='move';self.sensor_selected=False
        # Read-only views (comparisons, witnesses) navigate and select but never edit.
        self.read_only=False;self.box_modifiers=Qt.NoModifier
        self.focus_pool=QThreadPool(self);self.focus_pool.setMaxThreadCount(1);self.focus_signals=_FocusSignals(self)
        self.focus_signals.ready.connect(self._focus_ready);self.focus_running=False;self.focus_queued=None
        self.setAcceptDrops(True);self.setAccessibleName('Optical layout editor')
        self.setMouseTracking(True);self.setFocusPolicy(Qt.WheelFocus);self.setMinimumSize(280,140);self.anchor=0
        self.setToolTip('Click to select, Shift-click to extend, Ctrl-click to toggle. Drag empty space to box-select. Middle-drag or Alt-drag pans (3D: orbits; with Shift pans). Wheel zooms. F frames the selection. Escape cancels.')
        from .ui.graphics import canvas
        self.rhi_canvas=canvas(self)
        if self.rhi_canvas:self.rhi_canvas.hide()

    def set_field_overlay(self,field):
        """Trace the field point selected in an Analysis or Image area; None or the axis clears it."""
        field=None if field is None else (float(field[0]),float(field[1]))
        if field==(0.,0.):field=None
        if field!=getattr(self,'field_overlay',None):
            self.field_overlay=field;self.field_overlay_key=None;self.update()

    def field_overlay_paths(self):
        """Seven rays of the selected field across the first surface, as section paths (cached)."""
        field=getattr(self,'field_overlay',None);p=getattr(self,'layout_p',None)
        if field is None or p is None or not p.surfaces:return []
        axis=getattr(self,'meridian_axis',1)
        key=(id(p),getattr(self,'curve_key',None),field,axis)
        if key==getattr(self,'field_overlay_key',None):return self.field_overlay_cache
        tx,ty=np.tan(np.radians(field));aperture=p.surfaces[0].aperture*.8;lead=5.
        symmetric=all(s.kind!='cylinder' and not any(s.decenter) and not any(s.tilt) for s in p.surfaces) and not getattr(p,'assemblies',None)
        if symmetric:
            # A rotationally symmetric lens images every azimuth alike: show the field in this section.
            t=float(np.hypot(tx,ty));tx,ty=(0.,t) if axis==1 else (t,0.)
        origins=np.zeros((7,3));origins[:,axis]=np.linspace(-aperture,aperture,7)
        # Launched before surface 1 so each ray meets it at the sampled height.
        origins[:,0]-=tx*lead;origins[:,1]-=ty*lead;origins[:,2]=p.positions()[0]-lead
        directions=np.tile([tx,ty,1.],(7,1));directions/=np.linalg.norm(directions,axis=1)[:,None]
        try:segments=trace_segments(p,origins,directions)
        except (ValueError,RuntimeError,ZeroDivisionError):segments=[]
        paths=[]
        for coordinates in segments:
            points=np.asarray([v for v in coordinates if np.isfinite(v).all()])
            if len(points)>1:
                path=QPainterPath(QPointF(float(points[0,2]),float(points[0,axis])))
                for point in points[1:]:path.lineTo(float(point[2]),float(point[axis]))
                paths.append((path,QPointF(float(points[-1,2]),float(points[-1,axis]))))
        self.field_overlay_cache=paths;self.field_overlay_key=key
        return paths

    def set_project(self,p):
        previous=self.p
        identities=[previous.surfaces[i].uid for i in self.selection if previous and i<len(previous.surfaces)] if previous is not p else None
        active=previous.surfaces[self.index].uid if previous and self.index<len(previous.surfaces) and previous is not p else None
        super().set_project(p)
        self.section_paths()
        key=(self.curve_key,self.segment_key,str(p.materials),p.stop_uid,p.analysis.get('reference_wavelength',.5875618),p.image_plane(),p.preview.get('distance'),str(p.physics),str(p.barrel))
        numeric_scrub=getattr(self,'live_drafts',False) and not self.gesture
        if key!=getattr(self,'focus_key',None) or (getattr(self,'focus_deferred',False) and not numeric_scrub):
            self.focus_key=key
            # Numeric scrubs share the interpreter with the draft worker. Defer
            # this independent estimate until the final/restored project is set.
            self.focus_deferred=numeric_scrub
            if numeric_scrub:
                # The last estimate stays on screen until the gesture ends, so the marker does not flicker.
                self.focus_queued=None
            elif self.gesture or self.handle_pending:self.request_focus(key,self.layout_p.clone())
            else:
                from .focus_visual import focus_visual
                try:self.focus_estimate=focus_visual(self.layout_p,preview=True)
                except (ValueError,RuntimeError):self.focus_estimate={'valid':False}
        if identities is not None:
            lookup={s.uid:i for i,s in enumerate(p.surfaces)}
            self.selection=[lookup[uid] for uid in identities if uid in lookup] or [min(self.index,len(p.surfaces)-1)]
            self.index=lookup.get(active,self.selection[0])
        if self.view_scale is None:self.fit_view()
        self.update()

    def request_focus(self,key,project):
        # At most one estimate runs; only the newest waiting geometry is kept.
        if getattr(self,'focus_closed',False):return
        if getattr(self,'live_drafts',False) and not self.gesture:
            self.focus_deferred=True;self.focus_queued=None;return
        if self.focus_running:self.focus_queued=(key,project);return
        self.focus_running=True;self.focus_pool.start(_FocusWorker(key,project,self.focus_signals))

    def stop_focus(self,timeout=30.):
        """No further estimates, and wait for a running one to return. Deleting the pool while a worker
        runs would wait inside Qt with the interpreter locked, so it is drained here first by polling."""
        import time
        self.focus_closed=True;self.focus_queued=None
        deadline=time.monotonic()+timeout
        while not self.focus_pool.waitForDone(0) and time.monotonic()<deadline:time.sleep(.005)
        return self.focus_pool.waitForDone(0)

    def _focus_ready(self,key,result):
        self.focus_running=False
        if not getattr(self,'focus_deferred',False) and key==getattr(self,'focus_key',None):self.focus_estimate=result;self.update()
        if self.focus_queued is not None:
            key,project=self.focus_queued;self.focus_queued=None
            if key==getattr(self,'focus_key',None):self.request_focus(key,project)

    def fit_view(self):
        if not self.p:return
        if self.view_3d:self.frame_geometry();return
        self.orbit_pivot=None
        self.auto_fit=True
        q=self.layout_p;points=[]
        for ys,xs in self.section_curves:
            if xs is not None:points.extend(np.column_stack([xs,ys]))
        from .barrel import sections
        for section in sections(q) if q.barrel.get('visible',True) else []:
            for z in (section['z_min'],section['z_max']):
                for y in (-section['outer_radius'],section['outer_radius']):points.append([z,y])
        sensor_radius=(q.sensor_height if self.meridian_axis else q.sensor_width)/2
        points.extend([[q.image_plane(),-sensor_radius],[q.image_plane(),sensor_radius]])
        focus=getattr(self,'focus_estimate',{})
        fit_focus=focus.get('valid') and (focus['focus_z_mm']>=q.positions()[-1] or getattr(self,'include_virtual_focus',False))
        if fit_focus:
            z=focus['focus_z_mm'];right=max(q.image_plane(),z)+max(5.,abs(q.image_plane()-z)*.25)
            for zz in (q.positions()[-1],z,right):
                if not np.isfinite(zz):continue
                yy=focus['intercept'][:,self.meridian_axis]+zz*focus['slope'][:,self.meridian_axis]
                points.extend([[zz,float(yy.min())],[zz,float(yy.max())]])
            points.extend([[z,-max(s.aperture for s in q.surfaces)],[z,max(s.aperture for s in q.surfaces)]])
        for path in getattr(self,'inspected_paths',[]):
            world=np.asarray(path,float)
            if len(world):points.extend(np.column_stack([world[:,2],world[:,self.meridian_axis]]))
        data=np.asarray(points,float);data=data[np.isfinite(data).all(axis=1)]
        if not len(data):return
        low,high=data.min(axis=0),data.max(axis=0);span=np.maximum(high-low,1.)
        # Leave room for labels without consuming the optical section on short panels.
        margin_x = min(160, self.width() * .26)
        margin_y = min(140, self.height() * .36)
        self.view_scale=max(1e-6,min(max(1,self.width()-margin_x)/span[0],max(1,self.height()-margin_y)/span[1]));self.fit_scale=self.view_scale
        self.offset=QPointF((self.width()-(low[0]+high[0])*self.view_scale)/2,(self.height()+(low[1]+high[1])*self.view_scale)/2)
        self.setAccessibleDescription(f'Optical layout: {len(q.surfaces)} surfaces; sensor at {q.image_plane():.12g} mm. Selected surface {self.index+1}. '+self.shortcut_guide());self.update()

    def ensure_visible(self,indices):
        """Keep the user's zoom and pan after a structural edit; refit only
        when the edited surfaces would be off screen."""
        if not self.p or self.view_3d or not self.view_scale:return
        positions=self.section_positions
        for i in indices:
            if not 0<=i<len(positions):continue
            a=self.layout_p.surfaces[i].aperture
            for point in (self.point(positions[i],a),self.point(positions[i],-a)):
                if not QRectF(self.rect()).contains(point):self.fit_view();return
        self.update()

    def shortcut_guide(self):
        b=self.keymap.bindings;g=self.gesture
        if g and g.get('handle'):
            return 'Release to apply · Escape cancel · Shift fine · Ctrl snap'
        if g and g.get('operation'):
            return 'X, Y or Z constrain · type a value · Enter apply · Escape cancel · Shift fine · Ctrl snap'
        if self.view_3d:
            return 'Middle-drag orbit · Shift+middle-drag pan · wheel zoom · '+b['frame_selected']+' frame selection · '+b['frame_all']+' frame all'
        return ' · '.join(b[k]+' '+v for k,v in [('move','move'),('rotate','rotate'),('scale','scale'),('surface_mode','profiles'),('search','commands')])+' · Shift fine · Ctrl snap'+(f' · Expanded {self.p.physics.get("temperature_C",20):g} °C; values at reference temperature' if self.p and self.p.physics.get('thermal') else '')

    def set_handle_mode(self,mode):
        self.handle_mode=mode
        self.hover=None
        self.unsetCursor()
        self.update()

    def set_view(self,mode):
        self.hover=None
        self.unsetCursor()
        if self.view_3d and self.p and self.view_scale:self.saved_3d_camera=self.navigation_snapshot()
        if self.rhi_canvas and mode!='3D':self.rhi_canvas.hide()
        self.view_3d=mode=='3D';self.meridian_axis=0 if mode=='XZ' else 1
        if self.p:
            self.set_project(self.p);self.fit_view()
            if self.view_3d and getattr(self,'saved_3d_camera',None):self.restore_navigation(self.saved_3d_camera)
        self.view_changed.emit(mode)

    def resizeEvent(self,event):
        if self.p and self.auto_fit:self.fit_view()

    def point(self,z,y=0):return QPointF(self.offset.x()+z*self.view_scale,self.offset.y()-y*self.view_scale)

    def handles(self):
        if not self.p:return {}
        if self.view_3d:return {}
        i=self.index;s=self.layout_p.surfaces[i];z=self.section_positions[i]
        result={'sensor':self.point(self.layout_p.image_plane(),0)}
        # Profile handles belong to surface mode (Tab); in element mode a drag
        # on the lens moves the complete element.
        if not self.surface_edit:return result
        result.update(position=self.point(z,0),aperture=self.point(z,s.aperture))
        if s.kind in ('sphere','asphere','cylinder'):
            h=s.aperture*.7
            try:x=float(exchange.surface_sag(s,np.array([0.]),np.array([h]))[0])
            except ValueError:x=0.
            result['curvature']=self.point(z+x,h)
        return result

    def hit(self,pos):
        if self.view_3d:return hit_handle(self,pos) or self.hit_3d(pos)
        # The nearest handle within reach wins; handles scale with the interface.
        from .ui.theme import scaled
        reach=scaled(15);candidates=[((point-pos).manhattanLength(),name) for name,point in self.handles().items()]
        if candidates:
            distance,name=min(candidates)
            if distance<reach:return name,self.index
        best=(scaled(8),None);px,py=pos.x(),pos.y()
        for i,(ys,xs) in enumerate(self.section_curves):
            if xs is None or len(xs)<2:continue
            # Distance to the drawn polyline, not only its sample points.
            x=self.offset.x()+np.asarray(xs)*self.view_scale;y=self.offset.y()-np.asarray(ys)*self.view_scale
            ax,ay,bx,by=x[:-1],y[:-1],x[1:],y[1:];dx,dy=bx-ax,by-ay
            t=np.clip(((px-ax)*dx+(py-ay)*dy)/np.maximum(dx*dx+dy*dy,1e-12),0,1)
            distance=float(np.min(np.hypot(ax+t*dx-px,ay+t*dy-py)))
            if distance<best[0]:best=(distance,i)
        if best[1] is not None:return 'surface',best[1]
        sensor=self.layout_p.image_plane();half=self.layout_p.sensor_height/2
        top,bottom=self.point(sensor,half),self.point(sensor,-half)
        if abs(px-top.x())<scaled(5) and min(top.y(),bottom.y())-scaled(5)<=py<=max(top.y(),bottom.y())+scaled(5):return 'sensor_line',None
        # Clicking inside a glass body selects its front surface.
        if self.view_scale:
            physical=QPointF((px-self.offset.x())/self.view_scale,(self.offset.y()-py)/self.view_scale)
            for owner,path in zip(getattr(self,'glass_owners',[]),self.glass_paths):
                if path.contains(physical):return 'surface',owner
        return None,None

    def choose(self,index,extend=False,toggle=False):
        """Click selects; Shift extends from the anchor; Ctrl toggles one surface."""
        anchor=min(getattr(self,'anchor',index),len(self.p.surfaces)-1) if self.p else index
        if toggle:
            selection=set(self.selection)
            selection^={index}
            self.selection=sorted(selection) or [index]
        elif extend:self.selection=list(range(min(anchor,index),max(anchor,index)+1))
        else:self.selection=[index];self.anchor=index
        self.index=index if index in self.selection else self.selection[0];self.selected.emit(self.index);self.update()

    def paintEvent(self,event):
        if not self.p:return
        if self.view_scale is None:self.fit_view()
        if self.view_3d:self.paint_3d();return
        qp=QPainter(self);qp.setRenderHint(QPainter.Antialiasing);qp.fillRect(self.rect(),QColor(COLORS['surface.canvas']))
        sc=self.view_scale;self.scale=sc;p=self.layout_p
        from .barrel import sections
        if p.barrel.get('visible',True):
            for section in sections(p):
                for sign in (-1,1):
                    rect=QRectF(self.point(section['z_min'],sign*section['inner_radius']),self.point(section['z_max'],sign*section['outer_radius'])).normalized()
                    qp.fillRect(rect,QColor(COLORS['barrel_fill']));qp.setPen(QColor(COLORS['barrel_line']));qp.drawRect(rect)
        qp.setPen(QPen(QColor(COLORS['canvas_axis']),1,Qt.DashLine));qp.drawLine(QPointF(0,self.offset.y()),QPointF(self.width(),self.offset.y()))
        # Cache physical paths; panning/zooming only maps them to pixels.
        mapping=QTransform(sc,0,0,-sc,self.offset.x(),self.offset.y())
        for owner,path in zip(self.glass_owners,self.glass_paths):
            color=QColor(lens_color(p.surfaces[owner].kind,p.surfaces[owner+1].kind));color.setAlpha(64)
            qp.fillPath(mapping.map(path),color)
        qp.setPen(QPen(QColor(COLORS['ray']),1))
        for path in self.ray_paths:qp.drawPath(mapping.map(path))
        overlay=self.field_overlay_paths()
        if overlay:
            qp.setPen(QPen(QColor(COLORS['selection']),1.2))
            for path,_ in overlay:qp.drawPath(mapping.map(path))
            end=max((mapping.map(point) for _,point in overlay),key=lambda q:q.x())
            fx,fy=self.field_overlay
            qp.drawText(end+QPointF(6,14),f'Field {fx:g}\u00b0'+(f', {fy:g}\u00b0' if fy else ''))
        group_names=list(dict.fromkeys(s.group for s in p.surfaces if s.group))
        for name in group_names:
            ids=[i for i,s in enumerate(p.surfaces) if s.group==name]
            top=max(p.surfaces[i].aperture for i in ids)+3
            left=self.point(self.section_positions[ids[0]],top);right=self.point(self.section_positions[ids[-1]],-top)
            rect=QRectF(left,right).normalized().adjusted(-8,-10,8,8)
            qp.setPen(QPen(QColor(COLORS['group_frame']),1,Qt.DashLine));qp.drawRoundedRect(rect,4,4)
            qp.setPen(QColor(COLORS['group_label']));qp.drawText(rect.topLeft()+QPointF(3,-4),name)
        last_label_right=-1e6
        for i,(ys,xs) in enumerate(self.section_curves):
            if xs is None:continue
            hovered=self.hover==('surface',i) and i not in self.selection
            color=QColor(lens_color(p.surfaces[i].kind))
            if i in self.selection:color=QColor(COLORS['selection'])
            elif hovered:color=color.lighter(135)
            qp.setPen(QPen(color,3 if i in self.selection else 2.4 if hovered else 1.7));qp.drawPath(mapping.map(self.curve_paths[i]))
            label = str(i + 1)
            pos = self.point(self.section_positions[i], -p.surfaces[i].aperture)
            pos += QPointF(-qp.fontMetrics().horizontalAdvance(label)/2, qp.fontMetrics().height()+4)
            if pos.x()>last_label_right+4:
                qp.setPen(QColor(COLORS['canvas_text']));qp.drawText(pos,label)
                last_label_right=pos.x()+qp.fontMetrics().horizontalAdvance(label)
        sensor=p.image_plane();qp.setPen(QPen(QColor(COLORS['sensor']),2));qp.drawLine(self.point(sensor,p.sensor_height/2),self.point(sensor,-p.sensor_height/2))
        fm = qp.fontMetrics()
        sensor_anchor = self.point(sensor, p.sensor_height/2) + QPointF(-fm.horizontalAdvance('Sensor')/2, -8)
        show_sensor = sensor_anchor.y() >= fm.height() and sensor_anchor.x() + fm.horizontalAdvance('Sensor') < self.width()
        if show_sensor:
            qp.drawText(sensor_anchor, 'Sensor')
        focus=getattr(self,'focus_estimate',{})
        if focus.get('valid'):
            z=focus['focus_z_mm'];axis=self.meridian_axis
            if np.isfinite(z):
                aperture=max(s.aperture for s in p.surfaces)
                qp.setPen(QPen(QColor(COLORS['focus']),1.3,Qt.DashLine));qp.drawLine(self.point(z,aperture),self.point(z,-aperture))
                label='Focus estimate';anchor=self.point(z,aperture)+QPointF(4,-8)
                anchor.setX(max(8,min(anchor.x(),self.width()-qp.fontMetrics().horizontalAdvance(label)-8)));anchor.setY(max(42,min(anchor.y(),self.height()-45)))
                sensor_label=QRectF(sensor_anchor.x()-4,sensor_anchor.y()-qp.fontMetrics().height(),qp.fontMetrics().horizontalAdvance('Sensor')+8,qp.fontMetrics().height()+6)
                focus_label=QRectF(anchor.x(),anchor.y()-qp.fontMetrics().height(),qp.fontMetrics().horizontalAdvance(label),qp.fontMetrics().height())
                if show_sensor and sensor_label.intersects(focus_label):
                    anchor.setY(sensor_anchor.y() - fm.height() - 4)
                if anchor.y() >= fm.height() + 3 and (anchor.y() > 24 + fm.height() or anchor.x() > self.width() / 2):
                    qp.drawText(anchor,label)
                left=self.section_positions[-1];right=max(sensor,z)+max(5.,abs(sensor-z)*.25)
                for zz in (left,z,right):
                    yy=focus['intercept'][:,axis]+zz*focus['slope'][:,axis]
                    if zz==left:lo=(zz,float(yy.min()));hi=(zz,float(yy.max()))
                    else:
                        qp.drawLine(self.point(*lo),self.point(zz,float(yy.min())));qp.drawLine(self.point(*hi),self.point(zz,float(yy.max())))
                        lo=(zz,float(yy.min()));hi=(zz,float(yy.max()))
                # Matching principal-axis foci read as one position; differing ones are both listed. The RMS spot
                # is shown by the key metrics from the full analysis, so this quick estimate gives only the focus.
                caption='Focus estimate at Z '+ ' / '.join(dict.fromkeys(f'{v:.2f}' for v in focus['principal_focus_z_mm']))+' mm'
                # In a short view put the estimate and scale on one baseline.
                if self.height() < 18 * fm.height():
                    room = self.width() - 130 - fm.horizontalAdvance('100 mm') - (110 if getattr(self,'bokeh_inset',None) is not None else 0)
                    if room > fm.horizontalAdvance('Focus estimate'):
                        caption = fm.elidedText(caption, Qt.ElideRight, room)
                        qp.drawText(118 + fm.horizontalAdvance('100 mm'), self.height()-11, caption)
                else:
                    qp.drawText(12,self.height()-35,fm.elidedText(caption,Qt.ElideRight,max(0,self.width()-24)))
                # A magnified transverse inset makes the anisotropic blur visible.
                inset=getattr(self,'bokeh_inset',None)
                if inset is not None:
                    qp.drawImage(QRectF(self.width()-105,self.height()-130,90,90),inset)
                    qp.setPen(QColor(COLORS['focus']));qp.drawText(self.width()-105,self.height()-25,'Bokeh')
        for name,pos in self.handles().items():
            qp.setPen(QPen(QColor(COLORS['handle_outline']),2));qp.setBrush(QColor(COLORS['sensor'] if name=='sensor' else COLORS['selection']))
            from .ui.theme import scaled
            half=scaled(7 if self.hover==(name,self.index) else 5)
            if name=='curvature':qp.drawEllipse(pos,half,half)
            else:qp.drawRect(QRectF(pos.x()-half,pos.y()-half,2*half,2*half))
        qp.setBrush(Qt.NoBrush)
        if self.reorder or self.drop_ghost is not None:
            z=self.section_positions[self.insertion] if self.insertion<len(p.surfaces) else self.section_positions[-1]+4
            qp.setPen(QPen(QColor(COLORS['marker']),2,Qt.DashLine));x=self.point(z).x();qp.drawLine(QPointF(x,30),QPointF(x,self.height()-20))
        qp.setPen(QColor(COLORS['state.error'] if self.error else COLORS['canvas_text']))
        for segment in getattr(self,'inspected_paths',[]):
            if len(segment)<2:continue
            path=QPainterPath(self.point(segment[0][2],segment[0][self.meridian_axis]))
            for value in segment[1:]:path.lineTo(self.point(value[2],value[self.meridian_axis]))
            qp.setPen(QPen(QColor(COLORS['path']),1.7));qp.drawPath(path)
        text=self.error or (f'Surfaces {self.selection[0]+1} to {self.selection[-1]+1}' if len(self.selection)>1 else f'Surface {self.index+1} · {p.surfaces[self.index].kind}')
        if self.gesture and self.gesture.get('hud'):
            text=self.gesture['hud']+('   '+self.error if self.error else '')
        elif self.gesture and self.gesture['kind'] not in ('pan','box','navigation'):
            s=p.surfaces[self.index];text+=f'   z {self.section_positions[self.index]:.3f} mm   radius {s.radius:.3f} mm   aperture {s.aperture:.3f} mm'
        qp.drawText(12,21,text)
        if self.drop_ghost is not None:
            valid=getattr(self,'drop_valid',True);qp.setPen(QColor(COLORS['marker'] if valid else COLORS['state.error']))
            from PySide6.QtWidgets import QApplication
            transverse=(self.offset.y()-self.drop_ghost.y())/sc if QApplication.keyboardModifiers()&Qt.AltModifier else 0.
            label=f'z {(self.drop_ghost.x()-self.offset.x())/sc:.2f} mm'+(f'  decenter {transverse:.2f} mm' if transverse else '')+('' if valid else '  inside a glass element')
            qp.drawEllipse(self.drop_ghost,14,30);qp.drawText(self.drop_ghost+QPointF(18,-12),label)
        if self.gesture and self.gesture['kind']=='box':qp.drawRect(QRectF(self.gesture['start'],self.gesture['end']).normalized())
        if self.hasFocus():
            qp.setPen(QPen(QColor(COLORS['accent']),1));qp.setBrush(Qt.NoBrush);qp.drawRect(QRectF(self.rect()).adjusted(.5,.5,-.5,-.5))
        pivot=self.gesture.get('pivot_screen') if self.gesture else None
        if pivot is not None and self.gesture.get('operation') in ('rotate','scale'):
            from PySide6.QtGui import QCursor
            qp.setPen(QPen(QColor(COLORS['marker']),1,Qt.DashLine));qp.drawLine(pivot,QPointF(self.mapFromGlobal(QCursor.pos())))
            qp.setPen(QPen(QColor(COLORS['marker']),1.5));qp.drawLine(pivot+QPointF(-6,0),pivot+QPointF(6,0));qp.drawLine(pivot+QPointF(0,-6),pivot+QPointF(0,6))
        snap=self.gesture.get('snap_screen') if self.gesture else None
        if snap is not None:
            qp.setPen(QPen(QColor(COLORS['marker']),1.5));qp.drawPolygon([snap+QPointF(0,-6),snap+QPointF(6,0),snap+QPointF(0,6),snap+QPointF(-6,0)])
        length=10**math.floor(math.log10(80/sc))
        start=QPointF(15,self.height()-15);end=start+QPointF(length*sc,0)
        qp.setPen(QPen(QColor(COLORS['scale_bar']),1));qp.drawLine(start,end);qp.drawText(end+QPointF(7,4),f'{length:g} mm')

    def wheelEvent(self,event):
        if self.gesture and self.gesture['kind'] in ('modal','body'):
            self.gesture['wheel']+=event.angleDelta().y()/120*(.1 if event.modifiers()&Qt.ShiftModifier else 1.)
            self.transform_motion(event.position(),event.modifiers());event.accept();return
        self.auto_fit=False
        steps=wheel_steps(event)
        if self.view_3d:
            g=self.gesture if self.gesture and self.gesture['kind']=='navigation' else None
            camera=g['camera'] if g else self.capture_camera()
            camera.zoom(ZOOM_STEP**max(-100,min(100,steps)),[event.position().x(),event.position().y()],[self.width(),self.height()])
            self.apply_camera(camera);event.accept();return
        old=self.view_scale;low,high=self.zoom_limits();self.view_scale=max(low,min(high,old*ZOOM_STEP**steps))
        pos=event.position();self.offset=pos+(self.offset-pos)*(self.view_scale/old)
        if self.gesture and self.gesture['kind']=='pan':
            # Keep panning from the zoomed view instead of jumping back on the next move.
            self.gesture['offset']=self.offset-(pos-self.gesture['start'])
        self.update();event.accept()

    def zoom_limits(self):
        """Zoom range scaled to the system: from far outside its fit to deep inspection of thin gaps."""
        fit=getattr(self,'fit_scale',None) or self.view_scale or 1.
        return fit/1e3,fit*1e4

    def mousePressEvent(self,event):
        self.setFocus();pos=event.position()
        if self.gesture and self.gesture['kind'] in ('modal','body'):
            if event.button()==Qt.RightButton:self.suppress_context=True;self.cancel_gesture()
            elif event.button()==Qt.LeftButton:self.finish_transform()
            return
        if self.gesture or self.handle_pending or self.body_pending:
            # A second button never replaces the active gesture. Right-click
            # cancels it; other presses are ignored until the owner is released.
            if event.button()==Qt.RightButton:self.suppress_context=True;self.cancel_gesture()
            event.accept();return
        alt_navigation=event.button()==Qt.LeftButton and event.modifiers()&Qt.AltModifier
        if event.button()==Qt.MiddleButton or alt_navigation:
            self.hover=None
            # Alt+left drag navigates for touchpads and mice without a middle button.
            button=event.button()
            self.auto_fit=False
            if self.view_3d:
                from .camera import CameraGesture
                camera=self.capture_camera();self.gesture={'kind':'navigation','button':button,'camera':camera,'motion':CameraGesture(camera,[pos.x(),pos.y()],bool(event.modifiers()&Qt.ShiftModifier)),
                    'offset':QPointF(self.offset),'orbit':list(self.orbit),'scale':self.view_scale,'pivot':getattr(self,'orbit_pivot',None)}
                event.accept();return
            self.gesture={'kind':'pan','button':button,'start':pos,'offset':QPointF(self.offset),'orbit':list(self.orbit)};self.setCursor(Qt.ClosedHandCursor);return
        if event.button()!=Qt.LeftButton:return
        if self.read_only:
            kind,index=self.hit(pos)
            if kind=='surface':self.choose(index)
            return
        if self.box_pending:self.box_pending=False;self.gesture={'kind':'box','button':Qt.LeftButton,'start':pos,'end':pos};return
        if self.reorder:
            self.reorder=False;self.command.emit('reorder',self.insertion);self.update();return
        kind,index=self.hit(pos)
        if kind=='handle':
            self.body_pending=(pos,self.p.clone(),list(self.selection),False,self.handle_mode,index)
            return
        if kind=='surface':
            toggle=bool(event.modifiers()&Qt.ControlModifier)
            self.choose(index,bool(event.modifiers()&Qt.ShiftModifier),toggle)
            if (self.view_3d or not self.surface_edit) and not toggle:
                self.body_pending=(pos,self.p.clone(),list(self.selection),bool(event.modifiers()&Qt.ShiftModifier))
            return
        if kind=='sensor_line':self.sensorSelected.emit();return
        if kind is None:
            # Empty space: a click keeps only the active surface; a drag draws a selection box.
            self.gesture={'kind':'box','button':Qt.LeftButton,'start':pos,'end':pos,'click':True}
            return
        if kind:
            # The handle gesture starts only after the pointer moves, so a click
            # never restarts the preview or creates an Undo step.
            self.handle_pending=(kind,pos,self.p.clone(),QPointF(self.offset))

    def mouseMoveEvent(self,event):
        pos=event.position()
        g=self.gesture
        if g and g.get('button') is not None and not event.buttons()&g['button'] and g['kind'] not in ('modal','body'):
            # The owning button was released outside the widget.
            self.end_gesture(pos);return
        if g and g['kind']=='navigation':
            g['motion'].move(g['camera'],[pos.x(),pos.y()],bool(event.modifiers()&Qt.ShiftModifier));self.apply_camera(g['camera']);event.accept();return
        if self.handle_pending:
            if not event.buttons()&Qt.LeftButton:self.handle_pending=None
            elif (pos-self.handle_pending[1]).manhattanLength()>DRAG_THRESHOLD:
                from .keymap import MotionAccumulator
                kind,start,project,offset=self.handle_pending;self.handle_pending=None
                self.gesture={'kind':kind,'button':Qt.LeftButton,'start':start,'project':project,'offset':offset,'candidate':None,'valid':True,'x':MotionAccumulator(),'y':MotionAccumulator()}
                self.gesture_started.emit()
            else:return
        if self.body_pending and event.buttons()&Qt.LeftButton:
            start,source,ids,shifted,*handle=self.body_pending
            if (pos-start).manhattanLength()>DRAG_THRESHOLD:
                self.body_pending=None
                self.begin_transform(handle[0] if handle else 'move',source=source,indices=ids,start=start,drag=True)
                if handle:
                    self.gesture.update(handle=handle[0],axis=handle[1])
                # Cancelling the drag keeps the element the press selected, both of its surfaces.
                if self.gesture:self.gesture['selection']=(list(self.selection),self.index)
                # Shift used to extend the selection does not also make the drag fine.
                self.gesture['shift_latched']=shifted
        if self.gesture and self.gesture['kind'] in ('modal','body'):self.transform_motion(pos,event.modifiers());return
        if self.gesture and self.gesture['kind']=='box':
            self.gesture['end']=pos
            if (pos-self.gesture['start']).manhattanLength()>DRAG_THRESHOLD:self.gesture['click']=False
            self.update();return
        if self.reorder:
            z=self.drop_world(pos)[2] if self.view_3d else (pos.x()-self.offset.x())/self.view_scale
            self.insertion=int(np.searchsorted(self.section_positions,z));self.update();return
        if not self.gesture:
            hover=self.hit(pos)
            if hover!=self.hover:
                # Repaint and retarget the tooltip only when the hovered item changes.
                self.hover=hover
                cursors={'position':Qt.SizeHorCursor,'curvature':Qt.SizeHorCursor,'sensor':Qt.SizeHorCursor,'aperture':Qt.SizeVerCursor,'surface':Qt.PointingHandCursor}
                tips={'position':'Drag to move the selected surfaces. Neighbors and sensor stay fixed.','aperture':'Drag vertically to change the clear radius.','curvature':'Drag horizontally to change the base curvature.','sensor':'Drag to move the sensor plane.','surface':'Click to select. Shift-click extends the selection. Double-click selects the group.'}
                cursors['sensor_line']=Qt.PointingHandCursor
                tips['sensor_line']='Click to select the sensor and edit its settings in Properties.'
                if hover[0]=='handle':
                    tips['handle']={'move':'Drag along the labelled axis. Turn off Z lock to move in X or Y.',
                                    'rotate':'Drag around the dial to rotate about the labelled axis.',
                                    'scale':'Drag outward to enlarge the element, inward to shrink it.'}[self.handle_mode]
                    cursors['handle']=Qt.OpenHandCursor
                self.setCursor(cursors.get(hover[0],Qt.ArrowCursor))
                self.setToolTip(tips.get(hover[0],self.shortcut_guide()));self.update()
            return
        g=self.gesture
        if g['kind']=='pan':self.offset=g['offset']+pos-g['start'];self.update();return
        fine=bool(event.modifiers()&Qt.ShiftModifier)
        dx=g['x'].update(pos.x()-g['start'].x(),fine)/self.view_scale;dy=g['y'].update(g['start'].y()-pos.y(),fine)/self.view_scale
        p=g['project'];q=p.clone();s=q.surfaces[self.index]
        try:
            if g['kind']=='position':
                q=move_selection(p,self.selection,dx)
                if 0 in self.selection:self.offset=g['offset']+QPointF(dx*self.view_scale,0)
            elif g['kind']=='aperture':
                for i in self.selection:q.surfaces[i].aperture=p.surfaces[i].aperture+dy
            elif g['kind']=='sensor':q.sensor_distance+=dx
            elif g['kind']=='curvature':
                h=max(s.aperture*.7,.01);curvature=(1/s.radius if s.radius else 0)+2*dx/(h*h)
                s.radius=1/curvature if abs(curvature)>1e-8 else 0
            q.validate()
            for surface in q.surfaces:exchange.surface_sag(surface,np.array([0.]),np.array([surface.aperture]))
            # The candidate is only ever replaced by a valid geometry.
            self.error='';g['candidate']=q;g['valid']=True;self.set_project(q);self.draft.emit(q)
        except (ValueError,OverflowError,ZeroDivisionError) as exc:
            g['valid']=False;self.error=str(exc);self.message.emit(self.error)
        self.update()

    def leaveEvent(self,event):
        self.hover=None
        self.update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self,event):
        self.box_modifiers=event.modifiers()
        if self.handle_pending and self.handle_pending[0]=='sensor':self.sensorSelected.emit()  # click on the sensor
        self.body_pending=None;self.handle_pending=None
        if not self.gesture:return
        g=self.gesture
        if g['kind']=='modal':return
        if g['kind']=='body':
            if event.button()==Qt.LeftButton:self.finish_transform()
            return
        if event.button()!=g.get('button',Qt.LeftButton):return
        self.end_gesture(event.position())

    def end_gesture(self,pos):
        """Finish the active pointer gesture; a handle drag commits its last
        valid geometry, so releasing past a constraint keeps the valid part."""
        g=self.gesture;self.gesture=None;self.unsetCursor()
        if g is None:return
        if g['kind'] in ('pan','navigation'):self.update();return
        if g['kind'] in ('modal','body'):self.gesture=g;self.finish_transform();return
        if g['kind']=='box':
            if g.get('click'):
                self.selection=[self.index];self.selected.emit(self.index);self.update();return
            rect=QRectF(g['start'],pos).normalized()
            from .geometry import frames
            # A surface is inside the box when any part of its drawn profile is.
            ids=[]
            for i,(r,o) in enumerate(frames(self.layout_p)):
                if self.view_3d:inside=rect.contains(QPointF(*self.project_world([o])[0]))
                else:
                    ys,xs=self.section_curves[i] if i<len(self.section_curves) else (None,None)
                    if xs is None:inside=rect.contains(self.point(o[2],o[self.meridian_axis]))
                    else:inside=bool(np.any((self.offset.x()+np.asarray(xs)*self.view_scale>=rect.left())&(self.offset.x()+np.asarray(xs)*self.view_scale<=rect.right())&(self.offset.y()-np.asarray(ys)*self.view_scale>=rect.top())&(self.offset.y()-np.asarray(ys)*self.view_scale<=rect.bottom())))
                if inside:ids.append(i)
            if ids:
                ids=complete_selection(self.p,ids)
                if self.box_modifiers&Qt.ShiftModifier:ids=sorted(set(self.selection)|set(ids))
                elif self.box_modifiers&Qt.ControlModifier:ids=sorted(set(self.selection)-set(ids)) or [self.index]
                self.selection=ids;self.index=ids[0];self.selected.emit(self.index)
            self.update();return
        self.error=''
        if g['candidate'] is not None and g['candidate'].to_dict()!=g['project'].to_dict():self.committed.emit(g['candidate'])
        else:self.offset=g['offset'];self.set_project(g['project']);self.cancelled.emit()
        self.update()

    def cancel_gesture(self):
        if self.gesture:
            g=self.gesture;self.gesture=None;self.unsetCursor()
            if g.get('grabbed'):self.releaseMouse();self.releaseKeyboard()
            if g['kind']=='navigation':
                self.apply_camera(g['motion'].cancel());self.offset=g['offset'];self.orbit=g['orbit'];self.view_scale=g['scale'];self.orbit_pivot=g['pivot']
            elif g['kind']=='pan':self.offset=g['offset']
            elif g['kind']!='box':
                self.offset=g['offset'];self.set_project(g['project'])
                if 'selection' in g:self.selection,self.index=list(g['selection'][0]),g['selection'][1];self.selected.emit(self.index)
                self.cancelled.emit()
        self.body_pending=None;self.handle_pending=None;self.box_pending=False;self.reorder=False;self.error='';self.update()

    def event(self,event):
        kind=event.type()
        if kind==QEvent.DeferredDelete:self.stop_focus()
        if kind in (QEvent.UngrabMouse,QEvent.FocusOut,QEvent.WindowDeactivate,QEvent.Hide):
            # Losing focus or the window ends every gesture: navigation keeps
            # its view, edits are cancelled. Opening a menu is not a focus loss.
            if kind==QEvent.FocusOut and event.reason()==Qt.PopupFocusReason:return super().event(event)
            if kind==QEvent.UngrabMouse and self.gesture and self.gesture.get('grabbed'):return super().event(event)
            self.handle_pending=None;self.body_pending=None
            if self.gesture:
                if self.gesture['kind']=='navigation':self.gesture=None;self.unsetCursor()
                else:self.cancel_gesture()
        return super().event(event)

    def focusNextPrevChild(self,forward):
        # Tab is an editor key here (profile mode); Ctrl+Tab still moves focus on.
        if self.keymap.bindings.get('surface_mode')=='Tab' and not getattr(self,'_tab_out',False):return False
        return super().focusNextPrevChild(forward)

    def keyPressEvent(self,event):
        if event.key() in (Qt.Key_Tab,Qt.Key_Backtab) and event.modifiers()&Qt.ControlModifier:
            self._tab_out=True
            try:super().focusNextPrevChild(not (event.key()==Qt.Key_Backtab or event.modifiers()&Qt.ShiftModifier))
            finally:self._tab_out=False
            event.accept();return
        if self.editor_key(event):event.accept();return
        if event.key()==Qt.Key_Escape:self.cancel_gesture()
        else:super().keyPressEvent(event)

    def mouseDoubleClickEvent(self,event):
        self.cancel_gesture();kind,index=self.hit(event.position())
        if kind!='surface' or index is None:return
        name=self.p.surfaces[index].group
        ids=[i for i,s in enumerate(self.p.surfaces) if name and s.group==name]
        if ids and ids==list(range(ids[0],ids[-1]+1)):
            self.selection=ids;self.index=index;self.selected.emit(index);self.update()

    def contextMenuEvent(self,event):
        if getattr(self,'suppress_context',False) or self.gesture or self.read_only:self.suppress_context=False;event.accept();return
        kind,index=self.hit(QPointF(event.pos()))
        if index is not None and index not in self.selection:self.choose(index)
        menu=QMenu(self);insert=menu.addMenu('Insert after selection')
        actions=getattr(self,'command_actions',None)
        if actions is not None:
            for key in ('insert_element','insert_sphere','insert_plane','insert_asphere','insert_cylinder','insert_stop'):insert.addAction(actions[key])
            for key in ('duplicate','delete','group','ungroup','reorder'):menu.addAction(actions[key])
            menu.addAction(actions['set_stop']);menu.addSeparator()
            menu.addAction('Frame selected',self.frame_selection);menu.addAction(actions['fit'])
            focus=menu.addAction('Include virtual waist when fitting');focus.setCheckable(True);focus.setChecked(getattr(self,'include_virtual_focus',False));focus.toggled.connect(lambda checked:(setattr(self,'include_virtual_focus',checked),self.fit_view()))
            menu.exec(event.globalPos());return
        for label,kind in [('Lens element','element'),('Spherical surface','sphere'),('Plane','plane'),('Asphere','asphere'),('Cylinder','cylinder'),('Aperture stop','stop')]:
            insert.addAction(label,lambda checked=False,k=kind:self.command.emit('insert',k))
        for label,action in [('Duplicate','duplicate'),('Delete','delete'),('Group','group'),('Ungroup','ungroup')]:
            menu.addAction(label,lambda checked=False,a=action:self.command.emit(a,None))
        menu.addAction('Reorder selected',self.begin_reorder);menu.addSeparator();menu.addAction('Fit view',self.fit_view);menu.exec(event.globalPos())

    def begin_reorder(self):
        self.reorder=True;self.message.emit('Click an insertion marker to move the selection; Escape cancels.');self.setFocus();self.update()
    def cancel_reorder(self):
        """Another edit ends a pending reorder; its prompt is withdrawn."""
        if self.reorder:self.reorder=False;self.message.emit('');self.update()

