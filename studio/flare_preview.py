"""Shape-preserving, complete-path optical flare footprints."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
import numpy as np
from contextlib import nullcontext


def path_batch_size(project,rays,memory_bytes=128*1024*1024):
    from .physical_models import weighting_enabled
    state_bytes=256 if weighting_enabled(project) else 80
    # Longer paths also bound the time before cancellation/priority handoff.
    order=int(project.preview.get('reflection_order',2))
    temporal_fraction=4/max(4,order+2)
    return max(1,min(2048,600000//max(1,rays),int(memory_bytes*temporal_fraction)//max(1,rays*(11*8+state_bytes*2))))


@lru_cache(maxsize=12)
def launch_mesh(grid,radius,z,rim=None):
    from .optics import pupil
    points=pupil(grid,radius*.995)
    angle=np.linspace(0,2*np.pi,int(rim or max(64,grid*4)),endpoint=False)
    points=np.concatenate([points,np.column_stack([np.cos(angle),np.sin(angle)])*radius*(1-1e-9)])
    from scipy.spatial import Delaunay
    triangles=np.asarray(Delaunay(points).simplices,np.int32)
    vertices=points[triangles]
    cross=(vertices[:,1,0]-vertices[:,0,0])*(vertices[:,2,1]-vertices[:,0,1])-(vertices[:,1,1]-vertices[:,0,1])*(vertices[:,2,0]-vertices[:,0,0])
    areas=np.ascontiguousarray(abs(cross)*.5/(np.pi*radius*radius))
    origins=np.ascontiguousarray(np.column_stack([points,np.full(len(points),z)]))
    return origins,triangles,areas


def source_projection(project,gpu=None):
    from .bokeh import preview_point_bundle,project_band
    p=project.clone()
    slopes=np.array([project.preview.get('light_x',.1),project.preview.get('light_y',.05)])
    field=np.rad2deg(np.arctan(slopes))
    try:
        # Validate the full spectrum before selecting the reference band. Its
        # centroid is independent of the original polychromatic weights.
        p.validate()
        p.wavelengths=[project.analysis.get('reference_wavelength',project.wavelengths[0])]
        p.analysis['wavelength_weights']=[]
        if gpu is None:p.analysis['backend']='cpu'
        band=preview_point_bundle(p,field,distance=np.inf,n=17,gpu=gpu)[0]
        rays=project_band(band,p.image_plane());rays=rays[rays[:,8]>0]
        if not len(rays) or rays[:,7].sum()<=0:return {'status':'blocked','angles_deg':field.tolist()}
        points=rays[:,:2];xy=np.average(points,axis=0,weights=rays[:,7])
        status='on_sensor' if abs(xy[0])<=project.sensor_width/2 and abs(xy[1])<=project.sensor_height/2 else 'off_sensor'
        return {'status':status,'sensor_xy_mm':xy.tolist(),'angles_deg':field.tolist(),
                'method':'reference-band centroid of sampled direct optical transport',
                'bounds_mm':[float(points[:,0].min()),float(points[:,0].max()),float(points[:,1].min()),float(points[:,1].max())],
                'valid_rays':len(rays),'sampling_qualified':None}
    except (ValueError,RuntimeError) as exc:
        from .errors import BlockedError,NumericalError
        status='blocked' if isinstance(exc,BlockedError) else 'numerical_failure' if isinstance(exc,NumericalError) else 'unavailable'
        return {'status':status,'angles_deg':field.tolist(),'reason':str(exc)}


# The direct-source diagnostic is a small CPU trace. It runs beside the GPU
# frame instead of after it; it never uses the GPU, whose lock the frame holds.
_SOURCE_WORKER = ThreadPoolExecutor(max_workers=1, thread_name_prefix='flare-source')


class PhysicalFlarePreview:
    def __init__(self):self.entries={};self.optical_keys=set();self.sources={};self.lock=threading.RLock()
    def render(self,project,width=640,height=400,gpu=None,cancel=None,**options):
        """Render configured final quality; interactive callers request refinement=0.

        With refinement enabled, an omitted grid uses the same minimum launch
        density as the idle UI. Explicit sampling options remain available for
        drafts and convergence comparisons; no mesh is certified by this rule.
        """
        # No other optical job can overwrite a partially accumulated frame.
        with gpu.lock if gpu else nullcontext():
            return self._render(project,width,height,gpu,cancel,**options)
    def _render(self,project,width=640,height=400,gpu=None,cancel=None,*,grid=None,backend=None,selected=None,refinement=None,resident=True,path_batch_override=None):
        from .physical_models import render_project
        from .render import reflection_paths,spectral_weights,ray_status_summary,validate_path,render_dimensions
        from .fingerprints import scene_fingerprint,optical_fingerprint
        from .optics import _core,system_trace,packed
        p,warnings=render_project(project)
        refinement=int(p.preview.get('flare_refinement',2) if refinement is None else refinement)
        if grid is None:
            grid=int(p.preview.get('flare_grid',33))
            if refinement:grid=max(65,grid)
        grid=int(grid)
        if not 0<=refinement<=3:raise ValueError('Flare refinement must be between 0 and 3')
        if not 9<=grid<=129:raise ValueError('Flare pupil grid must be between 9 and 129')
        order=int(p.preview.get('reflection_order',2));limit=int(p.preview.get('path_budget',2048))
        paths=reflection_paths(p,order,limit) if selected is None else [tuple(path) for path in selected]
        render_dimensions(width,height)
        for path in paths:validate_path(p,path)
        if len(paths)>limit:raise ValueError(f'{len(paths)} selected reflection paths exceed the {limit}-path budget. Increase the path budget or reduce reflection order or selection.')
        backend=backend or p.preview.get('flare_backend','cuda')
        if backend not in ('cuda','optix','cpu'):raise ValueError('Flare backend must be cuda, optix or cpu')
        if backend=='cpu':gpu=None
        if not gpu:backend='cpu'
        adaptive_device=bool(refinement and resident and gpu and backend=='cuda' and getattr(gpu,'resident_refinement',False))
        resident=bool(resident and gpu and (not refinement or adaptive_device))
        key=(scene_fingerprint(p),width,height,grid,backend,getattr(gpu,'raster_mode',None),getattr(gpu,'transport_mode',None),tuple(paths),refinement,resident,path_batch_override);start=time.perf_counter()
        optics_key=(optical_fingerprint(p),grid);optical_hit=optics_key in self.optical_keys
        with self.lock:
            if key in self.entries:
                image,metrics,report=self.entries[key]
                return image,metrics,{**report,'cache_hit':True,'frame_cache_hit':True,'elapsed_ms':(time.perf_counter()-start)*1000}
        source_key=(optics_key[0],float(p.preview.get('light_x',.1)),float(p.preview.get('light_y',.05)))
        with self.lock:projection=self.sources.get(source_key)
        pending=_SOURCE_WORKER.submit(source_projection,p.clone(),None) if projection is None else None
        radius=p.surfaces[0].aperture;z=p.positions()[0]-max(20.,radius)
        origins,triangles,areas=launch_mesh(grid,radius,z);image=np.zeros((height,width,3),np.float32)
        colors=spectral_weights(p.wavelengths)/len(p.wavelengths);metrics=[{'path':path,'energy':0.,'valid_rays':0,'centroid_mm':None,'bounds_mm':None} for path in paths]
        # Compact GPU summaries accumulate as arrays: energy, rays, weighted centroid and bounds.
        summary_energy=np.zeros(len(paths));summary_rays=np.zeros(len(paths),np.int64);summary_weight=np.zeros(len(paths))
        summary_centroid=np.zeros((len(paths),2));summary_bounds=np.tile(np.array([np.inf,-np.inf,np.inf,-np.inf]),(len(paths),1));summary_seen=np.zeros(len(paths),bool)
        statuses=[];compact_status=np.zeros(13,dtype=int);mixed=0;total_triangles=0;fallback=None;adaptive_rays=0;adaptive_splits=0;peak=0
        # Physical event buffers and ray downloads stay below their native memory limits.
        path_batch=int(path_batch_override or path_batch_size(p,len(origins)))
        if refinement:
            maximum=len(origins)+len(triangles)*(4**refinement-1)
            path_batch=min(path_batch,max(1,(96*1024*1024)//(maximum*11*8)),max(1,32768//len(origins)))
            if adaptive_device:
                # Native sparse growth preserves live states and enforces a
                # hard device bound; it need not reserve uniform subdivision.
                initial=len(origins)+3*len(triangles)
                path_batch=min(int(path_batch_override or path_batch_size(p,len(origins))),128,max(1,(96*1024*1024)//(initial*11*8)))
        stage_times={'preparation_ms':0.,'trace_ms':0.,'raster_ms':0.,'transfer_and_metrics_ms':0.,'final_readback_ms':0.,'source_diagnostics_ms':0.}
        direction=np.array([p.preview.get('light_x',.1),p.preview.get('light_y',.05),1.]);direction/=np.linalg.norm(direction)
        directions=np.ascontiguousarray(np.tile(direction,(len(origins),1)))
        def trace_vertices(points,nodes,wavelength,cancel):
            nonlocal backend,fallback,gpu
            if gpu:
                try:return gpu.flare_vertices(p,points,nodes,wavelength,backend,cancel)
                except RuntimeError as error:
                    fallback=str(error)
                    if backend=='optix':
                        backend='cuda'
                        try:return gpu.flare_vertices(p,points,nodes,wavelength,backend,cancel)
                        except RuntimeError as error:fallback+='; CUDA recovery: '+str(error)
                    gpu=None;backend='cpu'
            from .pupil_sampling import batch_slices
            result=np.empty((len(points),11));s=packed(p,wavelength)
            unique,inverse=np.unique(nodes,axis=0,return_inverse=True)
            for index,row in enumerate(unique):
                indices=np.flatnonzero(inverse==index)
                for tile in batch_slices(len(indices),cancel,64):
                    chosen=indices[tile];result[chosen]=system_trace(p,s,points[chosen],np.tile(direction,(len(chosen),1)),p.image_plane(),path=row[1:row[0]+1].tolist(),wavelength=wavelength)[0]
            return result
        def summarize(rays,begin):
            nonlocal compact_status,mixed,total_triangles,peak
            compact_status+=rays[:,1:14].sum(0).astype(int);mixed+=int(rays[:,24].sum());total_triangles+=int(rays[:,25].sum());peak=max(peak,float(rays[:,23].max(initial=0)))
            rows=slice(begin,begin+len(rays));bands=len(p.wavelengths)
            summary_energy[rows]+=rays[:,14]/bands;summary_rays[rows]+=rays[:,21].astype(np.int64)
            lit=rays[:,22]>0;weight=np.where(lit,rays[:,22]/bands,0.)
            summary_centroid[rows]+=rays[:,15:17]*weight[:,None];summary_weight[rows]+=weight;summary_seen[rows]|=lit
            bounds=summary_bounds[rows]
            bounds[lit,0]=np.minimum(bounds[lit,0],rays[lit,17]);bounds[lit,1]=np.maximum(bounds[lit,1],rays[lit,18])
            bounds[lit,2]=np.minimum(bounds[lit,2],rays[lit,19]);bounds[lit,3]=np.maximum(bounds[lit,3],rays[lit,20])
            summary_bounds[rows]=bounds
        # Resident compact frames queue every band and read the per-path
        # summaries once at the end, so the GPU is not idle while Python
        # prepares the next band.
        deferred=bool(gpu and resident and not refinement and paths and getattr(gpu,'deferred_flare',False));queued=[]
        if deferred:
            try:gpu.flare_rows_begin(len(paths)*len(p.wavelengths))
            except RuntimeError:deferred=False
        stage_times['preparation_ms']=(time.perf_counter()-start)*1000
        # One call traces every band in the same launches when the frame allows it.
        bands_done=False
        if deferred and backend=='cuda' and len(paths)<=path_batch and getattr(gpu,'multiband_flare',False):
            if cancel and cancel.is_set():raise InterruptedError('Flare cancelled')
            try:bands_done=gpu.flare_bands(p,origins,triangles,areas,paths,width,height,colors)
            except RuntimeError as error:
                fallback=str(error)
                result=self._render(project,width,height,None,cancel,grid=grid,backend='cpu',selected=selected,refinement=refinement)
                return result[0],result[1],{**result[2],'fallback_reason':fallback}
            if bands_done:queued=[(0,len(paths)) for _ in p.wavelengths]
        for band,wavelength in enumerate([] if bands_done else p.wavelengths):
            for begin in range(0,len(paths),path_batch):
                if cancel and cancel.is_set():raise InterruptedError('Flare cancelled')
                batch=paths[begin:begin+path_batch]
                compact=bool(gpu and not refinement);frame=None
                if adaptive_device:
                    try:
                        rays=gpu.refine_flare(p,origins,triangles,areas,batch,wavelength,width,height,colors[band],refinement,band==0 and begin==0,cancel)
                        if rays is None:
                            result=self._render(project,width,height,gpu,cancel,grid=grid,backend=backend,selected=selected,refinement=refinement,resident=False,path_batch_override=path_batch)
                            return result[0],result[1],{**result[2],'resident_refinement_fallback':'Native sparse mesh exceeded its bounded workspace.'}
                        summarize(rays[:,:26],begin)
                        adaptive_rays+=int(rays[:,26].sum());adaptive_splits+=int(rays[:,27].sum())
                        timings=gpu.telemetry();stage_times['trace_ms']+=timings['trace_ms'];stage_times['raster_ms']+=timings['raster_ms']
                        continue
                    except RuntimeError as error:
                        result=self._render(project,width,height,None,cancel,grid=grid,backend='cpu',selected=selected,refinement=refinement)
                        return result[0],result[1],{**result[2],'fallback_reason':str(error)}
                elif refinement:
                    nodes=np.zeros((len(batch),9),np.int32)
                    for index,path in enumerate(batch):nodes[index,0]=len(path);nodes[index,1:len(path)+1]=path
                    rays=trace_vertices(np.tile(origins,(len(batch),1)),np.repeat(nodes,len(origins),axis=0),wavelength,cancel).reshape(len(batch),len(origins),11)
                    frame=None
                elif gpu:
                    try:
                        frame,rays=gpu.flare_footprints(p,origins,triangles,areas,batch,wavelength,width,height,colors[band],backend=backend,compact=compact,resident=resident,reset=(band==0 and begin==0) if resident else True,deferred=deferred)
                        if deferred:
                            queued.append((begin,len(batch)));continue
                        timings=gpu.telemetry()
                        for field,target in [('trace_ms','trace_ms'),('raster_ms','raster_ms'),('download_ms','transfer_and_metrics_ms')]:stage_times[target]+=timings[field]
                    except RuntimeError as error:
                        fallback=str(error)
                        if resident:
                            # A failed batch may have contributed pixels. Start
                            # the entire frame again so no energy is duplicated.
                            recovery='cuda' if backend=='optix' else 'cpu'
                            result=self._render(project,width,height,gpu if recovery=='cuda' else None,cancel,grid=grid,backend=recovery,selected=selected,refinement=refinement)
                            return result[0],result[1],{**result[2],'fallback_reason':fallback}
                        if backend=='optix':
                            backend='cuda'
                            try:frame,rays=gpu.flare_footprints(p,origins,triangles,areas,batch,wavelength,width,height,colors[band],backend=backend,compact=compact)
                            except RuntimeError as error:fallback+='; CUDA recovery: '+str(error)
                        if frame is None:gpu=None;backend='cpu';compact=False
                if not refinement and frame is None and not resident:
                    rays=[]
                    for path in batch:
                        if cancel and cancel.is_set():raise InterruptedError('Flare cancelled')
                        detail=system_trace(p,packed(p,wavelength),origins,directions,p.image_plane(),path=list(path),wavelength=wavelength)[0]
                        rays.append(detail)
                    rays=np.asarray(rays)
                    frame=_core.raster_footprints(rays,triangles,areas,colors[band],width,height,p.sensor_width,p.sensor_height)
                if compact:
                    summarize(rays,begin)
                    if frame is not None:image+=frame
                    continue
                statuses.append(rays[:,:,9].astype(int).ravel())
                states=[[origins,rays[index],triangles,areas] for index in range(len(batch))]
                if refinement:
                    from .adaptive_flare import refine,joined
                    states,info=refine(p,states,batch,wavelength,trace_vertices,refinement,width,height,cancel)
                    adaptive_rays+=info['adaptive_traced_rays'];adaptive_splits+=info['adaptive_split_triangles']
                    statuses.append(info['statuses'])
                    refined,indices,flux=joined(states)
                    if gpu:frame=gpu.raster_footprints(p,refined,indices,flux,colors[band],width,height)
                    else:frame=_core.raster_footprints(refined[None],indices,flux,colors[band],width,height,p.sensor_width,p.sensor_height)
                image+=frame
                for local,path in enumerate(batch):
                    from .adaptive_flare import metric
                    _,r,indices,flux=states[local];valid=r[:,8]>0;inside=valid&(abs(r[:,0])<=p.sensor_width/2)&(abs(r[:,1])<=p.sensor_height/2)
                    center,bounds,weights=metric(r,indices,flux);m=metrics[begin+local]
                    m['energy']+=float(weights[inside].sum())/len(p.wavelengths);m['valid_rays']+=int(inside.sum())
                    if center is not None:
                        old_energy=m.get('_centroid_weight',0);energy=float(weights.sum())/len(p.wavelengths)
                        if m['centroid_mm'] is not None:center=((np.asarray(m['centroid_mm'])*old_energy+np.asarray(center)*energy)/(old_energy+energy)).tolist()
                        m['centroid_mm']=center;m['_centroid_weight']=old_energy+energy
                        if m['bounds_mm'] is not None:
                            old=m['bounds_mm'];bounds=np.array([min(old[0],bounds[0]),max(old[1],bounds[1]),min(old[2],bounds[2]),max(old[3],bounds[3])])
                        m['bounds_mm']=list(bounds)
                    flags=valid[indices];mixed+=int(np.count_nonzero(flags.any(1)&~flags.all(1)));total_triangles+=len(indices)
        try:
            if resident and paths:
                read_start=time.perf_counter();image=gpu.frame_read(width,height);stage_times['final_readback_ms']=(time.perf_counter()-read_start)*1000
            # Deferred bands and resident adaptive frames can fail during final
            # transfer. Both need whole-frame recovery after accumulated work.
            rows=gpu.flare_rows_read(sum(count for _,count in queued)) if deferred else None
        except RuntimeError as error:
            if not resident:raise
            fallback=str(error);recovery='cuda' if backend=='optix' else 'cpu'
            result=self._render(project,width,height,gpu if recovery=='cuda' else None,cancel,grid=grid,backend=recovery,selected=selected,refinement=refinement,path_batch_override=path_batch_override)
            return result[0],result[1],{**result[2],'fallback_reason':fallback}
        if deferred:
            offset=0
            for begin,count in queued:summarize(rows[offset:offset+count],begin);offset+=count
            timings=gpu.telemetry()
            for field,target in [('trace_ms','trace_ms'),('raster_ms','raster_ms'),('download_ms','transfer_and_metrics_ms')]:stage_times[target]+=timings[field]
        if summary_seen.any() or summary_energy.any() or summary_rays.any():
            for index,m in enumerate(metrics):
                m['energy']+=float(summary_energy[index]);m['valid_rays']+=int(summary_rays[index])
                if summary_seen[index]:
                    m['centroid_mm']=(summary_centroid[index]/summary_weight[index]).tolist();m['bounds_mm']=summary_bounds[index].tolist()
        for path_metric in metrics:path_metric.pop('_centroid_weight',None)
        counts=ray_status_summary(np.concatenate(statuses) if statuses else np.empty(0,int))
        for index,name in enumerate(('valid','clipped','no_intersection','invalid_domain','backward','singular','nonconvergence','tir','invalid_image','path','aim_path','barrel_clipped','aim_ambiguous')):counts[name]+=int(compact_status[index])
        counts['rays']+=int(compact_status.sum());counts['numerical']+=int(sum(compact_status[i] for i in range(13) if i not in (0,1,2,7,11)));counts['qualified']=counts['numerical']==0
        diagnostic_start=time.perf_counter()
        if projection is None:
            projection=pending.result()
            with self.lock:
                if len(self.sources)>=32:self.sources.pop(next(iter(self.sources)))
                self.sources[source_key]=projection
        stage_times['source_diagnostics_ms']=(time.perf_counter()-diagnostic_start)*1000
        report={**counts,'model_warnings':warnings,'estimate':True,'draft':refinement==0,
                'backend':backend,'fallback_reason':fallback,'cache_hit':optical_hit,'frame_cache_hit':False,'grid':grid,'paths':len(paths),'reflection_order':order,
                'path_budget':limit,'mixed_boundary_triangles':mixed,'triangles':total_triangles,'sampling_qualified':None,
                'refinement_levels':refinement,'adaptive_traced_rays':adaptive_rays,'adaptive_split_triangles':adaptive_splits,
                'maximum_traced_power':peak,'gpu_compact_diagnostics':bool(compact_status.sum()),
                'resident_accumulation':resident,'path_batch_size':path_batch,'stage_timings':stage_times,'memory':gpu.telemetry() if gpu else None,
                'adaptive_device_states':adaptive_device,
                'transport':gpu.transport_stats() if gpu else None,
                'tile_diagnostics':{'scope':'last complete path batch',**gpu.tile_stats()} if gpu else None,
                'physical_coordinates':{'units':'mm','sensor_size':[p.sensor_width,p.sensor_height],'plane_z':p.image_plane()},
                'sampling':{'pupil_grid':grid,'refinement_levels':refinement,'complete_paths':len(paths),'qualified':None},
                'sensor_size_mm':[p.sensor_width,p.sensor_height],'source':projection,
                'method':'Complete-path traced pupil footprints; exact triangle/pixel area; sampled boundary and caustic reconstruction',
                'elapsed_ms':(time.perf_counter()-start)*1000,'intensity_units':'relative_irradiance'}
        with self.lock:
            if len(self.entries)>=8:self.entries.pop(next(iter(self.entries)))
            self.entries[key]=(image,metrics,report)
            if len(self.optical_keys)>=24:self.optical_keys.clear()
            self.optical_keys.add(optics_key)
        return image,metrics,report
