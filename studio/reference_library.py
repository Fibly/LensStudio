"""Local, provenance-aware empirical shape priors. Never bypass optical checks."""
import hashlib,json,math
from pathlib import Path
import numpy as np
from .model import Project
from .optics import focal_lengths


def topology(p):
    # Distinguish stops, cylinders, cemented boundaries and surface order.
    return '|'.join(s.kind+(' G' if s.material!='Air' else ' A') for s in p.surfaces)


def shape(p):
    f=abs(focal_lengths(p)[0])
    if not math.isfinite(f) or f<=1e-6:raise ValueError('Invalid focal length')
    return np.array([v for s in p.surfaces for v in (s.radius/f,s.thickness/f)])


def train_library(manifest_path,cancel=None):
    from .design import finite_spots,manufacturing_check
    manifest_path=Path(manifest_path);manifest=json.loads(manifest_path.read_text(encoding='utf8'))
    if manifest.get('schema')!=1:raise ValueError('Unsupported reference manifest schema')
    limits={'min_valid_fraction':.6,'max_rms_over_efl':.005,'max_abs_distortion_percent':10.,**manifest.get('limits',{})}
    if not all(math.isfinite(float(v)) for v in limits.values()):raise ValueError('Non-finite qualification limit')
    if not 0<limits['min_valid_fraction']<=1 or limits['max_rms_over_efl']<=0 or limits['max_abs_distortion_percent']<=0:raise ValueError('Invalid qualification limits')
    entries=[];rejected=[];seen=set();normalized_seen=[]
    for record in manifest.get('records',[]):
        if cancel and cancel.is_set():raise InterruptedError('Reference training cancelled')
        try:
            if record.get('verified_prescription') is not True or record.get('altered') is not False:
                raise ValueError('Requires reviewed complete prescription and explicit altered=false')
            if not record.get('source') or not record.get('family'):raise ValueError('Source and design/patent family required')
            path=(manifest_path.parent/record['path']).resolve()
            if path.suffix.lower()!='.lens':raise ValueError('Import and review the source as a native .lens project first')
            p=Project.load(path)
            if p.focusing.get('enabled') or any(c['groups'] for c in p.configurations):raise ValueError('Use a reviewed static configuration for reference training')
            fingerprint=hashlib.sha256(json.dumps({'surfaces':[s.__dict__ for s in p.surfaces],'materials':{k:m.__dict__ for k,m in p.materials.items()},'sensor_distance':p.sensor_distance},sort_keys=True).encode()).hexdigest()
            if fingerprint in seen:raise ValueError('Duplicate optical prescription; excluded to prevent split leakage')
            normalized=shape(p).reshape(-1,2);reference_f=abs(focal_lengths(p)[0]);descriptor=np.array([v for i,s in enumerate(p.surfaces) for v in [*normalized[i],s.aperture/reference_f,s.conic,p.materials[s.material].index(.5875618),*s.coefficients]])
            if any(key==topology(p) and len(old)==len(descriptor) and np.max(abs(old-descriptor))<1e-5 for key,old in normalized_seen):raise ValueError('Near-duplicate normalized optical design; review family assignment before training')
            seen.add(fingerprint);normalized_seen.append((topology(p),descriptor));manufacturing_check(p,p.jitter)
            f=abs(focal_lengths(p)[0]);rows=finite_spots(p,p.preview['distance'],17,cancel)
            if any(r['valid_fraction']<limits['min_valid_fraction'] for r in rows):raise ValueError('Insufficient valid rays at one or more sampled fields/wavelengths')
            if any(r['rms_mm']/f>limits['max_rms_over_efl'] for r in rows):raise ValueError('Spot RMS exceeds qualification limit')
            if any(abs(r['distortion_percent'])>limits['max_abs_distortion_percent'] for r in rows):raise ValueError('Distortion exceeds qualification limit')
            entries.append({'family':record['family'],'source':record['source'],'sha256':fingerprint,'project':p.to_dict(),
                            'efl_mm':f,'conditions':{'fields_deg':p.fields,'wavelengths_um':p.wavelengths,'distance_mm':p.preview['distance']},
                            'metrics':rows,'topology':topology(p),'shape':shape(p).tolist()})
        except (ValueError,KeyError,TypeError,OSError) as e:rejected.append({'path':record.get('path',''),'reason':str(e)})
    families=sorted({e['family'] for e in entries},key=lambda f:hashlib.sha256(f.encode()).hexdigest())
    holdout=set(families[-max(1,math.ceil(len(families)*.2)):]) if len(families)>1 else set(families)
    for e in entries:e['split']='holdout' if e['family'] in holdout else 'train'
    priors=[]
    for key in sorted({e['topology'] for e in entries}):
        train=[e for e in entries if e['split']=='train' and e['topology']==key]
        if len({e['family'] for e in train})<2:continue
        # Equal weight per family prevents numerous patent variants dominating.
        family_shapes=[np.mean([e['shape'] for e in train if e['family']==family],axis=0) for family in sorted({e['family'] for e in train})]
        x=np.array(family_shapes);cov=np.cov(x,rowvar=False);cov=.8*cov+.2*np.diag(np.diag(cov))
        priors.append({'topology':key,'count':len(train),'families':len(x),'mean':x.mean(0).tolist(),'covariance':cov.tolist()})
    return {'schema':1,'kind':'LensStudio empirical shape prior','limits':limits,'entries':entries,'priors':priors,'rejected':rejected,
            'note':'Qualification applies only to listed sampled conditions. Holdout families are excluded from priors; no held-out solver improvement is claimed. Glass, apertures and asphere terms are not learned. Private input prescriptions are embedded; keep this bundle local.'}


def load_library(path):
    library=json.loads(Path(path).read_text(encoding='utf8'))
    if library.get('schema')!=1 or library.get('kind')!='LensStudio empirical shape prior':raise ValueError('Unsupported reference model')
    for prior in library['priors']:
        n=len(prior['topology'].split('|'))*2;mean=np.asarray(prior['mean'],float);cov=np.asarray(prior['covariance'],float)
        if mean.shape!=(n,) or cov.shape!=(n,n) or not np.isfinite(mean).all() or not np.isfinite(cov).all():raise ValueError('Invalid reference model dimensions/data')
        if not np.allclose(cov,cov.T) or np.linalg.eigvalsh(cov).min()<-1e-9:raise ValueError('Invalid reference covariance')
    return library


def guide_proposal(candidate,base,library,settings,rng,strength=.15):
    prior=next((x for x in library.get('priors',[]) if x['topology']==topology(base)),None)
    if prior is None:return None
    target=rng.multivariate_normal(prior['mean'],prior['covariance']);f=abs(focal_lengths(base)[0]);q=candidate.clone()
    for i,(s,b) in enumerate(zip(q.surfaces,base.surfaces)):
        if b.radius:
            bound=float(settings['radius_fraction']);value=(1-strength)*s.radius+strength*target[2*i]*f
            s.radius=float(np.copysign(np.clip(abs(value),abs(b.radius)*(1-bound),abs(b.radius)*(1+bound)),b.radius))
        if b.thickness:
            bound=float(settings['air_gap_fraction'] if b.material=='Air' else settings['glass_thickness_fraction'])
            value=(1-strength)*s.thickness+strength*target[2*i+1]*f
            s.thickness=float(np.clip(value,b.thickness*(1-bound),b.thickness*(1+bound)))
    return q
