"""Stable-identity linear and rotary mechanisms, independent of object distance."""
import math
import numpy as np


def law_value(p,law,zoom=None):
    if not law.get('enabled',True):return 0.
    control=law['control']
    if control=='zoom':factor=p.zoom if zoom is None else zoom
    elif control=='focus':factor=p.motion.get('focus_factor',0.)
    else:factor=p.motion.get('controls',{})[control]['value']
    if law.get('samples'):
        data=law['samples'];return float(np.interp(factor,[s[0] for s in data],[s[1] for s in data]))
    return law['min']+(law['max']-law['min'])*factor


def members(p,law):
    affected=set(law.get('affected_uids',[]))
    if not affected and law.get('type','axial')=='axial':
        index=next(i for i,s in enumerate(p.surfaces) if s.uid==law['after_uid']);affected={s.uid for s in p.surfaces[index+1:]}
    return affected


def validate_motion(p):
    ids={s.uid for s in p.surfaces};controls=p.motion.get('controls',{})
    if not 0<=p.motion.get('focus_factor',0.)<=1:raise ValueError('Focus factor must be in [0, 1]')
    for name,control in controls.items():
        if name in ('focus','zoom') or not name:raise ValueError('Invalid independent motion control')
        if not 0<=control.get('value',0)<=1:raise ValueError('Motion control factor must be in [0, 1]')
    for law in p.motion.get('laws',[]):
        if law.get('control') not in {'focus','zoom',*controls}:raise ValueError('Unknown motion control')
        kind=law.get('type','axial')
        if kind not in ('axial','rotation'):raise ValueError('Unsupported motion law')
        if not all(math.isfinite(law.get(k,float('nan'))) for k in ('min','max')):raise ValueError('Invalid motion endpoints')
        affected=set(law.get('affected_uids',[]))
        if not affected<=ids:raise ValueError('Motion law references missing surfaces')
        if kind=='axial' and law.get('after_uid') not in ids:raise ValueError('Motion law references missing anchor')
        if kind=='axial' and not affected:
            anchor=next(i for i,s in enumerate(p.surfaces) if s.uid==law['after_uid'])
            affected={s.uid for s in p.surfaces[anchor+1:]}
        axis=np.asarray(law.get('axis',[0,0,1]),float)
        if axis.shape!=(3,) or not np.isfinite(axis).all() or np.linalg.norm(axis)<1e-12:raise ValueError('Motion requires a finite nonzero axis')
        for assembly in p.assemblies:
            overlap=affected&set(assembly['surfaces'])
            if overlap and overlap!=set(assembly['surfaces']):raise ValueError('Motion cannot split a rigid assembly')
        before='Air'
        for i,s in enumerate(p.surfaces[:-1]):
            if s.kind!='stop':before=s.material
            if before!='Air' and (s.uid in affected)!=(p.surfaces[i+1].uid in affected):raise ValueError('Motion cannot split a glass element')
        if kind=='rotation':
            axis=np.asarray(law.get('axis',[0,0,1]),float)
            if not affected or axis.shape!=(3,) or not np.isfinite(axis).all() or np.linalg.norm(axis)<1e-12:raise ValueError('Rotation requires members and a finite axis')
            if 'pivot' in law and (len(law['pivot'])!=3 or not all(math.isfinite(v) for v in law['pivot'])):raise ValueError('Invalid rotation pivot')
            for assembly in p.assemblies:
                overlap=affected&set(assembly['surfaces'])
                if overlap and overlap!=set(assembly['surfaces']):raise ValueError('Rotary motion cannot split a rigid assembly')
            for i,s in enumerate(p.surfaces[:-1]):
                if s.material!='Air' and (s.uid in affected)!=(p.surfaces[i+1].uid in affected):raise ValueError('Rotary motion cannot split a glass element')
        data=law.get('samples',[])
        if data:
            if len(data)<2 or any(len(s)!=2 or not all(math.isfinite(v) for v in s) for s in data):raise ValueError('Invalid tabulated motion law')
            if data[0][0]!=0 or data[-1][0]!=1 or any(b[0]<=a[0] for a,b in zip(data,data[1:])):raise ValueError('Motion table must cover increasing factors from 0 to 1')


def couple_rotators(p,first,second,control='anastigmatizer',maximum=45.):
    from .transforms import complete_selection
    q=p.clone();a=complete_selection(q,first);b=complete_selection(q,second)
    if set(a)&set(b):raise ValueError('Counterrotators must be separate complete elements')
    q.motion.setdefault('controls',{}).setdefault(control,{'value':0.,'label':control,'unit':'factor'})
    for members,sign in ((a,1),(b,-1)):
        q.motion.setdefault('laws',[]).append({'type':'rotation','control':control,'min':0.,'max':sign*maximum,'axis':[0.,0.,1.],'affected_uids':[q.surfaces[i].uid for i in members]})
    q.motion['enabled']=True;q.validate();return q
