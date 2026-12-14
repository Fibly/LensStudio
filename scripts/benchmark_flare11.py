"""Matched complete-path independent/DAG timings; no frame-cache reuse."""
import argparse,json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from studio.model import example
from studio.importing import import_project
from studio.library import lenssim_folders
from studio.flare_preview import PhysicalFlarePreview
from studio.render import GPU
from studio.startup import build_identity

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--frames',type=int,default=30);parser.add_argument('--output',type=Path,default=Path('validation/performance11/flare'));parser.add_argument('--case');parser.add_argument('--mode',type=int);args=parser.parse_args()
    out=args.output;out.mkdir(parents=True,exist_ok=True);rows=[]
    cases=[(name,example(name)) for name in ['Zoom study','Double Gauss study']]
    folder=next(p for p in lenssim_folders() if '5.2' in str(p))
    cases += [(name,import_project(folder/name).project) for name in ['18-200mm f3.5 Samsung ED OIS.txt','70-210mm f2.8 Sigma APO Zoom.txt','24mm f2.8 1.332x Super wide-angle large aperture anamorphic lens.txt','24mm f1.8 Sigma EX DG Aspherical Macro.txt']]
    if args.case:cases=[case for case in cases if args.case.lower() in case[0].lower()]
    for name,p in cases:
        reference=None;case=[]
        for mode in [0,1] if args.mode is None else [args.mode]:
            gpu=GPU(transport_mode=mode);solver=PhysicalFlarePreview();times=[];stages=[]
            try:
                for frame in range(args.frames+1):
                    p.preview['light_x']=.1+frame*.00001;began=time.perf_counter();image,metrics,report=solver.render(p,1280,720,gpu,grid=33)
                    elapsed=(time.perf_counter()-began)*1000
                    if frame:times.append(elapsed);stages.append(report['stage_timings'])
                    elif mode==0:reference=image.copy()
                    else:
                        if frame==0 and reference is not None:
                            l1=float(abs(image-reference).sum()/max(reference.sum(),1e-20));energy=float(abs(image.sum()-reference.sum())/max(reference.sum(),1e-20))
                row={'lens':name,'mode':mode,'frames':args.frames,'p50_ms':float(np.median(times)),'p95_ms':float(np.percentile(times,95)),
                     'stage_mean_ms':{key:float(np.mean([s[key] for s in stages])) for key in stages[0]},'transport':gpu.transport_stats(),'memory':gpu.telemetry(),'paths':report['paths']}
                if mode and reference is not None:row.update(independent_l1=l1,energy_error=energy)
                case.append(row);print(name,mode,round(row['p95_ms'],2),flush=True)
            finally:gpu.close()
        rows.extend(case);(out/'timing.json').write_text(json.dumps({'build':build_identity(),'cases':rows,'protocol':'Unprofiled solver wall time; complete order2 grid33 at1280x720; source angle changes defeat image cache; independent spatial/physical sampling; first cold excluded'},indent=2))
if __name__=='__main__':main()
