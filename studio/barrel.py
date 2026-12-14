"""Absorbing cylindrical barrel/baffle sections; no housing scattering model."""
import math
import numpy as np


def sections(p,enabled_only=False):
    if enabled_only and not p.barrel.get('enabled'):return []
    data=p.barrel.get('sections',[])
    if data:return data
    from .geometry import frames
    origins=[o for r,o in frames(p)];radius=max(s.aperture+np.linalg.norm(o[:2]) for s,o in zip(p.surfaces,origins))+1.
    return [{'z_min':float(min(o[2] for o in origins)-3),'z_max':float(max(o[2] for o in origins)+3),'inner_radius':radius,'outer_radius':radius+2.}]


def validate_barrel(p):
    for s in p.barrel.get('sections',[]):
        if not all(math.isfinite(s.get(k,float('nan'))) for k in ('z_min','z_max','inner_radius','outer_radius')):raise ValueError('Barrel dimensions must be finite')
        if s['z_max']<s['z_min'] or not 0<s['inner_radius']<s['outer_radius']:raise ValueError('Barrel needs ordered bounds and positive wall thickness')


def packed_barrel(p):
    return np.ascontiguousarray([[s[k] for k in ('z_min','z_max','inner_radius','outer_radius')] for s in sections(p,True)],dtype=float).reshape(-1,4)


def blocked_segments(p,segments):
    """A straight segment inside a cylindrical bore reaches maximum radius at its ends.

    Test the clipped interval against the bore and outer wall. A ray entering the
    finite annular solid is absorbed; a ray wholly outside it is not a numerical failure.
    """
    data=sections(p,True);result=np.zeros(len(segments),bool)
    for i,path in enumerate(segments):
        path=np.asarray(path,float)
        for a,b in zip(path,path[1:]):
            delta=b-a
            for s in data:
                if abs(delta[2])<1e-14:
                    if not s['z_min']<=a[2]<=s['z_max']:continue
                    lo,hi=0.,1.
                else:
                    t=sorted(((s['z_min']-a[2])/delta[2],(s['z_max']-a[2])/delta[2]));lo,hi=max(0.,t[0]),min(1.,t[1])
                    if lo>hi:continue
                # Convex quadratic radial distance: include its interval minimum.
                aa=float(delta[:2]@delta[:2]);minimum=np.clip(-float(a[:2]@delta[:2])/aa,lo,hi) if aa>0 else lo
                rmin=np.linalg.norm((a+minimum*delta)[:2]);rmax=max(np.linalg.norm((a+lo*delta)[:2]),np.linalg.norm((a+hi*delta)[:2]))
                if rmax>=s['inner_radius'] and rmin<=s['outer_radius']:result[i]=True;break
            if result[i]:break
    return result
