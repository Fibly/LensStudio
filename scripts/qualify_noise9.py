"""Matched wall-time Reference comparisons with independent seeds and no cleanup."""
import argparse,json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from studio.model import example,Surface
from studio.render import GPU,cpu_preview
from studio.pupil_sampling import _adaptive,_sparse,_importance
from studio.startup import build_identity


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=Path('validation/stability9/noise'));parser.add_argument('--seeds',type=int,default=4);args=parser.parse_args()
    out=args.output;out.mkdir(parents=True,exist_ok=True);g=GPU();rows=[];budget=1.5
    try:
        for name in ('Double Gauss study','Anamorphic study','Larger prescription'):
            p=example('Zoom study' if name=='Larger prescription' else name);p.physics['polarization']=True;p.preview.update(scene='Focus chart',adaptive_sampling=True);p.wavelengths=[.5875618]
            if name=='Anamorphic study':
                for s in p.surfaces:
                    if s.kind=='cylinder':s.angle=31
            if name=='Larger prescription':
                # Four real, transparent planar air interfaces lengthen transport
                # without changing the original lens's focus or radiance.
                p.surfaces[-1].thickness=2.;p.surfaces.extend([Surface(0,2.,40.,'Air','plane') for _ in range(4)]);p.surfaces[-1].thickness=0.;p.sensor_distance-=8
                p.configurations=[{'name':'Fixed configuration','position':0.,'groups':{}}]
            p.validate();width,height=256,160
            # Same independent dense transport and wavelengths for both policies.
            _adaptive.clear();_sparse.clear();_importance.clear();reference=np.mean([g.render_samples(p,width,height,100000+index*256,256)[0] for index in range(4)],axis=0)
            np.save(out/(name.replace(' ','-')+'-reference.npy'),reference)
            row={'case':name,'resolution':[width,height],'surfaces':len(p.surfaces),'seconds_per_seed':budget,'policies':{}}
            for policy in ('previous_cpu_physical','gpu_resident','gpu_adaptive'):
                images=[];times=[];counts=[];cold=[];diagnostics=[]
                for seed in range(42,42+args.seeds):
                    _adaptive.clear();_sparse.clear();_importance.clear();p.preview['adaptive_sampling']=policy=='gpu_adaptive'
                    prepared=time.perf_counter()
                    (g.render(p,width,height,0) if policy!='previous_cpu_physical' else cpu_preview(p,width,height,0))
                    cold.append(time.perf_counter()-prepared);sample=seed*1009;count=0;accum=np.zeros_like(reference,dtype=float);started=time.perf_counter()
                    while time.perf_counter()-started<budget:
                        if policy=='previous_cpu_physical':frame,report=cpu_preview(p,width,height,sample+count,diagnostics=True);number=1
                        else:frame,report=g.render_samples(p,width,height,sample+count,6);number=6
                        accum+=frame*number;count+=number
                    times.append(time.perf_counter()-started);counts.append(count);images.append(accum/count);diagnostics.append(report)
                images=np.asarray(images);variance=float(np.mean(np.var(images,axis=0,ddof=1)));mse=float(np.mean((images-reference)**2));relative_energy=float(np.max(abs(images.mean(0).sum((0,1))-reference.sum((0,1)))/np.maximum(reference.sum((0,1)),1e-30)))
                row['policies'][policy]={'variance':variance,'mse':mse,'per_seed_samples':counts,'elapsed_seconds':times,'cold_preparation_seconds':cold,'mean_maximum':float(images.max((1,2,3)).mean()),'max_integrated_energy_error':relative_energy,'last_diagnostics':diagnostics[-1]}
                np.save(out/(name.replace(' ','-')+'-'+policy+'.npy'),images)
            old=row['policies']['previous_cpu_physical'];new=row['policies']['gpu_adaptive']
            row.update(sample_throughput_speedup=float(np.mean(np.asarray(new['per_seed_samples'])/new['elapsed_seconds'])/np.mean(np.asarray(old['per_seed_samples'])/old['elapsed_seconds'])),variance_reduction=1-new['variance']/max(old['variance'],1e-30),mse_reduction=1-new['mse']/max(old['mse'],1e-30))
            rows.append(row);print(json.dumps({k:v for k,v in row.items() if k!='policies'}),flush=True)
        result={'build':build_identity(),'cases':rows,'cleanup':False,'clamped_weights':False,'method':f'{args.seeds} R2 scrambles; same prescription, scene, physical models and wall-time budget. CPU physical baseline is a policy comparison, not a prior GPU build speed claim. Dense comparison uses 1024 independent sample phases; cold preparation measured separately. Variance is between-seed variance, MSE includes finite-reference bias. All raw peaks retained.',
                'complex_case_target_passed':all(r['sample_throughput_speedup']>=2 and r['variance_reduction']>=.5 for r in rows)}
        (out/'report.json').write_text(json.dumps(result,indent=2))
    finally:g.close()


if __name__=='__main__':main()
