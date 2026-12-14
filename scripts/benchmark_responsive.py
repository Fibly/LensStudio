"""Same-machine preview timings, moment error and UI latency under rendering."""
import os,sys,time,json,statistics
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]));os.environ['QT_QPA_PLATFORM']='offscreen';sys.argv.append('--smoke')
import numpy as np
destination=Path(sys.argv[sys.argv.index('--output')+1]) if '--output' in sys.argv else Path('validation/responsive-performance.json')
destination.parent.mkdir(parents=True,exist_ok=True)
from studio.model import example
from studio.fast_preview import FastPreview
from studio.optics import _core,packed,pupil,stop_index,system_trace
from studio.render import GPU,cpu_preview


def timings(fn,n=15):
    values=[]
    for _ in range(n):
        start=time.perf_counter();fn();values.append((time.perf_counter()-start)*1000)
    return {'median_ms':statistics.median(values),'p95_ms':float(np.percentile(values,95)),'max_ms':max(values)}


def run():
    result={'fixtures':{}};gpu=GPU()
    for name in ('Studio singlet','Double Gauss study','Zoom study'):
        p=example(name);fast=FastPreview();calibration_start=time.perf_counter();fast.calibrate(p);calibration_ms=(time.perf_counter()-calibration_start)*1000;start=time.perf_counter();image,report=fast.render(p);cold=(time.perf_counter()-start)*1000
        counter=[0]
        def raster():counter[0]+=1;p.preview['chart_scale']=1+counter[0]*.001;fast.render(p)
        row={'cold_calibration_ms':calibration_ms,'first_raster_ms':cold,'cached_image':timings(lambda:fast.render(p)),'cached_calibration_new_raster':timings(raster),'calibration_rays':report['calibration_rays'],'CPU_320x200':timings(lambda:cpu_preview(p,320,200),5),'CUDA_320x200':timings(lambda:gpu.render(p,320,200),5)}
        before=gpu.stats();gpu.render(p,320,200);row['reusable_cuda_buffers']=before==gpu.stats();s=packed(p,p.wavelengths[0]);rng=np.random.default_rng(11);N=64000;o=np.column_stack([rng.uniform(-9,9,N),rng.uniform(-6,6,N),np.full(N,p.image_plane())]);xy=pupil(31,p.surfaces[stop_index(p)].aperture);targets=np.ascontiguousarray(xy[np.arange(N)%len(xy)])
        def separate():
            aimed=_core.aim_reverse(s,o,targets,stop_index(p));return _core.trace(s,o,aimed[:,:3],float('nan'),-1,-1,True)
        row['two_call_aim_trace']=timings(separate,5);row['fused_aim_trace']=timings(lambda:_core.reverse_trace(s,o,targets,stop_index(p)),5)
        (bands,_),_=fast.calibrate(p);errors=[]
        for sensor in ([0.,0.],[.17*p.sensor_width,.11*p.sensor_height],[-.23*p.sensor_width,.15*p.sensor_height]):
            origins=np.tile([*sensor,p.image_plane()],(len(xy),1));aimed=_core.aim_reverse(s,origins,xy,stop_index(p));r=system_trace(p,s,origins,aimed[:,:3],float('nan'),reverse=True,wavelength=p.wavelengths[0])[0];valid=(aimed[:,3]==0)&(r[:,8]>0)
            t=(-p.preview['distance']-r[:,2])/r[:,5];points=r[:,:2]+t[:,None]*r[:,3:5];power=np.where(valid,r[:,7]*abs(aimed[:,2])**4,0)
            if not power.sum():continue
            mean=np.average(points,axis=0,weights=power);delta=points-mean;cov=(delta.T*power)@delta/power.sum();model=bands[0][0]
            from scipy.ndimage import map_coordinates
            coordinate=np.array([[(sensor[1]/p.sensor_height+.5)*8],[(.5-sensor[0]/p.sensor_width)*12]])
            estimate=np.array([map_coordinates(model[0][:,:,i],coordinate,order=1)[0] for i in range(2)]);estimate_cov=np.array([[map_coordinates(model[1][:,:,i,j],coordinate,order=1)[0] for j in range(2)] for i in range(2)])
            mass=float(map_coordinates(model[2],coordinate,order=1)[0]);blur=np.sqrt(max(0,np.trace(cov)));estimated_blur=np.sqrt(max(0,np.trace(estimate_cov)))
            h=.01;mapped=[]
            for offset in ([h,0],[-h,0],[0,h],[0,-h]):
                launch=np.tile([sensor[0]+offset[0],sensor[1]+offset[1],p.image_plane()],(len(xy),1));aim=_core.aim_reverse(s,launch,xy,stop_index(p));ray=system_trace(p,s,launch,aim[:,:3],float('nan'),reverse=True,wavelength=p.wavelengths[0])[0]
                good=(aim[:,3]==0)&(ray[:,8]>0);weight=np.where(good,ray[:,7]*abs(aim[:,2])**4,0);time_to_object=(-p.preview['distance']-ray[:,2])/ray[:,5];point=ray[:,:2]+time_to_object[:,None]*ray[:,3:5];mapped.append(np.average(point,axis=0,weights=weight))
            local_jacobian=np.column_stack([(mapped[0]-mapped[1])/(2*h),(mapped[2]-mapped[3])/(2*h)])
            errors.append({'sensor_xy_mm':sensor,'mapping_error_object_mm':float(np.linalg.norm(estimate-mean)),'mapping_error_sensor_pixels_320':float(np.linalg.norm(np.linalg.lstsq(local_jacobian,estimate-mean,rcond=None)[0])*320/p.sensor_width),'reference_blur_object_mm':float(blur),'estimated_blur_object_mm':float(estimated_blur),'blur_relative_error':float(abs(estimated_blur-blur)/max(blur,1e-9)),'throughput_absolute_error':float(abs(mass-power.mean()))})
        row['moments_vs_31_grid']=errors
        row['built_in_scenes']={}
        for scene in ('Depth study','Bokeh lights'):
            scene_project=p.clone();scene_project.preview['scene']=scene;scene_fast=FastPreview();begin=time.perf_counter();scene_fast.render(scene_project);scene_cold=(time.perf_counter()-begin)*1000
            def redraw():scene_fast.images.clear();scene_fast.render(scene_project)
            row['built_in_scenes'][scene]={'cold_ms':scene_cold,'cached_calibration_new_raster':timings(redraw,8),'cached_image':timings(lambda:scene_fast.render(scene_project),8)}
        result['fixtures'][name]=row;destination.write_text(json.dumps(result,indent=2))
    gpu.close()
    from PySide6.QtWidgets import QApplication
    from studio.app import Window
    from studio.ui.theme import apply_theme
    app=QApplication([]);apply_theme(app);w=Window();w.render_timer.stop();w.auto_timer.stop();w.show();app.processEvents();w.jobs.cancel();w.jobs.pool.waitForDone();w.jobs.preview_pool.waitForDone();app.processEvents()
    w.fast_mode=False;w.p=example('Double Gauss study');w.p.preview['render_samples']=128;w.refresh();w.restart_render();w.render_next()
    result['UI_workspace_under_render']=timings(lambda:(w.switch_workspace('Layout' if w.workspaces.current!='Layout' else 'Design'),app.processEvents()),15)
    def edit():
        q=w.p.clone();q.surfaces[0].radius+=.0001;w.commit(q);app.processEvents()
    result['UI_edit_under_render']=timings(edit,15)
    w.dirty=False;w.close()
    while w.isVisible():app.processEvents();time.sleep(.001)
    destination.write_text(json.dumps(result,indent=2));print(json.dumps(result,indent=2))


if __name__=='__main__':run()
