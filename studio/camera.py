"""World-space, orthographic upright turntable; all pointer distances are Qt DIPs."""
from dataclasses import dataclass,field
import copy
import numpy as np


@dataclass
class OrthographicCamera:
    target:np.ndarray=field(default_factory=lambda:np.zeros(3))
    scale:float=1.
    pitch:float=15.
    yaw:float=-15.

    @staticmethod
    def axes_at(angles):
        pitch,yaw=np.deg2rad(angles)
        right=np.array([np.sin(yaw),0.,np.cos(yaw)])
        side=np.array([-np.cos(yaw),0.,np.sin(yaw)])
        up=np.array([0.,np.cos(pitch),0.])+side*np.sin(pitch)
        return right,up,np.cross(right,up)

    def axes(self):return self.axes_at([self.pitch,self.yaw])
    def state(self):return {'version':1,'target':self.target.tolist(),'scale':float(self.scale),'pitch':float(self.pitch),'yaw':float(self.yaw)}
    @classmethod
    def from_state(cls,state):
        if state.get('version')!=1:raise ValueError('Unsupported camera preference')
        target=np.asarray(state['target'],float)
        values=np.array([state['scale'],state['pitch'],state['yaw']],float)
        if target.shape!=(3,) or not np.isfinite(target).all() or not np.isfinite(values).all() or not 1e-6<=values[0]<=1e6 or abs(values[1])>90:raise ValueError('Invalid camera preference')
        return cls(target.copy(),*values)
    def offset(self,size):
        right,up,_=self.axes()
        return np.asarray(size,float)/2+[-self.target@right*self.scale,self.target@up*self.scale]
    def project(self,points,size):
        right,up,_=self.axes();relative=np.asarray(points,float)-self.target
        return np.column_stack([relative@right,-relative@up])*self.scale+np.asarray(size)/2
    def unproject(self,point,size):
        right,up,_=self.axes();delta=(np.asarray(point)-np.asarray(size)/2)/self.scale
        return self.target+right*delta[0]-up*delta[1]
    def pan(self,delta):
        right,up,_=self.axes();self.target+=(-right*delta[0]+up*delta[1])/self.scale
    def orbit(self,delta):
        # Exact Top is a preset. At the pole, yaw would only roll the diagram;
        # hold it until the first inward pitch motion, without snapping the preset.
        if abs(self.pitch)<89.999:self.yaw=(self.yaw+delta[0]*.4+180)%360-180
        change=delta[1]*.4
        limit=90. if abs(self.pitch)>89.5 and self.pitch*change<=0 else 89.5
        if abs(self.pitch)>89.5 and self.pitch*change>0:return
        self.pitch=float(np.clip(self.pitch+change,-limit,limit))
    def zoom(self,factor,point,size):
        anchor=self.unproject(point,size);self.scale=float(np.clip(self.scale*factor,1e-6,1e6))
        self.target+=anchor-self.unproject(point,size)
    def preset(self,name):
        self.pitch,self.yaw={'Side':(0.,0.),'Front':(0.,90.),'Top':(90.,90.),'Isometric':(25.,-30.)}[name]
    def fit(self,points,size,margin=(80,60)):
        points=np.asarray(points,float);points=points[np.isfinite(points).all(1)]
        if not len(points):return
        self.target=(points.min(0)+points.max(0))/2
        right,up,_=self.axes();relative=points-self.target
        span=np.maximum(2*np.max(np.abs(np.column_stack([relative@right,relative@up])),axis=0),1.)
        self.scale=float(np.clip(np.min(np.maximum(np.asarray(size)-margin,1)/span),1e-6,1e6))


class CameraGesture:
    def __init__(self,camera,point,pan=False):
        self.original=copy.deepcopy(camera.state());self.last=np.asarray(point,float);self.pan_mode=pan
    def move(self,camera,point,pan=False):
        point=np.asarray(point,float);delta=point-self.last;self.last=point;self.pan_mode=pan
        camera.pan(delta) if pan else camera.orbit(delta)
    def cancel(self):return OrthographicCamera.from_state(self.original)
