"""Audit near-duplicate prescriptions across the complete-family train/test split."""
import json,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from scipy.spatial import cKDTree
from studio.model import Project


def geometry(p):
    vector=[]
    for s in p.surfaces:
        m=p.materials[s.material];n=m.index(.5875618);disp=m.index(.4861327)-m.index(.6562725)
        vector.extend([np.sign(s.radius)*10,np.log(max(abs(s.radius),1e-20)),np.log(max(s.thickness,1e-20)),np.log(s.aperture),np.log(max(n-1,1e-20)),np.log(max(abs(disp),1e-20))])
    vector.append(np.log(p.sensor_distance));return vector


def main():
    metadata_path=Path('studio/assets/jitter-model-v1/metadata.json');metadata=json.loads(metadata_path.read_text());held=set(metadata['held_out_families']);groups={}
    for line in Path('training/jitter9/pilot.jsonl').open():
        row=json.loads(line);p=Project.from_dict(row['prescription']);groups.setdefault(len(p.surfaces),[]).append((row['record'],row['family'],geometry(p)))
    matches=[];minimum=None
    for size,rows in groups.items():
        train=[r for r in rows if r[1] not in held];test=[r for r in rows if r[1] in held]
        if not train or not test:continue
        tree=cKDTree(np.asarray([r[2] for r in train]));distance,index=tree.query([r[2] for r in test],p=np.inf)
        minimum=min(minimum if minimum is not None else np.inf,float(distance.min()))
        for i,d in enumerate(distance):
            if d<=np.log(1.02):matches.append({'test_record':test[i][0],'test_family':test[i][1],'train_record':train[index[i]][0],'train_family':train[index[i]][1],'maximum_log_parameter_distance':float(d)})
    report={'records':sum(len(rows) for rows in groups.values()),'held_out_families':sorted(held),'cross_split_near_duplicate_pairs':len(matches),'nearest_cross_split_log_distance':minimum,
            'rule':'Same complete surface count/order and curvature signs; every radius, thickness, aperture, (reference index minus one), chromatic index span and sensor distance within 2% multiplicatively. All perturbations and infeasible records included. Conditions and random UIDs excluded.',
            'matches':matches[:64],'passed':not matches,'limits':'This numerical geometry audit does not classify all possible optically equivalent families.'}
    out=Path('validation/stability9/jitter');out.mkdir(parents=True,exist_ok=True);(out/'corpus-audit.json').write_text(json.dumps(report,indent=2));metadata['qualification']['near_duplicate_audit']={k:v for k,v in report.items() if k!='matches'};metadata_path.write_text(json.dumps(metadata,indent=2));print(json.dumps({k:v for k,v in report.items() if k!='matches'},indent=2))


if __name__=='__main__':main()
