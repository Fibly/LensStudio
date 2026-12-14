"""Targeted 5k paired-fidelity pilot; private presets are never training inputs."""
import argparse,json,os,sys,time,hashlib
from pathlib import Path
os.environ.setdefault('OPENBLAS_NUM_THREADS','1');os.environ.setdefault('OMP_NUM_THREADS','1')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]));sys.path.insert(0,str(Path(__file__).parent))
import numpy as np
from concurrent.futures import ProcessPoolExecutor
from train_jitter10 import prescription,measure,split_family
from studio.jitter_descriptor import descriptor,HEADS
from studio.design import manufacturing_check
from studio.startup import build_identity

def record(index):
    p,c,family=prescription(index+200000);start=time.perf_counter();tiers={};reason='';converged=False
    try:
        p.validate();manufacturing_check(p,{'min_edge_thickness_mm':.2,'min_air_gap_mm':.05,'max_surface_slope':1.2,'max_asphere_departure_mm':.1})
        for n in (11,21,31):tiers[str(n)]=measure(p,c,n).tolist()
        floors=np.array([.002,1,1,.05,.05,.2,.01,.01,.5,.5,.5,.004,.2,1])
        fine=np.asarray(tiers['31']);medium=np.asarray(tiers['21'])
        converged=bool(np.all(abs(fine[:-1]-medium[:-1])<=.15*np.maximum(abs(fine[:-1]),floors[:-1])))
    except ValueError as error:reason=str(error)
    fine=np.asarray(tiers.get('31',[0.]*len(HEADS)));mask=np.full(len(HEADS),converged);mask[-1]=True
    return {'record':index,'family':family,'split':split_family(family),'descriptor':descriptor(p,c).tolist(),'metrics':fine.tolist(),'mask':mask.tolist(),'converged':converged,'reason':reason,
            'grids':[11,21,31],'tiers':tiers,'metric_delta':(fine-np.asarray(tiers['11'])).tolist() if '31' in tiers else None,'seconds':time.perf_counter()-start,'condition':c,'prescription':p.to_dict()}

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--records',type=int,default=5000);parser.add_argument('--workers',type=int,default=4);parser.add_argument('--generate-only',action='store_true');parser.add_argument('--model-output',type=Path,default=Path('training/jitter11/model-v3'));args=parser.parse_args()
    from scripts.model_staging import output_directory
    output=output_directory(args.model_output) if not args.generate_only else None
    folder=Path('training/jitter11');folder.mkdir(parents=True,exist_ok=True);path=folder/'paired-v3.jsonl';done=sum(1 for _ in path.open()) if path.exists() else 0;begin=time.monotonic()
    with ProcessPoolExecutor(max_workers=args.workers) as pool,path.open('a',encoding='utf8') as stream:
        for i,row in enumerate(pool.map(record,range(done,args.records),chunksize=8),done+1):
            stream.write(json.dumps(row,separators=(',',':'))+'\n')
            if i%250==0:stream.flush();print(f'Paired {i}/{args.records}: {(i-done)/(time.monotonic()-begin):.1f} records/s',flush=True)
    if not args.generate_only:
        from train_jitter10_models import train
        train(path,output,25)
        metadata=json.loads((output/'metadata.json').read_text());metadata.update(model_id='lens-studio-paired-v3-5000',solver='ABI 11 FP64 CPU transport; paired grids11/21/31; 21/31 convergence mask; failures retained',
            paired_fidelity=True,pilot_records=args.records,generator_source_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),build=build_identity())
        (output/'metadata.json').write_text(json.dumps(metadata,indent=2))
        (output/'PROVENANCE.md').write_text('# Paired Jitter pilot v3\n\nGenerated prescription families only; private installed presets and bundled acceptance studies excluded. Grids11/21/31 and per-metric offsets are physically measured. Complete-family train/calibration/test separation. No family is admitted for default guidance before verified search speed and merit qualification.\n')
if __name__=='__main__':main()
