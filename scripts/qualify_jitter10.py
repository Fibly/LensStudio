"""Compatibility entry point for staged, read-only model qualification."""
import argparse
import copy
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.model_staging import output_directory
from scripts.qualify_jitter14 import qualify
from studio.jitter_model import Guidance


def main(*,corpus=None,out=None,model_path=None):
    parser=argparse.ArgumentParser()
    parser.add_argument('--families',type=int,default=9)
    parser.add_argument('--seeds',type=int,default=3)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--corpus',type=Path)
    parser.add_argument('--model-dir',type=Path)
    parser.add_argument('--calibration-only',action='store_true')
    args=parser.parse_args()
    if args.families<3 or args.families%3 or args.seeds<1:
        parser.error('Use a positive multiple of three families and at least one seed')
    if not args.calibration_only and (args.families<9 or args.seeds<3):
        parser.error('Admission requires nine families and three seeds; use --calibration-only for a smaller probe')
    output=output_directory(args.output or out or Path('validation/navigation10/jitter'))
    model_path=(args.model_dir or model_path or ROOT/'studio/assets/jitter-model-v2').resolve()
    corpus=(args.corpus or corpus or ROOT/'training/jitter10/broad-v2.jsonl').resolve()
    output.mkdir(parents=True,exist_ok=True)
    calibration=qualify(corpus,model_path,output/'calibration',families=args.families,seeds=args.seeds)
    result=calibration if args.calibration_only else qualify(corpus,model_path,output/'held-out',
        split='test',families=args.families,seeds=args.seeds,calibration=calibration)
    metadata=copy.deepcopy(Guidance(model_path).metadata)
    admitted=[] if args.calibration_only else result['admitted_families']
    metadata.update(admitted_families=admitted,performance_admitted=len(admitted)==3)
    metadata['qualification']['search']=result['family_qualification']
    (output/'candidate-metadata.json').write_text(json.dumps(metadata,indent=2),encoding='utf8')
    (output/'qualification.json').write_text(json.dumps(result,indent=2),encoding='utf8')


if __name__=='__main__':main()
