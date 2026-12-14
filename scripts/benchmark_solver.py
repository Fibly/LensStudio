"""Reproducible equal-evaluation-budget comparison; no speed claim implied."""
import json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from studio.model import example
from studio.design import jitter_optimize

results=[]
for seed in (17,42,123):
    for learned in (False,True):
        p=example();p.fields=[0,5,10];p.wavelengths=[.5875618]
        for s in p.surfaces:s.aperture=5
        start=time.perf_counter()
        candidate,report=jitter_optimize(p,{'iterations':80,'sample_grid':9,'seed':seed,'surrogate':learned})
        results.append({'seed':seed,'ml':learned,'seconds':time.perf_counter()-start,**report})
destination=Path(__file__).resolve().parents[1]/'validation'/'solver-comparison.json'
destination.write_text(json.dumps(results,indent=2),encoding='utf8')
for row in results:print(row['seed'],row['ml'],row['best_score'],row['seconds'],row['surrogate_ranked_proposals'])
