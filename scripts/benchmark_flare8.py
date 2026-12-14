"""Cold/edit/larger/higher-order whole-render timings, separately from desktop."""
import json,sys,time,uuid,copy
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from studio.model import example
from studio.render import GPU,reflection_paths
from studio.flare_preview import PhysicalFlarePreview


def main():
    gpu=GPU();report={'cases':[]};out=Path('validation/preview8');out.mkdir(parents=True,exist_ok=True)
    try:
        cases=[]
        for name in ('Zoom study','Double Gauss study'):
            p=example(name);cases.append((name,p))
        large=example('Double Gauss study');extra=copy.deepcopy(large.surfaces);large.surfaces[-1].thickness=10
        for s in extra:s.uid=uuid.uuid4().hex;s.group='Rear '+s.group
        large.surfaces+=extra;large.validate();cases.append(('24-interface stacked study',large))
        for name,p in cases:
            cache=PhysicalFlarePreview();times=[]
            for i in range(7):
                p.surfaces[0].radius+=.0001;start=time.perf_counter();image,metrics,data=cache.render(p,1280,720,gpu,grid=33)
                times.append((time.perf_counter()-start)*1000)
            report['cases'].append({'case':name,'resolution':[1280,720],'surfaces':len(p.surfaces),'paths':len(metrics),'cold_ms':times[0],'optical_edits_ms':times[1:],'edit_p95_ms':float(np.percentile(times[1:],95)),'numerical':data['numerical']})
        # Zero-flux raster still clears/returns the full image. This measures a
        # bulk presentation-transfer floor, not an isolated memcpy microbenchmark.
        p=example();r=np.zeros((3,11));r[:,8]=1;t=np.array([[0,1,2]],np.int32);a=np.zeros(1);times=[]
        for i in range(20):
            start=time.perf_counter();gpu.raster_footprints(p,r,t,a,np.zeros(3),1280,720);times.append((time.perf_counter()-start)*1000)
        report['bulk_return_floor_ms']={'p50':float(np.median(times[1:])),'p95':float(np.percentile(times[1:],95)),'returned_bytes':1280*720*3*4}
        for order in (4,6,8):
            p=example('Zoom study');p.preview['reflection_order']=order;start=time.perf_counter();image,metrics,data=PhysicalFlarePreview().render(p,320,180,gpu,grid=33)
            report['cases'].append({'case':'Zoom higher order','order':order,'paths':len(metrics),'resolution':[320,180],'elapsed_ms':(time.perf_counter()-start)*1000,'numerical':data['numerical']})
        p=example('Double Gauss study')
        try:reflection_paths(p,4,2048)
        except ValueError as error:report['double_gauss_order4_budget']=str(error)
        report['passed']=all(row['numerical']==0 for row in report['cases'])
        (out/'flare-render-timings.json').write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
    finally:gpu.close()


if __name__=='__main__':main()
