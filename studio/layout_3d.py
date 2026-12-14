"""Orthographic 3D inspection of the same physical surface geometry."""
import numpy as np
from PySide6.QtCore import QPointF,Qt
from PySide6.QtGui import QPainter,QPen,QColor,QPainterPath,QImage
from .geometry import frames
from .exchange import surface_sag
from .ui.theme import COLORS,lens_color


class Layout3D:
    def camera_axes(self):
        from .camera import OrthographicCamera
        key=tuple(self.orbit)
        if key!=getattr(self,'axes_key',None):
            right,up,_=OrthographicCamera.axes_at(self.orbit)
            right.setflags(write=False);up.setflags(write=False)
            self.axes_key=key;self.axes_cache=(right,up)
        return self.axes_cache
    def capture_camera(self):
        from .camera import OrthographicCamera
        from .geometry import frames
        right,up=self.camera_axes();normal=np.cross(right,up)
        pivot=getattr(self,'orbit_pivot',None)
        if pivot is None:pivot=np.mean([o for r,o in frames(self.layout_p)],axis=0)
        target=right*(self.width()/2-self.offset.x())/self.view_scale+up*(self.offset.y()-self.height()/2)/self.view_scale+normal*np.dot(pivot,normal)
        return OrthographicCamera(target,self.view_scale,*self.orbit)
    def apply_camera(self,camera):
        self.orbit=[camera.pitch,camera.yaw];self.view_scale=camera.scale;self.orbit_pivot=camera.target.copy()
        self.offset=QPointF(*camera.offset([self.width(),self.height()]));self.update()
    def navigation_snapshot(self):
        return self.capture_camera().state() if self.view_3d and self.p and self.view_scale else None
    def restore_navigation(self,state):
        from .camera import OrthographicCamera
        try:camera=OrthographicCamera.from_state(state)
        except (ValueError,TypeError,KeyError):return False
        self.apply_camera(camera);self.auto_fit=False;return True
    def frame_geometry(self,selection=None):
        from .camera import OrthographicCamera
        points=[]
        for i,paths in enumerate(self.mesh_curves()):
            if selection is None or i in selection:
                for path in paths:points.extend(path)
        if selection is None:
            q=self.layout_p
            points.extend([[x,y,q.image_plane()] for x in (-q.sensor_width/2,q.sensor_width/2) for y in (-q.sensor_height/2,q.sensor_height/2)])
            from .barrel import sections
            for section in sections(q) if q.barrel.get('visible',True) else []:
                for z in (section['z_min'],section['z_max']):
                    for angle in np.linspace(0,2*np.pi,65):points.append([section['outer_radius']*np.cos(angle),section['outer_radius']*np.sin(angle),z])
        if not points:return
        camera=OrthographicCamera(pitch=self.orbit[0],yaw=self.orbit[1]);camera.fit(points,[self.width(),self.height()])
        self.apply_camera(camera);self.auto_fit=selection is None
    def standard_view(self,name):
        from .camera import OrthographicCamera
        camera=OrthographicCamera();camera.preset(name);self.orbit=[camera.pitch,camera.yaw];self.fit_view()
    def project_world(self,points):
        right,up=self.camera_axes();points=np.asarray(points)
        return np.column_stack([self.offset.x()+points@right*self.view_scale,self.offset.y()-points@up*self.view_scale])
    def mesh_curves(self):
        key=(self.curve_key,str(self.p.motion),tuple(s.material for s in self.layout_p.surfaces))
        if key!=getattr(self,'mesh_key',None):
            curves=[]
            p=self.layout_p
            for s,(r,o) in zip(p.surfaces,frames(p)):
                paths=[]
                for radius in np.linspace(.2,1,4)*s.aperture:
                    a=np.linspace(0,2*np.pi,65);x,y=radius*np.cos(a),radius*np.sin(a)
                    try:paths.append(np.column_stack([x,y,surface_sag(s,x,y)])@r.T+o)
                    except ValueError:continue
                curves.append(paths)
            self.mesh_key=key;self.mesh_cache=curves
        return self.mesh_cache
    def sensor_outline(self):
        p = self.layout_p
        z = p.image_plane()
        x, y = p.sensor_width/2, p.sensor_height/2
        return [[-x,-y,z], [x,-y,z], [x,y,z], [-x,y,z], [-x,-y,z]]

    def hit_3d(self,pos):
        if getattr(self,'solid',True):
            triangles,owners=self.solid_mesh();right,up=self.camera_axes();depth=np.cross(right,up)
            key=(self.solid_key,tuple(self.orbit),self.view_scale,self.offset.x(),self.offset.y())
            if key!=getattr(self,'pick_key',None):
                xy=self.project_world(triangles.reshape(-1,3)).reshape(-1,3,2)
                self.pick_cache=(xy,xy.min(1),xy.max(1),triangles@depth);self.pick_key=key
            xy,low,high,z=self.pick_cache;point=np.array([pos.x(),pos.y()]);ids=np.flatnonzero(np.all((point>=low)&(point<=high),axis=1))
            if len(ids):
                a=xy[ids,0];b=xy[ids,1]-a;c=xy[ids,2]-a;p=point-a;det=b[:,0]*c[:,1]-b[:,1]*c[:,0]
                safe=np.abs(det)>1e-8;den=np.where(safe,det,1.)
                u=(p[:,0]*c[:,1]-p[:,1]*c[:,0])/den;v=(b[:,0]*p[:,1]-b[:,1]*p[:,0])/den
                hit=safe&(u>=0)&(v>=0)&(u+v<=1)
                if hit.any():
                    ids=ids[hit];u=u[hit];v=v[hit];d=z[ids,0]*(1-u-v)+z[ids,1]*u+z[ids,2]*v
                    return 'surface',int(owners[ids[np.argmax(d)]])
        # Pick only the drawn edges. The empty centre stays available for
        # selection boxes, even when looking straight through the sensor.
        outline = self.project_world(self.sensor_outline())
        edges = np.diff(outline, axis=0)
        delta = [pos.x(), pos.y()] - outline[:-1]
        along = (delta*edges).sum(axis=1)/np.maximum((edges*edges).sum(axis=1), 1e-12)
        distance = np.linalg.norm(delta-edges*np.clip(along, 0., 1.)[:,None], axis=1)
        if distance.min() <= 5:
            return 'sensor_line', None
        best=(12,None)
        for i,curves in enumerate(self.mesh_curves()):
            for curve in curves:
                xy=self.project_world(curve);distance=np.min(np.linalg.norm(xy-[pos.x(),pos.y()],axis=1))
                if distance<best[0]:best=(distance,i)
        return ('surface',best[1]) if best[1] is not None else (None,None)
    def solid_mesh(self):
        self.mesh_curves()
        if getattr(self,'solid_key',None)!=self.mesh_key:
            from .solid_layout import lens_triangles
            self.solid_cache=lens_triangles(self.layout_p);self.solid_key=self.mesh_key
            triangles,_=self.solid_cache
            normals=np.cross(triangles[:,1]-triangles[:,0],triangles[:,2]-triangles[:,0])
            self.solid_normals=normals/np.maximum(np.linalg.norm(normals,axis=1)[:,None],1e-20)
            self.solid_centers=triangles.mean(axis=1)
        return self.solid_cache
    def draw_world_path(self,qp,curve,color,width=1.):
        if getattr(self,'_gpu_paths_enabled',False):
            points=np.asarray(curve,float)
            if len(points)>1:
                vertices=np.stack([points[:-1],points[1:]],axis=1).reshape(-1,3)
                rgb=QColor(color);rgba=np.array([rgb.redF(),rgb.greenF(),rgb.blueF(),rgb.alphaF()])
                self._gpu_paths.append(np.column_stack([vertices,np.zeros_like(vertices),np.tile(rgba,(len(vertices),1))]))
            return
        xy=self.project_world(curve)
        if len(xy)<2:return
        path=QPainterPath(QPointF(*xy[0]))
        for point in xy[1:]:path.lineTo(QPointF(*point))
        qp.setPen(QPen(QColor(color),width));qp.drawPath(path)
    def mesh_colors(self,owners):
        palette=np.array([QColor(lens_color(s.kind)).getRgb()[:3] for s in self.layout_p.surfaces],float)
        colors=palette[owners]
        if not self.sensor_selected:
            colors[np.isin(owners,self.selection)]=QColor(COLORS['mesh_selected']).getRgb()[:3]
        return colors
    def paint_mesh_cpu(self,qp,triangles,owners,normals,normal,depths,opacity):
        """Software fallback: one native painter's-order raster with exact
        coverage antialiasing instead of a QPainter polygon per triangle."""
        ratio=self.devicePixelRatioF();width,height=round(self.width()*ratio),round(self.height()*ratio)
        if width<1 or height<1:return
        xy=self.project_world(triangles.reshape(-1,3)).reshape(-1,3,2)*ratio
        light=.38+.62*np.abs(normals@normal)
        base=self.mesh_colors(owners)
        colors=np.empty((len(triangles),4),np.float32)
        colors[:,:3]=np.floor(base*light[:,None])/255.;colors[:,3]=round(opacity*255)/255.
        from .optics import _core
        pixels=_core.raster_mesh(xy,colors,np.argsort(depths).astype(np.int32),width,height)
        image=QImage(pixels.data,width,height,width*4,QImage.Format_RGBA8888_Premultiplied);image.setDevicePixelRatio(ratio)
        qp.drawImage(0,0,image)
    def paint_overlay_3d(self,qp):
        """Interaction feedback shared with the 2D editor: transform readout,
        errors, box selection and drop position."""
        from .layout_handles import paint_handles
        paint_handles(self,qp)
        g=self.gesture
        if g and g.get('snap_screen') is not None:
            snap=g['snap_screen']
            qp.setPen(QPen(QColor(COLORS['marker']),1.5))
            qp.setBrush(Qt.NoBrush)
            qp.drawPolygon([snap+QPointF(0,-6),snap+QPointF(6,0),snap+QPointF(0,6),snap+QPointF(-6,0)])
        if g and g.get('hud'):text=g['hud']+('   '+self.error if self.error else '')
        elif self.error:text=self.error
        elif self.sensor_selected:text='Sensor selected · Select a surface to edit the lens'
        elif self.p and self.p.surfaces and 0<=self.index<len(self.p.surfaces):
            text='Surfaces '+', '.join(str(i+1) for i in self.selection) if len(self.selection)>1 else f'Surface {self.index+1} · {self.p.surfaces[self.index].kind}'
        else:text=''
        qp.setPen(QColor(COLORS['state.error'] if self.error else COLORS['canvas_text']));qp.drawText(12,21,qp.fontMetrics().elidedText(text,Qt.ElideRight,self.width()-24))
        if g and g['kind']=='box':
            from PySide6.QtCore import QRectF
            qp.setPen(QPen(QColor(COLORS['canvas_text']),1,Qt.DashLine));qp.drawRect(QRectF(g['start'],g['end']).normalized())
        if getattr(self,'drop_ghost',None) is not None:
            qp.setPen(QPen(QColor(COLORS['marker']),1.5));qp.drawEllipse(self.drop_ghost,14,30)
        if self.hasFocus():
            qp.setPen(QPen(QColor(COLORS['accent']),1));qp.setBrush(Qt.NoBrush);qp.drawRect(self.rect().adjusted(0,0,-1,-1))
    def draw_layout_lines(self, qp):
        p = self.layout_p
        curves = self.mesh_curves()
        self.draw_world_path(qp, [[0,0,-10],[0,0,p.image_plane()]], COLORS['canvas_axis'])
        for i,paths in enumerate(curves):
            if paths and not self.sensor_selected and i in self.selection:
                self.draw_world_path(qp,paths[-1],COLORS['selection'],1.8)
            elif paths and self.hover==('surface',i):
                self.draw_world_path(qp,paths[-1],COLORS['highlight'],1.8)
            if getattr(self,'wire',False) or not getattr(self,'solid',True):
                for path in paths:self.draw_world_path(qp,path,COLORS['selection'] if not self.sensor_selected and i in self.selection else lens_color(p.surfaces[i].kind),1.6 if i in self.selection else .8)
            if i+1<len(curves) and p.surfaces[i].material!='Air' and paths and curves[i+1]:
                for j in range(0,65,8):self.draw_world_path(qp,[paths[-1][j],curves[i+1][-1][j]],lens_color(p.surfaces[i].kind,p.surfaces[i+1].kind))
        for s,(r,o) in zip(p.surfaces,frames(p)):
            if s.kind=='cylinder':
                a=np.deg2rad(s.angle);v=r@np.array([np.cos(a),np.sin(a),0.])*s.aperture
                self.draw_world_path(qp,[o-v,o+v],COLORS['cylinder_axis'],1.2)
        from .barrel import sections
        if p.barrel.get('visible',True):
            for section in sections(p):
                a=np.linspace(0,2*np.pi,65)
                for radius in (section['inner_radius'],section['outer_radius']):
                    rings=[np.column_stack([radius*np.cos(a),radius*np.sin(a),np.full(65,z)]) for z in (section['z_min'],section['z_max'])]
                    for ring in rings:self.draw_world_path(qp,ring,COLORS['barrel_line'])
                    for j in range(0,65,8):self.draw_world_path(qp,[rings[0][j],rings[1][j]],COLORS['barrel_line_dim'])
        color = 'selection' if self.sensor_selected else 'highlight' if self.hover == ('sensor_line',None) else 'sensor'
        self.draw_world_path(qp, self.sensor_outline(), COLORS[color], 1.5)
        focus=getattr(self,'focus_estimate',{})
        if focus.get('valid'):
            for segment in focus['segments']:self.draw_world_path(qp,segment,COLORS['focus_segment'],.8)
        for segment in getattr(self,'inspected_paths',[]):self.draw_world_path(qp,segment,COLORS['path'],1.7)

    def overlay_frame(self):
        # Navigation hides the edit handles. Reuse the stationary caption and
        # focus border instead of uploading a viewport-sized texture per move.
        ratio = self.devicePixelRatioF()
        key = None
        if self.gesture and self.gesture['kind'] == 'navigation':
            key = (self.size(), ratio, self.hasFocus(), self.index, tuple(self.selection), self.sensor_selected,
                   self.layout_p.surfaces[self.index].kind, self.error, self.font().toString())
            if key == getattr(self, '_navigation_overlay', None):
                return None
        self._navigation_overlay = key
        frame = QImage(round(self.width()*ratio), round(self.height()*ratio), QImage.Format_RGBA8888)
        frame.setDevicePixelRatio(ratio)
        frame.fill(Qt.transparent)
        qp = QPainter(frame)
        qp.setRenderHint(QPainter.Antialiasing)
        self.paint_overlay_3d(qp)
        qp.end()
        return frame

    def paint_3d(self):
        accelerated = self.rhi_canvas is not None and not self.rhi_canvas.failed
        right, up = self.camera_axes()
        normal = np.cross(right, up)
        p = self.layout_p
        self.mesh_curves()
        if not accelerated:
            qp = QPainter(self)
            qp.fillRect(self.rect(), QColor(COLORS['surface.canvas']))
            qp.setRenderHint(QPainter.Antialiasing)
        vertices = np.empty((0,10), np.float32)
        indices = None
        gpu_key = ('empty',)
        if getattr(self, 'solid', True):
            triangles, owners = self.solid_mesh()
            glass = getattr(self, 'shading', 'Solid') == 'Fake Glass'
            opacity = getattr(self, 'glass_opacity', .25) if glass else 1.
            if accelerated:
                gpu_key = (self.mesh_key, tuple(self.selection), self.sensor_selected, opacity)
                if gpu_key != getattr(self, 'gpu_mesh_key', None):
                    points = triangles.reshape(-1,3)
                    bases = self.mesh_colors(owners)/255.
                    self.gpu_mesh_cache = np.column_stack([
                        points, np.repeat(self.solid_normals,3,axis=0),
                        np.repeat(bases,3,axis=0), np.full(len(points),opacity)
                    ]).astype(np.float32)
                    self.gpu_mesh_key = gpu_key
                    self.gpu_mesh_radius = float(np.linalg.norm(points, axis=1).max(initial=1.))*1.1
                vertices = self.gpu_mesh_cache
                if glass:
                    # Translations and zoom preserve the depth ordering.
                    sort_key = (self.solid_key, tuple(self.orbit))
                    if sort_key != getattr(self, 'glass_sort_key', None):
                        order = np.argsort(self.solid_centers @ normal)
                        self.glass_indices = (order[:,None]*3 + np.arange(3)).astype(np.uint32).ravel()
                        self.glass_sort_key = sort_key
                    indices = self.glass_indices
            else:
                self.paint_mesh_cpu(qp, triangles, owners, self.solid_normals, normal,
                                    self.solid_centers @ normal, opacity)
        if not accelerated:
            self.draw_layout_lines(qp)
            self.paint_overlay_3d(qp)
            qp.end()
            return

        line_key = (self.mesh_key, tuple(self.selection), self.sensor_selected, self.hover, getattr(self,'shading','Solid'),
                    getattr(self,'wire',False), str(p.barrel), p.image_plane(), p.sensor_width, p.sensor_height,
                    id(getattr(self,'focus_estimate',None)), id(getattr(self,'inspected_paths',None)))
        if line_key != getattr(self,'gpu_line_key',None):
            self._gpu_paths_enabled = True
            self._gpu_paths = []
            try:
                self.draw_layout_lines(None)
                lines = np.concatenate(self._gpu_paths) if self._gpu_paths else np.empty((0,10))
                self.gpu_line_cache = np.ascontiguousarray(lines,np.float32)
                self.gpu_line_radius = float(np.linalg.norm(lines[:,:3],axis=1).max(initial=1.))*1.1
                self.gpu_line_key = line_key
            finally:
                self._gpu_paths_enabled = False
                self._gpu_paths = []
        matrix = np.eye(4)
        matrix[0,:3] = right*2*self.view_scale/self.width()
        matrix[0,3] = self.offset.x()*2/self.width()-1
        matrix[1,:3] = up*2*self.view_scale/self.height()
        matrix[1,3] = 1-self.offset.y()*2/self.height()
        matrix[2,:3] = -normal/max(getattr(self,'gpu_mesh_radius',1.), self.gpu_line_radius)
        self.rhi_canvas.setGeometry(self.rect())
        self.rhi_canvas.set_frame(self.overlay_frame(), vertices, matrix=matrix, normal=normal,
                                  mesh_key=gpu_key, indices=indices, lines=self.gpu_line_cache, line_key=line_key)
        self.rhi_canvas.show()
