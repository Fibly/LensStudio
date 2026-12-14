"""Physical scene navigation, distinct from image inspection and optical editing."""
from .theme import COLORS
import numpy as np
from PySide6.QtCore import Qt,QEvent,QObject,QPointF
from PySide6.QtGui import QColor,QPen,QPainter
from PySide6.QtWidgets import QWidget,QFormLayout,QHBoxLayout,QComboBox,QPushButton,QTabWidget
from .controls import numeric
from ..geometry import rotation
from ..bokeh import scene_settings


class SceneControls(QObject):
    def __init__(self,window):
        super().__init__(window);self.window=window;self.gesture=None;self.mode='Image inspection';self.target='Camera'
        window.preview_image.installEventFilter(self)
        window.preview_image.scene_overlay=self.paint
        self.bar=QWidget();row=QHBoxLayout(self.bar);row.setContentsMargins(8,0,8,0)
        self.navigation=QComboBox();self.navigation.addItems(['Image inspection','Scene navigation']);self.navigation.currentTextChanged.connect(lambda value:setattr(self,'mode',value));self.mode=self.navigation.currentText()
        self.targets=QComboBox();self.targets.addItems(['Camera','Light grid']);self.targets.currentTextChanged.connect(lambda value:setattr(self,'target',value))
        row.addWidget(self.navigation);row.addWidget(self.targets)
        self.gizmo_mode=QComboBox();self.gizmo_mode.addItems(['Translate','Rotate']);row.addWidget(self.gizmo_mode)
        for title,target in [('Reset camera','camera'),('Reset grid','grid')]:
            button=QPushButton(title);button.clicked.connect(lambda checked=False,t=target:self.reset(t));row.addWidget(button)
        # Controls keep their natural width at the left, like other area toolbars.
        row.addStretch(1)
        self.navigation.setAccessibleName('Pointer mode');self.targets.setAccessibleName('Object to move');self.gizmo_mode.setAccessibleName('Gizmo mode')
        window.preview_content.insertWidget(0,self.bar)
        self.widget=QTabWidget();self.numbers={}
        for target in ('camera','grid'):
            page=QWidget();form=QFormLayout(page)
            for kind,suffix in [('translation_mm',' mm'),('rotation_deg','°')]:
                key=target+'_'+kind
                for axis in range(3):
                    number=numeric(-1e7,1e7,suffix);number.valueChanged.connect(lambda value,k=key,a=axis:self.edit(k,a,value))
                    self.numbers[key,axis]=number;form.addRow(('Position ' if kind=='translation_mm' else 'Rotation ')+'XYZ'[axis],number)
            self.widget.addTab(page,target.title())
        self.widget.setToolTip('Scene poses move the camera or lights without changing lens focus. Middle-drag orbits; Shift+middle-drag pans; wheel dollies. Select Light grid to translate or rotate the complete grid.')

    def sync(self):
        w=self.window;active=w.p.preview['scene']=='Bokeh lights' and w.mesh_scene is None
        self.bar.setVisible(active);self.widget.setVisible(active)
        s=scene_settings(w.p)
        for (key,axis),number in self.numbers.items():
            blocked=number.blockSignals(True)
            number.setValue(float(s[key][axis]));number.blockSignals(blocked)

    def edit(self,key,axis,value):
        w=self.window
        if w.loading:return
        q=w.p.clone();data=q.preview.setdefault('bokeh_scene',{});data.setdefault(key,[0.,0.,0.])[axis]=value
        w.guard(lambda:w.commit(q,('bokeh_pose',key,axis)))

    def reset(self,target):
        w=self.window;q=w.p.clone();data=q.preview.setdefault('bokeh_scene',{})
        for suffix in ('translation_mm','rotation_deg'):data[target+'_'+suffix]=[0.,0.,0.]
        w.commit(q)

    def handles(self,view):
        """Axis handles drawn as the world axes seen from the scene camera."""
        from .theme import scaled
        center=QPointF(scaled(76),view.height()-scaled(82));length=scaled(45)
        try:camera=rotation(scene_settings(self.window.p)['camera_rotation_deg'])
        except (KeyError,ValueError,TypeError):camera=np.eye(3)
        points=[]
        for axis in range(3):
            local=camera.T@np.eye(3)[axis];screen=np.array([local[0],-local[1]])
            if np.linalg.norm(screen)<.2:screen=np.array([-.62,.55])*(1 if local[2]>=0 else -1)  # axis toward the viewer
            screen=screen/max(np.linalg.norm(screen),1e-9)
            points.append(center+QPointF(*(screen*length)))
        return center,points

    def paint(self,view,painter):
        if self.window.p.preview['scene']!='Bokeh lights' or self.mode!='Scene navigation':return
        center,points=self.handles(view);painter.save();painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QColor(COLORS['canvas_text']));painter.drawText(center+QPointF(-40,53),self.target+' '+self.gizmo_mode.currentText().lower())
        for axis,(point,color) in enumerate(zip(points,[COLORS['gizmo_x'],COLORS['gizmo_y'],COLORS['gizmo_z']])):
            painter.setPen(QPen(QColor(color),2));painter.setBrush(Qt.NoBrush);painter.drawLine(center,point)
            if self.gizmo_mode.currentIndex():painter.drawEllipse(point,10,10)
            else:painter.drawEllipse(point,5,5)
            painter.drawText(point+QPointF(8,-5),'XYZ'[axis])
        painter.restore()

    def eventFilter(self,view,event):
        w=self.window
        if w.p.preview['scene']!='Bokeh lights' or self.mode!='Scene navigation' or w.mesh_scene is not None:return False
        kind=event.type()
        if kind==QEvent.MouseButtonPress and self.gesture:
            # Another button cancels the active gesture instead of replacing it.
            self.gesture=None;self.pending=None
            if w.interacting:w.cancel_interaction()
            return True
        if kind==QEvent.MouseButtonPress and event.button() in (Qt.MiddleButton,Qt.LeftButton):
            if event.button()==Qt.LeftButton and not view.show_overlays:return False
            center,handles=self.handles(view);axis=next((i for i,point in enumerate(handles) if (point-event.position()).manhattanLength()<20),None) if event.button()==Qt.LeftButton else None
            if event.button()==Qt.LeftButton and axis is None:return False
            direction=None
            if axis is not None:
                along=handles[axis]-center;norm=max((along.x()**2+along.y()**2)**.5,1e-9);direction=(along.x()/norm,along.y()/norm)
            view.setFocus(Qt.MouseFocusReason)
            # The interaction begins after the pointer moves, so a click changes nothing.
            self.pending=(event.position(),event.button(),w.p.clone(),bool(event.modifiers()&Qt.ShiftModifier),axis,direction);return True
        if kind==QEvent.MouseMove and getattr(self,'pending',None) and not self.gesture:
            start,button,p,pan,axis,direction=self.pending
            if not event.buttons()&button:self.pending=None;return True
            if (event.position()-start).manhattanLength()<=4:return True
            from ..keymap import MotionAccumulator
            self.pending=None;w.begin_interaction();self.gesture=(start,p,pan,axis,MotionAccumulator(),MotionAccumulator(),button,direction)
        if kind==QEvent.MouseMove and self.gesture:
            start,p,pan,axis,x_motion,y_motion,button,direction=self.gesture
            if not event.buttons()&button:self.gesture=None;w.finish_zoom();return True
            raw=event.position()-start
            fine=bool(event.modifiers()&Qt.ShiftModifier) and not (pan and axis is None);delta=QPointF(x_motion.update(raw.x(),fine),y_motion.update(raw.y(),fine))
            s=scene_settings(p);q=p.clone();data=q.preview.setdefault('bokeh_scene',{})
            target='camera' if self.target=='Camera' else 'grid';translation=s[target+'_translation_mm'].copy();angles=s[target+'_rotation_deg'].copy()
            if axis is not None:
                # Dragging along the drawn arrow increases the value.
                amount=delta.x()*direction[0]+delta.y()*direction[1]
                if self.gizmo_mode.currentIndex():angles[axis]+=amount*.25
                else:translation[axis]+=amount*p.preview['distance']/max(view.width(),view.height())*.5
            elif pan:
                camera=rotation(s['camera_rotation_deg']);amount=p.preview['distance']/max(view.width(),view.height())*.5
                translation+=camera@np.array([-delta.x()*amount,delta.y()*amount,0.])
            elif target=='camera':
                from scipy.spatial.transform import Rotation
                turn=rotation([delta.y()*.25,delta.x()*.25,0.]);center=np.array([0.,0.,-p.preview['distance']])+s['grid_translation_mm']
                translation=center+turn@(translation-center)
                angles=Rotation.from_matrix(turn@rotation(angles)).as_euler('xyz',degrees=True)
            else:angles+=np.array([delta.y()*.25,delta.x()*.25,0.])
            data[target+'_translation_mm']=translation.tolist();data[target+'_rotation_deg']=angles.tolist()
            w.update_draft(q);return True
        if kind==QEvent.MouseButtonRelease and getattr(self,'pending',None):
            self.pending=None;return True
        if kind==QEvent.MouseButtonRelease and self.gesture:
            if event.button()!=self.gesture[6]:return True
            self.gesture=None;w.finish_zoom();return True
        if kind==QEvent.KeyPress and event.key()==Qt.Key_Escape and self.gesture:
            self.gesture=None;w.cancel_interaction();return True
        if kind in (QEvent.FocusOut,QEvent.WindowDeactivate,QEvent.Hide) and self.gesture:
            self.gesture=None;w.cancel_interaction();return False
        if kind==QEvent.Wheel:
            p=w.p.clone();s=scene_settings(p);target='camera' if self.target=='Camera' else 'grid'
            factor=.1 if event.modifiers()&Qt.ShiftModifier else 1.
            amount=p.preview['distance']*.04*event.angleDelta().y()/120*factor
            axis=rotation(s['camera_rotation_deg'])@np.array([0.,0.,-1.])
            p.preview.setdefault('bokeh_scene',{})[target+'_translation_mm']=(s[target+'_translation_mm']+axis*amount).tolist()
            # Consecutive wheel ticks form one Undo step.
            w.guard(lambda:w.commit(p,('bokeh_wheel',target)));return True
        return False
