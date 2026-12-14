from pathlib import Path
import ctypes, time, threading
import numpy as np
from .chart import pixels as chart_pixels, sample_chart, width_mm
from .optics import packed, trace, pupil, ray_arrays, image_coordinate, ghost_indices, stop_index, _core

def spectral_weights(wavelengths):
    """Illustrative three-band response, normalized for equal-energy white input."""
    if len(wavelengths)==1:return np.ones((1,3))
    w=np.asarray(wavelengths);response=np.column_stack([np.clip((w-.55)/.10,0,1),np.clip(1-abs(w-.55)/.10,0,1),np.clip((.55-w)/.10,0,1)])
    return np.divide(response*len(w),response.sum(0),out=np.zeros_like(response),where=response.sum(0)>0)

def render_dimensions(width,height):
    if not isinstance(width,(int,np.integer)) or not isinstance(height,(int,np.integer)) or width<1 or height<1 or width*height>np.iinfo(np.int32).max//3:
        raise ValueError('Invalid render dimensions')


def balanced_sample_budget(p):
    from .render_settings import reference_samples
    bands=len(p.wavelengths);requested=reference_samples(p)
    return ((requested+bands-1)//bands)*bands

from .errors import NumericalError  # noqa: E402  re-exported for callers


class DeviceError(RuntimeError):
    """The CUDA/OptiX device, driver or context failed. Callers retire the
    session GPU only for this error; numerical failures and ordinary
    exceptions keep the device and surface as preview failures."""


class GPU:
    def __init__(self,interactive=True,*,raster_mode=1,transport_mode=2):
        from .services.resources import BUDGET,ScheduledLibrary,release_orphans
        release_orphans()
        self.lock=threading.RLock();self.sample_lock=threading.RLock();self.handle=None;self.optix_handle=None
        self.lib=ScheduledLibrary(ctypes.CDLL(str(Path(__file__).with_name('lens_gpu.dll'))),BUDGET.gpu)
        d=ctypes.c_double;i=ctypes.c_int;ptr=ctypes.c_void_p
        self.lib.optical_abi_version.restype=i
        from .optical_layout import ABI_VERSION
        if self.lib.optical_abi_version()!=ABI_VERSION:raise DeviceError('CUDA optics ABI mismatch: rebuild CPU and CUDA engines together')
        if hasattr(self.lib.library,'optical_layout_signature'):
            from .optical_layout import SURFACE_STRIDE
            signature=(ctypes.c_int*4)();self.lib.optical_layout_signature.argtypes=[ptr,i];self.lib.optical_layout_signature.restype=i
            if self.lib.optical_layout_signature(ctypes.cast(signature,ptr),4) or signature[0]!=ABI_VERSION or signature[1]!=SURFACE_STRIDE:
                raise DeviceError('CUDA optical layout mismatch: rebuild CPU and CUDA engines together')
            self.layout_signature=tuple(signature)
        if hasattr(self.lib.library,'gpu_kernel_image_status'):
            self.lib.gpu_kernel_image_status.restype=i
            if self.lib.gpu_kernel_image_status()==209:  # cudaErrorNoKernelImageForDevice
                raise DeviceError('This GPU architecture is not included in the CUDA build. Rebuild for your GPU.')
        self.lib.gpu_context_create.argtypes=[i];self.lib.gpu_context_create.restype=ptr
        self.lib.gpu_context_destroy.argtypes=[ptr];self.lib.gpu_context_destroy.restype=None
        self.lib.gpu_context_stats.argtypes=[ptr,ptr];self.lib.gpu_context_stats.restype=None
        self.lib.gpu_context_telemetry.argtypes=[ptr,ptr];self.lib.gpu_context_telemetry.restype=i
        self.lib.gpu_context_raster_mode.argtypes=[ptr,i];self.lib.gpu_context_raster_mode.restype=i
        self.lib.gpu_context_transport_mode.argtypes=[ptr,i];self.lib.gpu_context_transport_mode.restype=i
        self.lib.gpu_context_transport_stats.argtypes=[ptr,ptr];self.lib.gpu_context_transport_stats.restype=i
        self.lib.gpu_context_tile_stats.argtypes=[ptr,ptr];self.lib.gpu_context_tile_stats.restype=i
        self.lib.gpu_context_grid.argtypes=[ptr,ptr];self.lib.gpu_context_grid.restype=i
        self.lib.trace_context_gpu.argtypes=[ptr,ptr,i,ptr,ptr,d,i,i,i,ptr,i,ptr,i];self.lib.trace_context_gpu.restype=i
        self.lib.flare_context_gpu.argtypes=[ptr,ptr,ptr,i,ptr,i,ptr,d,ptr,i,ptr,ptr,i,ptr,ptr,ptr,i,i,d,d];self.lib.flare_context_gpu.restype=i
        self.lib.flare_resident_context_gpu.argtypes=self.lib.flare_context_gpu.argtypes+[i,i];self.lib.flare_resident_context_gpu.restype=i
        self.resident_refinement=hasattr(self.lib.library,'flare_adaptive_context_gpu')
        if self.resident_refinement:
            self.lib.flare_adaptive_context_gpu.argtypes=[ptr,ptr,i,ptr,i,ptr,d,ptr,i,ptr,ptr,i,ptr,ptr,i,i,d,d,i,i,ptr]
            self.lib.flare_adaptive_context_gpu.restype=i
        self.production_frame_bits=0
        if hasattr(self.lib.library,'production_frame_precision_gpu'):
            self.lib.production_frame_precision_gpu.restype=i
            self.production_frame_bits=self.lib.production_frame_precision_gpu()
        self.production_raster_version=0
        if hasattr(self.lib.library,'production_raster_version_gpu'):
            self.lib.production_raster_version_gpu.restype=i
            self.production_raster_version=self.lib.production_raster_version_gpu()
        checked_area=self.production_frame_bits==64 and self.production_raster_version>=2
        self.production_flare=hasattr(self.lib.library,'flare_production_v2_context_gpu') and checked_area
        if self.production_flare:
            self.lib.flare_production_v2_context_gpu.argtypes=[ptr,ptr,i,ptr,i,ptr,d,ptr,i,ptr,ptr,i,ptr,ptr,i,i,d,d,i,i,ptr,ptr]
            self.lib.flare_production_v2_context_gpu.restype=i
        self.area_maps=hasattr(self.lib.library,'area_maps_context_gpu') and checked_area
        if self.area_maps:
            self.lib.area_maps_context_gpu.argtypes=[ptr,ptr,i,ptr,i,ptr,d,ptr,i,ptr,ptr,i,ptr,ptr,i,i,d,d,i,i,ptr,ptr,ptr]
            self.lib.area_maps_context_gpu.restype=i
        self.area_maps_v2=self.area_maps and hasattr(self.lib.library,'area_maps_v2_context_gpu')
        if self.area_maps_v2:
            self.lib.area_maps_v2_context_gpu.argtypes=self.lib.area_maps_context_gpu.argtypes
            self.lib.area_maps_v2_context_gpu.restype=i
        self.area_maps_colored = self.area_maps_v2 and hasattr(self.lib.library, 'area_maps_colored_context_gpu')
        if self.area_maps_colored:
            self.lib.area_maps_colored_context_gpu.argtypes = self.lib.area_maps_context_gpu.argtypes
            self.lib.area_maps_colored_context_gpu.restype = i
        # Scene descriptors are versioned separately from the ABI: an older library of the same
        # ABI must never be handed a descriptor (mask kind 3, texture, occluders) it does not know.
        self.scene_descriptor_version=0
        if hasattr(self.lib.library,'scene_descriptor_version_gpu'):
            self.lib.scene_descriptor_version_gpu.restype=i
            self.scene_descriptor_version=self.lib.scene_descriptor_version_gpu()
        self.area_integrals=hasattr(self.lib.library,'area_integrals_context_gpu')
        if self.area_integrals:
            self.lib.area_integrals_context_gpu.argtypes=self.lib.area_maps_context_gpu.argtypes
            self.lib.area_integrals_context_gpu.restype=i
        self.phase_timers=hasattr(self.lib.library,'adaptive_phase_times_gpu')
        if self.phase_timers:
            self.lib.adaptive_phase_times_gpu.argtypes=[ptr,i];self.lib.adaptive_phase_times_gpu.restype=i
        self.area_maps_textured=self.area_maps_v2 and self.scene_descriptor_version>=2 and hasattr(self.lib.library,'area_maps_textured_context_gpu')
        if self.area_maps_textured:
            self.lib.area_maps_textured_context_gpu.argtypes=self.lib.area_maps_context_gpu.argtypes+[ptr,i,i,ptr,i]
            self.lib.area_maps_textured_context_gpu.restype=i
        self.lib.frame_read_context_gpu.argtypes=[ptr,ptr,i,i];self.lib.frame_read_context_gpu.restype=i
        self.deferred_flare=hasattr(self.lib.library,'flare_rows_begin_gpu')
        if self.deferred_flare:
            self.lib.flare_rows_begin_gpu.argtypes=[ptr,i];self.lib.flare_rows_begin_gpu.restype=i
            self.lib.flare_rows_read_gpu.argtypes=[ptr,ptr,i];self.lib.flare_rows_read_gpu.restype=i
        self.multiband_flare=hasattr(self.lib.library,'flare_bands_context_gpu')
        self.multiband_physics=hasattr(self.lib.library,'gpu_context_band_physics')
        if self.multiband_physics:
            self.lib.gpu_context_band_physics.argtypes=[ptr,ptr,i,i,i,i,i,ptr];self.lib.gpu_context_band_physics.restype=i
        if self.multiband_flare:
            self.lib.flare_bands_context_gpu.argtypes=[ptr,ptr,i,i,ptr,ptr,i,ptr,d,ptr,i,ptr,ptr,i,ptr,i,i,d,d];self.lib.flare_bands_context_gpu.restype=i
        self.lib.fast_grid_context_gpu.argtypes=[ptr,ptr,i,i,i,i,i,ptr,i,i,d];self.lib.fast_grid_context_gpu.restype=i
        self.lib.flare_vertices_context_gpu.argtypes=[ptr,ptr,ptr,i,ptr,ptr,i,ptr,d,ptr];self.lib.flare_vertices_context_gpu.restype=i
        self.lib.raster_footprints_context_gpu.argtypes=[ptr,ptr,i,ptr,ptr,i,ptr,ptr,i,i,d,d];self.lib.raster_footprints_context_gpu.restype=i
        self.lib.bokeh_reconstruct_context_gpu.argtypes=[ptr,ptr,i,i,ptr,ptr,i,ptr,ptr,ptr,i,d,ptr,ptr,i];self.lib.bokeh_reconstruct_context_gpu.restype=i
        self.lib.flare_summary_context_gpu.argtypes=[ptr,i,i,i,d,d,ptr];self.lib.flare_summary_context_gpu.restype=i
        self.lib.scene_create.argtypes=[ptr,i,ctypes.c_char_p];self.lib.scene_create.restype=ptr
        self.lib.scene_destroy.argtypes=[ptr];self.lib.scene_destroy.restype=None
        self.lib.scene_error.restype=ctypes.c_char_p
        self.lib.render_context_gpu.argtypes=[ptr,ptr,i,ptr,i,i,d,d,d,d,i,ctypes.c_uint,i];self.lib.render_context_gpu.restype=i
        self.lib.gpu_context_chart.argtypes=[ptr,ptr,i,i];self.lib.gpu_context_chart.restype=i
        self.lib.render_chart_context_gpu.argtypes=[ptr,ptr,i,ptr,i,i,d,d,d,d,ctypes.c_uint,d,i];self.lib.render_chart_context_gpu.restype=i
        self.lib.aim_context_gpu.argtypes=[ptr,ptr,i,ptr,i,ptr,i,d,ptr,i];self.lib.aim_context_gpu.restype=i
        self.lib.aim_candidates_context_gpu.argtypes=[ptr,ptr,i,ptr,i,ptr,i,d,ptr,i,ptr,i];self.lib.aim_candidates_context_gpu.restype=i
        self.lib.forward_seedmap_context_gpu.argtypes=[ptr,ptr,i,ptr,i,i,ptr,i,i,ptr];self.lib.forward_seedmap_context_gpu.restype=i
        self.multi_aiming=hasattr(self.lib,'aim_candidates_multi_context_gpu')
        if self.multi_aiming:
            self.lib.forward_seedmap_multi_context_gpu.argtypes=[ptr,ptr,i,i,ptr,ptr,i,i,ptr,ptr,ptr,i,i,ptr];self.lib.forward_seedmap_multi_context_gpu.restype=i
            self.lib.aim_candidates_multi_context_gpu.argtypes=[ptr,ptr,i,i,ptr,ptr,i,i,ptr,ptr,ptr,i,i,ptr,i,ptr];self.lib.aim_candidates_multi_context_gpu.restype=i
        self.lib.gpu_context_barrel.argtypes=[ptr,ptr,i];self.lib.gpu_context_barrel.restype=i
        self.lib.render_tile_context_gpu.argtypes=[ptr,ptr,i,ptr,i,i,d,d,d,d,i,ctypes.c_uint,d,i,i,i];self.lib.render_tile_context_gpu.restype=i
        self.lib.render_direct_tile_context_gpu.argtypes=[ptr,ptr,i,ptr,ptr,ptr,i,i,d,d,d,d,i,d,i,i];self.lib.render_direct_tile_context_gpu.restype=i
        self.lib.huygens_context_gpu.argtypes=[ptr,ptr,i,ptr,i,d,ptr];self.lib.huygens_context_gpu.restype=i
        self.lib.huygens_complex_context_gpu.argtypes=[ptr,ptr,i,ptr,i,d,ptr];self.lib.huygens_complex_context_gpu.restype=i
        self.lib.gpu_context_physics.argtypes=[ptr,ptr,i,i,i,i,d];self.lib.gpu_context_physics.restype=i
        self.lib.trace_weighted_context_gpu.argtypes=[ptr,ptr,i,ptr,ptr,d,ptr,i,i,ptr,ptr,i];self.lib.trace_weighted_context_gpu.restype=i
        self.lib.render_sampled_tile_context_gpu.argtypes=[ptr,ptr,i,ptr,i,i,i,d,ptr,i,i,d,d,d,d,i,ctypes.c_uint,d,i,i];self.lib.render_sampled_tile_context_gpu.restype=i
        self.lib.render_samples_context_gpu.argtypes=[ptr,ptr,i,ptr,i,i,i,d,i,i,d,d,d,d,i,ctypes.c_uint,d,i,i,ptr,i];self.lib.render_samples_context_gpu.restype=i
        self.lib.render_samples_read_gpu.argtypes=[ptr,ptr,ptr,i,i,i];self.lib.render_samples_read_gpu.restype=i
        self.lib.trace_diagnostic_context_gpu.argtypes=[ptr,ptr,i,ptr,ptr,d,i,ptr,i];self.lib.trace_diagnostic_context_gpu.restype=i
        self.lib.trace_irradiance_context_gpu.argtypes=[ptr,ptr,i,ptr,ptr,d,i,ptr,i];self.lib.trace_irradiance_context_gpu.restype=i
        self.lib.pupil_calibration_context_gpu.argtypes=[ptr,ptr,i,ptr,ptr,ptr,ptr];self.lib.pupil_calibration_context_gpu.restype=i
        self.multiband_calibration=hasattr(self.lib.library,'pupil_calibration_bands_context_gpu')
        if self.multiband_calibration:
            self.lib.pupil_calibration_bands_context_gpu.argtypes=[ptr,ptr,i,i,ptr,ptr,ptr,ptr];self.lib.pupil_calibration_bands_context_gpu.restype=i
        self.proposal_reuse=hasattr(self.lib.library,'sampled_tile_proposal_reuse_gpu')
        self.multiband_irradiance=hasattr(self.lib.library,'trace_irradiance_bands_context_gpu')
        if self.multiband_irradiance:
            self.lib.trace_irradiance_bands_context_gpu.argtypes=[ptr,ptr,i,i,ptr,ptr,d,i,ptr,i,i,i];self.lib.trace_irradiance_bands_context_gpu.restype=i
        self.lib.render_scene_tile_context_gpu.argtypes=[ptr,ptr,ptr,i,ptr,i,i,i,d,ptr,i,i,d,d,d,ptr,ctypes.c_uint,i,i];self.lib.render_scene_tile_context_gpu.restype=i
        self.frames = None
        self.chart_loaded=False;self.tile_memory={}
        self.handle=self.lib.gpu_context_create(int(interactive))
        if not self.handle:raise DeviceError('CUDA device initialization failed')
        self.raster_mode=int(raster_mode)
        if self.lib.gpu_context_raster_mode(self.handle,self.raster_mode):self.close();raise ValueError('Choose scatter (0), fixed tiles (1) or compact tiles (2)')
        self.transport_mode=int(transport_mode)
        if self.lib.gpu_context_transport_mode(self.handle,self.transport_mode):self.close();raise ValueError('Choose independent (0), DAG (1) or adaptive transport (2)')
    def transport_stats(self):
        with self.lock:
            data=np.empty(6);code=self.lib.gpu_context_transport_stats(self.handle,data.ctypes.data)
            if code:raise DeviceError('Optical GPU context is closed')
        return dict(zip(('shared_dag','memory_fallback','shared_interface_steps','independent_interface_steps','cached_graphs','event_bytes'),data.tolist()))
    def tile_stats(self):
        data=np.zeros(8)
        with self.lock:
            if not self.handle:raise DeviceError('CUDA context is closed')
            code=self.lib.gpu_context_tile_stats(self.handle,data.ctypes.data)
            if code:raise DeviceError(f'Footprint telemetry failed: {code}')
        result=dict(zip(('valid_footprints','small_footprints','degenerate_footprints','overflow_footprints','tile_entries','tiles','tile_capacity','allocation_fallback'),data.tolist()))
        result['list_storage']='global CSR capacity' if self.raster_mode==2 and not result['allocation_fallback'] else 'capacity per tile'
        return result
    def close(self):
        with self.lock:
            if getattr(self, 'frames', None):
                self.frames.close()
                self.frames = None
            for emitter in getattr(self,'bokeh_scenes',{}).values():emitter.close()
            self.bokeh_scenes={}
            if self.optix_handle:self.lib.scene_destroy(self.optix_handle);self.optix_handle=None
            if self.handle:self.lib.gpu_context_destroy(self.handle);self.handle=None

    def flare_rows_begin(self,rows):
        """Start a frame whose per-path summaries are read once, after its last band."""
        with self.lock:
            code=self.lib.flare_rows_begin_gpu(self.handle,rows)
            if code:raise DeviceError(f'Flare summary allocation failed: {code}')
    def flare_rows_read(self,rows):
        output=np.empty((rows,26))
        with self.lock:
            code=self.lib.flare_rows_read_gpu(self.handle,output.ctypes.data,rows)
            if code:raise DeviceError(f'Flare summary transfer failed: {code}')
        if not np.isfinite(output).all():raise NumericalError('Optical footprint transport failed numerical validation')
        return output
    def flare_bands(self,p,origins,triangles,areas,paths,width,height,colors):
        """Queue a whole flare frame, every band in the same trace launches,
        with deferred summaries. False when the frame needs the per-band path
        (paths without a shared DAG, or physical models with a library that
        cannot hold them for every band)."""
        from .physical_models import physical_data
        from .optics import packed_bands
        # The shared DAG needs mode 1, or mode 2 with at least 32 paths (the native
        # side also checks for polynomial aspheres); others take the per-band path.
        if not self.multiband_flare or not (self.transport_mode==1 or self.transport_mode==2 and len(paths)>=32):return False
        models=[physical_data(p,wavelength) for wavelength in p.wavelengths];meta,layers,flags,source=models[0]
        if flags and (not self.multiband_physics or len(p.wavelengths)>64):return False
        origins=np.ascontiguousarray(origins,dtype=float);triangles=np.ascontiguousarray(triangles,dtype=np.int32);areas=np.ascontiguousarray(areas,dtype=float)
        nodes=np.zeros((len(paths),9),np.int32)
        for index,path in enumerate(paths):validate_path(p,path);nodes[index,0]=len(path);nodes[index,1:len(path)+1]=path
        direction=np.array([p.preview.get('light_x',.1),p.preview.get('light_y',.05),1.]);direction/=np.linalg.norm(direction)
        surfaces=np.ascontiguousarray(np.concatenate(packed_bands(p,p.wavelengths)));wavelengths=np.ascontiguousarray(p.wavelengths,dtype=float);colors=np.ascontiguousarray(colors,dtype=float)
        # Each band's models have the same layout; the banded trace reads them band-major.
        blocks=[np.concatenate([m.ravel(),l.ravel(),src]) for m,l,_,src in models]
        if flags and any(len(m)!=len(meta) or len(l)!=len(layers) for m,l,_,_ in models):return False
        data=np.ascontiguousarray(np.concatenate(blocks) if flags else blocks[0])
        with self.lock:
            if not self.handle:raise DeviceError('Optical GPU context is closed')
            self.set_barrel(p)
            if flags:code=self.lib.gpu_context_band_physics(self.handle,data.ctypes.data,len(blocks[0]),len(blocks),len(meta),len(layers),flags,wavelengths.ctypes.data)
            else:code=self.lib.gpu_context_physics(self.handle,data.ctypes.data,len(data),len(meta),len(layers),flags,p.wavelengths[0])
            if code==801:return False  # models do not fit for every band: use the per-band path
            if code:raise DeviceError(f'Physical model upload failed: {code}')
            code=self.lib.flare_bands_context_gpu(self.handle,surfaces.ctypes.data,len(p.surfaces),len(p.wavelengths),wavelengths.ctypes.data,origins.ctypes.data,len(origins),direction.ctypes.data,p.image_plane(),nodes.ctypes.data,len(nodes),triangles.ctypes.data,areas.ctypes.data,len(triangles),colors.ctypes.data,width,height,p.sensor_width,p.sensor_height)
            if code==801:return False  # cudaErrorNotSupported: use the per-band path
            if code:raise DeviceError(f'cuda footprint rendering failed: {code}')
        return True
    def flare_footprints(self,p,origins,triangles,areas,paths,wavelength,width,height,color,*,backend='cuda',compact=False,resident=False,reset=True,deferred=False):
        from .physical_models import physical_data
        origins=np.ascontiguousarray(origins,dtype=float);triangles=np.ascontiguousarray(triangles,dtype=np.int32);areas=np.ascontiguousarray(areas,dtype=float)
        nodes=np.zeros((len(paths),9),np.int32)
        for index,path in enumerate(paths):validate_path(p,path);nodes[index,0]=len(path);nodes[index,1:len(path)+1]=path
        direction=np.array([p.preview.get('light_x',.1),p.preview.get('light_y',.05),1.]);direction/=np.linalg.norm(direction)
        # Deferred calls queue the band and return; summaries come from flare_rows_read.
        if deferred and not (compact and resident):raise ValueError('Deferred flare summaries need compact resident accumulation')
        s=packed(p,wavelength);color=np.ascontiguousarray(color,dtype=float);image=None if resident else np.empty((height,width,3),np.float32);results=None if deferred else np.empty((len(paths),26) if compact else (len(paths),len(origins),11),float)
        meta,layers,flags,source=physical_data(p,wavelength);data=np.ascontiguousarray(np.concatenate([meta.ravel(),layers.ravel(),source]))
        with self.lock:
            if not self.handle:raise DeviceError('Optical GPU context is closed')
            self.set_barrel(p)
            code=self.lib.gpu_context_physics(self.handle,data.ctypes.data,len(data),len(meta),len(layers),flags,wavelength)
            if code:raise DeviceError(f'Physical model upload failed: {code}')
            if backend=='optix' and self.optix_handle is None:
                dummy=np.array([[0,0,0],[1,0,0],[0,1,0]],np.float32)
                self.optix_handle=self.lib.scene_create(dummy.ctypes.data,3,str(Path(__file__).with_name('query.ptx')).encode())
                if not self.optix_handle:raise DeviceError(self.lib.scene_error().decode(errors='replace'))
            code=self.lib.flare_resident_context_gpu(self.handle,self.optix_handle if backend=='optix' else None,s.ctypes.data,len(s),origins.ctypes.data,len(origins),direction.ctypes.data,p.image_plane(),nodes.ctypes.data,len(nodes),triangles.ctypes.data,areas.ctypes.data,len(triangles),color.ctypes.data,None if resident else image.ctypes.data,None if deferred else results.ctypes.data,width,height,p.sensor_width,p.sensor_height,int(reset),2 if deferred else int(compact))
            if code:raise DeviceError(f'{backend} footprint rendering failed: {code}')
        if deferred:return None,None
        if (image is not None and not np.isfinite(image).all()) or not np.isfinite(results).all() or (not compact and np.any(results[:,:,10]<-1000)):raise NumericalError('Optical footprint transport failed numerical validation')
        return image,results
    def refine_flare(self,p,origins,triangles,areas,paths,wavelength,width,height,color,levels,reset,cancel=None):
        """Native sparse mesh; only split flags and summaries leave the device.

        Unsupported bounds leave the whole frame to the existing host route.
        The callback is held alive for this synchronous native call only.
        """
        if not self.resident_refinement:return None
        from .physical_models import physical_data
        render_dimensions(width,height)
        origins=np.ascontiguousarray(origins,float);triangles=np.ascontiguousarray(triangles,np.int32)
        areas=np.ascontiguousarray(areas,float);color=np.ascontiguousarray(color,float)
        if origins.ndim!=2 or origins.shape[1]!=3 or triangles.ndim!=2 or triangles.shape[1]!=3 or areas.shape!=(len(triangles),) or color.shape!=(3,) or not 1<=levels<=3:
            raise ValueError('Invalid resident refinement arrays or levels')
        nodes=np.zeros((len(paths),9),np.int32)
        for index,path in enumerate(paths):nodes[index,0]=len(path);nodes[index,1:len(path)+1]=path
        output=np.empty((len(paths),29));s=packed(p,wavelength)
        direction=np.array([p.preview.get('light_x',.1),p.preview.get('light_y',.05),1.]);direction/=np.linalg.norm(direction)
        meta,layers,flags,source=physical_data(p,wavelength)
        data=np.ascontiguousarray(np.concatenate([meta.ravel(),layers.ravel(),source]))
        callback=ctypes.CFUNCTYPE(ctypes.c_int)(lambda:int(cancel is not None and cancel.is_set()))
        with self.lock:
            if not self.handle:raise DeviceError('Optical GPU context is closed')
            self.set_barrel(p)
            code=self.lib.gpu_context_physics(self.handle,data.ctypes.data,len(data),len(meta),len(layers),flags,wavelength)
            if code:raise DeviceError(f'Physical model upload failed: {code}')
            code=self.lib.flare_adaptive_context_gpu(self.handle,s.ctypes.data,len(s),origins.ctypes.data,len(origins),direction.ctypes.data,p.image_plane(),nodes.ctypes.data,len(nodes),triangles.ctypes.data,areas.ctypes.data,len(triangles),color.ctypes.data,output.ctypes.data,width,height,p.sensor_width,p.sensor_height,levels,int(reset),callback)
            if code==600 and cancel is not None and cancel.is_set():raise InterruptedError('Flare refinement cancelled')  # cudaErrorNotReady from AD_CANCEL
            if code in (2,801):return None  # bounded allocation / unsupported size
            if code:raise DeviceError(f'CUDA resident refinement failed: {code}')
        if not np.isfinite(output).all() or np.any(output[:,28]):raise NumericalError('Resident refinement failed numerical validation')
        return output
    def flare_production(self,p,origins,triangles,areas,paths,wavelength,width,height,color,levels,settings,reset,cancel=None):
        """Production area route (native resident): parametrized refinement, clipped
        boundary triangles, unknown launch measure and rim segments; 32 summary
        columns per path (40 in extension v2). None when the bounded device workspace cannot hold the
        batch (nothing has been rasterized; the caller retries a smaller batch)."""
        if not getattr(self,'production_flare',False):raise DeviceError('The CUDA library has no production flare route')
        from .physical_models import physical_data
        render_dimensions(width,height)
        origins=np.ascontiguousarray(origins,float);triangles=np.ascontiguousarray(triangles,np.int32)
        areas=np.ascontiguousarray(areas,float);color=np.ascontiguousarray(color,float);settings=np.ascontiguousarray(settings,float)
        if origins.ndim!=2 or origins.shape[1]!=3 or triangles.ndim!=2 or triangles.shape[1]!=3 or areas.shape!=(len(triangles),) or color.shape!=(3,) or settings.shape!=(12,) or not 1<=levels<=12:
            raise ValueError('Invalid production flare arrays or levels')
        nodes=np.zeros((len(paths),9),np.int32)
        for index,path in enumerate(paths):nodes[index,0]=len(path);nodes[index,1:len(path)+1]=path
        output=np.empty((len(paths),40));s=packed(p,wavelength)
        direction=np.array([p.preview.get('light_x',.1),p.preview.get('light_y',.05),1.]);direction/=np.linalg.norm(direction)
        meta,layers,flags,source=physical_data(p,wavelength)
        data=np.ascontiguousarray(np.concatenate([meta.ravel(),layers.ravel(),source]))
        callback=ctypes.CFUNCTYPE(ctypes.c_int)(lambda:int(cancel is not None and cancel.is_set()))
        with self.lock:
            if not self.handle:raise DeviceError('Optical GPU context is closed')
            self.set_barrel(p)
            code=self.lib.gpu_context_physics(self.handle,data.ctypes.data,len(data),len(meta),len(layers),flags,wavelength)
            if code:raise DeviceError(f'Physical model upload failed: {code}')
            code=self.lib.flare_production_v2_context_gpu(self.handle,s.ctypes.data,len(s),origins.ctypes.data,len(origins),direction.ctypes.data,p.image_plane(),nodes.ctypes.data,len(nodes),triangles.ctypes.data,areas.ctypes.data,len(triangles),color.ctypes.data,output.ctypes.data,width,height,p.sensor_width,p.sensor_height,levels,int(reset),callback,settings.ctypes.data)
            if code==600 and cancel is not None and cancel.is_set():raise InterruptedError('Flare cancelled')
            if code in (2,801):return None
            if code:raise DeviceError(f'CUDA production flare failed: {code}')
        if not np.isfinite(output).all() or np.any(output[:,28]):raise NumericalError('Production flare failed numerical validation')
        return output
    def phase_times(self,reset=False):
        """Native adaptive area-map phase wall seconds accumulated since the last reset
        (setup/trace/refine, classify/clip, summary, raster) and call counts; None when
        the library has no timers."""
        if not getattr(self,'phase_timers',False):return None
        out=np.zeros(6)
        with self.lock:self.lib.adaptive_phase_times_gpu(out.ctypes.data,int(reset))
        return {'refine_s':out[0],'classify_clip_s':out[1],'summary_s':out[2],'raster_s':out[3],'calls':int(out[4]),'integral_only_calls':int(out[5])}
    def complete_frame(self, prepared, cancel=None, *, scene=None, samples=None):
        from .device_frame import DeviceFrames
        with self.lock:
            if not self.handle:
                raise DeviceError('Optical GPU context is closed')
            if self.frames is None:
                self.frames = DeviceFrames(self.lib)
            return self.frames.render(prepared, cancel, scene, samples)

    def area_map_batch(self,p,origins,triangles,areas,orders,maps,wavelength,width,height,color,levels,settings,reset,cancel=None,*,texture=None):
        """Point-source area maps (bokeh lights) on the production engine: origins are unit-disk
        launch coordinates; maps[m] = (plane centre x, y, radius, plane z, source x, y, z, emitter
        normal x, y, z, scale, 0). orders[m] is the map's reflection path ([] for direct
        transmission). 40 summary columns per map, as flare_production; None when the bounded
        device workspace cannot hold the batch (nothing has been rasterized).

        texture=(rgb (h, w, 3) >= 0, affine (9,)) rasterizes object-role maps (32 or 64 doubles,
        role 1) with radiance L(texel) x color, texel = A launch + b (affine[0:4] row-major A,
        affine[4:6] b, affine[6:9] constant radiance outside the texel square); the integral of
        bilinear L times the linear transport over each pixel preimage is exact. 64-double maps
        add up to six opaque occluder rectangles perpendicular to z (m[32], m[33 + 5k ..])."""
        if not getattr(self,'area_maps',False):raise DeviceError('The CUDA library has no area-map route')
        from .physical_models import physical_data
        render_dimensions(width,height)
        origins=np.ascontiguousarray(origins,float);triangles=np.ascontiguousarray(triangles,np.int32)
        areas=np.ascontiguousarray(areas,float);color=np.ascontiguousarray(color,float);settings=np.ascontiguousarray(settings,float)
        maps=np.ascontiguousarray(maps,float)
        # 32-double maps carry a role (object area to an aperture target) and need extension v2.
        if maps.ndim==2 and maps.shape[1]==32 and not getattr(self,'area_maps_v2',False):raise DeviceError('The CUDA library has no object-role area maps')
        if texture is not None:
            if not getattr(self,'area_maps_textured',False):raise DeviceError('The CUDA library has no textured object maps (scene descriptor version 2)')
            rgb=np.ascontiguousarray(texture[0],float);affine=np.ascontiguousarray(texture[1],float)
            if rgb.ndim!=3 or rgb.shape[2]!=3 or min(rgb.shape[:2])<2 or affine.shape!=(9,) or not np.isfinite(rgb).all() or not np.isfinite(affine).all() or rgb.min()<0 or affine[6:].min()<0:raise ValueError('Invalid texture or texture affine')
            if maps.ndim!=2 or maps.shape[1] not in (32,64) or np.any(maps[:,31]!=1):raise ValueError('Textured maps must be object-role maps of 32 or 64 doubles')
        elif maps.ndim==2 and maps.shape[1]==64:raise ValueError('64-double maps need a texture')
        if maps.ndim == 2 and maps.shape[1] == 35 and not getattr(self, 'area_maps_colored', False):
            raise DeviceError('The CUDA library has no per-map colour support')
        if origins.ndim!=2 or origins.shape[1]!=3 or triangles.ndim!=2 or triangles.shape[1]!=3 or areas.shape!=(len(triangles),) or color.shape!=(3,) or settings.shape!=(12,) or maps.ndim!=2 or maps.shape[0]!=len(orders) or maps.shape[1] not in (12,32,35,64) or not 1<=levels<=12:
            raise ValueError('Invalid area-map arrays or levels')
        nodes=np.zeros((len(orders),9),np.int32)
        for index,path in enumerate(orders):nodes[index,0]=len(path);nodes[index,1:len(path)+1]=path
        output=np.empty((len(orders),40));s=packed(p,wavelength);direction=np.array([0.,0.,1.])
        meta,layers,flags,source=physical_data(p,wavelength)
        data=np.ascontiguousarray(np.concatenate([meta.ravel(),layers.ravel(),source]))
        callback=ctypes.CFUNCTYPE(ctypes.c_int)(lambda:int(cancel is not None and cancel.is_set()))
        with self.lock:
            if not self.handle:raise DeviceError('Optical GPU context is closed')
            self.set_barrel(p)
            code=self.lib.gpu_context_physics(self.handle,data.ctypes.data,len(data),len(meta),len(layers),flags,wavelength)
            if code:raise DeviceError(f'Physical model upload failed: {code}')
            arguments=(self.handle,s.ctypes.data,len(s),origins.ctypes.data,len(origins),direction.ctypes.data,p.image_plane(),nodes.ctypes.data,len(nodes),triangles.ctypes.data,areas.ctypes.data,len(triangles),color.ctypes.data,output.ctypes.data,width,height,p.sensor_width,p.sensor_height,levels,int(reset),callback,settings.ctypes.data,maps.ctypes.data)
            if texture is not None:code=self.lib.area_maps_textured_context_gpu(*arguments,rgb.ctypes.data,rgb.shape[1],rgb.shape[0],affine.ctypes.data,maps.shape[1])
            elif maps.shape[1] == 35:
                code = self.lib.area_maps_colored_context_gpu(*arguments)
            else:code=(self.lib.area_maps_v2_context_gpu if maps.shape[1]==32 else self.lib.area_maps_context_gpu)(*arguments)
            if code==600 and cancel is not None and cancel.is_set():raise InterruptedError('Bokeh cancelled')
            if code in (2,801):return None
            if code:raise DeviceError(f'CUDA area maps failed: {code}')
        if not np.isfinite(output).all() or np.any(output[:,28]):raise NumericalError('Area maps failed numerical validation')
        return output
    def area_integral_batch(self,p,origins,triangles,areas,orders,maps,wavelength,levels,settings,cancel=None,*,endpoint=False):
        """Integral-only area maps (32-double maps, roles 0/1/2): 44 summary columns per map
        (full power 22, moments, unknown 29, caps 32..39, all-valid landing extrema 40..43);
        no frame or raster. endpoint selects the camera source contract for reverse (role 2)
        maps. None when the bounded device workspace cannot hold the batch."""
        if not getattr(self,'area_integrals',False):raise DeviceError('The CUDA library has no integral-only area maps')
        from .physical_models import physical_data
        origins=np.ascontiguousarray(origins,float);triangles=np.ascontiguousarray(triangles,np.int32)
        areas=np.ascontiguousarray(areas,float);settings=np.ascontiguousarray(settings,float);maps=np.ascontiguousarray(maps,float)
        if origins.ndim!=2 or origins.shape[1]!=3 or triangles.ndim!=2 or triangles.shape[1]!=3 or areas.shape!=(len(triangles),) or settings.shape!=(12,) or maps.shape!=(len(orders),32) or not 1<=levels<=12:
            raise ValueError('Invalid integral area-map arrays or levels')
        nodes=np.zeros((len(orders),9),np.int32)
        for index,path in enumerate(orders):nodes[index,0]=len(path);nodes[index,1:len(path)+1]=path
        output=np.empty((len(orders),44));s=packed(p,wavelength);direction=np.array([0.,0.,1.]);color=np.zeros(3)
        meta,layers,flags,source=physical_data(p,wavelength,endpoint)
        data=np.ascontiguousarray(np.concatenate([meta.ravel(),layers.ravel(),source]))
        callback=ctypes.CFUNCTYPE(ctypes.c_int)(lambda:int(cancel is not None and cancel.is_set()))
        with self.lock:
            if not self.handle:raise DeviceError('Optical GPU context is closed')
            self.set_barrel(p)
            code=self.lib.gpu_context_physics(self.handle,data.ctypes.data,len(data),len(meta),len(layers),flags,wavelength)
            if code:raise DeviceError(f'Physical model upload failed: {code}')
            code=self.lib.area_integrals_context_gpu(self.handle,s.ctypes.data,len(s),origins.ctypes.data,len(origins),direction.ctypes.data,p.image_plane(),nodes.ctypes.data,len(nodes),triangles.ctypes.data,areas.ctypes.data,len(triangles),color.ctypes.data,output.ctypes.data,1,1,1.,1.,levels,1,callback,settings.ctypes.data,maps.ctypes.data)
            if code==600 and cancel is not None and cancel.is_set():raise InterruptedError('Integration cancelled')
            if code in (2,801):return None
            if code:raise DeviceError(f'CUDA integral area maps failed: {code}')
        if not np.isfinite(output[:,:40]).all() or np.any(output[:,28]):raise NumericalError('Integral area maps failed numerical validation')
        return output
    def frame_read(self,width,height):
        render_dimensions(width,height);output=np.empty((height,width,3),np.float32)
        with self.lock:
            code=self.lib.frame_read_context_gpu(self.handle,output.ctypes.data,width,height)
            if code:raise DeviceError(f'Flare frame transfer failed: {code}')
        if not np.isfinite(output).all():raise NumericalError('Flare accumulation returned nonfinite pixels')
        return output
    def fast_traced(self,models,data,scene,width,height,physical_width):
        render_dimensions(width,height);output=np.empty((height,width,3),np.float32)
        with self.lock:
            if not self.handle:raise DeviceError('CUDA context is closed')
            if scene==0 and not self.chart_loaded:
                chart=chart_pixels();code=self.lib.gpu_context_chart(self.handle,chart.ctypes.data,chart.shape[1],chart.shape[0])
                if code:raise DeviceError(f'CUDA chart upload error {code}')
                self.chart_loaded=True
            code=self.lib.fast_grid_context_gpu(self.handle,data.ctypes.data,models.shape[0],models.shape[1],models.shape[3],models.shape[2],scene,output.ctypes.data,width,height,physical_width)
            if code:raise DeviceError(f'CUDA sampled footprint raster error {code}')
        if not np.isfinite(output).all():raise NumericalError('CUDA sampled footprint returned invalid pixels')
        return output
    def flare_vertices(self,p,origins,nodes,wavelength,backend='cuda',cancel=None):
        from .physical_models import physical_data
        from .pupil_sampling import batch_slices
        origins=np.ascontiguousarray(origins,dtype=float);nodes=np.ascontiguousarray(nodes,dtype=np.int32)
        if origins.ndim!=2 or origins.shape[1]!=3 or nodes.shape!=(len(origins),9):raise ValueError('Invalid adaptive flare vertices')
        output=np.empty((len(origins),11));s=packed(p,wavelength)
        meta,layers,flags,source=physical_data(p,wavelength);data=np.ascontiguousarray(np.concatenate([meta.ravel(),layers.ravel(),source]))
        direction=np.array([p.preview.get('light_x',.1),p.preview.get('light_y',.05),1.]);direction/=np.linalg.norm(direction)
        max_order=int(nodes[:,0].max(initial=2));capacity=len(s)*(max_order+2)+4
        maximum=min(600000,48*1024*1024//(capacity*14*8)) if flags else 600000
        with self.lock:
            if not self.handle:raise DeviceError('Optical GPU context is closed')
            self.set_barrel(p);code=self.lib.gpu_context_physics(self.handle,data.ctypes.data,len(data),len(meta),len(layers),flags,wavelength)
            if code:raise DeviceError(f'Physical model upload failed: {code}')
            if backend=='optix' and self.optix_handle is None:
                dummy=np.array([[0,0,0],[1,0,0],[0,1,0]],np.float32)
                self.optix_handle=self.lib.scene_create(dummy.ctypes.data,3,str(Path(__file__).with_name('query.ptx')).encode())
                if not self.optix_handle:raise DeviceError(self.lib.scene_error().decode(errors='replace'))
            for tile in batch_slices(len(origins),cancel,min(8192,maximum),max_size=maximum):
                code=self.lib.flare_vertices_context_gpu(self.handle,self.optix_handle if backend=='optix' else None,s.ctypes.data,len(s),origins[tile].ctypes.data,nodes[tile].ctypes.data,tile.stop-tile.start,direction.ctypes.data,p.image_plane(),output[tile].ctypes.data)
                if code:raise DeviceError(f'{backend} adaptive flare trace failed: {code}')
        if not np.isfinite(output).all() or np.any(output[:,10]<-1000):raise NumericalError('Adaptive optical transport failed numerical validation')
        return output
    def bokeh_reconstruct(self,bands,z,bounds,pixels):
        render_dimensions(pixels,pixels)
        # Pack once per immutable bundle, never on a sensor/exposure edit.
        identity=tuple(id(b) for b in bands)
        first=bands[0];barrel=first['barrel'];bounds=np.ascontiguousarray(bounds,float);output=np.empty((pixels,pixels,3),np.float32)
        with self.lock:
            if not self.handle:raise DeviceError('Optical GPU context is closed')
            if getattr(self,'_bokeh_identity',None)!=identity:
                self._bokeh_bands=bands;self._bokeh_identity=identity
                self._bokeh_exit=np.ascontiguousarray([b['all_rays'] for b in bands],float)
                self._bokeh_params=np.ascontiguousarray([[b['exit_index'],b['exit_absorption']] for b in bands],float)
                self._bokeh_colors=np.ascontiguousarray([b['spectral_weight'] for b in bands],float)
            code=self.lib.bokeh_reconstruct_context_gpu(self.handle,self._bokeh_exit.ctypes.data,len(first['all_rays']),len(bands),first['triangles'].ctypes.data,first['areas'].ctypes.data,len(first['areas']),self._bokeh_params.ctypes.data,self._bokeh_colors.ctypes.data,barrel.ctypes.data,len(barrel),float(z),bounds.ctypes.data,output.ctypes.data,pixels)
            if code:raise DeviceError(f'Bokeh reconstruction failed: {code}')
        if not np.isfinite(output).all():raise NumericalError('Bokeh reconstruction returned invalid pixels')
        return output

    def raster_footprints(self,p,rays,triangles,areas,color,width,height):
        if self.production_raster_version<2 or self.production_frame_bits!=64:
            raise DeviceError('GPU library lacks the checked linear-power area raster; rebuild the native renderer')
        render_dimensions(width,height);rays=np.ascontiguousarray(rays,dtype=float);triangles=np.ascontiguousarray(triangles,dtype=np.int32);areas=np.ascontiguousarray(areas,dtype=float);color=np.ascontiguousarray(color,dtype=float)
        if rays.ndim!=2 or rays.shape[1]!=11 or triangles.ndim!=2 or triangles.shape[1]!=3 or len(areas)!=len(triangles) or color.shape!=(3,):raise ValueError('Invalid adaptive footprint raster arrays')
        output=np.empty((height,width,3),np.float32)
        with self.lock:
            if not self.handle:raise DeviceError('Optical GPU context is closed')
            code=self.lib.raster_footprints_context_gpu(self.handle,rays.ctypes.data,len(rays),triangles.ctypes.data,areas.ctypes.data,len(areas),color.ctypes.data,output.ctypes.data,width,height,p.sensor_width,p.sensor_height)
            if code:raise DeviceError(f'Adaptive footprint raster failed: {code}')
        if not np.isfinite(output).all():raise NumericalError('Adaptive raster returned invalid pixels')
        return output
    def __del__(self):
        handle=getattr(self,'handle',None);optix=getattr(self,'optix_handle',None)
        if not (handle or optix):return
        try:
            from .services.resources import adopt_orphan
            lib=self.lib;emitters=list(getattr(self,'bokeh_scenes',{}).values())
            frames = getattr(self, 'frames', None)
            def release():
                if frames:
                    frames.close()
                for emitter in emitters:emitter.close()
                if optix:lib.scene_destroy(optix)
                if handle:lib.gpu_context_destroy(handle)
            adopt_orphan(release)
        except Exception:pass
    def stats(self):
        with self.lock:
            if not self.handle:raise DeviceError('CUDA context is closed')
            data=np.zeros(2,dtype=np.uint64);self.lib.gpu_context_stats(self.handle,data.ctypes.data)
            return dict(allocations=int(data[0]),surface_uploads=int(data[1]))
    def set_barrel(self,p):
        from .barrel import packed_barrel
        b=packed_barrel(p);code=self.lib.gpu_context_barrel(self.handle,b.ctypes.data,len(b))
        if code:raise DeviceError(f'CUDA barrel upload error {code}')
    def telemetry(self):
        with self.lock:
            data=np.empty(7);code=self.lib.gpu_context_telemetry(self.handle,data.ctypes.data)
            if code:raise DeviceError('CUDA context is closed or invalid')
            return dict(zip(('device_bytes','peak_device_bytes','pinned_bytes','last_device_batch_ms','trace_ms','raster_ms','download_ms'),data.tolist()))
    def _trace(self,s,o,d,plane,ghost,reverse,nodes,p=None,cancel=None):
        r=np.empty((len(o),9))
        if not len(o):return r
        with self.lock:
            if not self.handle:raise DeviceError('CUDA context is closed')
            if p is not None:self.set_barrel(p)
            from .pupil_sampling import batch_slices
            for tile in batch_slices(len(o),cancel,128,max_size=8192):
                code=self.lib.trace_context_gpu(self.handle,s.ctypes.data,len(s),o[tile].ctypes.data,d[tile].ctypes.data,plane,*ghost,int(reverse),nodes.ctypes.data,len(nodes),r[tile].ctypes.data,len(o[tile]))
                if code:raise DeviceError(f'CUDA trace error {code}')
        return r
    def huygens(self,rays,targets,k,cancel=None):
        rays=np.ascontiguousarray(rays,dtype=float);targets=np.ascontiguousarray(targets,dtype=float)
        if rays.ndim!=2 or rays.shape[1] not in (9,10) or not len(rays) or targets.ndim!=2 or targets.shape[1]!=3 or not np.isfinite(rays).all() or not np.isfinite(targets).all() or not np.isfinite(k):raise ValueError('Invalid Huygens ray/target arrays')
        result=np.empty(len(targets))
        with self.lock:
            if not self.handle:raise DeviceError('CUDA context is closed')
            from .pupil_sampling import batch_slices
            for indices in batch_slices(len(targets),cancel,128,max_size=4096,min_size=128):
                tile=targets[indices];out=result[indices]
                fn=self.lib.huygens_complex_context_gpu if rays.shape[1]==10 else self.lib.huygens_context_gpu
                code=fn(self.handle,rays.ctypes.data,len(rays),tile.ctypes.data,len(tile),k,out.ctypes.data)
                if code:raise DeviceError(f'CUDA diffraction error {code}')
        return result
    def aim(self,s,xy,stop,source,infinite,launch,cancel=None):
        result=np.empty((len(xy),9))
        with self.lock:
            if not self.handle:raise DeviceError('CUDA context is closed')
            from .pupil_sampling import batch_slices
            for tile in batch_slices(len(xy),cancel,32):
                code=self.lib.aim_context_gpu(self.handle,s.ctypes.data,len(s),xy[tile].ctypes.data,stop,source.ctypes.data,int(infinite),launch,result[tile].ctypes.data,len(xy[tile]))
                if code:raise DeviceError(f'CUDA aiming error {code}')
        return result
    def seedmap(self,s,origins,stop,source,infinite,physical=False,cancel=None):
        origins=np.ascontiguousarray(origins,dtype=float);source=np.ascontiguousarray(source,dtype=float);result=np.empty((len(origins),5))
        if origins.ndim!=2 or origins.shape[1]!=3 or source.shape!=(3,):raise ValueError('Invalid reachability map arrays')
        with self.lock:
            if not self.handle:raise DeviceError('CUDA context is closed')
            from .pupil_sampling import batch_slices
            for tile in batch_slices(len(origins),cancel,256,max_size=4096,min_size=64):
                code=self.lib.forward_seedmap_context_gpu(self.handle,s.ctypes.data,len(s),origins[tile].ctypes.data,len(origins[tile]),stop,source.ctypes.data,int(infinite),int(physical),result[tile].ctypes.data)
                if code:raise DeviceError(f'CUDA reachability map error {code}')
        return result
    def seedmap_multi(self,sets,origins,condition,surface_set,sources,physical,stop,infinite,cancel=None):
        """seedmap for several conditions at once: origin i uses condition
        condition[i], whose surface set, source and physical flag are given per
        condition. Each row equals the single-condition seedmap's row."""
        sets=np.ascontiguousarray(sets,dtype=float);origins=np.ascontiguousarray(origins,dtype=float);condition=np.ascontiguousarray(condition,dtype=np.int32)
        surface_set=np.ascontiguousarray(surface_set,dtype=np.int32);sources=np.ascontiguousarray(sources,dtype=float);physical=np.ascontiguousarray(physical,dtype=np.int32)
        from .optical_layout import SURFACE_STRIDE
        if sets.ndim!=3 or sets.shape[2]!=SURFACE_STRIDE or origins.ndim!=2 or origins.shape[1]!=3 or condition.shape!=(len(origins),) or surface_set.ndim!=1 or sources.shape!=(len(surface_set),3) or physical.shape!=surface_set.shape:raise ValueError('Invalid multi-condition reachability arrays')
        result=np.empty((len(origins),5))
        with self.lock:
            if not self.handle:raise DeviceError('CUDA context is closed')
            from .pupil_sampling import batch_slices
            for tile in batch_slices(len(origins),cancel,1024,max_size=16384,min_size=256):
                code=self.lib.forward_seedmap_multi_context_gpu(self.handle,sets.ctypes.data,sets.shape[1],len(sets),origins[tile].ctypes.data,condition[tile].ctypes.data,len(origins[tile]),len(surface_set),surface_set.ctypes.data,sources.ctypes.data,physical.ctypes.data,stop,int(infinite),result[tile].ctypes.data)
                if code:raise DeviceError(f'CUDA reachability map error {code}')
        return result
    def aim_candidates_multi(self,sets,xy,condition,surface_set,sources,launches,stop,infinite,seeds,cancel=None):
        """aim_candidates for several conditions at once; each target's row
        equals the single-condition call's row."""
        sets=np.ascontiguousarray(sets,dtype=float);xy=np.ascontiguousarray(xy,dtype=float);condition=np.ascontiguousarray(condition,dtype=np.int32);seeds=np.ascontiguousarray(seeds,dtype=float)
        surface_set=np.ascontiguousarray(surface_set,dtype=np.int32);sources=np.ascontiguousarray(sources,dtype=float);launches=np.ascontiguousarray(launches,dtype=float)
        from .optical_layout import SURFACE_STRIDE
        if sets.ndim!=3 or sets.shape[2]!=SURFACE_STRIDE or xy.ndim!=2 or xy.shape[1]!=2 or condition.shape!=(len(xy),) or seeds.ndim!=3 or seeds.shape[2]!=4 or seeds.shape[1]>32 or len(seeds)!=len(xy) or surface_set.ndim!=1 or sources.shape!=(len(surface_set),3) or launches.shape!=surface_set.shape:raise ValueError('Invalid multi-condition aiming arrays')
        result=np.empty((len(xy),9))
        with self.lock:
            if not self.handle:raise DeviceError('CUDA context is closed')
            from .pupil_sampling import batch_slices
            for tile in batch_slices(len(xy),cancel,256,max_size=2048,min_size=64):
                code=self.lib.aim_candidates_multi_context_gpu(self.handle,sets.ctypes.data,sets.shape[1],len(sets),xy[tile].ctypes.data,condition[tile].ctypes.data,len(xy[tile]),len(surface_set),surface_set.ctypes.data,sources.ctypes.data,launches.ctypes.data,stop,int(infinite),seeds[tile].ctypes.data,seeds.shape[1],result[tile].ctypes.data)
                if code:raise DeviceError(f'CUDA branch aiming error {code}')
        return result
    def aim_candidates(self,s,xy,stop,source,infinite,launch,seeds,cancel=None):
        result=np.empty((len(xy),9));seeds=np.ascontiguousarray(seeds)
        with self.lock:
            if not self.handle:raise DeviceError('CUDA context is closed')
            from .pupil_sampling import batch_slices
            # Keep enough independent targets in flight even when a complex
            # candidate solve exceeds the cooperative 8 ms scheduling target.
            for tile in batch_slices(len(xy),cancel,64,max_size=256,min_size=64):
                code=self.lib.aim_candidates_context_gpu(self.handle,s.ctypes.data,len(s),xy[tile].ctypes.data,stop,source.ctypes.data,int(infinite),launch,seeds[tile].ctypes.data,seeds.shape[1],result[tile].ctypes.data,len(xy[tile]))
                if code:raise DeviceError(f'CUDA branch aiming error {code}')
        return result
    def trace_weighted(self,p,s,o,d,plane,wavelength,reverse=False,path=(),cancel=None,endpoint=False):
        from .physical_models import physical_data,ModelDataError
        meta,layers,flags,source=physical_data(p,wavelength,endpoint)
        data=np.concatenate([meta.ravel(),layers.ravel(),source]);nodes=np.ascontiguousarray(path,dtype=np.int32)
        output=np.empty((len(o),11));transport=np.empty((len(o),12))
        with self.lock:
            if not self.handle:raise DeviceError('CUDA context is closed')
            self.set_barrel(p)
            code=self.lib.gpu_context_physics(self.handle,data.ctypes.data,len(data),len(meta),len(layers),flags,wavelength)
            if code:raise DeviceError(f'CUDA physical model upload error {code}')
            from .pupil_sampling import batch_slices
            maximum=max(1,min(8192,96*1024*1024//((len(s)*(len(nodes)+2)+4)*14*8)))
            for tile in batch_slices(len(o),cancel,min(2048,maximum),max_size=maximum):
                code=self.lib.trace_weighted_context_gpu(self.handle,s.ctypes.data,len(s),o[tile].ctypes.data,d[tile].ctypes.data,plane,nodes.ctypes.data,len(nodes),int(reverse),output[tile].ctypes.data,transport[tile].ctypes.data,len(o[tile]))
                if code:raise DeviceError(f'CUDA physical trace error {code}')
        if np.any(output[:,10]<-1000) or not np.isfinite(transport).all():raise ModelDataError('CUDA physical transport failed energy/finite-value validation')
        jones=np.ascontiguousarray(transport[:,:8]).view(np.complex128).reshape(-1,2,2)
        return output,jones,transport[:,8:].copy()
    def _irradiance_models(self,p,wavelength,endpoint=False):
        from .physical_models import physical_data
        meta,layers,flags,source=physical_data(p,wavelength,endpoint)
        data=np.ascontiguousarray(np.concatenate([meta.ravel(),layers.ravel(),source]))
        self.set_barrel(p)
        code=self.lib.gpu_context_physics(self.handle,data.ctypes.data,len(data),len(meta),len(layers),flags,wavelength)
        if code:raise DeviceError(f'CUDA physical model upload error {code}')
    def trace_irradiance(self,p,s,o,d,plane,wavelength,reverse=False,cancel=None,endpoint=False):
        """FP64 geometry/irradiance without an event tape or unused Jones export.
        endpoint: camera measurement contract for a polarized source (physical_data)."""
        from .pupil_sampling import batch_slices
        o,d=ray_arrays(o,d);output=np.empty((len(o),11))
        with self.lock:
            if not self.handle:raise DeviceError('CUDA context is closed')
            self._irradiance_models(p,wavelength,endpoint)
            for tile in batch_slices(len(o),cancel,8192,max_size=32768,memory=self.tile_memory.setdefault('irradiance',{})):
                code=self.lib.trace_irradiance_context_gpu(self.handle,s.ctypes.data,len(s),o[tile].ctypes.data,d[tile].ctypes.data,plane,int(reverse),output[tile].ctypes.data,tile.stop-tile.start)
                if code:raise DeviceError(f'CUDA irradiance trace error {code}')
        if not np.isfinite(output).all() or np.any(output[:,10]<-1000):raise NumericalError('CUDA incremental physical transport failed validation')
        return output
    def batched_bands(self,p,wavelengths,feature):
        """Whether these bands may share launches through the batched call named
        by feature: the library has it, there are at most 64 bands, and physical
        models, if any, can be held for every band."""
        from .physical_models import physical_data
        if not getattr(self,feature,False) or len(wavelengths)>64:return False
        return self.multiband_physics or not any(physical_data(p,wavelength)[2] for wavelength in wavelengths)
    def _band_models(self,p,wavelengths,endpoint=False):
        """Upload the physical models of these bands for a batched call (one
        band's state when there are none). False when their layouts differ.
        The caller holds the lock."""
        from .physical_models import physical_data
        models=[physical_data(p,wavelength,endpoint) for wavelength in wavelengths];meta,layers,flags,_=models[0]
        if not flags:self._irradiance_models(p,wavelengths[0],endpoint);return True
        if any(len(m)!=len(meta) or len(l)!=len(layers) for m,l,_,_ in models):return False
        data=np.ascontiguousarray(np.concatenate([np.concatenate([m.ravel(),l.ravel(),src]) for m,l,_,src in models]));bands=np.ascontiguousarray(wavelengths,dtype=float)
        self.set_barrel(p)
        code=self.lib.gpu_context_band_physics(self.handle,data.ctypes.data,len(data)//len(models),len(models),len(meta),len(layers),flags,bands.ctypes.data)
        if code==801:return False  # cudaErrorNotSupported: models do not fit for every band
        if code:raise DeviceError(f'CUDA physical model upload error {code}')
        return True
    def trace_irradiance_bands(self,p,surfaces,wavelengths,o,d,plane,reverse=False,cancel=None,endpoint=False):
        """trace_irradiance for several bands in shared launches: every band
        traces the origins o, with its own directions in d (band-major). None
        when the library or the frame needs per-band calls (more than 64
        bands, or physical models the library cannot hold for every band)."""
        from .pupil_sampling import batch_slices
        if not self.batched_bands(p,wavelengths,'multiband_irradiance'):return None
        bands=len(surfaces);band_rays=len(o)
        if band_rays<1 or len(d)!=band_rays*bands:raise ValueError('Every band needs one direction per origin')
        o=np.ascontiguousarray(o,dtype=float);d=np.ascontiguousarray(d,dtype=float)
        if o.shape!=(band_rays,3) or d.shape!=(len(d),3) or not np.isfinite(o).all() or not np.isfinite(d).all():raise ValueError('Invalid ray arrays')
        s=np.ascontiguousarray(np.concatenate(surfaces));count=len(surfaces[0]);output=np.empty((len(d),11))
        with self.lock:
            if not self.handle:raise DeviceError('CUDA context is closed')
            if not self._band_models(p,wavelengths,endpoint):return None
            for tile in batch_slices(len(d),cancel,8192,max_size=32768,memory=self.tile_memory.setdefault('irradiance',{})):
                code=self.lib.trace_irradiance_bands_context_gpu(self.handle,s.ctypes.data,count,bands,o.ctypes.data,d[tile].ctypes.data,plane,int(reverse),output[tile].ctypes.data,tile.stop-tile.start,band_rays,tile.start)
                if code==801:return None  # cudaErrorNotSupported: trace band by band
                if code:raise DeviceError(f'CUDA irradiance trace error {code}')
        if not np.isfinite(output).all() or np.any(output[:,10]<-1000):raise NumericalError('CUDA incremental physical transport failed validation')
        return output
    def calibrate_pupil(self,p,s,wavelength,geometry,cancel=None):
        geometry=np.ascontiguousarray(geometry,float)
        if geometry.shape!=(117,14) or not np.isfinite(geometry).all():raise ValueError('Invalid pupil cone grid')
        output=np.empty((1521,15));edges=np.empty((117,12));counts=np.zeros(2,np.uint64)
        if cancel is not None and cancel.is_set():raise InterruptedError('Pupil calibration cancelled')
        with self.lock:
            if not self.handle:raise DeviceError('CUDA context is closed')
            self._irradiance_models(p,wavelength,True)
            code=self.lib.pupil_calibration_context_gpu(self.handle,s.ctypes.data,len(s),geometry.ctypes.data,output.ctypes.data,edges.ctypes.data,counts.ctypes.data)
            if code:raise DeviceError(f'CUDA pupil calibration error {code}')
        if cancel is not None and cancel.is_set():raise InterruptedError('Pupil calibration cancelled')
        if not np.isfinite(output).all() or not np.isfinite(edges).all() or np.any(output[:,14]<-1000):raise NumericalError('CUDA pupil calibration failed physical validation')
        return output[:,:3].copy(),output[:,3].copy(),output[:,4:].copy(),edges,counts
    def calibrate_pupil_bands(self,p,surfaces,wavelengths,geometries,cancel=None):
        """calibrate_pupil for several bands in the same launches. None when the
        library or the frame needs the per-band path (see batched_bands)."""
        if not self.batched_bands(p,wavelengths,'multiband_calibration'):return None
        geometry=np.ascontiguousarray(np.stack(geometries),float);bands=len(geometry)
        if geometry.shape!=(bands,117,14) or not np.isfinite(geometry).all():raise ValueError('Invalid pupil cone grid')
        surfaces=np.ascontiguousarray(np.concatenate(surfaces));count=len(surfaces)//bands
        output=np.empty((bands,1521,15));edges=np.empty((bands,117,12));counts=np.zeros((bands,2),np.uint64)
        if cancel is not None and cancel.is_set():raise InterruptedError('Pupil calibration cancelled')
        with self.lock:
            if not self.handle:raise DeviceError('CUDA context is closed')
            if not self._band_models(p,wavelengths,True):return None
            code=self.lib.pupil_calibration_bands_context_gpu(self.handle,surfaces.ctypes.data,count,bands,geometry.ctypes.data,output.ctypes.data,edges.ctypes.data,counts.ctypes.data)
            if code==801:return None  # cudaErrorNotSupported: calibrate band by band
            if code:raise DeviceError(f'CUDA pupil calibration error {code}')
        if cancel is not None and cancel.is_set():raise InterruptedError('Pupil calibration cancelled')
        if not np.isfinite(output).all() or not np.isfinite(edges).all() or np.any(output[:,:,14]<-1000):raise NumericalError('CUDA pupil calibration failed physical validation')
        return [(output[b,:,:3].copy(),output[b,:,3].copy(),output[b,:,4:].copy(),edges[b].copy(),counts[b].copy()) for b in range(bands)]
    def render_scene(self,p,scene,width,height,sample,cancel=None,diagnostics=False,warnings=None):
        from .pupil_sampling import prepare_importance,device_proposal,batch_slices
        render_dimensions(width,height);s=packed(p,p.wavelengths[sample%len(p.wavelengths)])
        prepare_importance(p,s,p.wavelengths[sample%len(p.wavelengths)],cancel);proposal,radial,bound,report=device_proposal(p,s)
        output=np.empty((height,width,3),np.float32)
        settings=np.array([p.preview.get('subject_x',0),p.preview.get('subject_y',0),-p.preview['distance'],p.preview.get('subject_scale',1),np.deg2rad(p.preview.get('subject_rotation_y',0)),p.preview.get('environment_strength',.15),p.preview.get('light_intensity',.85),p.preview.get('light_x',.1),p.preview.get('light_y',.05),1.],float)
        if not np.isfinite(settings).all() or settings[3]<=0:raise ValueError('Invalid scene pose/light settings')
        with self.lock,scene.lock:
            if not self.handle or scene.closed or not scene.handle:raise RuntimeError('Render session or scene is closed')
            self.set_barrel(p)
            # Like the lens-only path, tiles resume from the size the last sample
            # reached; the scene's ray buffers allow up to 838,860 rays per call.
            for tile in batch_slices(width*height,cancel,128,max_size=min(width*height,524288),memory=self.tile_memory.setdefault('scene',{})):
                code=self.lib.render_scene_tile_context_gpu(self.handle,scene.handle,s.ctypes.data,len(s),proposal.ctypes.data,report.get('proposal_bins',len(proposal)//2),radial,report.get('proposal_fields',1),bound,output.ctypes.data,width,height,p.image_plane(),p.sensor_width,p.sensor_height,settings.ctypes.data,sample,tile.start,tile.stop)
                if code:raise DeviceError(f'OptiX device render error {code}: '+scene.lib.scene_error().decode(errors='replace'))
        if not np.isfinite(output).all():raise NumericalError('OptiX returned non-finite image data')
        status=np.where(output[:,:,0]<0,-output[:,:,0],0).astype(int)
        if np.any((status<0)|(status>12)):raise NumericalError('OptiX returned an invalid ray diagnostic')
        output[status!=0]=0
        output*=spectral_weights(p.wavelengths)[sample%len(p.wavelengths)]
        report={**ray_status_summary(status.ravel()),**report,'model_warnings':warnings or [],'native_abi':_core.ABI_VERSION,'sample':sample,'backend':'CUDA / OptiX device rendering','estimate':False}
        return (output,report) if diagnostics else output
    def trace_diagnostic(self,s,o,d,plane=float('nan'),reverse=False,p=None,cancel=None):
        o,d=ray_arrays(o,d)
        result=np.empty((len(o),11))
        with self.lock:
            if not self.handle:raise DeviceError('CUDA context is closed')
            if p is not None:self.set_barrel(p)
            from .pupil_sampling import batch_slices
            for t in batch_slices(len(o),cancel,128,max_size=8192):
                code=self.lib.trace_diagnostic_context_gpu(self.handle,s.ctypes.data,len(s),o[t].ctypes.data,d[t].ctypes.data,plane,int(reverse),result[t].ctypes.data,len(o[t]))
                if code:raise DeviceError(f'CUDA diagnostic trace error {code}')
        if not np.isfinite(result).all() or np.any((result[:,9]<0)|(result[:,9]>12)|(result[:,9]!=np.floor(result[:,9]))):raise NumericalError('CUDA diagnostic data failed finite/status validation')
        return result
    def trace_path(self,p,origins,directions,path,wavelength=.5875618,s=None):
        from .physical_models import thermal_project,weighting_enabled
        p=thermal_project(p)
        o,d=ray_arrays(origins,directions);validate_path(p,path);s=packed(p,wavelength) if s is None else s
        if weighting_enabled(p):return self.trace_weighted(p,s,o,d,p.image_plane(),wavelength,path=path)[0][:,:9]
        return self._trace(s,o,d,p.image_plane(),(-1,-1),False,np.ascontiguousarray(path,dtype=np.int32),p)
    def trace(self,p,origins,directions,wavelength=.5875618,image=True,ghost=(-1,-1),reverse=False):
        from .physical_models import thermal_project,weighting_enabled
        p=thermal_project(p)
        o,d=ray_arrays(origins,directions);pair=ghost_indices(p,ghost);plane=image_coordinate(p,image);s=packed(p,wavelength)
        if weighting_enabled(p):return self.trace_weighted(p,s,o,d,plane,wavelength,reverse,[pair[1],pair[0]] if pair!=(-1,-1) else [])[0][:,:9]
        return self._trace(s,o,d,plane,pair,reverse,np.empty(0,dtype=np.int32),p)
    def _band_state(self,prepared,warnings,wavelength,cancel=None,*,surfaces=None):
        """Everything a resident Reference sample needs that depends only on
        the project and band, prepared once per batch and band."""
        from .pupil_sampling import device_proposal,prepare_importance
        from .physical_models import physical_data
        s=packed(prepared,wavelength) if surfaces is None else surfaces;prepare_importance(prepared,s,wavelength,cancel,gpu=self)
        meta,layers,flags,source=physical_data(prepared,wavelength,True)
        return {'project':prepared,'warnings':warnings,'s':s,'proposal':device_proposal(prepared,s),
                'physics':(np.ascontiguousarray(np.concatenate([meta.ravel(),layers.ravel(),source])),len(meta),len(layers),flags)}
    def render(self,p,width=640,height=400,sample=0,diagnostics=False,cancel=None,_resident=None):
        started=time.perf_counter()
        from .physical_models import render_project,weighting_enabled
        state=_resident[2] if _resident is not None and len(_resident)>2 else None
        p,warnings=(state['project'],state['warnings']) if state else render_project(p)
        if weighting_enabled(p) and p.preview.get('sampler','direct_solid_angle')!='direct_solid_angle':
            raise ValueError('Physical models require direct solid-angle sampling on the GPU')
        if p.preview['scene']=='Bokeh lights' and p.preview.get('bokeh_backend','cuda')=='optix' and not weighting_enabled(p):
            from .bokeh_optix import render
            return render(self,p,width,height,sample,cancel,diagnostics)
        render_dimensions(width,height)
        s=state['s'] if state else packed(p,p.wavelengths[sample%len(p.wavelengths)]);r=None if _resident is not None else np.zeros((height,width,3),dtype=np.float32)
        sampler=p.preview.get('sampler','direct_solid_angle');report={'sampler':sampler,'intensity_units':'legacy_relative_brightness'}
        if sampler=='direct_solid_angle' and state:proposal,radial,bound,report=state['proposal']
        elif sampler=='direct_solid_angle':
            from .pupil_sampling import device_proposal,prepare_importance
            prepare_importance(p,s,p.wavelengths[sample%len(p.wavelengths)],cancel,gpu=self)
            proposal,radial,bound,report=device_proposal(p,s)
        elif sampler!='legacy_stop':raise ValueError('Unknown preview sampler')
        scene={'Focus chart':0,'Depth study':1,'Bokeh lights':2,'Flare bench':2}.get(p.preview['scene'],0)
        with self.lock:
            if not self.handle:raise DeviceError('CUDA context is closed')
            self.set_barrel(p)
            if state:model_data,metas,layer_count,flags=state['physics']
            else:
                from .physical_models import physical_data
                meta,layers,flags,source=physical_data(p,p.wavelengths[sample%len(p.wavelengths)],True)
                model_data=np.ascontiguousarray(np.concatenate([meta.ravel(),layers.ravel(),source]));metas,layer_count=len(meta),len(layers)
            code=self.lib.gpu_context_physics(self.handle,model_data.ctypes.data,len(model_data),metas,layer_count,flags,p.wavelengths[sample%len(p.wavelengths)])
            if code:raise DeviceError(f'CUDA physical preview upload error {code}')
            if scene==2:
                from .bokeh import packed_grid
                grid=packed_grid(p);code=self.lib.gpu_context_grid(self.handle,grid.ctypes.data)
                if code:raise DeviceError(f'CUDA light grid upload error {code}')
            if scene==0:
                if not self.chart_loaded:
                    chart=chart_pixels();code=self.lib.gpu_context_chart(self.handle,chart.ctypes.data,chart.shape[1],chart.shape[0])
                    if code:raise DeviceError(f'CUDA chart upload error {code}')
                    self.chart_loaded=True
            from .pupil_sampling import batch_slices
            # Tiles follow the cooperative 8 ms target from the size the last
            # sample reached; only the physical-model event buffers cap them.
            maximum=max(1,min(65536,96*1024*1024//((len(s)*2+4)*14*8))) if flags else width*height
            prepared=time.perf_counter()
            for tile in batch_slices(width*height,cancel,min(8192,maximum),max_size=maximum,memory=self.tile_memory.setdefault(bool(flags),{})):
                begin,end=tile.start,tile.stop
                # The context lock is held for the whole sample, so tiles after
                # the first reuse its proposal instead of comparing it again.
                tile_proposal=(None if self.proposal_reuse and begin>0 else proposal) if sampler=='direct_solid_angle' else None
                if _resident is not None:
                    color,reset=_resident[:2]
                    code=self.lib.render_samples_context_gpu(self.handle,s.ctypes.data,len(s),None if tile_proposal is None else tile_proposal.ctypes.data,report.get('proposal_bins',len(proposal)//2),radial,report.get('proposal_fields',1),bound,width,height,p.image_plane(),p.sensor_width,p.sensor_height,p.preview['distance'],scene,sample,width_mm(p),begin,end,color.ctypes.data,int(reset and begin==0))
                elif sampler=='direct_solid_angle':
                    code=self.lib.render_sampled_tile_context_gpu(self.handle,s.ctypes.data,len(s),None if tile_proposal is None else tile_proposal.ctypes.data,report.get('proposal_bins',len(proposal)//2),radial,report.get('proposal_fields',1),bound,r.ctypes.data,width,height,p.image_plane(),p.sensor_width,p.sensor_height,p.preview['distance'],scene,sample,width_mm(p),begin,end)
                else:code=self.lib.render_tile_context_gpu(self.handle,s.ctypes.data,len(s),r.ctypes.data,width,height,p.image_plane(),p.sensor_width,p.sensor_height,p.preview['distance'],scene,sample,width_mm(p),stop_index(p),begin,end)
                if code:raise DeviceError(f'CUDA render error {code}')
        # A frame can be a single tile, so a cancellation that arrived while it
        # ran is honoured here rather than returning the frame as completed.
        if cancel is not None and cancel.is_set():raise InterruptedError('Render cancelled')
        stages={'preparation':(prepared-started)*1000,'trace_accumulation_diagnostics':(time.perf_counter()-prepared)*1000}
        if _resident is not None:return {**report,'stage_ms':stages,'backend':'CUDA','model_warnings':warnings,'native_abi':_core.ABI_VERSION,'sample':sample}
        if not np.isfinite(r).all():raise NumericalError('CUDA returned non-finite image data')
        status=np.where(r[:,:,0]<0,-r[:,:,0],0).astype(int)
        if np.any((status<0)|(status>12)):raise NumericalError('CUDA returned an invalid ray diagnostic')
        self.last_diagnostics=ray_status_summary(status.ravel())
        self.last_diagnostics.update(**report,backend='CUDA',model_warnings=warnings,native_abi=_core.ABI_VERSION,sample=sample)
        r[status!=0]=0
        r*=spectral_weights(p.wavelengths)[sample%len(p.wavelengths)]
        return (r,self.last_diagnostics) if diagnostics else r

    def render_samples(self,p,width=640,height=400,sample=0,count=6,cancel=None):
        """Accumulate a cancellable wavelength-balanced batch with one image transfer."""
        if not isinstance(count,int) or count<1 or count>256:raise ValueError('Invalid progressive sample count')
        if p.preview.get('sampler','direct_solid_angle')!='direct_solid_angle' or p.preview.get('bokeh_backend','cuda')!='cuda':raise ValueError('Resident samples require CUDA direct-solid-angle rendering')
        render_dimensions(width,height);started=time.perf_counter()
        # Only resident image batches share this accumulator. Keep its ownership
        # through readback, while the context lock still yields between samples
        # to interactive optical requests. A queued batch remains cancellable.
        while True:
            if cancel is not None and cancel.is_set():raise InterruptedError('Preview cancelled')
            if self.sample_lock.acquire(timeout=.01):break
        try:
            if cancel is not None and cancel.is_set():raise InterruptedError('Preview cancelled')
            return self._render_samples(p,width,height,sample,count,cancel,started)
        finally:
            self.sample_lock.release()

    def _render_samples(self,p,width,height,sample,count,cancel,started):
        stages={'preparation':0.,'trace_accumulation_diagnostics':0.}
        from .physical_models import render_project
        from .optics import packed_bands
        prepared,warnings=render_project(p);colors=spectral_weights(prepared.wavelengths)
        adaptive=sample>=24 and prepared.preview.get('adaptive_sampling',True)
        bands=list(range(len(prepared.wavelengths))) if adaptive else list(dict.fromkeys((sample+i)%len(prepared.wavelengths) for i in range(count)))
        surfaces=dict(zip(bands,packed_bands(prepared,[prepared.wavelengths[band] for band in bands])))
        # The context lock is held per sample, not per batch, so an interactive
        # request (bokeh, focal surface) waits for one sample at most. Each
        # sample re-uploads its own lens, barrel, model and scene state, and the
        # resident accumulation buffer is protected by the separate batch lock.
        with self.lock:
            if adaptive:
                from .pupil_sampling import prepare_importance,refine_importance
                for band,wavelength in enumerate(prepared.wavelengths):
                    s=surfaces[band];prepare_importance(prepared,s,wavelength,cancel,gpu=self);refine_importance(prepared,s,wavelength,cancel,gpu=self)
        # Project preparation, packing, importance and models depend only on the
        # band, so they are prepared once per band for the batch.
        states={}
        for index in range(count):
            if cancel is not None and cancel.is_set():raise InterruptedError('Preview cancelled')
            color=np.ascontiguousarray(colors[(sample+index)%len(colors)],dtype=float);band=(sample+index)%len(prepared.wavelengths)
            if band not in states:states[band]=self._band_state(prepared,warnings,prepared.wavelengths[band],cancel,surfaces=surfaces[band])
            report=self.render(p,width,height,sample+index,cancel=cancel,_resident=(color,index==0,states[band]))
            for key,value in report['stage_ms'].items():stages[key]+=value
        if cancel is not None and cancel.is_set():raise InterruptedError('Preview cancelled')
        with self.lock:
            image=np.empty((height,width,3),np.float32);counts=np.zeros(13,np.uint64)
            read_started=time.perf_counter()
            code=self.lib.render_samples_read_gpu(self.handle,image.ctypes.data,counts.ctypes.data,width,height,count)
            if code:raise DeviceError(f'CUDA progressive frame transfer failed: {code}')
            stages['readback']=(time.perf_counter()-read_started)*1000
        if cancel is not None and cancel.is_set():raise InterruptedError('Preview cancelled')
        if not np.isfinite(image).all() or np.any(image<0):raise NumericalError('CUDA progressive accumulation failed finite-value validation')
        elapsed=(time.perf_counter()-started)*1000;stages['other_preparation']=max(0,elapsed-sum(stages.values()))
        self.last_diagnostics={**ray_count_summary(counts),**report,'stage_ms':stages,'sample':sample,'sample_count':count,'resident_accumulation':True,'elapsed_ms':elapsed,'memory':self.telemetry()}
        return image,self.last_diagnostics

def ray_status_summary(status):
    return ray_count_summary(np.bincount(status,minlength=13))

def ray_count_summary(counts):
    names=('valid','clipped','no_intersection','invalid_domain','backward','singular','nonconvergence','tir','invalid_image','path','aim_path','barrel_clipped','aim_ambiguous')
    result={name:int(counts[i]) for i,name in enumerate(names)}
    result['rays']=int(sum(counts));result['numerical']=int(sum(counts[i] for i in range(13) if i not in (0,1,2,7,11)))
    result['qualified']=result['numerical']==0
    return result

def cpu_preview(p,width=320,height=200,sample=0,diagnostics=False,cancel=None):
    from .physical_models import render_project,weighting_enabled
    p,warnings=render_project(p)
    render_dimensions(width,height)
    x,y=np.meshgrid(np.arange(width),np.arange(height));count=width*height
    # Match CUDA's deterministic pupil samples for reproducible backend comparison.
    h=np.arange(count,dtype=np.uint32)+np.uint32((sample*1234567)&0xffffffff)
    h^=h>>16;h*=np.uint32(0x7feb352d);h^=h>>15;h*=np.uint32(0x846ca68b);h^=h>>16
    u=(h&65535).astype(float)/65536.;v=(h>>16).astype(float)/65536.
    from .pupil_sampling import sensor_origins
    o=sensor_origins(p,width,height)
    a=v*6.28318530718;rad=np.sqrt(u)*p.surfaces[stop_index(p)].aperture
    wavelength=p.wavelengths[sample%len(p.wavelengths)]
    s=packed(p,wavelength);xy=np.ascontiguousarray(np.column_stack([rad*np.cos(a),rad*np.sin(a)]));results=[]
    from .barrel import packed_barrel
    barrel=packed_barrel(p)
    physical=weighting_enabled(p)
    sampler=p.preview.get('sampler','direct_solid_angle');sampler_report={'sampler':sampler,'intensity_units':'legacy_relative_brightness'}
    if sampler=='direct_solid_angle':
        from .pupil_sampling import sample_rays,prepare_importance
        prepare_importance(p,s,wavelength,cancel)
        directions,angular,sampler_report=sample_rays(p,s,o,sample)
    elif sampler!='legacy_stop':raise ValueError('Unknown preview sampler')
    from .pupil_sampling import batch_slices
    for tile in batch_slices(count,cancel,32):
        origins=np.ascontiguousarray(o[tile]);targets=xy[tile]
        if sampler=='direct_solid_angle':
            from .optics import system_trace
            rays=system_trace(p,s,origins,directions[tile],float('nan'),reverse=True,wavelength=wavelength,endpoint=True)[0]
            results.append(np.column_stack([rays,directions[tile,2]]))
        elif physical:
            aimed=_core.aim_reverse(s,origins,targets,stop_index(p))
            from .optics import system_trace
            rays=system_trace(p,s,origins,aimed[:,:3],float('nan'),reverse=True,wavelength=wavelength,endpoint=True)[0]
            rays[aimed[:,3]!=0,8]=0;rays[aimed[:,3]!=0,9]=aimed[aimed[:,3]!=0,3]
            results.append(np.column_stack([rays,aimed[:,2]]))
        else:results.append(_core.reverse_trace(s,origins,targets,stop_index(p),barrel))
    detailed=np.concatenate(results);r=detailed[:,:9]
    color,valid=scene_radiance(p,r)
    if sampler=='legacy_stop':angular=abs(detailed[:,11])**4
    color*=r[:,7,None]*angular[:,None];color[~valid]=0
    color*=spectral_weights(p.wavelengths)[sample%len(p.wavelengths)]
    image=color.reshape(height,width,3).astype(np.float32)
    report={**ray_status_summary(detailed[:,9].astype(int)),**sampler_report,'backend':'CPU physical models' if physical else 'CPU','model_warnings':warnings,'native_abi':_core.ABI_VERSION,'sample':sample}
    return (image,report) if diagnostics else image


def scene_radiance(p,r):
    with np.errstate(divide='ignore',invalid='ignore'):
        t=(-p.preview['distance']-r[:,2])/r[:,5];points=r[:,:2]+r[:,3:5]*t[:,None]
    valid=(r[:,8]>0)&(t>0)&np.isfinite(points).all(1);color=np.zeros((len(r),3));px,py=points.T
    scene=p.preview['scene'];distance=p.preview['distance']
    if scene=='Focus chart':
        color[:]=sample_chart(px,py,width_mm(p))
    elif scene=='Depth study':
        color[:]=[.02,.03,.05]
        for j in range(5):
            tt=(-distance*(.55+.25*j)-r[:,2])/r[:,5]
            xx=r[:,0]+tt*r[:,3]-(j-2)*65;yy=r[:,1]+tt*r[:,4]
            color[(abs(xx)<22)&(abs(yy)<100)]=[.2+.15*j,.7-.09*j,.5]
    else:
        from .bokeh import packed_grid
        color=_core.bokeh_colors(r,packed_grid(p));valid=r[:,8]>0
    return color,valid

def ghost_paths(p):
    indices=[i for i,s in enumerate(p.surfaces) if s.kind!='stop']
    return [(i,j) for j in indices for i in indices if i<j]

def validate_path(p,path):
    if not len(path) or len(path)>8 or len(path)%2:raise ValueError('Reflection order must be even, from 2 to 8')
    for j,i in enumerate(path):
        if not isinstance(i,(int,np.integer)) or not 0<=i<len(p.surfaces) or p.surfaces[i].kind=='stop':raise ValueError('Invalid reflecting surface')
        if j and (i>=path[j-1] if j%2 else i<=path[j-1]):raise ValueError('Reflection path does not alternate direction')

def reflection_paths(p,order=2,limit=2048):
    if order not in (2,4,6,8):raise ValueError('Reflection order must be 2, 4, 6 or 8')
    indices=[i for i,s in enumerate(p.surfaces) if s.kind!='stop'];paths=[]
    def visit(path,depth):
        if len(path)==depth:
            paths.append(tuple(path))
            if len(paths)>limit:raise ValueError(f'Reflection path budget exceeded ({limit}); reduce order or increase the explicit budget')
            return
        for i in indices:
            if not path or (i<path[-1] if len(path)%2 else i>path[-1]):visit(path+[i],depth)
    for depth in range(2,order+1,2):visit([],depth)
    return paths

def path_trace(p,o,d,path,wavelength,gpu=None,s=None):
    """s: the prescription packed for this wavelength, when the caller traces many paths."""
    validate_path(p,path)
    if gpu:return gpu.trace_path(p,o,d,path,wavelength,s=s)
    from . import _core
    from .physical_models import thermal_project,weighting_enabled
    p=thermal_project(p)
    if p.barrel.get('enabled') or weighting_enabled(p):
        from .optics import system_trace
        return system_trace(p,packed(p,wavelength),o,d,p.image_plane(),path=list(path),wavelength=wavelength)[0][:,:9]
    return _core.trace_path(packed(p,wavelength) if s is None else s,o,d,p.image_plane(),list(path))

def sensor_pixels(x,y,sensor_width,sensor_height,width,height):
    """Pixel indices of sensor-plane points and the on-sensor mask.

    Pixel (i,j) covers continuous image coordinates [i,i+1) x [j,j+1). Points
    beyond an edge, nonfinite or arbitrarily far, are rejected before any integer
    conversion; truncation toward zero would bin points up to a pixel outside
    the sensor into its edge pixels. Points farther than a full sensor width or
    height from the centre (twice the half extent) are discarded before scaling,
    so extreme finite coordinates cannot overflow."""
    x=np.asarray(x,float);y=np.asarray(y,float)
    near=np.isfinite(x)&np.isfinite(y);near[near]=(np.abs(x[near])<=sensor_width)&(np.abs(y[near])<=sensor_height)
    u=(.5-x[near]/sensor_width)*width;v=(.5+y[near]/sensor_height)*height
    inside=near.copy();inside[near]=(u>=0)&(u<width)&(v>=0)&(v<height)
    column=np.zeros(x.shape,np.int64);row=np.zeros(y.shape,np.int64)
    kept=inside[near];column[inside]=np.minimum(np.floor(u[kept]),width-1);row[inside]=np.minimum(np.floor(v[kept]),height-1)
    return column,row,inside

def physical_flare(p,width=640,height=400,samples=4096,seed=0,order=2,limit=2048,gpu=None,cancel=None,selected=None,diagnostics=False,*,reconstruct=False):
    from .physical_models import render_project,weighting_enabled
    p,warnings=render_project(p);all_status=[]
    from scipy.stats import qmc
    coordinates=qmc.Sobol(2,scramble=True,seed=seed).random_base2(int(np.ceil(np.log2(max(samples,1)))))[:samples]
    angle=coordinates[:,0]*2*np.pi;radius=p.surfaces[0].aperture*np.sqrt(coordinates[:,1]);z0=p.positions()[0]-max(20,p.surfaces[0].aperture)
    o=np.column_stack([radius*np.cos(angle),radius*np.sin(angle),np.full(samples,z0)]);direction=np.array([p.preview.get('light_x',.1),p.preview.get('light_y',.05),1.]);direction/=np.linalg.norm(direction);d=np.tile(direction,(samples,1));image=np.zeros((height,width,3),np.float32);metrics=[]
    # Integrate the traced pupil cells over pixels instead of depositing point hits.
    triangles=None
    if reconstruct and samples>=3:
        from scipy.spatial import Delaunay
        count=max(64,int(np.ceil(np.sqrt(samples)*4)))
        angle=(np.arange(count)+seed*.6180339887498949)*(2*np.pi/count)
        rim=np.column_stack([np.cos(angle),np.sin(angle)])*p.surfaces[0].aperture*(1-1e-9)
        o=np.ascontiguousarray(np.concatenate([o,np.column_stack([rim,np.full(count,z0)])]))
        d=np.tile(direction,(len(o),1))
        triangles=np.ascontiguousarray(Delaunay(o[:,:2]).simplices,np.int32)
        xy=o[triangles,:2];a=xy[:,1]-xy[:,0];b=xy[:,2]-xy[:,0]
        areas=np.ascontiguousarray(abs(a[:,0]*b[:,1]-a[:,1]*b[:,0])*.5/(np.pi*p.surfaces[0].aperture**2))
    def vertices(points,nodes,wavelength,cancel):
        if gpu:return gpu.flare_vertices(p,points,nodes,wavelength,cancel=cancel)
        from .optics import system_trace
        from .pupil_sampling import batch_slices
        result=np.empty((len(points),11));s=packed(p,wavelength)
        unique,inverse=np.unique(nodes,axis=0,return_inverse=True)
        for index,row in enumerate(unique):
            indices=np.flatnonzero(inverse==index)
            for tile in batch_slices(len(indices),cancel,64):
                chosen=indices[tile]
                result[chosen]=system_trace(p,s,points[chosen],np.tile(direction,(len(chosen),1)),p.image_plane(),path=row[1:row[0]+1].tolist(),wavelength=wavelength)[0]
        return result
    # One packed prescription per band and one native call per path keep the
    # per-call validation and synchronization out of the inner loop.
    from .physical_models import thermal_project
    thermal=thermal_project(p);packs={w:packed(thermal,w) for w in p.wavelengths}
    for path in (reflection_paths(p,order,limit) if selected is None else selected):
        energy=0.;valid_count=0;centroid=None;bounds=None
        for band,wavelength in enumerate(p.wavelengths):
            if cancel and cancel.is_set():raise InterruptedError('Flare cancelled')
            from .pupil_sampling import batch_slices
            r=np.concatenate([path_trace(p,o[tile],d[tile],path,wavelength,gpu,s=packs[wavelength]) for tile in batch_slices(len(o),cancel,4096,max_size=65536)]);valid=(r[:,8]>0)&np.isfinite(r[:,:2]).all(1);safe=np.where(valid[:,None],r[:,:2],0)
            if diagnostics:
                from .optics import system_trace
                status=np.zeros(len(o),int)
                if (~valid).any():status[~valid]=system_trace(p,packed(p,wavelength),o[~valid],d[~valid],p.image_plane(),path=list(path),wavelength=wavelength)[0][:,9].astype(int)
                all_status.append(status)
            valid[samples:]=False
            x,y,inside=sensor_pixels(safe[:,0],safe[:,1],p.sensor_width,p.sensor_height,width,height);valid&=inside
            weights=r[valid,7]/samples/len(p.wavelengths);energy+=float(weights.sum());valid_count+=int(valid.sum())
            if valid.any():
                points=r[valid,:2];centroid=np.average(points,axis=0,weights=np.maximum(r[valid,7],1e-30)).tolist()
                box=[points[:,0].min(),points[:,0].max(),points[:,1].min(),points[:,1].max()]
                bounds=box if bounds is None else [min(box[0],bounds[0]),max(box[1],bounds[1]),min(box[2],bounds[2]),max(box[3],bounds[3])]
            colors=spectral_weights(p.wavelengths)[band]
            if triangles is not None:
                from .adaptive_flare import refine,joined
                detail=np.zeros((len(o),11));detail[:,:9]=r
                states,info=refine(p,[[o,detail,triangles,areas]],[tuple(path)],wavelength,vertices,2,width,height,cancel)
                refined,indices,flux=joined(states)
                if diagnostics:all_status.append(info['statuses'])
                color=colors/len(p.wavelengths)
                image+=gpu.raster_footprints(p,refined,indices,flux,color,width,height) if gpu else _core.raster_footprints(refined[None],indices,flux,color,width,height,p.sensor_width,p.sensor_height)
            else:
                flat=y[valid]*image.shape[1]+x[valid]
                for c in range(3):image[:,:,c]+=np.bincount(flat,weights*colors[c],minlength=image.shape[0]*image.shape[1]).reshape(image.shape[:2])
        metrics.append({'path':path,'energy':energy,'valid_rays':valid_count,'centroid_mm':centroid,'bounds_mm':None if bounds is None else list(map(float,bounds))})
    if triangles is None:image*=width*height/(p.sensor_width*p.sensor_height)
    from .flare_preview import source_projection
    report={**ray_status_summary(np.concatenate(all_status) if all_status else np.array([],int)),'model_warnings':warnings,'estimate':triangles is not None,'source':source_projection(p),'sampler':'scrambled Sobol pupil cells with adaptive triangle/pixel integration' if triangles is not None else 'scrambled Sobol uniform incident disk','sensor_size_mm':[p.sensor_width,p.sensor_height],'backend':'CPU physical models' if weighting_enabled(p) else 'CUDA' if gpu else 'CPU'}
    return (image,metrics,report) if diagnostics else (image,metrics)

class FlareCache:
    """Cached complete-path, shape-preserving optical footprints."""
    def __init__(self):
        from .flare_preview import PhysicalFlarePreview
        self.renderer=PhysicalFlarePreview()
        self.entries=self.renderer.entries
    def render(self,p,width=640,height=400,gpu=None,cancel=None,**settings):
        return self.renderer.render(p,width,height,gpu,cancel,**settings)


def flare(p,width=640,height=400,n=35,wavelength=.5875618,selected=None,gpu=None,cancel=None):
    xy=pupil(n,p.surfaces[0].aperture*.999);z0=p.positions()[0]-max(20,p.surfaces[0].aperture)
    o=np.column_stack([xy,np.full(len(xy),z0)]);direction=np.array([p.preview.get('light_x',.1),p.preview.get('light_y',.05),1.]);direction/=np.linalg.norm(direction)
    d=np.tile(direction,(len(o),1));image=np.zeros((height,width,3),dtype=np.float32);metrics=[]
    paths=ghost_paths(p) if selected is None else selected
    for pair in paths:
        if cancel and cancel.is_set():raise InterruptedError('Flare cancelled')
        r=(gpu.trace if gpu else trace)(p,o,d,wavelength,ghost=pair);mask=r[:,8]>0
        px,py,inside=sensor_pixels(r[:,0],r[:,1],p.sensor_width,p.sensor_height,width,height);mask&=inside
        energy=r[mask,7]/len(o)
        flat=py[mask]*image.shape[1]+px[mask];accumulated=np.bincount(flat,np.broadcast_to(energy,flat.shape) if np.ndim(energy)==0 else energy,minlength=image.shape[0]*image.shape[1]).reshape(image.shape[:2])
        for c in range(3):image[:,:,c]+=accumulated
        metrics.append({'path':pair,'energy':float(energy.sum()),'valid_rays':int(mask.sum())})
    # Irradiance density per sensor area, unit incident power over launch disk.
    return image*(width*height/(p.sensor_width*p.sensor_height)),metrics

def save_image(path,image,exposure=0.):
    if str(path).lower().endswith('.npy'):
        with open(path,'wb') as stream:np.save(stream,np.asarray(image,dtype=np.float32),allow_pickle=False)
    elif str(path).lower().endswith('.exr'):
        import OpenEXR
        OpenEXR.File({}, {'RGB':np.asarray(image,dtype=np.float32)}).write(str(path))
    else:
        from PIL import Image
        a=np.maximum(image,0)*2.**float(exposure);a=a/(1+a);Image.fromarray((a**(1/2.2)*255).astype('uint8')).save(path)
