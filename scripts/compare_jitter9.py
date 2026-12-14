"""Measured comparisons; preserve the legacy sensor-refocusing policy explicitly."""
import json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from studio.model import example
from studio.optics import autofocus,focal_lengths
from studio.design import jitter_optimize
from studio.jitter_contract import JitterRequest
from studio.jitter_metrics import Evaluator
from studio.jitter_search import run
from studio.startup import build_identity


def main():
    folder=Path('validation/stability9/jitter');folder.mkdir(parents=True,exist_ok=True);rows=[]
    for name in ('Singlet study','Zoom study','Double Gauss study'):
        p=example(name);p.analysis['backend']='cpu';p.wavelengths=[.5875618];p.fields=[0.,2.];p.analysis['fields']=[{'x':0.,'y':0.},{'x':2.,'y':0.}];p=autofocus(p,p.preview['distance'])
        settings={'evaluations':64,'seconds':60,'sample_grid':11,'validation_grid':25,'guidance':False,'local_models':False,
                  'conditions':{'fields':[[0,0],[2,0]],'wavelengths':p.wavelengths,'zooms':[p.zoom]},
                  'goals':[{'type':'spot_circle','target':0,'tolerance':.1},{'type':'coma_proxy','target':0,'weight':.2},
                           {'type':'distortion','target':0,'weight':.2},{'type':'focal_length','target':focal_lengths(p)[0],'tolerance':5,'weight':.2}]}
        request=JitterRequest.create(p,settings);evaluation=Evaluator(request.settings);row={'case':name,'legacy':{},'conventional':{}}
        t=time.perf_counter();candidate,report=jitter_optimize(p,{'iterations':64,'sample_grid':11,'seed':42,'max_new_aspheres':0,'surrogate':False,'zooms':[p.zoom]})
        row['legacy']={'seconds':time.perf_counter()-t,'legacy_report':report,'independent_common_objectives':evaluation(candidate,31,independent=True),'sensor_plane_mm':candidate.image_plane()}
        t=time.perf_counter();result=run(request)
        row['conventional']={'seconds':time.perf_counter()-t,'report':{k:v for k,v in result.report.items() if k not in ('checkpoint','pareto_candidates')},'independent_common_objectives':evaluation(result.candidate(),31,independent=True),'sensor_plane_mm':result.candidate().image_plane()}
        rows.append(row);print(name,'complete',flush=True)
    p=example('Anamorphic study');p.analysis['backend']='cpu';p.wavelengths=[.4861327,.6562725]
    for s in p.surfaces:
        if s.kind=='cylinder':s.angle=25
    settings={'evaluations':64,'seconds':60,'sample_grid':17,'validation_grid':25,'guidance':False,
              'conditions':{'fields':[[0,0],[2,1],[-2,-1]],'wavelengths':p.wavelengths},
              'goals':[{'type':'rms_spot','target':0,'tolerance':.1},{'type':'squeeze','target':1.5,'tolerance':.2},
                       {'type':'transmission','target':.5,'relation':'min','weight':.2,'tolerance':.1}]}
    broad={}
    for local in (False,True):
        result=run(JitterRequest.create(p,{**settings,'local_models':local}))
        broad['local_models' if local else 'conventional']={k:v for k,v in result.report.items() if k not in ('checkpoint','pareto_candidates')}
    report={'build':build_identity(),'legacy_goal_cases':rows,'broader_xy_spectral_case':broad,
            'limits':'The legacy objective is a weighted linear normalized score and automatically refocuses the sensor on every proposal. New Jitter uses squared tolerance-normalized objectives, locks the sensor by default and reserves independent validation within its evaluation budget. Common 31-grid CPU objectives are reported for both; these policy differences prevent a universal speed/merit equivalence claim.'}
    (folder/'baseline-comparison.json').write_text(json.dumps(report,indent=2))


if __name__=='__main__':main()
