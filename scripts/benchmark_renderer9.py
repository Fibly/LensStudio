"""Matched old batch/readback policy and resident GPU flare transport."""
import json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from studio.model import example
from studio.render import GPU
from studio.flare_preview import PhysicalFlarePreview
from studio.pupil_sampling import sparse_calibration,_sparse,_importance
from studio.optics import packed
from studio.startup import build_identity


def main():
    out=Path('validation/stability9/renderer');out.mkdir(parents=True,exist_ok=True)
    g=GPU();rows=[];calibration=[]
    try:
        for name,physical,clipped in [('Zoom study',False,False),('Double Gauss study',False,False),('Double Gauss study',True,False),('Double Gauss study',True,True),('Anamorphic study',True,False)]:
            base=example(name);base.physics['polarization']=physical
            if clipped:base.preview['light_x']=.35
            if name=='Anamorphic study':
                for s in base.surfaces:
                    if s.kind=='cylinder':s.angle=35
            row={'lens':name,'physical_models':physical,'clipped_source':clipped,'resolution':[1280,720],'runs':{}}
            timings={False:[],True:[]};reports={};caches={False:PhysicalFlarePreview(),True:PhysicalFlarePreview()}
            # Alternate order to reduce bias from unrelated desktop GPU load.
            for i in range(13):
                for resident in ((False,True) if i%2==0 else (True,False)):
                    p=base.clone();cache=caches[resident]
                    p.preview['light_y']=.05+i*.00001
                    t=time.perf_counter();image,metrics,report=cache.render(p,1280,720,g,grid=33,resident=resident,path_batch_override=None if resident or not physical else 2)
                    timings[resident].append((time.perf_counter()-t)*1000);reports[resident]=report
            for resident in (False,True):
                times=timings[resident];report=reports[resident]
                row['runs']['resident' if resident else 'previous_policy']={'cold_ms':times[0],'warm_ms':times[1:],'p50_ms':float(np.median(times[1:])),'p95_ms':float(np.percentile(times[1:],95)),'report':report}
            row['speedup']=row['runs']['previous_policy']['p50_ms']/row['runs']['resident']['p50_ms'];rows.append(row)
            print(name,physical,clipped,round(row['speedup'],2),flush=True)
        for name in ('Zoom study','Double Gauss study','Anamorphic study'):
            p=example(name);p.physics['polarization']=True;s=packed(p,p.wavelengths[0]);r={'lens':name}
            for device in (False,True):
                _sparse.clear();_importance.clear();t=time.perf_counter();sparse_calibration(p,s,p.wavelengths[0],gpu=g if device else None)
                r['gpu_ms' if device else 'cpu_ms']=(time.perf_counter()-t)*1000
            r['speedup']=r['cpu_ms']/r['gpu_ms'];calibration.append(r)
        accuracy=[]
        for name,light in [('Zoom study',.1),('Double Gauss study',.1),('Double Gauss study',.35)]:
            p=example(name);p.preview['light_x']=light
            reference=np.load(Path('validation/preview8/dense-final')/(name.replace(' ','-')+'-'+str(light)+'-reference.npy'))
            image,_,report=PhysicalFlarePreview().render(p,320,180,g,grid=65,refinement=2)
            expected=reference.sum((0,1));energy=abs(image.sum((0,1))-expected)/np.maximum(expected,1e-30)
            accuracy.append({'lens':name,'light_x':light,'per_channel_energy_error':energy.tolist(),'normalized_l1':float(abs(image-reference).sum()/reference.sum()),'reference':'independent 4-million-ray Sobol dense bins per path/band from preview8/dense-final','numerical':report['numerical']})
        result={'build':build_identity(),'cases':rows,'weighted_calibration':calibration,'accuracy':accuracy,'dense_accuracy_passed':all(max(r['per_channel_energy_error'])<.02 and r['normalized_l1']<.05 for r in accuracy)}
        (out/'benchmarks.json').write_text(json.dumps(result,indent=2))
        print(json.dumps({'accuracy':accuracy,'calibration':calibration},indent=2),flush=True)
    finally:g.close()


if __name__=='__main__':main()
