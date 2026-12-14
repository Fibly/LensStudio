"""Dense-reference bias and seed noise of point bins versus deterministic footprints."""
import argparse,json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from studio.model import example
from studio.render import GPU,physical_flare
from studio.flare_preview import PhysicalFlarePreview
from studio.startup import build_identity


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=Path('validation/stability9/flare-noise'));parser.add_argument('--seeds',type=int,default=4);args=parser.parse_args()
    out=args.output;out.mkdir(parents=True,exist_ok=True);g=GPU();rows=[];budget=.5
    try:
        for name,source in [('Zoom study',.1),('Double Gauss study',.1),('Double Gauss study',.35)]:
            p=example(name);p.preview['light_x']=source;reference=np.load(Path('validation/preview8/dense-final')/(name.replace(' ','-')+'-'+str(source)+'-reference.npy'))
            row={'case':name,'source_x':source,'resolution':[320,180],'seconds_per_seed':budget,'policies':{}}
            for policy in ('point_bins','footprints'):
                frames=[];elapsed=[];counts=[];diagnostics=[];cache=PhysicalFlarePreview()
                # Preparation/warmup is outside the matched accumulation budget.
                if policy=='point_bins':physical_flare(p,320,180,2048,300,gpu=g)
                else:cache.render(p,320,180,g,grid=65,refinement=2)
                for seed in range(42,42+args.seeds):
                    started=time.perf_counter();count=0;accum=np.zeros_like(reference,dtype=float)
                    while count==0 or time.perf_counter()-started<budget:
                        if policy=='point_bins':frame,_,report=physical_flare(p,320,180,2048,seed*1009+count,gpu=g,diagnostics=True)
                        else:
                            cache.entries.clear();frame,_,report=cache.render(p,320,180,g,grid=65,refinement=2)
                        accum+=frame;count+=1
                    frames.append(accum/count);elapsed.append(time.perf_counter()-started);counts.append(count);diagnostics.append(report)
                frames=np.asarray(frames);mean=frames.mean(0);energy=np.max(abs(mean.sum((0,1))-reference.sum((0,1)))/np.maximum(reference.sum((0,1)),1e-30))
                bright=reference.max(2)>=np.percentile(reference.max(2),99)
                row['policies'][policy]={'elapsed_seconds':elapsed,'batches':counts,'variance':float(np.var(frames,axis=0,ddof=1).mean()),'mse':float(((frames-reference)**2).mean()),
                    'normalized_l1':float(abs(mean-reference).sum()/reference.sum()),'energy_error':float(energy),
                    'bright_region_flux_ratio':float(mean[bright].sum()/max(reference[bright].sum(),1e-30)),'raw_maximum':float(mean.max()),'last_diagnostics':diagnostics[-1]}
                np.save(out/(name.replace(' ','-')+'-'+str(source)+'-'+policy+'.npy'),frames)
            old=row['policies']['point_bins'];new=row['policies']['footprints'];row['variance_reduction']=1-new['variance']/max(old['variance'],1e-30);row['mse_reduction']=1-new['mse']/max(old['mse'],1e-30)
            row['dense_accuracy_passed']=new['energy_error']<.02 and new['normalized_l1']<.05
            rows.append(row);print(name,source,row['mse_reduction'],flush=True)
        report={'build':build_identity(),'cases':rows,'cleanup':False,'clamped_weights':False,'passed':all(r['dense_accuracy_passed'] and r['variance_reduction']>=.5 for r in rows),
                'method':f'{args.seeds} independent scrambled Sobol point-bin seeds versus deterministic grid-65 refinement-2 complete-path footprints. Equal wall-time accumulation budgets after warmup; actual final batch overrun reported. No exact-frame cache reused. Dense comparison is independent 4-million-ray bins per path/band.',
                'limits':'Deterministic footprints have zero between-seed variance by construction; this is not a Monte Carlo convergence proof. Dense-reference L1, energy, MSE and bright-region flux report discretization bias. Physical-model variants and other reflection orders need separate dense references.'}
        (out/'report.json').write_text(json.dumps(report,indent=2))
    finally:g.close()


if __name__=='__main__':main()
