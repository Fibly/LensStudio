"""World-space editor transforms; prescription ordering is a separate operation."""
import numpy as np
from .geometry import frames, rotation


def complete_selection(p, indices):
    selected=set(indices)
    if not selected or min(selected)<0 or max(selected)>=len(p.surfaces):raise ValueError('Select an element first')
    previous=None
    while previous!=selected:
        previous=set(selected)
        from .physical_models import media
        _,after=media(p)
        for i,s in enumerate(p.surfaces[:-1]):
            if after[i]!='Air' and (i in selected or i+1 in selected):selected.update((i,i+1))
        for group in p.assemblies:
            members={i for i,s in enumerate(p.surfaces) if s.uid in group['surfaces']}
            if members&selected:selected.update(members)
    return sorted(selected)


def transform_selection(p, indices, operation, value, pivot=None):
    ids=complete_selection(p,indices);q=p.clone();poses=frames(p)
    pivot=np.asarray(pivot if pivot is not None else np.mean([poses[i][1] for i in ids],axis=0),float)
    if operation=='move':
        delta=np.asarray(value,float);matrix=np.eye(3);factor=1.
        if delta.shape!=(3,):raise ValueError('Movement needs X, Y and Z')
    elif operation=='rotate':
        matrix=rotation(value);delta=np.zeros(3);factor=1.
    elif operation=='scale':
        factor=float(value);matrix=np.eye(3);delta=np.zeros(3)
        if not np.isfinite(factor) or factor<=0:raise ValueError('Scale must be positive')
        for i in ids:
            s=q.surfaces[i];s.radius*=factor;s.aperture*=factor
            s.coefficients=[a*factor**(-3-2*j) for j,a in enumerate(s.coefficients)]
            if i+1 in ids:s.thickness*=factor
        for group in q.focusing.get('groups',[]):
            if set(group['surfaces'])<=set(ids):
                group['travel']=[v*factor for v in group['travel']]
                for sample in q.focusing.get('samples',[]):sample['offsets'][group['name']]=sample['offsets'].get(group['name'],0.)*factor
        selected_groups={q.surfaces[i].group for i in ids if q.surfaces[i].group}
        for name in selected_groups:
            if all(i in ids for i,s in enumerate(q.surfaces) if s.group==name):
                for config in q.configurations:
                    if name in config['groups']:config['groups'][name]*=factor
        for law in q.motion.get('laws',[]):
            affected=set(law.get('affected_uids',[]))
            if affected and affected<={q.surfaces[i].uid for i in ids}:
                if law.get('type','axial')=='axial':
                    law['min']*=factor;law['max']*=factor
                    if law.get('samples'):law['samples']=[[a,b*factor] for a,b in law['samples']]
                if 'pivot' in law:law['pivot']=(pivot+(np.asarray(law['pivot'])-pivot)*factor).tolist()
        q.sensor_offset=p.image_plane()-sum(s.thickness for s in q.surfaces[:-1])-q.sensor_distance
    else:raise ValueError('Unknown transform')
    if not np.isfinite(np.r_[pivot,delta,matrix.ravel()]).all():raise ValueError('Transform must be finite')
    selected_uids={p.surfaces[i].uid for i in ids}
    from .motion import members as law_members
    for old,law in zip(p.motion.get('laws',[]),q.motion.get('laws',[])):
        members=law_members(p,old)
        if not members&selected_uids:continue
        if not members<=selected_uids:raise ValueError('Transform all members of a motion mechanism together')
        law['axis']=(matrix@np.asarray(old.get('axis',[0.,0.,1.]))).tolist()
        if law.get('type','axial')!='rotation':continue
        positions=p.positions();indices=[i for i,s in enumerate(p.surfaces) if s.uid in members]
        center=np.asarray(old.get('pivot',[0.,0.,float(np.mean([positions[i] for i in indices]))]),float)
        law['pivot']=(pivot+matrix@((center-pivot)*factor)+delta).tolist()
    # Resolve the parent assembly in the new prescription, then recover local poses.
    for s in q.surfaces:s.decenter=[0.,0.,0.];s.tilt=[0.,0.,0.]
    parents=frames(q)
    for i,((old_rotation,old_origin),(parent_rotation,parent_origin)) in enumerate(zip(poses,parents)):
        target_origin=pivot+matrix@((old_origin-pivot)*factor)+delta if i in ids else old_origin
        target_rotation=matrix@old_rotation if i in ids else old_rotation
        q.surfaces[i].decenter=(parent_rotation.T@(target_origin-parent_origin)).tolist()
        from scipy.spatial.transform import Rotation
        q.surfaces[i].tilt=Rotation.from_matrix(parent_rotation.T@target_rotation).as_euler('xyz',degrees=True).tolist()
    q.validate();return q
