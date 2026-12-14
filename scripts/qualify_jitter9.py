"""Held-out complete-family search qualification with exact candidate validation."""
import argparse,copy,json,os,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from studio.model import Project
from studio.optics import analyze
from studio.jitter_contract import JitterRequest
from studio.jitter_search import run
from studio.jitter_model import PilotGuidance as Guidance
from studio.startup import build_identity


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=Path('validation/stability9/jitter'));args=parser.parse_args()
    from scripts.model_staging import output_directory
    out=output_directory(args.output);out.mkdir(parents=True,exist_ok=True)
    os.environ['LOCALAPPDATA']=str(out/'profile/local');os.environ['LENSSTUDIO_SETTINGS_DIR']=str(out/'profile/settings')
    model=Guidance();families=model.metadata['held_out_families'];selected={}
    for line in Path('training/jitter9/pilot.jsonl').open():
        row=json.loads(line)
        if row['family'] in families and row['feasible'] and row['family'] not in selected:selected[row['family']]=row
    rows=[]
    for family in families:
        p=Project.from_dict(selected[family]['prescription']);p.analysis['backend']='cpu';p.wavelengths=[.5875618]
        q=p.clone();q.analysis['fields']=[{'x':0.,'y':0.},{'x':2.,'y':1.}];target=analyze(q,11)['efl_x_mm']
        settings={'preset':'Quick','evaluations':64,'seconds':15,'sample_grid':11,'validation_grid':25,'local_models':False,'local_learning':False,
                  'conditions':{'fields':[[0,0],[2,1]],'wavelengths':p.wavelengths,'distances':[2000.],'zooms':[0.]},
                  'goals':[{'type':'rms_spot','target':0,'relation':'max','weight':1,'tolerance':.02},
                           {'type':'focal_length','target':target,'weight':.2,'tolerance':2},
                           {'type':'transmission','target':.65,'relation':'min','weight':.1,'tolerance':.1}],
                  'experimental_guidance':True}
        pair={'family':family,'surfaces':len(p.surfaces),'runs':[]}
        for seed in (42,43,44):
            row={'seed':seed}
            for guided in (False,True):
                result=run(JitterRequest.create(p,{**settings,'seed':seed,'guidance':guided}),model_path=model.path if guided else None);report=result.report
                name='guided' if guided else 'conventional';row[name]={key:report[key] for key in ('status','apply_allowed','elapsed_seconds','evaluations','initial_merit','best_merit','initial_verified_merit','verified_merit','model_provenance','pretrained_ranked_proposals')}
                row[name]['history']=report['history']
            conventional=row['conventional'];guided=row['guided'];threshold=conventional['best_merit']
            def time_to(run):
                elapsed=0.
                for h in run['history']:
                    elapsed+=h['seconds']
                    if h.get('best_merit') is not None and h['best_merit']<=threshold:return elapsed
                return None
            a,b=time_to(conventional),time_to(guided)
            row['same_search_merit_speedup']=a/b if a and b else None
            row['verified_merit_improvement']=1-guided['verified_merit']/conventional['verified_merit'] if guided['verified_merit'] is not None and conventional['verified_merit'] not in (None,0) else None
            pair['runs'].append(row)
        rows.append(pair);(out/'held-out-progress.json').write_text(json.dumps(rows,indent=2));print(f'Held-out family {family} complete',flush=True)
    speeds=[r['same_search_merit_speedup'] for f in rows for r in f['runs'] if r['same_search_merit_speedup'] is not None];merits=[r['verified_merit_improvement'] for f in rows for r in f['runs'] if r['verified_merit_improvement'] is not None]
    baseline=sum(r['conventional']['apply_allowed'] for f in rows for r in f['runs']);guided=sum(r['guided']['apply_allowed'] for f in rows for r in f['runs']);total=sum(len(f['runs']) for f in rows)
    result={'build':build_identity(),'families':rows,'median_search_time_to_same_merit_speedup':float(np.median(speeds)) if speeds else None,'median_verified_merit_improvement':float(np.median(merits)) if merits else None,'conventional_verified_feasibility':baseline/total,'guided_verified_feasibility':guided/total,
            'limits':'Search time-to-merit is provisional; only finalists receive independent high-fidelity validation. Both runs use the same Quick budget. A definitive 2x time-to-verified-merit gate requires repeated validation at the threshold and is not inferred from predictions.'}
    # A provisional time-to-search-merit measurement never admits the stronger
    # time-to-verified-merit target. Admission requires the complete evidence.
    result['performance_admitted']=False;result['experimental']=True
    (out/'held-out.json').write_text(json.dumps(result,indent=2));metadata=copy.deepcopy(model.metadata);metadata['qualification'].update({k:v for k,v in result.items() if k not in ('families','build')});metadata['performance_admitted']=False
    (out/'candidate-metadata.json').write_text(json.dumps(metadata,indent=2));print(json.dumps({k:v for k,v in result.items() if k!='families'},indent=2),flush=True)


if __name__=='__main__':main()
