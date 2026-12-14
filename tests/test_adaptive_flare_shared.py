"""Shared-array flare refinement equals the original per-path algorithm exactly."""
import numpy as np

from studio import _core
from studio.adaptive_flare import refine


# The per-path algorithm before refinement shared its arrays across paths.
def reference_refine(p,states,paths,wavelength,trace,levels,width,height,cancel=None):
    traced=0;split_count=0;remaining=0;statuses=[]
    scale=np.array([width/p.sensor_width,height/p.sensor_height])
    # The first level splits every triangle of the launch mesh, which paths
    # share: its edge bookkeeping and midpoints are computed once per mesh.
    shared={}
    def subdivision(origins,triangles,candidate):
        selected=triangles[candidate]
        edges=np.stack([selected[:,[0,1]],selected[:,[1,2]],selected[:,[2,0]]],axis=1)
        unique,inverse=np.unique(np.sort(edges.reshape(-1,2),axis=1),axis=0,return_inverse=True)
        return unique,inverse.reshape(-1,3),(origins[unique[:,0]]+origins[unique[:,1]])*.5
    for level in range(levels):
        pending=[];work=[];nodes=[]
        for state,path in zip(states,paths):
            origins,rays,triangles,areas=state
            if level==0:
                candidate=np.arange(len(triangles))
                if not len(candidate):work.append(None);continue
                key=(id(origins),id(triangles))
                if key not in shared:shared[key]=(origins,triangles,subdivision(origins,triangles,candidate))
                unique,inverse,midpoints=shared[key][2]
            else:
                valid=rays[triangles,8]>0;mixed=valid.any(1)&~valid.all(1)
                xy=rays[triangles,:2]*scale
                det=(xy[:,1,0]-xy[:,0,0])*(xy[:,2,1]-xy[:,0,1])-(xy[:,1,1]-xy[:,0,1])*(xy[:,2,0]-xy[:,0,0])
                candidate=np.flatnonzero(mixed|(valid.all(1)&(abs(det)>.2)))
                if not len(candidate):work.append(None);continue
                unique,inverse,midpoints=subdivision(origins,triangles,candidate)
            pending.append(midpoints);work.append((candidate,unique,inverse,len(midpoints)))
            row=np.zeros(9,np.int32);row[0]=len(path);row[1:len(path)+1]=path
            nodes.append(np.tile(row,(len(midpoints),1)))
        if not pending:break
        if cancel is not None and cancel.is_set():raise InterruptedError('Flare refinement cancelled')
        detail=trace(np.concatenate(pending),np.concatenate(nodes),wavelength,cancel)
        statuses.append(detail[:,9].astype(int))
        traced+=len(detail);offset=0;made=0
        for index,item in enumerate(work):
            if item is None:continue
            candidate,edges,inverse,count=item;mid=detail[offset:offset+count];offset+=count
            origins,rays,triangles,areas=states[index];selected=triangles[candidate]
            corner=rays[selected];midray=mid[inverse];cv=corner[:,:,8]>0;mv=midray[:,:,8]>0
            mixed=(cv.any(1)|mv.any(1))&~(cv.all(1)&mv.all(1))
            all_valid=cv.all(1)&mv.all(1)
            predicted=(rays[edges[:,0],:2]+rays[edges[:,1],:2])*.5
            error=np.linalg.norm((mid[:,:2]-predicted)*scale,axis=1)[inverse].max(1)
            expected=(rays[edges[:,0],7]+rays[edges[:,1],7])*.5
            power_error=(abs(mid[:,7]-expected)/np.maximum(np.maximum(mid[:,7],expected),1e-20))[inverse].max(1)
            split=mixed|(all_valid&((error>.25)|(power_error>.025)))
            if not split.any():continue
            chosen=candidate[split];corners=selected[split];mids=inverse[split]+len(origins)
            a,b,c=corners.T;ab,bc,ca=mids.T
            children=np.stack([np.column_stack([a,ab,ca]),np.column_stack([ab,b,bc]),np.column_stack([ca,bc,c]),np.column_stack([ab,bc,ca])],axis=1).reshape(-1,3)
            keep=np.ones(len(triangles),bool);keep[chosen]=False
            states[index]=[np.concatenate([origins,(origins[edges[:,0]]+origins[edges[:,1]])*.5]),np.concatenate([rays,mid]),np.concatenate([triangles[keep],children]).astype(np.int32),np.concatenate([areas[keep],np.repeat(areas[chosen]*.25,4)])]
            made+=len(chosen)
        split_count+=made
        if not made:break
    for origins,rays,triangles,areas in states:
        flags=rays[triangles,8]>0;remaining+=int(np.count_nonzero(flags.any(1)&~flags.all(1)))
    return states,{'adaptive_traced_rays':traced,'adaptive_split_triangles':split_count,'remaining_boundary_triangles':remaining,'refinement_levels':levels,'interpolation_tolerance_px':.25,'power_tolerance':.025,'statuses':np.concatenate(statuses) if statuses else np.empty(0,int)}





class Project:
    sensor_width = 36.; sensor_height = 24.


def fake_trace(origins, nodes, wavelength, cancel):
    """A smooth nonlinear map with a clipped region and per-path variation."""
    x, y = origins[:, 0], origins[:, 1]; path = nodes[:, 1].astype(float)
    out = np.zeros((len(origins), 11))
    out[:, 0] = x + .02 * x * x * (1 + .1 * path); out[:, 1] = y - .015 * y ** 3; out[:, 7] = np.exp(-(x * x + y * y) / 30)
    out[:, 8] = (x * x + y * y < 12 + path).astype(float); out[:, 9] = np.where(out[:, 8] > 0, 0, 1)
    return out


def states(paths, shared):
    from studio.flare_preview import launch_mesh
    origins, triangles, areas = launch_mesh(9, 5., -20.)
    result = []
    for index, path in enumerate(paths):
        rays = fake_trace(origins, np.tile([len(path), *path, *[0] * (8 - len(path))], (len(origins), 1)), .55, None)
        result.append([origins if shared else origins.copy(), rays, triangles if shared else triangles.copy(), areas.copy()])
    return result


def run(function, paths, shared, levels):
    s = states(paths, shared)
    return function(Project(), s, paths, .55, fake_trace, levels, 320, 213)


def test_shared_array_refinement_matches_the_per_path_algorithm():
    paths = [(1, 0), (3, 1), (5, 2), (7, 4)]
    for shared in (True, False):
        for levels in (1, 2, 3):
            new_states, new_info = run(refine, paths, shared, levels)
            old_states, old_info = run(reference_refine, paths, shared, levels)
            for a, b in zip(new_states, old_states):
                for x, y in zip(a, b):
                    assert x.shape == y.shape and np.array_equal(x, y)
            for key in old_info:
                if key == 'statuses': assert np.array_equal(new_info[key], old_info[key])
                else: assert new_info[key] == old_info[key]


def test_native_edge_unique_matches_numpy():
    rng = np.random.default_rng(5)
    for n in (1, 7, 5000):
        triangles = rng.integers(0, max(3, n), (n, 3)).astype(np.int64)
        edges = np.stack([triangles[:, [0, 1]], triangles[:, [1, 2]], triangles[:, [2, 0]]], axis=1)
        unique, inverse = np.unique(np.sort(edges.reshape(-1, 2), axis=1), axis=0, return_inverse=True)
        native_unique, native_inverse = _core.subdivision_edges(triangles, max(3, n))
        assert np.array_equal(unique, native_unique) and np.array_equal(inverse.reshape(-1, 3), native_inverse)


def test_native_split_matches_numpy_including_nan():
    rng = np.random.default_rng(6); rays = rng.normal(size=(40, 11)); mid = rng.normal(size=(30, 11))
    rays[3, 7] = np.nan; mid[4, 0] = np.nan; mid[5, 7] = np.inf
    unique = rng.integers(0, 40, (30, 2)).astype(np.int64); inverse = rng.integers(0, 30, (25, 3)).astype(np.int64); selected = rng.integers(0, 40, (25, 3)).astype(np.int64)
    scale = np.array([3., 2.])
    cv = rays[selected][:, :, 8] > 0; mv = mid[inverse][:, :, 8] > 0
    mixed = (cv.any(1) | mv.any(1)) & ~(cv.all(1) & mv.all(1)); all_valid = cv.all(1) & mv.all(1)
    predicted = (rays[unique[:, 0], :2] + rays[unique[:, 1], :2]) * .5
    with np.errstate(invalid='ignore'):
        error = np.linalg.norm((mid[:, :2] - predicted) * scale, axis=1)[inverse].max(1)
        expected = (rays[unique[:, 0], 7] + rays[unique[:, 1], 7]) * .5
        power = (abs(mid[:, 7] - expected) / np.maximum(np.maximum(mid[:, 7], expected), 1e-20))[inverse].max(1)
        reference = mixed | (all_valid & ((error > .25) | (power > .025)))
    assert np.array_equal(_core.subdivision_split(rays, mid, unique, inverse, selected, 3., 2.), reference)
