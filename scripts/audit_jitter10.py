"""Corpus family isolation, label parity and independent dense pupil audit."""
import hashlib,json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from studio.model import Project
from studio.optics import analyze
from studio.bokeh import point_bundle
from studio.jitter_descriptor import family_name
from studio.startup import build_identity
from train_jitter10 import measure,split_family


def main():
    path=Path('training/jitter10/broad-v2.jsonl');out=Path('validation/navigation10/jitter');out.mkdir(parents=True,exist_ok=True)
    counts={};families={};qualified={};selected={};hashes={};leaks=[];source_ids=set();records=0
    for line in path.open():
        row=json.loads(line);records+=1;group=row['family'];split=split_family(group);families.setdefault(split,set()).add(group)
        if row['split']!=split:raise AssertionError('Noncanonical family split')
        if row['record'] in source_ids:raise AssertionError('Duplicate record ID')
        source_ids.add(row['record']);counts[split]=counts.get(split,0)+1
        if row['mask'][0]:
            qualified[split]=qualified.get(split,0)+1
            if group not in selected:selected[group]=row
        key=hashlib.sha256(np.asarray(row['descriptor'],np.float32).tobytes()).hexdigest()
        if key in hashes and hashes[key]!=split:leaks.append(key)
        hashes[key]=split
    audit=[]
    # Separate entry point (analysis/bokeh), paired label grid and a denser grid.
    for group,row in list(sorted(selected.items()))[::3]:
        p=Project.from_dict(row['prescription']);c=row['condition'];q=p.clone();q.wavelengths=[c['wavelength']];q.analysis['fields']=[{'x':c['field'][0],'y':c['field'][1]}]
        data=analyze(q,31,distance=c['distance']);r=data['rows'][0];band=point_bundle(q,c['field'],distance=c['distance'],n=31)[0]
        independent=np.array([r['rms_mm'],data['efl_x_mm'],data['efl_y_mm'],band['rays'][:,7].sum()/band['total_rays'],1-r['throughput_fraction'],r['distortion_vector_percent'],r['centroid_x_mm'],r['centroid_y_mm']])
        expected=np.array(row['metrics'])[:8];np.testing.assert_allclose(independent,expected,rtol=1e-9,atol=1e-10)
        dense=measure(p,c,63);base=np.array(row['metrics']);floors=np.array([.002,1,1,.05,.05,.2,.01,.01,.5,.5,.5,.004,.2,1])
        audit.append({'family':group,'kind':family_name(p),'surfaces':len(p.surfaces),'independent_grid31_max_abs_error':float(abs(independent-expected).max()),
                      'grid63_max_relative_change':float(np.max(abs(dense[:-1]-base[:-1])/np.maximum(abs(dense[:-1]),floors[:-1]))),
                      'grid63_converged':bool(np.all(abs(dense[:-1]-base[:-1])<=.15*np.maximum(abs(dense[:-1]),floors[:-1])))})
    result={'build':build_identity(),'records':records,'split_counts':counts,'qualified_counts':qualified,'families':{k:sorted(v) for k,v in families.items()},'exact_descriptor_cross_split_leaks':leaks,
            'independent_audit':audit,'dense_convergence_fraction':sum(a['grid63_converged'] for a in audit)/len(audit),
            'corpus_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'passed':not leaks,'limits':'All labels require 15/31-grid convergence; grid63 audit reports remaining pupil limitations. Complete base families and all condition variants remain isolated. No bundled study or relatives are generated.'}
    (out/'corpus-audit.json').write_text(json.dumps(result,indent=2));print(json.dumps({k:v for k,v in result.items() if k not in ('families','independent_audit')},indent=2),flush=True)

if __name__=='__main__':main()
