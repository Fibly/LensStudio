"""Sparse geometric image estimate. Never used by scientific analyses."""
from functools import lru_cache
import hashlib
import threading
import time
import numpy as np
from .chart import pixels, width_mm
from .optics import packed_bands, _core


@lru_cache(maxsize=1)
def chart_pyramid():
    levels=[pixels()]
    while min(levels[-1].shape[:2])>=8:
        a=levels[-1];h,w=a.shape[:2];a=a[:h//2*2,:w//2*2]
        levels.append((a[::2,::2]+a[1::2,::2]+a[::2,1::2]+a[1::2,1::2])*.25)
    return levels


def interpolate(a,width,height):
    x=(np.arange(width)+.5)/width*12
    y=(np.arange(height)+.5)/height*8
    yy,xx=np.meshgrid(y,x,indexing='ij')
    from scipy.ndimage import map_coordinates
    return map_coordinates(a,[yy,xx],order=1,mode='nearest',prefilter=False)


def sample_level(a,px,py,physical_width):
    h,w=a.shape[:2];u=px/physical_width+.5;v=.5-py/(physical_width*h/w)
    valid=(u>=0)&(u<=1)&(v>=0)&(v<=1)
    x=np.clip(u,0,1)*(w-1);y=np.clip(v,0,1)*(h-1)
    x0=x.astype(np.int32);y0=y.astype(np.int32);x1=np.minimum(x0+1,w-1);y1=np.minimum(y0+1,h-1)
    tx=(x-x0)[...,None];ty=(y-y0)[...,None]
    result=(a[y0,x0]*(1-tx)+a[y0,x1]*tx)*(1-ty)+(a[y1,x0]*(1-tx)+a[y1,x1]*tx)*ty
    result[~valid]=.025
    return result


class FastPreview:
    def __init__(self,*,max_image_bytes=32*1024*1024,max_calibration_bytes=64*1024*1024):
        if max_image_bytes<1 or max_calibration_bytes<1:raise ValueError('Fast cache limits must be positive')
        self.max_image_bytes=max_image_bytes;self.image_bytes=0
        self.max_calibration_bytes=max_calibration_bytes;self.calibration_bytes=0;self.entry_bytes={}
        self.entries={};self.images={};self.exits={};self.aliases={};self.lock=threading.RLock();self.calibrations=0

    def calibrate(self,p,cancel=None,gpu=None,*,interactive=False):
        with self.lock:
            calibration,_,hit=self._calibrate(p,cancel,gpu,interactive=interactive)
            return calibration,hit

    def _calibrate(self,p,cancel=None,gpu=None,*,interactive=False):
        if cancel and cancel.is_set():raise InterruptedError('Fast calibration cancelled')
        surfaces=packed_bands(p,p.wavelengths)
        distance=float(p.preview['distance']);scene=p.preview['scene']
        depths=[distance*(.55+.25*j) for j in range(5)] if scene=='Depth study' else [distance]
        from .barrel import packed_barrel
        import json
        advanced=json.dumps({'physics':p.physics,'coatings':p.coatings,'wavelengths':p.wavelengths,'adaptive':p.preview.get('fast_adaptive',True),'absorption':{name:material.absorption for name,material in p.materials.items()}},sort_keys=True).encode()
        base=hashlib.sha256(b''.join(s.tobytes() for s in surfaces)+packed_barrel(p).tobytes()+advanced+np.array([p.image_plane(),p.sensor_width,p.sensor_height,*depths]).tobytes()).hexdigest()
        # Entries are keyed by the quadrature actually used. When adaptive
        # quadrature keeps the default grid, the idle pass after a gesture
        # reuses the interactive calibration instead of recalculating it.
        alias=self.aliases.get((base,bool(interactive)))
        if alias in self.entries:return self._entry(alias,p.preview.get('fast_adaptive',True) and not interactive),self.exits[alias],True
        from .pupil_sampling import sparse_calibrations,traced_quadratures
        exits=[];numerical=0;total=0;barrel_clipped=0
        calibrations=[];mapping_curvature=0.;pupil_variation=0.;curvature_bands=0
        if cancel and cancel.is_set():raise InterruptedError('Fast calibration cancelled')
        for directions,detailed,valid,powers,calibration in sparse_calibrations(p,surfaces,p.wavelengths,cancel,gpu):
            calibrations.append(calibration)
            rays=detailed.reshape(9,13,13,11)[:,:,0]
            with np.errstate(divide='ignore',invalid='ignore'):
                t=(-distance-rays[:,:,2])/rays[:,:,5];xy=rays[:,:,:2]+t[:,:,None]*rays[:,:,3:5]
            # The indicator needs every central calibration ray; a band with
            # any blocked one is not evaluated (reported, not read as flat).
            if np.all(rays[:,:,8]>0) and np.isfinite(xy).all():
                curvature_bands+=1
                first=max(float(np.median(np.linalg.norm(np.diff(xy,axis=1),axis=2))),1e-9)
                mapping_curvature=max(mapping_curvature,float(max(np.linalg.norm(np.diff(xy,n=2,axis=0),axis=2).max(),np.linalg.norm(np.diff(xy,n=2,axis=1),axis=2).max()))/first)
            edge=calibration['pupil_edge_u'];mean=edge.mean(1)
            pupil_variation=max(pupil_variation,float(np.max(np.divide(np.ptp(edge,axis=1),mean,out=np.zeros_like(mean),where=mean>1e-12))))
        adaptive=p.preview.get('fast_adaptive',True) and not interactive
        field_grid=(33,25) if adaptive and mapping_curvature>.2 else (25,17)
        rings=6 if adaptive and pupil_variation>.6 else 4
        key=f'{base}:{field_grid[0]}x{field_grid[1]}:{rings}'
        if len(self.aliases)>=32:self.aliases.clear()
        self.aliases[(base,bool(interactive))]=key
        if key in self.entries:return self._entry(key,adaptive),self.exits[key],True
        from .render import spectral_weights
        colors=np.ascontiguousarray(np.vstack([spectral_weights(p.wavelengths)/len(p.wavelengths),[4.,80.,0.]]))
        device_data=models=None
        quadratures=traced_quadratures(p,surfaces,p.wavelengths,calibrations,cancel,gpu,rings=rings,field_grid=field_grid)
        for band,(calibration,(detailed,valid,powers,quadrature)) in enumerate(zip(calibrations,quadratures)):
            numerical+=calibration['numerical']
            numerical+=quadrature['numerical']
            barrel_clipped+=calibration['barrel_clipped']
            barrel_clipped+=quadrature['barrel_clipped']
            total+=calibration['traced_rays']+quadrature['traced_rays'];r=detailed[:,:9];field_count,ray_count=powers.shape
            exits.append((r.reshape(field_count,ray_count,9),powers))
            if models is None:
                # Footprint models are written in place into the device buffer,
                # one coordinate at a time, followed by the colours.
                size=len(p.wavelengths)*len(depths)*field_count*ray_count*3
                device_data=np.empty(size+colors.size);device_data[size:]=colors.ravel()
                models=device_data[:size].reshape(len(p.wavelengths),len(depths),field_count*ray_count,3)
            power=powers.ravel()
            for index,depth in enumerate(depths):
                with np.errstate(divide='ignore',invalid='ignore'):
                    t=(-depth-r[:,2])/r[:,5];x=r[:,0]+t*r[:,3];y=r[:,1]+t*r[:,4]
                finite=valid&np.isfinite(x)&np.isfinite(y)
                target=models[band,index]
                np.copyto(target[:,0],np.where(finite,x,0));np.copyto(target[:,1],np.where(finite,y,0));np.copyto(target[:,2],np.where(finite,power,0))
        models=models.reshape(len(p.wavelengths),len(depths),field_count,ray_count,3);models.setflags(write=False);device_data.setflags(write=False)
        data=((models,colors,device_data),{'calibration_key':key,'calibration_rays':total,'numerical':numerical,'barrel_clipped':barrel_clipped,'sampler':'direct_solid_angle','intensity_units':'relative_irradiance','pupil_samples':ray_count,'field_grid':list(field_grid),'adaptive_quadrature':{'enabled':bool(adaptive),'mapping_curvature':mapping_curvature if curvature_bands else None,'mapping_curvature_bands_evaluated':curvature_bands,'pupil_edge_variation':pupil_variation,'radial_rings':rings},'method':f'{field_grid[0]}x{field_grid[1]} field grid, {ray_count}-ray Gauss pupil quadrature with sampled pupil-edge pilots; native interpolation of traced optical footprints. Disconnected or tiny pupil lobes may be missed by the estimate.'})
        self.calibrations+=1
        # Ray views retain their complete native allocations, including columns
        # not exposed by the view. Count each owning buffer once.
        buffers={}
        for array in [device_data,colors,*(array for band in exits for array in band)]:
            while isinstance(array.base,np.ndarray):array=array.base
            buffers[id(array)]=array.nbytes
        amount=sum(buffers.values())
        while self.entries and (len(self.entries)>=8 or self.calibration_bytes+amount>self.max_calibration_bytes):
            oldest=next(iter(self.entries));self.entries.pop(oldest);self.exits.pop(oldest)
            self.calibration_bytes-=self.entry_bytes.pop(oldest)
        if amount<=self.max_calibration_bytes:
            self.entries[key]=data;self.exits[key]=exits;self.entry_bytes[key]=amount;self.calibration_bytes+=amount
        return data,exits,False

    def _entry(self,key,enabled):
        calibration,report=self.entries.pop(key);self.entries[key]=(calibration,report)
        adaptive=report['adaptive_quadrature'];enabled=bool(enabled)
        if adaptive['enabled']==enabled:return calibration,report
        return calibration,{**report,'adaptive_quadrature':{**adaptive,'enabled':enabled}}

    def render(self,p,width=640,height=427,cancel=None,gpu=None,*,interactive=False):
        from .physical_models import render_project
        p,warnings=render_project(p)
        if p.preview.get('bokeh_backend')=='cpu' and p.preview.get('scene')=='Bokeh lights':gpu=None
        from .render import render_dimensions,DeviceError
        render_dimensions(width,height)
        if p.preview['scene'] not in ('Focus chart','Depth study','Bokeh lights') or p.preview.get('scene_path'):
            raise ValueError('This scene requires reference rendering')
        start=time.perf_counter()
        with self.lock:
            (calibration,report),exits,hit=self._calibrate(p,cancel,gpu,interactive=interactive)
            models,colors,device_data=calibration
            from .fingerprints import scene_fingerprint
            image_key=(report['calibration_key'],scene_fingerprint(p),width,height,width_mm(p))
            if cancel and cancel.is_set():raise InterruptedError('Fast image cancelled')
            if image_key in self.images:
                image,backend=self.images.pop(image_key)
                self.images[image_key]=(image,backend)
                return image,{**report,'backend':backend,'model_warnings':warnings,'cache_hit':hit,'elapsed_ms':(time.perf_counter()-start)*1000,'estimate':True,'raster_cached':True}
            if p.preview['scene']=='Bokeh lights':
                from .bokeh import packed_grid
                grid=packed_grid(p);matrix=grid[:9].reshape(3,3);transformed=[]
                for rays,powers in exits:
                    o=(rays[:,:,:3]-grid[9:12])@matrix.T;d=rays[:,:,3:6]@matrix.T
                    with np.errstate(divide='ignore',invalid='ignore'):
                        t=-o[:,:,2]/d[:,:,2];xy=o[:,:,:2]+t[:,:,None]*d[:,:,:2]
                    valid=(t>0)&np.isfinite(xy).all(2)&(rays[:,:,8]>0)
                    transformed.append(np.concatenate([np.where(valid[:,:,None],xy,0),np.where(valid,powers,0)[:,:,None]],axis=2)[None])
                models=np.ascontiguousarray(transformed);colors=colors.copy();colors[-1,:2]=grid[12:14]
                device_data=np.ascontiguousarray(np.concatenate([models.ravel(),colors.ravel()]))
            if cancel and cancel.is_set():raise InterruptedError('Fast image cancelled')
            scene={'Focus chart':0,'Depth study':1,'Bokeh lights':2}[p.preview['scene']]
            backend='CPU native sampled footprints'
            if gpu is not None:
                try:
                    image=gpu.fast_traced(models,device_data,scene,width,height,width_mm(p));backend='CUDA cached sampled footprints'
                except DeviceError:raise
                except (RuntimeError,OSError):image=_core.fast_traced(models,colors,chart_pyramid()[0],scene,width,height,width_mm(p))
            else:image=_core.fast_traced(models,colors,chart_pyramid()[0],scene,width,height,width_mm(p))
            if cancel and cancel.is_set():raise InterruptedError('Fast image cancelled')
            report={**report,'backend':backend}
            while self.images and (len(self.images)>=16 or self.image_bytes+image.nbytes>self.max_image_bytes):
                old,_=self.images.pop(next(iter(self.images)));self.image_bytes-=old.nbytes
            if image.nbytes<=self.max_image_bytes:
                self.images[image_key]=(image,backend);self.image_bytes+=image.nbytes
        return image,{**report,'model_warnings':warnings,'cache_hit':hit,'elapsed_ms':(time.perf_counter()-start)*1000,'estimate':True,'raster_cached':False}
