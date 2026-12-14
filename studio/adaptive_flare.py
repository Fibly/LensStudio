"""Batched subdivision of clipped pupils and nonlinear ghost mappings."""
import numpy as np
from . import _core


def refine(p,states,paths,wavelength,trace,levels,width,height,cancel=None):
    """Subdivide every path's triangles in shared array operations. Each
    path's indices occupy their own consecutive range in the joined arrays,
    so one sorted unique over all edges orders each path's edges exactly as a
    unique over that path alone; every value and ordering is the per-path one."""
    traced=0;split_count=0;remaining=0;statuses=[]
    scale=np.array([width/p.sensor_width,height/p.sensor_height])
    rows=np.zeros((len(paths),9),np.int32)
    for index,path in enumerate(paths):rows[index,0]=len(path);rows[index,1:len(path)+1]=path
    for level in range(levels):
        counts=np.array([len(state[1]) for state in states]);ray_offsets=np.concatenate([[0],np.cumsum(counts)])
        origins=np.concatenate([state[0] for state in states]);rays=np.concatenate([state[1] for state in states])
        sizes=np.array([len(state[2]) for state in states]);owner=np.repeat(np.arange(len(states)),sizes)
        triangles=np.concatenate([state[2] for state in states]).astype(np.int64)+ray_offsets[owner][:,None]
        shared=level==0 and all(state[0] is states[0][0] and state[2] is states[0][2] for state in states)
        if shared:
            # The launch mesh, which every path shares, is subdivided once.
            single,single_inverse=_core.subdivision_edges(states[0][2],len(states[0][1]))
            candidate=np.arange(len(triangles));edge_count=np.full(len(states),len(single))
            unique=(single[None]+ray_offsets[:-1,None,None]).reshape(-1,2);inverse=(single_inverse[None]+len(single)*np.arange(len(states))[:,None,None]).reshape(-1,3)
        else:
            if level==0:candidate=np.arange(len(triangles))
            else:
                # Mixed corner validity, or a valid triangle whose image area is not small.
                candidate=_core.subdivision_candidates(rays,triangles,float(scale[0]),float(scale[1]))
            if not len(candidate):break
            unique,inverse=_core.subdivision_edges(triangles[candidate],len(rays))
            edge_count=np.bincount(np.searchsorted(ray_offsets,unique[:,0],side='right')-1,minlength=len(states))
        if not len(candidate):break
        edge_offsets=np.concatenate([[0],np.cumsum(edge_count)]);edge_owner=np.repeat(np.arange(len(states)),edge_count)
        midpoints=(origins[unique[:,0]]+origins[unique[:,1]])*.5
        if cancel is not None and cancel.is_set():raise InterruptedError('Flare refinement cancelled')
        mid=trace(midpoints,rows[edge_owner],wavelength,cancel)
        statuses.append(mid[:,9].astype(int));traced+=len(mid)
        # Mixed validity, or a midpoint off the linear prediction by .25 px or by
        # 2.5% in power, splits a triangle.
        selected=triangles[candidate];split=_core.subdivision_split(rays,mid,unique,inverse,selected,float(scale[0]),float(scale[1]))
        if not split.any():break
        chosen=candidate[split];chosen_owner=owner[chosen]
        # Children in path-local indices: corners minus the path's ray offset,
        # midpoints after the path's own origins.
        base=ray_offsets[chosen_owner][:,None];corners=selected[split]-base
        mids=inverse[split]-edge_offsets[chosen_owner][:,None]+counts[chosen_owner][:,None]
        a,b,c=corners.T;ab,bc,ca=mids.T
        children=np.stack([np.column_stack([a,ab,ca]),np.column_stack([ab,b,bc]),np.column_stack([ca,bc,c]),np.column_stack([ab,bc,ca])],axis=1).reshape(-1,3)
        keep=np.ones(len(triangles),bool);keep[chosen]=False
        made=np.bincount(chosen_owner,minlength=len(states));child_offsets=np.concatenate([[0],np.cumsum(made*4)]);tri_offsets=np.concatenate([[0],np.cumsum(sizes)])
        for index in np.flatnonzero(made):
            origins_p,rays_p,triangles_p,areas_p=states[index];e0,e1=edge_offsets[index],edge_offsets[index+1];t0,t1=tri_offsets[index],tri_offsets[index+1]
            kept=keep[t0:t1];removed=~kept
            states[index]=[np.concatenate([origins_p,midpoints[e0:e1]]),np.concatenate([rays_p,mid[e0:e1]]),
                           np.concatenate([triangles_p[kept],children[child_offsets[index]:child_offsets[index+1]]]).astype(np.int32),np.concatenate([areas_p[kept],np.repeat(areas_p[removed]*.25,4)])]
        split_count+=int(made.sum())
    for origins_p,rays_p,triangles_p,areas_p in states:
        flags=rays_p[triangles_p,8]>0;remaining+=int(np.count_nonzero(flags.any(1)&~flags.all(1)))
    return states,{'adaptive_traced_rays':traced,'adaptive_split_triangles':split_count,'remaining_boundary_triangles':remaining,'refinement_levels':levels,'interpolation_tolerance_px':.25,'power_tolerance':.025,'statuses':np.concatenate(statuses) if statuses else np.empty(0,int)}


def joined(states):
    rays=[];triangles=[];areas=[];offset=0
    for origin,detail,indices,flux in states:
        rays.append(detail);triangles.append(indices+offset);areas.append(flux);offset+=len(detail)
    return np.concatenate(rays),np.concatenate(triangles),np.concatenate(areas)


def metric(rays,triangles,areas):
    valid=rays[:,8]>0
    areas=areas*valid[triangles].all(1)
    weights=np.bincount(triangles.ravel(),weights=np.repeat(areas/3,3),minlength=len(rays))*np.maximum(rays[:,7],0)*valid
    if weights.sum()<=0:return None,None,weights
    xy=rays[valid,:2];center=np.average(rays[:,:2],axis=0,weights=weights)
    bounds=[float(xy[:,0].min()),float(xy[:,0].max()),float(xy[:,1].min()),float(xy[:,1].max())]
    return center.tolist(),bounds,weights
