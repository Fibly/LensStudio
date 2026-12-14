"""Alternating matched tile/scatter transport with independent dense accuracy."""
import json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from studio.model import example
from studio.render import GPU
from studio.flare_preview import PhysicalFlarePreview
from studio.startup import build_identity


def main():
    out=Path('validation/navigation10/renderer');out.mkdir(parents=True,exist_ok=True)
    g={i:GPU(raster_mode=i) for i in (0,1)};rows=[];accuracy=[]
    try:
        for name,physical,light in [('Zoom study',False,.1),('Double Gauss study',False,.1),('Double Gauss study',True,.1),('Double Gauss study',True,.35),('Anamorphic study',True,.1)]:
            p=example(name);p.physics['polarization']=physical;p.preview['light_x']=light
            caches={i:PhysicalFlarePreview() for i in g};times={i:[] for i in g};reports={}
            for frame in range(11):
                for mode in ((0,1) if frame%2==0 else (1,0)):
                    p.preview['light_y']=.05+frame*.00001;t=time.perf_counter()
                    _,_,report=caches[mode].render(p,1280,720,g[mode],grid=33)
                    times[mode].append((time.perf_counter()-t)*1000);reports[mode]=report
            row={'lens':name,'physical':physical,'light_x':light,'runs':{str(i):{'p50_ms':float(np.median(times[i][1:])),'p95_ms':float(np.percentile(times[i][1:],95)),'cold_ms':times[i][0],'stage_report':reports[i],'tiles':g[i].tile_stats()} for i in g}}
            row['speedup']=row['runs']['0']['p50_ms']/row['runs']['1']['p50_ms'];rows.append(row)
            print(name,physical,light,round(row['speedup'],2),'times',round(row['runs']['0']['p95_ms'],2),round(row['runs']['1']['p95_ms'],2),flush=True)
        for name,light in [('Zoom study',.1),('Double Gauss study',.1),('Double Gauss study',.35)]:
            p=example(name);p.preview['light_x']=light
            reference=np.load(Path('validation/preview8/dense-final')/(name.replace(' ','-')+'-'+str(light)+'-reference.npy'))
            actual,_,_=PhysicalFlarePreview().render(p,320,180,g[1],grid=65,refinement=2)
            energy=np.abs(actual.sum((0,1))-reference.sum((0,1)))/np.maximum(reference.sum((0,1)),1e-30)
            accuracy.append({'lens':name,'source_x':light,'energy_error':energy.tolist(),'normalized_l1':float(abs(actual-reference).sum()/reference.sum())})
        result={'build':build_identity(),'cases':rows,'accuracy':accuracy,'passed':all(max(a['energy_error'])<.02 and a['normalized_l1']<.05 for a in accuracy)}
        (out/'tiled.json').write_text(json.dumps(result,indent=2));print(json.dumps(accuracy,indent=2),flush=True)
    finally:
        for gpu in g.values():gpu.close()

if __name__=='__main__':main()
