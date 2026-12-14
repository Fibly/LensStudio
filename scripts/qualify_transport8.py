"""Matched transport, scene-pose, noise and display checks for ABI 8."""
import json,sys,time
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from studio.model import example
from studio.render import GPU,cpu_preview,reflection_paths
from studio.flare_preview import launch_mesh,PhysicalFlarePreview
from studio.fast_preview import FastPreview
from studio.focal_surface import calculate


def main():
    out=Path('validation/preview8/transport');out.mkdir(parents=True,exist_ok=True)
    report={};gpu=GPU()
    try:
        rows=[]
        for pose in ({},{'grid_rotation_deg':[0,30,12]}, {'grid_translation_mm':[80,10,-100],'camera_translation_mm':[20,5,100],'camera_rotation_deg':[1,2,0]}):
            p=example('Double Gauss study');p.preview.update(scene='Bokeh lights',bokeh_scene=pose)
            cpu=np.mean([cpu_preview(p,96,64,i) for i in range(6)],axis=0)
            cuda=np.mean([gpu.render(p,96,64,i) for i in range(6)],axis=0)
            p.preview['bokeh_backend']='optix';optix=np.mean([gpu.render(p,96,64,i) for i in range(6)],axis=0)
            row={'pose':pose,'cpu_cuda_max_abs':float(abs(cpu-cuda).max()),'optix_cuda_l1':float(abs(optix-cuda).sum()/max(cuda.sum(),1e-20))}
            assert row['cpu_cuda_max_abs']<2e-6 and row['optix_cuda_l1']<.02
            rows.append(row)
        report['bokeh_pose_parity']=rows
        p=example('Double Gauss study');radius=p.surfaces[0].aperture;o,t,a=launch_mesh(17,radius,p.positions()[0]-max(20,radius));paths=reflection_paths(p)
        compact,summary=gpu.flare_footprints(p,o,t,a,paths,p.wavelengths[0],160,90,[1,0,0],compact=True)
        full,rays=gpu.flare_footprints(p,o,t,a,paths,p.wavelengths[0],160,90,[1,0,0],compact=False)
        report['compact_diagnostics']={'image_max_abs':float(abs(full-compact).max()),'valid_count':int(summary[:,1].sum()),'full_valid_count':int((rays[:,:,9]==0).sum()),'sensor_energy_error':float(abs(summary[:,14].sum()-compact[:,:,0].sum()*p.sensor_width*p.sensor_height/(160*90)))}
        assert report['compact_diagnostics']['image_max_abs']<2e-6 and report['compact_diagnostics']['sensor_energy_error']<1e-6
        report['reflection_orders']=[]
        for order in (2,4,6,8):
            q=example('Zoom study');q.preview.update(reflection_order=order,path_budget=2048)
            start=time.perf_counter()
            try:
                image,metrics,data=PhysicalFlarePreview().render(q,160,90,gpu,grid=17)
                row={'order':order,'paths':len(metrics),'elapsed_ms':(time.perf_counter()-start)*1000,'numerical':data['numerical'],'finite':bool(np.isfinite(image).all())};assert row['finite']
            except ValueError as error:row={'order':order,'budget_rejected':str(error)}
            report['reflection_orders'].append(row)
        # Fixed render-time budgets include all wavelengths for each independent seed.
        from studio.pupil_sampling import _importance,_sparse
        from studio.display import cleanup_image
        p=example('Counterrotating anamorphic study');p.preview['scene']='Focus chart';width,height=96,64
        FastPreview().render(p,width,height,gpu=gpu)
        noise=[]
        from studio.pupil_sampling import remember_importance,calibration_key
        from studio.optics import packed
        proposal=dict(_importance)
        histogram={}
        for wavelength in p.wavelengths:
            surfaces=packed(p,wavelength);key=calibration_key(p,surfaces);directions,detailed,valid,powers,calibration=_sparse[key]
            u=np.column_stack([np.zeros(117),calibration['pupil_edge_u']*(2/3)]).ravel();phi=np.tile(np.array([0.]+list(np.arange(12)/12)),117)
            remember_importance(p,surfaces,powers.ravel(),u,phi,np.repeat(np.arange(117),13));histogram[key]=_importance[key]
        for sampler in ('quadrature_histogram','uniform_solid_angle','field_conditioned'):
            _importance.clear()
            if sampler=='field_conditioned':_importance.update(proposal)
            elif sampler=='quadrature_histogram':_importance.update(histogram)
            p.preview['sampler']='direct_solid_angle';images=[];counts=[];times=[]
            for seed in range(4):
                acc=np.zeros((height,width,3));count=0;start=time.perf_counter()
                while time.perf_counter()-start<.15 or count==0:
                    for wave in range(len(p.wavelengths)):
                        acc+=gpu.render(p,width,height,seed*1008+count+wave)
                    count+=len(p.wavelengths)
                images.append(acc/count);counts.append(count);times.append(time.perf_counter()-start)
            stack=np.asarray(images);noise.append({'sampler':sampler,'samples':counts,'elapsed_seconds':times,'mean_pixel_variance':float(stack.var(0).mean()),'mean_integrated_energy':float(stack.mean(0).sum()),'maximum':float(stack.max())})
        report['matched_time_noise']=noise
        bright=np.zeros((11,11,3),np.float32);bright[4:7,4:7]=100
        filtered=cleanup_image(bright,fireflies=True);assert filtered[5,5,0]==100 and np.array_equal(cleanup_image(bright),bright)
        report['real_bright_patch_preserved']=True
        focal=example('Double Gauss study');focal.analysis['backend']='cpu';data=calculate(focal,grid=3,pupil_grid=49,limits=[4,3],convergence=True)
        (out/'focal-convergence.json').write_text(json.dumps(data,indent=2))
        report['focal_convergence']={'rows':len(data['rows']),'converged':sum(row.get('status')=='converged' for row in data['rows']),'qualified':data['qualified']}
        from studio.optics import _core
        from studio.ui.image_view import ImageView
        from PySide6.QtWidgets import QApplication
        _app=QApplication.instance() or QApplication([]);v=ImageView();rng=np.random.default_rng(42);raw=rng.random((36,52,3),dtype=np.float32)*20
        for normalize in (False,True):
            v.show_array(raw,normalize=normalize,exposure=1)
            pixels=_core.display_pixels(raw,normalize,1)
            reference=raw/(raw.max() if normalize else 1)*2
            if not normalize:reference=reference/(1+reference)
            expected=(np.clip(reference,0,1)**(1/2.2)*255).astype('uint8');assert abs(pixels.astype(int)-expected.astype(int)).max()<=1
        report['display_conversion_one_lsb']=True;report['passed']=True
    finally:gpu.close()
    (out/'transport.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))


if __name__=='__main__':main()
