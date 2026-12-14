"""Independent dense-reference error for compact and refined Fast footprints."""
import argparse,sys,json,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from studio.render import GPU
from studio.fast_preview import FastPreview
from studio.importing import import_project
from studio.library import lenssim_folders
from studio.startup import build_identity

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=Path('validation/performance11/fast-quality'));args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    folder=next(f for f in lenssim_folders() if '5.2' in str(f));g=GPU();rows=[]
    try:
        for name in ('18-200mm f3.5 Samsung ED OIS.txt','70-210mm f2.8 Sigma APO Zoom.txt','24mm f2.8 1.332x Super wide-angle large aperture anamorphic lens.txt','24mm f1.8 Sigma EX DG Aspherical Macro.txt'):
            p=import_project(folder/name).project;p.preview['scene']='Focus chart';width,height=160,100
            # Independent low-discrepancy image-side samples, separate from
            # Fast's deterministic Gauss nodes and forward point-source bundles.
            start=time.perf_counter();ref=np.mean([g.render_samples(p,width,height,100000+j*96,96)[0] for j in range(8)],axis=0)
            row={'preset':name,'reference_samples':768,'reference_seconds':time.perf_counter()-start,'resolutions':[width,height],'modes':{}}
            for interactive in (True,False):
                fast,report=FastPreview().render(p,width,height,gpu=g,interactive=interactive)
                row['modes']['interaction' if interactive else 'idle']={'pupil_samples':report['pupil_samples'],'field_grid':report['field_grid'],'normalized_l1':float(abs(fast-ref).sum()/max(ref.sum(),1e-30)),'mse':float(np.mean((fast-ref)**2)),'energy_error_rgb':(abs(fast.sum((0,1))-ref.sum((0,1)))/np.maximum(ref.sum((0,1)),1e-30)).tolist()}
                np.save(args.output/(Path(name).stem+('-interaction' if interactive else '-idle')+'.npy'),fast)
            rows.append(row);np.save(args.output/(Path(name).stem+'-reference.npy'),ref);print(name,{k:round(v['normalized_l1'],4) for k,v in row['modes'].items()},flush=True)
        (args.output/'quality.json').write_text(json.dumps({'build':build_identity(),'cases':rows,'limits':'768 independent sample phases at160x100. Fast is an estimate; these measurements do not qualify every field, scene or disconnected pupil.'},indent=2))
    finally:g.close()
if __name__=='__main__':main()
