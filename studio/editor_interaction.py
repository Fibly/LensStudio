"""Modal transforms shared by orthographic meridians and the 3D layout."""
import json
import numpy as np
from PySide6.QtCore import Qt,QPointF
from PySide6.QtGui import QCursor
from .keymap import MotionAccumulator
from .transforms import transform_selection,complete_selection


def axial_move(p,ids,delta):
    """A move along the optical axis of whole elements in an untransformed design changes
    the spacings, so gaps and the sensor gap show it, rather than adding decenters."""
    from .construction import move_selection
    from .geometry import transformed
    # Mechanisms keep pivots and axes in world coordinates and links can derive other
    # geometry from a spacing; the pose path handles both.
    if transformed(p) or p.motion.get('laws') or p.links or abs(delta[0])>0 or abs(delta[1])>0:return None
    selected=sorted(complete_selection(p,ids))
    if selected!=list(range(selected[0],selected[-1]+1)):return None
    # Surface 1 is the origin, so a section that starts there keeps its place and the
    # sensor gap changes; the subject distance stays measured from surface 1. Baffle
    # sections are placed in that frame.
    if selected[0]==0 and p.barrel.get('sections'):return None
    try:q=move_selection(p,selected,float(delta[2]))
    except ValueError:return None
    # A linked spacing keeps its derived value, which would move unselected surfaces;
    # the result is used only if exactly the selection moved by the requested distance.
    import numpy as np
    before=np.r_[p.positions(),p.image_plane()];after=np.r_[q.positions(),q.image_plane()]
    inside=np.zeros(len(before),bool);inside[selected]=True
    shift=after-before;relative=shift[inside].mean()-shift[~inside].mean() if (~inside).any() else 0.
    if np.ptp(shift[inside])>1e-9 or ((~inside).any() and np.ptp(shift[~inside])>1e-9) or abs(relative-float(delta[2]))>1e-9:return None
    # Enabled manufacturing constraints check sampled physical clearance, as validation
    # does for a pose move; an intersecting move is rejected with the same message.
    if q.constraints.get('enabled'):
        from .geometry import sampled_clearance
        for i in range(len(q.surfaces)-1):sampled_clearance(q,i)
    return q


class Editing:
    def begin_transform(self,operation,source=None,original=None,indices=None,start=None,drag=False):
        if self.gesture:self.cancel_gesture()
        before=(list(self.selection),self.index)
        source=source or self.p;ids=complete_selection(source,indices or self.selection)
        self.selection=ids;self.index=ids[0]
        if start is None:
            start=QPointF(self.mapFromGlobal(QCursor.pos()))
            # Invoked from a menu or the command search: start from the canvas centre.
            if not self.rect().contains(start.toPoint()):start=QPointF(self.rect().center())
        from .geometry import frames
        poses=frames(source);pivot=np.mean([poses[i][1] for i in ids],axis=0)
        pivot_screen=QPointF(*self.project_world([pivot])[0]) if self.view_3d else self.point(pivot[2],pivot[self.meridian_axis])
        self.gesture={'kind':'body' if drag else 'modal','operation':operation,'start':start,'selection':before,'pivot_screen':pivot_screen,'axis_space':'global',
                      'project':original or source.clone(),'source':source.clone(),'offset':QPointF(self.offset),
                      'candidate':source.clone(),'valid':True,'ids':ids,'axis':2 if operation=='move' and getattr(self,'z_lock',True) else None,'numeric':'','wheel':0.,
                      'x':MotionAccumulator(),'y':MotionAccumulator(),
                      'rotation':MotionAccumulator(),'log_scale':MotionAccumulator()}
        self.gesture_started.emit();self.set_project(source);self.selection=ids;self.index=ids[0];self.setFocus()
        if not drag:
            # A modal transform owns the pointer and keyboard until confirmed or cancelled.
            self.grabMouse();self.grabKeyboard();self.gesture['grabbed']=True
        self.update()

    def transform_motion(self,pos,modifiers):
        g=self.gesture;shift=bool(modifiers&Qt.ShiftModifier);snap=bool(modifiers&Qt.ControlModifier)
        if not shift:g['shift_latched']=False
        fine=shift and not g.get('shift_latched',False);g['snap_screen']=None
        x=g['x'].update(pos.x()-g['start'].x(),fine);y=g['y'].update(g['start'].y()-pos.y(),fine)
        op=g['operation'];axis=g['axis'];number=g['numeric'];wheel=g['wheel'];step=(.1 if fine else 1.)
        try:
            if op=='move':
                right,up=self.camera_axes() if self.view_3d else (np.array([0.,0.,1.]),np.eye(3)[self.meridian_axis])
                value=(right*x+up*y)/self.view_scale
                if axis is not None:
                    direction=np.eye(3)[axis]
                    if g.get('axis_space')=='local':
                        # Local axes follow the first selected surface's frame.
                        from .geometry import frames
                        direction=frames(g['source'])[g['ids'][0]][0]@np.eye(3)[axis]
                    if g.get('handle')=='move':
                        # Invert foreshortening so the grip tracks the pointer.
                        projection = float(right@direction)**2 + float(up@direction)**2
                        amount = float(value@direction)/projection if projection >= .15**2 else x/self.view_scale
                    else:
                        amount=float(value@direction) if abs(float(value@direction))>1e-10 else x/self.view_scale
                    value=direction*(amount+wheel*self.keymap.snap_mm)
                elif wheel:value[2]+=wheel*self.keymap.snap_mm
                if number:
                    direction=np.eye(3)[2 if axis is None else axis]
                    if axis is not None and g.get('axis_space')=='local':
                        from .geometry import frames
                        direction=frames(g['source'])[g['ids'][0]][0]@np.eye(3)[axis]
                    value=direction*float(number.replace(',','.'))
                if snap:
                    increment=self.keymap.snap_mm*step;value=np.round(value/increment)*increment
                    from .geometry import frames
                    poses=frames(g['source']);pivot=np.mean([poses[i][1] for i in g['ids']],axis=0)
                    references=[o for i,(r,o) in enumerate(poses) if i not in g['ids']]
                    for assembly in g['source'].assemblies:
                        members=[i for i,s in enumerate(g['source'].surfaces) if s.uid in assembly['surfaces']]
                        if set(members)&set(g['ids']):continue
                        references.append(np.array(assembly.get('pivot',[0,0,0]),float)+[0,0,g['source'].positions()[min(members)]]+assembly.get('decenter',[0,0,0]))
                    references.append(np.array([0.,0.,g['source'].image_plane()]))
                    # Snap to the nearest reference within reach, and mark it.
                    best=None
                    for reference in references:
                        adjustment=reference-(pivot+value)
                        if axis is not None:adjustment=np.eye(3)[axis]*adjustment[axis]
                        else:
                            if not self.view_3d:adjustment[1-self.meridian_axis]=0.
                        distance=np.linalg.norm(adjustment)*self.view_scale
                        if distance<8 and (best is None or distance<best[0]):best=(distance,adjustment,reference)
                    if best is not None:
                        value+=best[1];target=best[2]
                        g['snap_screen']=QPointF(*self.project_world([target])[0]) if self.view_3d else self.point(target[2],target[self.meridian_axis])
            elif op=='rotate':
                if number:angle=float(number.replace(',','.'))
                else:
                    # The angle swept around the pivot, as on a dial.
                    centre=g['pivot_screen'];a=g['start']-centre;b=pos-centre
                    angle=np.degrees(np.arctan2(a.x()*b.y()-a.y()*b.x(),a.x()*b.x()+a.y()*b.y())) if min(a.manhattanLength(),b.manhattanLength())>4 else 0.
                    # Only slow new motion when Shift is pressed. Unwrap the
                    # dial across ±180° instead of jumping to the opposite sign.
                    motion=g['rotation']
                    delta=(-angle-motion.last+180.)%360.-180.
                    angle=motion.update(motion.last+delta,fine)+wheel*self.keymap.snap_degrees
                if snap:angle=round(angle/(self.keymap.snap_degrees*step))*self.keymap.snap_degrees*step
                value=np.eye(3)[axis if axis is not None else (2 if self.view_3d else 1-self.meridian_axis)]*angle
            else:
                if number:value=float(number.replace(',','.'))
                else:
                    # The ratio of pointer distances from the pivot.
                    centre=g['pivot_screen'];a=g['start']-centre;b=pos-centre
                    ratio=(b.x()**2+b.y()**2)**.5/max((a.x()**2+a.y()**2)**.5,10.)
                    value=float(np.exp(g['log_scale'].update(np.log(max(ratio,1e-3)),fine)+wheel*.05))
                if snap:value=max(.001,round(value/(.1*step))*.1*step)
            q=axial_move(g['source'],g['ids'],value) if op=='move' else None
            spacing=q is not None
            if q is None:q=transform_selection(g['source'],g['ids'],op,value)
            if g.get('handle')=='move':
                # Surface 1 defines the origin. Follow it on a spacing edit
                # so the other elements stay fixed on screen.
                self.offset=QPointF(g['offset'])
                if spacing and 0 in g['ids']:
                    self.offset+=QPointF(float(right@value),-float(up@value))*self.view_scale
            if op=='rotate':g['angle']=angle
            if op=='scale':g['factor']=value
            g['candidate']=q;g['valid']=True;self.error='';self.set_project(q);self.draft.emit(q)
            g['hud']=self.transform_hud(op,value,axis,number,snap,step)
            # Surface 1 is the layout origin: a section starting there changes the sensor gap.
            if spacing and 0 in g['ids']:g['hud']+=f'  · sensor gap {q.sensor_distance-g["source"].sensor_distance:+.4g} mm, subject distance from surface 1 unchanged'
            confirm='Release to apply' if g['kind']=='body' else 'Enter or click to confirm'
            self.message.emit(g['hud']+'   '+confirm+', Escape or right-click to cancel')
        except (ValueError,OverflowError,ZeroDivisionError) as exc:g['valid']=False;self.error=str(exc);g['hud']=self.transform_hud(op,None,axis,number,snap,step)
        self.update()

    def transform_hud(self,op,value,axis,number,snap,step):
        """One plain line for the canvas: operation, axis, delta with units, typed value and snapping."""
        names={0:'X',1:'Y',2:'Z'}
        label={'move':'Move','rotate':'Rotate','scale':'Scale'}[op]
        g=self.gesture or {}
        space=' local' if g.get('axis_space')=='local' else ''
        constraint='' if op=='scale' else ('  '+names[axis]+space+(' (locked)' if op=='move' and axis==2 and not space and getattr(self,'z_lock',True) else '') if axis is not None else '  Free')
        if value is None:amount='invalid'
        elif op=='move':amount=f'{float(np.linalg.norm(value)) if axis is None else float(value[axis]):.4g} mm'
        elif op=='rotate':amount=f'{float(np.max(np.abs(value))) * (1 if float(np.sum(value))>=0 else -1):.4g}°'
        else:amount=f'×{float(value):.4g}'
        typed=f'  [{number}_]' if number else ''
        snapping='' if not snap else ('  snap '+(f'{self.keymap.snap_mm*step:g} mm' if op=='move' else f'{self.keymap.snap_degrees*step:g}°' if op=='rotate' else f'{.1*step:g}'))
        return label+constraint+'  '+amount+typed+snapping

    def finish_transform(self):
        g=self.gesture;self.gesture=None;self.error=''
        if g.get('grabbed'):self.releaseMouse();self.releaseKeyboard()
        # The candidate always holds the last valid pose.
        if g['candidate'].to_dict()!=g['project'].to_dict():self.committed.emit(g['candidate'])
        else:self.set_project(g['project']);self.cancelled.emit()
        self.update()

    def editor_key(self,event):
        g=self.gesture;key=event.key()
        if g and g['kind'] in ('modal','body'):
            if key in (Qt.Key_Return,Qt.Key_Enter):
                if g['numeric']:
                    try:float(g['numeric'].replace(',','.'))
                    except ValueError:
                        self.error='Invalid number: '+g['numeric'];self.message.emit(self.error+'. Backspace to edit, Escape to cancel.');self.update();return True
                self.finish_transform();return True
            if key==Qt.Key_Escape:self.cancel_gesture();return True
            # Ctrl+Z cancels the transform whether or not there is history to undo.
            if key==Qt.Key_Z and event.modifiers()&Qt.ControlModifier:self.cancel_gesture();return True
            if key in (Qt.Key_X,Qt.Key_Y,Qt.Key_Z):
                # Repeated presses cycle: global axis, local axis, free.
                axis={Qt.Key_X:0,Qt.Key_Y:1,Qt.Key_Z:2}[key]
                if g['axis']!=axis:g['axis']=axis;g['axis_space']='global'
                elif g.get('axis_space')=='global' and g['operation']=='move':g['axis_space']='local'
                else:g['axis']=None;g['axis_space']='global'
                if axis==2 and g['axis'] is None and getattr(self,'z_lock',True):self.message.emit('Z lock released for this transform')
            elif key==Qt.Key_Backspace:g['numeric']=g['numeric'][:-1]
            elif event.text()=='-' and not g['numeric'].endswith(('e','E')):
                # Minus toggles the sign of the typed value.
                g['numeric']=g['numeric'][1:] if g['numeric'].startswith('-') else '-'+g['numeric']
            elif event.text() and event.text() in '0123456789.,+eE':g['numeric']+=event.text()
            elif key in (Qt.Key_Shift,Qt.Key_Control):pass
            elif key in (Qt.Key_G,Qt.Key_R,Qt.Key_S) and not event.modifiers()&~Qt.KeypadModifier:
                # Switch the operation without leaving the transform.
                g.pop('handle',None)
                g['operation']={Qt.Key_G:'move',Qt.Key_R:'rotate',Qt.Key_S:'scale'}[key];g['numeric']=''
            else:return True
            self.transform_motion(QPointF(self.mapFromGlobal(QCursor.pos())),event.modifiers());return True
        if g is None and key in (Qt.Key_Left,Qt.Key_Right,Qt.Key_Up,Qt.Key_Down) and event.modifiers()&Qt.ControlModifier and self.p:
            # Ctrl+arrows pan the view without a mouse.
            step=QPointF(40 if key==Qt.Key_Left else -40 if key==Qt.Key_Right else 0,40 if key==Qt.Key_Up else -40 if key==Qt.Key_Down else 0)
            self.offset+=step;self.auto_fit=False;self.update();return True
        if g is None and key in (Qt.Key_Left,Qt.Key_Right) and self.p and not event.modifiers()&(Qt.ControlModifier|Qt.AltModifier):
            # Arrow keys step the selection through the surfaces; Shift extends it.
            index=max(0,min(len(self.p.surfaces)-1,self.index+(1 if key==Qt.Key_Right else -1)))
            self.choose(index,bool(event.modifiers()&Qt.ShiftModifier));return True
        action=self.keymap.action(event)
        if getattr(self,'sensor_selected',False) and action in ('move','rotate','scale','duplicate','delete'):
            self.message.emit('Select a lens surface first. Sensor settings are in Properties > Lens.')
            return True
        if getattr(self,'read_only',False) and action in ('move','rotate','scale','duplicate','delete','box','surface_mode'):return True
        if action in ('move','rotate','scale'):self.begin_transform(action);return True
        if action=='duplicate':self.command.emit('duplicate_place',None);return True
        if action=='delete':
            actions=getattr(self,'command_actions',None)
            if actions is None:self.command.emit('delete',None)
            elif actions['delete'].isEnabled():actions['delete'].trigger()
            return True
        if action=='surface_mode':
            if self.view_3d:
                self.message.emit('Choose YZ or XZ to edit individual surface profiles.')
                return True
            self.surface_edit=not self.surface_edit
            self.message.emit('Surface profiles' if self.surface_edit else 'Complete elements and assemblies')
            self.update()
            return True
        if action=='search':
            actions=getattr(self,'command_actions',None)
            if actions:actions.search()
            return True
        if action in ('select_all','deselect'):
            self.selection=list(range(len(self.p.surfaces))) if action=='select_all' else [self.index];self.selected.emit(self.index);self.update();return True
        if action in ('frame_selected','frame_all'):self.frame_selection() if action=='frame_selected' else self.fit_view();return True
        if action=='box':self.box_pending=True;self.message.emit('Drag a box to select; Escape cancels');return True
        return False

    def dragEnterEvent(self,event):
        if getattr(self,'read_only',False):return
        if event.mimeData().hasFormat('application/x-lensstudio-shape') or event.mimeData().hasFormat('application/x-lensstudio-prototype'):event.acceptProposedAction()

    def drop_slot_valid(self,slot):
        """A shape cannot be dropped between the faces of a glass element."""
        return slot<=0 or slot>=len(self.p.surfaces) or self.p.surfaces[slot-1].material=='Air'

    def dragMoveEvent(self,event):
        self.drop_ghost=event.position();z=self.drop_world(event.position())[2]
        self.insertion=int(np.searchsorted(self.section_positions,z))
        self.drop_valid=self.drop_slot_valid(self.insertion);self.update()
        if self.drop_valid:event.acceptProposedAction()
        else:event.ignore()

    def dragLeaveEvent(self,event):self.drop_ghost=None;self.update()

    def dropEvent(self,event):
        mime=event.mimeData();pos=event.position()
        try:value=json.loads(bytes(mime.data('application/x-lensstudio-shape' if mime.hasFormat('application/x-lensstudio-shape') else 'application/x-lensstudio-prototype')))
        except (ValueError,UnicodeDecodeError):self.drop_ghost=None;self.message.emit('The dropped item is not a Lens Studio shape.');self.update();return
        if not self.drop_slot_valid(self.insertion):self.drop_ghost=None;self.message.emit('Drop at an element boundary.');self.update();return
        world=self.drop_world(pos)
        # Drops land on the optical axis unless Alt is held for an off-axis position.
        if not event.modifiers()&Qt.AltModifier:world[0]=world[1]=0.
        value['slot']=self.insertion;value['pose']={'world':world.tolist(),'z':float(world[2]),'transverse':float(world[self.meridian_axis])}
        self.drop_ghost=None;self.command.emit('library_drop' if 'id' in value else 'palette_drop',value);event.acceptProposedAction();self.update()

    def drop_world(self,pos):
        if self.view_3d:
            from .geometry import frames
            right,up=self.camera_axes();normal=np.cross(right,up);anchor=frames(self.p)[self.index][1]
            return right*(pos.x()-self.offset.x())/self.view_scale+up*(self.offset.y()-pos.y())/self.view_scale+normal*np.dot(anchor,normal)
        world=np.zeros(3);world[2]=(pos.x()-self.offset.x())/self.view_scale;world[self.meridian_axis]=(self.offset.y()-pos.y())/self.view_scale;return world

    def frame_selection(self):
        if self.view_3d:self.frame_geometry(self.selection);return
        from .geometry import frames
        poses=frames(self.p);points=np.array([poses[i][1] for i in self.selection]);ap=max(self.p.surfaces[i].aperture for i in self.selection)
        center=points.mean(0);extent=max(np.ptp(points[:,2])+2*ap,2*ap,1.)
        self.orbit_pivot=center.copy()
        low,high=self.zoom_limits() if hasattr(self,'zoom_limits') else (.1,1e6)
        self.view_scale=max(low,min(high,min(self.width()-120,self.height()-100)/extent))
        x,y=(np.dot(center,self.camera_axes()[0]),np.dot(center,self.camera_axes()[1])) if self.view_3d else (center[2],center[self.meridian_axis])
        self.offset=QPointF(self.width()/2-x*self.view_scale,self.height()/2+y*self.view_scale);self.auto_fit=False;self.update()
