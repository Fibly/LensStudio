"""Sequential CPU condition-batch parity and end-to-end evaluation timings."""
import argparse
import json
from pathlib import Path
import sys
import time

import numpy as np
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from performance14_common import identity


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    from studio.evaluation import EvaluationContext
    from studio.model import example
    from studio.optics import analyze
    rows=[]
    for name in ('Studio singlet','Zoom study','Double Gauss study'):
        p=example(name);p.analysis['backend']='cpu'
        reference=analyze(p,31)
        for batch in (False,True):
            samples=[]
            for _ in range(15):
                start=time.perf_counter()
                with EvaluationContext(batch_conditions=batch) as context:
                    result=analyze(p,31,context=context)
                samples.append((time.perf_counter()-start)*1000)
                assert result['rows']==reference['rows']
                for a,b in zip(result['spots'],reference['spots']):np.testing.assert_array_equal(a,b)
            rows.append({'lens':name,'batch_conditions':batch,'p50_ms':float(np.median(samples[3:])),
                         'p95_ms':float(np.percentile(samples[3:],95)),'samples_ms':samples,'parity_passed':True})
    report={'identity':identity(),'cases':rows,'default_enabled':False,
            'policy':'Explicit LENSSTUDIO_EVALUATION_BATCH=1 trial only; enable by default only after repeatable matched-output end-to-end improvement.'}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2))
    print(json.dumps(rows,indent=2),flush=True)


if __name__=='__main__':main()
