"""Paired per-metric error ensemble; training-only dependencies, family splits."""
import argparse,os,sys,json,hashlib
from pathlib import Path
os.environ.setdefault('OPENBLAS_NUM_THREADS','1');os.environ.setdefault('OMP_NUM_THREADS','1')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from train_jitter10_models import train
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--corpus',type=Path,default=Path('training/jitter11/paired-v3.jsonl'));parser.add_argument('--output',type=Path,default=Path('training/jitter11/fidelity-v3'));parser.add_argument('--epochs',type=int,default=25);args=parser.parse_args()
    corpus=args.corpus;output=args.output
    train(corpus,output,args.epochs,delta=True,verbose=False)
    m=json.loads((output/'metadata.json').read_text());m['solver']='ABI11 FP64 physical CPU transport; paired11/21/31 grids, convergence-masked labels'
    m['trainer_source_sha256']=hashlib.sha256(Path(__file__).with_name('train_jitter10_models.py').read_bytes()).hexdigest()
    (output/'metadata.json').write_text(json.dumps(m,indent=2))
    (output/'PROVENANCE.md').write_text('# Fidelity error v3\n\nSigned per-metric grid31 minus grid11 errors from the 5,000-record paired physical corpus. Complete-family splits; comparison, interval coverage and individually qualified heads are recorded in metadata.json. This ensemble schedules counted promotions only. It cannot accept a candidate or replace independent CPU validation.\n')
    print(json.dumps({'model':m['model_id'],'qualified_heads':m['qualified_heads'],'test_mse':m['qualification']['test_physical_mse']},indent=2))
