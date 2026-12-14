"""Unprofiled matched Fast complex-preset timings and sampling qualification."""
import argparse,json,sys,time,hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from studio.render import GPU
from studio.importing import import_project
from studio.library import lenssim_folders
from studio.fast_preview import FastPreview
from studio.pupil_sampling import _sparse,_importance
from studio.startup import build_identity

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,default=Path('validation/performance11/fast'));p.add_argument('--interactive',action='store_true');args=p.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    folder=next(f for f in lenssim_folders() if '5.2' in str(f));gpu=GPU();rows=[]
    try:
        # Load modules/chart once; first-use import cost is explicitly separate.
        from studio.model import example
        start=time.perf_counter();FastPreview().render(example(),64,40,gpu=gpu);initial=(time.perf_counter()-start)*1000
        for name in ['18-200mm f3.5 Samsung ED OIS.txt','70-210mm f2.8 Sigma APO Zoom.txt','24mm f2.8 1.332x Super wide-angle large aperture anamorphic lens.txt','24mm f1.8 Sigma EX DG Aspherical Macro.txt']:
            path=folder/name;p=import_project(path).project;times=[];warm=[];reference=None
            for i in range(5):
                _sparse.clear();_importance.clear();solver=FastPreview();begin=time.perf_counter();image,report=solver.render(p,640,400,gpu=gpu,interactive=args.interactive);times.append((time.perf_counter()-begin)*1000)
                if reference is None:reference=image
                for j in range(6):
                    q=p.clone();q.preview['scene']='Bokeh lights';q.preview['bokeh_scene']={'grid_translation_mm':[j*.001,0,0]}
                    begin=time.perf_counter();solver.render(q,640,400,gpu=gpu,interactive=args.interactive);warm.append((time.perf_counter()-begin)*1000)
            row={'preset':name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'cold_ms':times,'cold_p95_ms':float(np.percentile(times,95)),'scene_p95_ms':float(np.percentile(warm,95)),'sampling':report,'memory':gpu.telemetry()};rows.append(row)
            print(name,round(row['cold_p95_ms'],2),round(row['scene_p95_ms'],2),report['field_grid'],report['pupil_samples'],flush=True)
        (args.output/'timing.json').write_text(json.dumps({'build':build_identity(),'first_use_ms':initial,'cases':rows,'protocol':'Unprofiled640x400; five new optical calibrations and30 scene changes; adaptive quadrature may increase sampling, so comparisons report its count'},indent=2))
    finally:gpu.close()
if __name__=='__main__':main()
