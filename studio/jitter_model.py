"""Offline NumPy ensemble inference; predictions never authorize a candidate."""
import hashlib,json
from pathlib import Path
import numpy as np
from io import BytesIO
from .jitter_contract import condition_rows
from .optimize import operand_error

MAX_SURFACES=24
HEADS=('rms_spot','focal_length','focal_length_y','transmission','feasibility')


def descriptor(project,condition):
    p=project;scale=max(s.aperture for s in p.surfaces);features=[];before=1.
    kinds={'sphere':0,'plane':1,'asphere':2,'cylinder':3,'stop':4}
    for s in p.surfaces:
        after=before if s.kind=='stop' else p.materials[s.material].index(condition['wavelength'])
        features.extend([scale/s.radius if s.radius else 0.,s.thickness/scale,s.aperture/scale,s.conic,
                         s.coefficients[0]*scale**3,s.coefficients[1]*scale**5,before-1,after-1,*[float(kinds[s.kind]==i) for i in range(5)]])
        before=after
    if len(p.surfaces)>MAX_SURFACES:raise ValueError('Prescription exceeds the bundled descriptor coverage')
    features.extend([0.]*(13*(MAX_SURFACES-len(p.surfaces))))
    features.extend([len(p.surfaces)/MAX_SURFACES,p.sensor_distance/scale,p.sensor_width/scale,p.sensor_height/scale,
                     scale/(condition['distance'] if np.isfinite(condition['distance']) else 1e30),*np.tan(np.deg2rad(condition['field'])),condition['wavelength'],np.log(scale),condition['zoom']])
    return np.asarray(features,np.float32)


class PilotGuidance:
    def __init__(self,path=None):
        folder=Path(path or Path(__file__).with_name('assets')/'jitter-model-v1')
        self.metadata=json.loads((folder/'metadata.json').read_text(encoding='utf-8'));self.path=folder
        raw=(folder/'weights.npz').read_bytes()
        if hashlib.sha256(raw).hexdigest()!=self.metadata['weights_sha256']:raise ValueError('Bundled optimizer model checksum mismatch')
        with np.load(BytesIO(raw),allow_pickle=False) as archive:self.weights={name:archive[name] for name in archive.files}
        if self.metadata['descriptor_version']!=1 or self.metadata['heads']!=list(HEADS):raise ValueError('Unsupported optimizer model contract')
    def coverage(self,p,settings):
        bounds=self.metadata['coverage']
        reference=self.metadata.get('analysis_reference_wavelength_um',.5875618)
        if p.analysis.get('reference_wavelength',.5875618)!=reference:return False,'The analysis reference wavelength is outside this model training contract.'
        if not bounds['surfaces'][0]<=len(p.surfaces)<=bounds['surfaces'][1]:return False,'Surface count is outside trained coverage.'
        if p.assemblies or p.focusing.get('enabled') or p.motion.get('enabled') or any(c.get('groups') for c in p.configurations):return False,'Assembly/mechanism models are outside this pilot.'
        if any(p.physics.get(key) for key in ('coatings','polarization','absorption','thermal','radiometry')) or p.barrel.get('enabled'):return False,'Enabled physical or barrel models are outside the pilot.'
        if any(s.kind not in ('sphere','plane') or any(s.decenter) or any(s.tilt) or s.angle or s.conic or any(s.coefficients) for s in p.surfaces):return False,'Aspheric, cylindrical or aligned designs need a separately qualified model.'
        conditions=list(condition_rows(settings,p))
        if any(abs(v)>bounds['field_limit_deg'] for c in conditions for v in c['field']) or any(not bounds['wavelength_um'][0]<=c['wavelength']<=bounds['wavelength_um'][1] for c in conditions):return False,'Field/wavelength is outside trained coverage.'
        if any(not bounds['distance_mm'][0]<=c['distance']<=bounds['distance_mm'][1] for c in conditions):return False,'Subject distance is outside trained coverage.'
        if any(g['type'] not in HEADS for g in settings['goals'] if g.get('weight',1)>0):return False,'A selected goal has no qualified pretrained head.'
        if settings['structure']['enabled']:return False,'Structural search keeps separate local models; this pilot has no structural head.'
        vectors=np.asarray([descriptor(p,c) for c in conditions]);lo=self.weights['coverage_low'];hi=self.weights['coverage_high']
        active=hi-lo>1e-6
        if np.any((vectors[:,active]<lo[active]-.15*(hi[active]-lo[active]))|(vectors[:,active]>hi[active]+.15*(hi[active]-lo[active]))):return False,'The normalized prescription is unfamiliar to the pretrained ensemble.'
        return True,''
    def admission(self,p,settings):
        covered,reason=self.coverage(p,settings);qualified=bool(self.metadata.get('performance_admitted',False));experimental=settings.get('experimental_guidance',False)
        return {'enabled':covered and (qualified or experimental),'covered':covered,'experimental':not qualified,'reason':reason or ('Held-out performance admission passed.' if qualified else 'Pilot has not passed both performance targets; enable experimental guidance explicitly.'),
                'model_id':self.metadata['model_id'],'weights_sha256':self.metadata['weights_sha256'],'training_records':self.metadata['training_records'],'held_out_families':self.metadata['held_out_families'],'qualification':self.metadata.get('qualification',{})}
    def predict(self,vectors):
        w=self.weights;x=(np.asarray(vectors,np.float32)-w['x_mean'])/w['x_scale'];predictions=[]
        for member in range(self.metadata['ensemble_members']):
            h=np.tanh(x@w[f'w1_{member}']+w[f'b1_{member}']);y=h@w[f'w2_{member}']+w[f'b2_{member}'];predictions.append(y*w['y_scale']+w['y_mean'])
        predictions=np.asarray(predictions)
        predictions[:,:,:3]=np.expm1(np.clip(predictions[:,:,:3],-15,15))*np.array([.01,50.,50.])
        predictions[:,:,3:]=np.clip(predictions[:,:,3:],0,1)
        return np.mean(predictions,axis=0),np.std(predictions,axis=0)
    def rank_many(self,projects,settings):
        from .jitter_metrics import matches
        vectors=[];slices=[]
        for p in projects:
            covered,_=self.coverage(p,settings)
            if not covered:slices.append(None);continue
            start=len(vectors);vectors.extend(descriptor(p,c) for c in condition_rows(settings,p));slices.append(slice(start,len(vectors)))
        if not vectors:return [None]*len(projects)
        predicted,spread=self.predict(vectors);scores=[]
        for p,section in zip(projects,slices):
            if section is None:scores.append(None);continue
            part=predicted[section];score=0.
            for goal in settings['goals']:
                if not goal.get('weight',1):continue
                column=HEADS.index(goal['type']);mask=[matches(c,goal) for c in condition_rows(settings,p)];vals=part[mask,column]
                if not len(vals):score=float('inf');break
                value=max(vals,key=lambda v:abs(operand_error(v,goal))) if goal.get('reduction')=='worst' else float(vals.mean())
                score+=goal.get('weight',1)*(operand_error(value,goal)/goal.get('tolerance',1))**2
            score+=1e3*(1-float(part[:,4].min()))+float(spread[section].mean())*.1;scores.append(float(score))
        return scores

    def rank(self,p,settings):return self.rank_many([p],settings)[0]


def guidance_folder(path=None):
    root=Path(__file__).with_name('assets')
    if path:return Path(path)
    return next(folder for folder in [root/'jitter-model-v3',root/'jitter-model-v2',root/'jitter-model-v1'] if (folder/'metadata.json').is_file())


def Guidance(path=None):
    """Preserve explicit pilot artifacts; prefer the installed versioned model."""
    folder=guidance_folder(path)
    metadata=json.loads((folder/'metadata.json').read_text(encoding='utf-8'))
    if metadata.get('descriptor_version')==2:
        from .jitter_guidance2 import BroadGuidance
        return BroadGuidance(folder)
    return PilotGuidance(folder)
