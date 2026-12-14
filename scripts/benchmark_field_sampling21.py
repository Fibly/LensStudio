"""Paired complete CPU renders with exact old/new field-CDF sample comparisons."""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import types

import numpy as np

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--baseline-file',type=Path)
    parser.add_argument('--revision',default='HEAD')
    parser.add_argument('--pairs',type=int,default=32)
    args=parser.parse_args()
    if args.pairs<2:parser.error('At least two alternating pairs are required')
    args.output=args.output.resolve();args.output.parent.mkdir(parents=True,exist_ok=True)
    os.environ['LOCALAPPDATA']=str(args.output.parent/'field-benchmark-profile/local')
    os.environ['LENSSTUDIO_SETTINGS_DIR']=str(args.output.parent/'field-benchmark-profile/settings')
    from studio import pupil_sampling as sampling
    from studio.model import example
    from studio.optics import packed
    from studio.render import cpu_preview
    if args.baseline_file:
        source=args.baseline_file.read_bytes();identity=str(args.baseline_file.resolve())
    else:
        source=subprocess.check_output(['git','show',args.revision+':studio/pupil_sampling.py'],cwd=ROOT)
        identity=args.revision+':studio/pupil_sampling.py'
    baseline=types.ModuleType('studio._field_baseline21');baseline.__package__='studio'
    sys.modules[baseline.__name__]=baseline
    exec(compile(source,identity,'exec'),baseline.__dict__)
    original=sampling.ConeDomain.sample
    @contextmanager
    def implementation(method):
        sampling.ConeDomain.sample=baseline.ConeDomain.sample if method=='baseline' else original
        try:yield
        finally:sampling.ConeDomain.sample=original
    result={'baseline':identity,'baseline_sha256':hashlib.sha256(source).hexdigest(),
            'current_sha256':hashlib.sha256((ROOT/'studio/pupil_sampling.py').read_bytes()).hexdigest(),
            'scope':'Warm CPU Reference frames with the same prepared proposal and native transport; sampling method is the sole changed component.',
            'pairs':args.pairs,'cases':[],'passed':False}
    for name,lens,scene in [('singlet','Studio singlet','Focus chart'),
                            ('gauss','Double Gauss study','Focus chart'),
                            ('bokeh','Double Gauss study','Bokeh lights')]:
        p=example(lens);p.preview['scene']=scene
        wavelength=p.wavelengths[384%len(p.wavelengths)];s=packed(p,wavelength)
        sampling.prepare_importance(p,s,wavelength);sampling.refine_importance(p,s,wavelength)
        saved=p.to_dict()
        for width,height in [(80,53),(320,214)]:
            origins=sampling.sensor_origins(p,width,height)
            importance,_=sampling.importance_for(p,s)
            assert importance is not None and importance.probabilities.ndim==2
            u,v=sampling.random_coordinates(len(origins),384)
            integration=sampling.domain(s)
            expected=baseline.ConeDomain.sample(integration,origins,u,v,importance)
            actual=original(integration,origins,u,v,importance)
            for left,right in zip(expected,actual):np.testing.assert_array_equal(left,right)
            times={label:[] for label in ('baseline','current')}
            for label in times:
                with implementation(label):cpu_preview(p,width,height,384)
            for pair in range(args.pairs):
                images={}
                order=list(times) if pair%2==0 else list(reversed(times))
                for label in order:
                    with implementation(label):
                        start=time.perf_counter();images[label]=cpu_preview(p,width,height,384)
                        times[label].append((time.perf_counter()-start)*1000)
                np.testing.assert_array_equal(images['baseline'],images['current'])
            medians={label:float(np.median(values)) for label,values in times.items()}
            row={'case':name,'dimensions':[width,height],'median_ms':medians,
                 'p95_ms':{label:float(np.percentile(values,95)) for label,values in times.items()},
                 'speedup':medians['baseline']/medians['current'],'samples_directions_pdf_and_pixels_bit_exact':True,
                 'raw_ms':times}
            result['cases'].append(row)
            assert p.to_dict()==saved
            print(json.dumps({k:v for k,v in row.items() if k!='raw_ms'}),flush=True)
            args.output.write_text(json.dumps(result,indent=2))
    result['passed']=True;args.output.write_text(json.dumps(result,indent=2))


if __name__=='__main__':main()
