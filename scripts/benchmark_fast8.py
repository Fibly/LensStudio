"""Current Fast versus the previous Gaussian estimate and sampled Reference."""
import importlib.util,json,subprocess,sys,time
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from studio.model import example
from studio.fast_preview import FastPreview
from studio.render import GPU


def main():
    out=Path('validation/preview8');out.mkdir(parents=True,exist_ok=True)
    baseline=out/'baseline_fast.py'
    baseline.write_bytes(subprocess.check_output(['git','show','HEAD:studio/fast_preview.py']))
    spec=importlib.util.spec_from_file_location('studio._baseline_fast8',baseline);module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    gpu=GPU();rows=[]
    try:
        for name in ('Zoom study','Double Gauss study'):
            p=example(name);cache=FastPreview();old=module.FastPreview();row={'lens':name,'frames':[]}
            for width,height in ((320,213),(640,427)):
                for label,renderer in (('old_gaussian',old),('sampled_native',cache)):
                    # Keep each cold optical calibration independent.
                    renderer=module.FastPreview() if label=='old_gaussian' else FastPreview()
                    from studio import pupil_sampling
                    pupil_sampling._sparse.clear();pupil_sampling._importance.clear()
                    measurements=[]
                    for index in range(17):
                        p.preview['chart_scale']=.92+index*.01;start=time.perf_counter()
                        image,report=renderer.render(p,width,height,gpu=gpu)
                        measurements.append((time.perf_counter()-start)*1000)
                    row['frames'].append({'renderer':label,'resolution':[width,height],'cold_ms':measurements[0],'warm_p50_ms':float(np.median(measurements[1:])),'warm_p95_ms':float(np.percentile(measurements[1:],95)),'report':report})
                    if label=='old_gaussian':old=renderer
                    else:cache=renderer
            p.preview['chart_scale']=1.;width,height=320,213
            reference=np.mean([gpu.render(p,width,height,sample=i) for i in range(384)],axis=0)
            np.save(out/(name.replace(' ','-')+'-reference.npy'),reference)
            for label,renderer in (('old_gaussian',old),('sampled_native',cache)):
                image,report=renderer.render(p,width,height,gpu=gpu)
                # Report raw error and response-normalized shape separately.
                ratio=reference.sum(axis=(0,1))/np.maximum(image.sum(axis=(0,1)),1e-30)
                row[label+'_error']={'raw_l1':float(abs(image-reference).sum()/reference.sum()),'shape_l1':float(abs(image*ratio-reference).sum()/reference.sum()),'channel_energy_ratio':ratio.tolist()}
                np.save(out/(name.replace(' ','-')+'-'+label+'.npy'),image)
            calibration,report=cache.calibrate(p,gpu=gpu)[0]
            models,colors,data=calibration
            from studio.chart import pixels,width_mm
            from studio.optics import _core
            cpu=_core.fast_traced(models,colors,pixels(),0,320,213,width_mm(p));cuda=gpu.fast_traced(models,data,0,320,213,width_mm(p))
            row['cpu_cuda_max_abs']=float(abs(cpu-cuda).max());rows.append(row)
            print(json.dumps(row),flush=True);(out/'fast-performance.json').write_text(json.dumps(rows,indent=2))
    finally:gpu.close()


if __name__=='__main__':main()
