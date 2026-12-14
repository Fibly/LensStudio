"""Explicit rigid transforms: nominal motion, assembly pose, local surface pose."""
import numpy as np


def rotation(angles):
    x,y,z=np.deg2rad(angles);cx,sx=np.cos(x),np.sin(x);cy,sy=np.cos(y),np.sin(y);cz,sz=np.cos(z),np.sin(z)
    return np.array([[cz,-sz,0],[sz,cz,0],[0,0,1]])@np.array([[cy,0,sy],[0,1,0],[-sy,0,cy]])@np.array([[1,0,0],[0,cx,-sx],[0,sx,cx]])


def frames(p,positions=None,zoom=None):
    positions=p.positions(zoom) if positions is None else positions;result=[];motion_offsets=np.zeros((len(p.surfaces),3))
    if p.motion.get('enabled'):
        from .motion import law_value,members
        for law in p.motion.get('laws',[]):
            if law.get('type','axial')!='axial':continue
            selected=members(p,law);axis=np.asarray(law.get('axis',[0.,0.,1.]),float);axis/=np.linalg.norm(axis)
            for i,s in enumerate(p.surfaces):
                if s.uid in selected:motion_offsets[i]+=axis*law_value(p,law,zoom)
        anchor=p.motion.get('anchor_uid')
        if anchor:motion_offsets-=motion_offsets[next(i for i,s in enumerate(p.surfaces) if s.uid==anchor)].copy()
    nominal_positions=np.asarray(positions)-motion_offsets[:,2]
    for i,s in enumerate(p.surfaces):
        r=np.eye(3);o=np.array([0.,0.,nominal_positions[i]])
        for group in p.assemblies:
            if s.uid not in group['surfaces']:continue
            indices=[j for j,v in enumerate(p.surfaces) if v.uid in group['surfaces']]
            pivot=np.array(group.get('pivot',[0,0,0]),float)+[0,0,nominal_positions[min(indices)]]
            r=rotation(group.get('tilt',[0,0,0]));o=pivot+r@(o-pivot)+group.get('decenter',[0,0,0])
        o=o+r@np.asarray(s.decenter)+motion_offsets[i];r=r@rotation(s.tilt);result.append((r,o))
    if p.motion.get('enabled'):
        from .motion import law_value
        for law in p.motion.get('laws',[]):
            if law.get('type','axial')!='rotation':continue
            selected=[i for i,s in enumerate(p.surfaces) if s.uid in law['affected_uids']]
            pivot=np.asarray(law.get('pivot',[0.,0.,float(np.mean([positions[i] for i in selected]))]),float)
            axis=np.asarray(law.get('axis',[0.,0.,1.]),float);axis/=np.linalg.norm(axis)
            theta=np.deg2rad(law_value(p,law,zoom));cross=np.array([[0,-axis[2],axis[1]],[axis[2],0,-axis[0]],[-axis[1],axis[0],0]])
            rr=np.eye(3)+np.sin(theta)*cross+(1-np.cos(theta))*(cross@cross)
            for i in selected:
                r,o=result[i];result[i]=(rr@r,pivot+rr@(o-pivot))
    return result


def transformed(p):
    return bool(p.assemblies) or any(any(s.decenter) or any(s.tilt) for s in p.surfaces) or p.motion.get('enabled',False) and any(law.get('type')=='rotation' for law in p.motion.get('laws',[]))

def sampled_clearance(p,index,limit=0.):
    """Check actual overlapping projected apertures using the native intersections."""
    from .optics import _pack,_core
    from .exchange import surface_sag
    packed=_pack(p,p.analysis.get('reference_wavelength',.5875618),p.positions())
    a,b=p.surfaces[index:index+2];r,o=frames(p)[index]
    rr,aa=np.meshgrid(np.linspace(0,a.aperture,17),np.linspace(0,2*np.pi,65));x=(rr*np.cos(aa)).ravel();y=(rr*np.sin(aa)).ravel()
    points=np.column_stack([x,y,surface_sag(a,x,y)])@r.T+o
    origins=points.copy();origins[:,2]=min(packed[index,24],packed[index+1,24])-4*max(a.aperture,b.aperture)-10
    directions=np.tile([0.,0.,1.],(len(points),1));rays=_core.trace_detailed(packed[index+1:index+2],origins,directions,float('nan'),False,False)
    rb,ob=frames(p)[index+1];local=(rays[:,:3]-ob)@rb;overlap=np.sum(local[:,:2]**2,axis=1)<=b.aperture**2
    if np.any((rays[:,9]!=0)&overlap):raise ValueError('Transformed surface intersection failed in clearance check')
    if np.any(overlap) and np.min(rays[overlap,2]-points[overlap,2])<limit-1e-8:raise ValueError('Transformed surfaces violate thickness/clearance constraint')
