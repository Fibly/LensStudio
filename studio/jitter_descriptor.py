"""Version 2 physical descriptors: ordered interfaces, full poses and conditions."""
import numpy as np
from .geometry import frames

VERSION=2
MAX_SURFACES=32
SURFACE_FEATURES=41
HEADS=('rms_spot','focal_length','focal_length_y','transmission','clipping','distortion',
       'centroid_x','centroid_y','directional_focus_x','directional_focus_y','rms_focus','spot_circle','coma_proxy','feasibility')
SCALES=np.array([.01,50.,50.,1.,1.,1.,5.,5.,10.,10.,10.,.02,1.,1.])


def at_condition(project,condition):
    p=project.clone();p.zoom=condition['zoom']
    if np.isfinite(condition['distance']):p.preview['distance']=condition['distance']
    for name,value in condition.get('controls',{}).items():p.motion['controls'][name]['value']=value
    return p


def descriptor(project,condition):
    p=at_condition(project,condition)
    if not 1<=len(p.surfaces)<=MAX_SURFACES:raise ValueError('Descriptor supports up to 32 surfaces')
    scale=max(s.aperture for s in p.surfaces);positions=p.positions(distance=condition['distance'])
    poses=frames(p,positions);values=[];before=np.ones(3);waves=[.4861327,.5875618,.6562725]
    kinds={'sphere':0,'plane':1,'asphere':2,'cylinder':3,'stop':4}
    for s,(rotation,origin) in zip(p.surfaces,poses):
        after=before if s.kind=='stop' else np.array([p.materials[s.material].index(w) for w in waves])
        coefficients=np.array(s.coefficients)*scale**np.arange(3,27,2)
        values.extend([scale/s.radius if s.radius else 0.,s.thickness/scale,s.aperture/scale,s.conic,
                       *coefficients,*np.sin(np.deg2rad([s.angle])),*np.cos(np.deg2rad([s.angle])),
                       *rotation.ravel(),*(origin/scale),*(before-1),*(after-1),
                       *[float(kinds[s.kind]==i) for i in range(5)]])
        before=after
    # Exactly 41 values per physical interface. Padding preserves order/count.
    assert len(values)==SURFACE_FEATURES*len(p.surfaces)
    values.extend([0.]*(SURFACE_FEATURES*(MAX_SURFACES-len(p.surfaces))))
    stop=next((i for i,s in enumerate(p.surfaces) if s.uid==p.stop_uid or s.kind=='stop'),0)
    values.extend([len(p.surfaces)/MAX_SURFACES,p.image_plane()/scale,p.sensor_width/scale,p.sensor_height/scale,
                   scale/condition['distance'] if np.isfinite(condition['distance']) else 0.,
                   *np.tan(np.deg2rad(condition['field'])),condition['wavelength'],np.log(scale),condition['zoom'],stop/MAX_SURFACES])
    vector=np.asarray(values,np.float32)
    if not np.isfinite(vector).all():raise ValueError('Nonfinite normalized optical descriptor')
    return vector


def transformed(values):return np.arcsinh(np.asarray(values)/SCALES)
def descriptor_many(project,conditions):
    bases={};result=[]
    for c in conditions:
        key=(c['zoom'],c['distance'],tuple(sorted(c.get('controls',{}).items())))
        if key not in bases:bases[key]=descriptor(project,{**c,'field':[0.,0.]})
        vector=bases[key].copy();vector[-6:-4]=np.tan(np.deg2rad(c['field']));vector[-4]=c['wavelength'];result.append(vector)
    return np.asarray(result,np.float32)
def physical(values):
    result=np.sinh(np.clip(values,-18,18))*SCALES
    result[...,0]=np.maximum(result[...,0],0.)
    result[...,[3,4,-1]]=np.clip(result[...,[3,4,-1]],0,1)
    result[...,5]=np.maximum(result[...,5],0.)
    result[...,[11,12]]=np.maximum(result[...,[11,12]],0.)
    return result


def family_name(p):
    if any(s.kind=='cylinder' for s in p.surfaces):return 'anamorphic'
    if any(s.kind=='asphere' for s in p.surfaces):return 'aspheric'
    return 'ordinary'
