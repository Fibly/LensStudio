"""Immutable, schema-4-compatible optimizer requests and results."""
from dataclasses import dataclass
import copy,hashlib,itertools,json,math
from .model import Project
from .jitter_registry import GOALS,default_variables,get_value,independent,canonical

PRESETS={'Quick':(64,15),'Balanced':(256,60),'Deep':(2048,600)}


def scene_assets(project):
    """Freeze imported geometry and its local glTF buffers/textures for a run."""
    from pathlib import Path
    from urllib.parse import unquote
    source=project.preview.get('scene_path')
    if not source:return {}
    path=Path(source).resolve();paths=[path]
    if path.suffix.lower()=='.gltf':
        document=json.loads(path.read_bytes())
        for kind in ('buffers','images'):
            for item in document.get(kind,[]):
                uri=item.get('uri','')
                if not uri or uri.startswith('data:'):continue
                if '://' in uri:raise ValueError('Optimizer scenes require local reviewed glTF dependencies')
                paths.append((path.parent/unquote(uri)).resolve())
    return {str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}


def legacy_settings(p):
    old=p.jitter;new=copy.deepcopy(old.get('workbench',{}))
    if 'variables' not in new:new['variables']=default_variables(p,old)
    if 'goals' not in new:
        new['goals']=[{'type':'spot_circle','target':0.,'relation':'max','weight':old.get('spot_weight',1.),'tolerance':.1,'reduction':'mean'},
                      {'type':'coma_proxy','target':0.,'relation':'max','weight':old.get('coma_weight',.2),'tolerance':1.,'reduction':'mean'},
                      {'type':'distortion','target':0.,'relation':'max','weight':old.get('distortion_weight',.2),'tolerance':1.,'reduction':'mean'}]
    return new


def condition_rows(settings,p):
    from .optics import field_specs,field_xy
    c=settings.get('conditions',{});controls=c.get('controls',{})
    fields=c.get('fields') or [list(field_xy(f)) for f in field_specs(p)]
    waves=c.get('wavelengths') or p.wavelengths
    distances=c.get('distances') or ['infinity' if p.analysis.get('conjugate')=='infinity' else p.preview.get('distance',2000.)]
    zooms=c.get('zooms') or [p.zoom]
    directions=c.get('source_directions') or [[p.preview.get('light_x',.1),p.preview.get('light_y',.05)]]
    spans=[zooms,distances,fields,waves,directions,*controls.values()]
    if any(not span for span in spans):raise ValueError('Each condition needs at least one value')
    if math.prod(map(len,spans))>8192:raise ValueError('The condition product exceeds 8192; narrow the selected conditions')
    for zoom,distance,*factors in itertools.product(zooms,distances,*controls.values()):
        distance=math.inf if distance=='infinity' else float(distance)
        for field,wavelength,direction in itertools.product(fields,waves,directions):
            yield {'zoom':float(zoom),'distance':distance,'field':list(map(float,field)),'wavelength':float(wavelength),
                   'source_direction':list(map(float,direction)),'controls':dict(zip(controls,factors))}


@dataclass(frozen=True)
class JitterRequest:
    project_json:str
    settings_json:str
    request_id:str
    source_project_json:str=''

    @classmethod
    def create(cls,project,settings=None):
        p=project.clone();p.validate();source_json=json.dumps(p.to_dict(),sort_keys=True,separators=(',',':'));custom={**legacy_settings(p),**copy.deepcopy(settings or {})}
        preset=custom.get('preset','Balanced')
        if preset not in PRESETS:raise ValueError('Unknown Jitter budget preset')
        evaluations,seconds=PRESETS[preset]
        defaults={'contract':1,'preset':preset,'evaluations':evaluations,'seconds':seconds,'seed':42,'sample_grid':11,'validation_grid':31,
                  'focus_policy':'fixed_sensor','focus_groups':[],'guidance':True,'experimental_guidance':False,'local_models':True,'local_learning':True,'verification_interval':16,'exploration_fraction':.25,
                  'constraints':{'geometry':True,'min_throughput':.05,'max_surface_slope':1.,'min_edge_thickness_mm':.5,'min_air_gap_mm':.05,'max_asphere_departure_mm':.05},
                  'structure':{'enabled':False,'insert':False,'remove':False,'reorder':False,'surface_types':[],'max_elements':16,'max_aspheres':8,'protected_assemblies':[],'protected_uids':[],
                               'new_surface_variables':[{'property':'radius','lower':-250.,'upper':250.},{'property':'thickness','lower':.5,'upper':15.}]},
                  'conditions':{},'convergence_relative':.15}
        config={**defaults,**custom};config['structure']={**defaults['structure'],**custom.get('structure',{})};config['constraints']={**defaults['constraints'],**custom.get('constraints',{})}
        if not 4<=int(config['evaluations'])<=100000 or not math.isfinite(config['seconds']) or config['seconds']<=0:raise ValueError('Positive time and at least four evaluation slots are required')
        if not 3<=int(config['sample_grid'])<=65 or not int(config['sample_grid'])<=int(config['validation_grid'])<=129:raise ValueError('Validation sampling must be at least the search sampling')
        if not 0<=int(config['seed'])<2**31:raise ValueError('Seed must be between 0 and 2,147,483,647')
        if config['focus_policy'] not in ('fixed_sensor','sensor_compensation','focus_groups'):raise ValueError('Unknown focus policy')
        if not .2<=config['exploration_fraction']<=1:raise ValueError('Reserve at least 20% conventional exploration')
        if not isinstance(config['verification_interval'],int) or config['verification_interval']<0:raise ValueError('Verification interval must be a nonnegative evaluation count')
        if not config['variables'] and not config['structure']['enabled']:raise ValueError('Select independent variables or permitted structural changes')
        seen=set()
        for variable in config['variables']:
            ref=variable['reference'];ok,reason=independent(p,ref)
            if not ok:raise ValueError(reason)
            if ref['property'] in ('sensor_distance','sensor_offset') and config['focus_policy']=='fixed_sensor':raise ValueError('The sensor is locked by the fixed-sensor focus policy')
            get_value(p,ref);key=json.dumps(canonical(ref),sort_keys=True)
            if key in seen:raise ValueError('A parameter and its curvature/radius alias cannot both vary')
            seen.add(key)
            if ref['property']=='material':
                if not variable.get('choices') or any(name not in p.materials or name=='Air' for name in variable['choices']):raise ValueError('Select available catalog glass choices')
            elif not all(math.isfinite(variable.get(k,math.nan)) for k in ('lower','upper')) or variable['lower']>=variable['upper']:raise ValueError('Variable bounds must be finite and ordered')
        if not config['goals']:raise ValueError('Select at least one measured goal')
        if not any(goal.get('weight',1)>0 for goal in config['goals']):raise ValueError('At least one goal must have positive weight')
        for goal in config['goals']:
            if goal['type'] not in GOALS:raise ValueError('Unsupported Jitter goal: '+goal['type'])
            if not math.isfinite(goal.get('weight',1)) or goal.get('weight',1)<0 or not math.isfinite(goal.get('tolerance',1)) or goal.get('tolerance',1)<=0:raise ValueError('Goal weights must be nonnegative and tolerances positive')
            if goal.get('reduction','mean') not in ('mean','worst'):raise ValueError('Choose mean or worst goal reduction')
            relation=goal.get('relation','equal')
            if relation not in ('equal','min','max','range'):raise ValueError('Choose a target, minimum, maximum or range')
            if relation=='range':
                target=goal.get('target')
                if not isinstance(target,list) or len(target)!=2 or not all(math.isfinite(v) for v in target) or target[0]>target[1]:raise ValueError('Goal ranges must have finite, ordered limits')
                goal['limits']=goal.pop('target');goal['relation']='equal'
            elif not math.isfinite(goal.get('target',0)):raise ValueError('Goal targets must be finite')
            if goal.get('limits') and (len(goal['limits'])!=2 or not all(math.isfinite(v) for v in goal['limits']) or goal['limits'][0]>goal['limits'][1]):raise ValueError('Goal ranges must have finite, ordered limits')
            if goal.get('spectral_mode','polychromatic') not in ('polychromatic','monochromatic'):raise ValueError('Choose monochromatic or polychromatic image matching')
            for key in ('pixels','width','height','samples','trials'):
                if key in goal and (not isinstance(goal[key],int) or not 1<=goal[key]<=4096):raise ValueError('Goal sampling and image dimensions must be positive bounded integers')
            if goal.get('weight',1)>0 and config['sample_grid']<GOALS[goal['type']]['minimum_grid']:raise ValueError(f'{GOALS[goal["type"]]["label"]} requires a pupil grid of at least {GOALS[goal["type"]]["minimum_grid"]}')
        rows=list(condition_rows(config,p))
        for row in rows:
            if not 0<=row['zoom']<=1 or row['distance']<=0 or math.isnan(row['distance']) or len(row['field'])!=2 or any(not math.isfinite(v) or abs(v)>=89 for v in row['field']):raise ValueError('Invalid field, distance or zoom condition')
            if len(row['source_direction'])!=2 or not all(math.isfinite(v) for v in row['source_direction']):raise ValueError('Invalid flare source condition')
            for name,value in row['controls'].items():
                if name not in p.motion.get('controls',{}) or not 0<=value<=1:raise ValueError('Invalid independent control condition')
            for name in {s.material for s in p.surfaces}:p.materials[name].index(row['wavelength'])
        from .jitter_metrics import matches
        for goal in config['goals']:
            if goal.get('weight',1)<=0:continue
            selected=[row for row in rows if matches(row,goal)]
            if not selected:raise ValueError('A goal selector matches no requested condition')
            if goal['type']=='chromatic_displacement' and len({row['wavelength'] for row in selected})<2:raise ValueError('Chromatic displacement requires at least two selected wavelengths')
        config['scene_assets']=scene_assets(p) if any(g['type']=='image_mse' and g.get('weight',1)>0 for g in config['goals']) else {}
        structure=config['structure']
        allowed={'radius','curvature','thickness','aperture','conic','angle','decenter','tilt','material',*[f'A{i}' for i in range(12)]}
        for template in structure['new_surface_variables']:
            if template.get('property') not in allowed or template.get('axis',0) not in (0,1,2):raise ValueError('Unsupported new-surface variable')
            if template['property']=='material':
                if not template.get('choices') or any(name not in p.materials or name=='Air' for name in template['choices']):raise ValueError('Select available new-surface catalog choices')
            elif not all(math.isfinite(template.get(k,math.nan)) for k in ('lower','upper')) or template['lower']>=template['upper']:raise ValueError('New-surface variable bounds must be finite and ordered')
        if not 1<=int(structure['max_elements'])<=128 or not 0<=int(structure['max_aspheres'])<=256:raise ValueError('Choose valid structural complexity limits')
        if set(structure['protected_uids'])-{s.uid for s in p.surfaces} or set(structure['protected_assemblies'])-{a['name'] for a in p.assemblies}:raise ValueError('A protected structural entity is unavailable')
        if any(kind not in ('sphere','plane','asphere','cylinder') for kind in structure['surface_types']):raise ValueError('Unsupported structural surface type')
        if structure['enabled'] and not any([structure['insert'],structure['remove'],structure['reorder'],structure['surface_types']]):raise ValueError('Enable at least one permitted structural operation')
        if config['focus_policy']=='focus_groups' and not config['focus_groups']:raise ValueError('Select focus groups and travel limits explicitly')
        if config['focus_policy']=='focus_groups':
            selected=[g for g in p.focusing.get('groups',[]) if g['name'] in config['focus_groups']]
            if len(selected)!=len(config['focus_groups']):raise ValueError('Define the selected complete focus groups and their travel limits first')
            p.focusing['enabled']=True
            for zoom,distance in sorted({(r['zoom'],r['distance']) for r in rows}):
                if not math.isfinite(distance):raise ValueError('Focus-group fitting requires finite subject distances')
                sample=next((i for i,s in enumerate(p.focusing.get('samples',[])) if s.get('zoom',0)==zoom and s['distance_mm']==distance),None)
                if sample is None:
                    sample=len(p.focusing.setdefault('samples',[]));p.focusing['samples'].append({'zoom':zoom,'distance_mm':distance,'offsets':{}})
                for g in selected:
                    ref={'property':'focus_sample','sample':sample,'group':g['name']}
                    if not any(v['reference']==ref for v in config['variables']):config['variables'].append({'reference':ref,'lower':g['travel'][0],'upper':g['travel'][1]})
            p.validate()
        for goal in config['goals']:
            if goal.get('reference_image'):
                from pathlib import Path
                path=Path(goal['reference_image'])
                if not path.is_file():raise ValueError('The raw linear matching reference is missing')
                goal['reference_sha256']=hashlib.sha256(path.read_bytes()).hexdigest()
        project_json=json.dumps(p.to_dict(),sort_keys=True,separators=(',',':'));settings_json=json.dumps(config,sort_keys=True,separators=(',',':'))
        identity=hashlib.sha256((project_json+settings_json).encode()).hexdigest()
        return cls(project_json,settings_json,identity,source_json)

    @classmethod
    def from_dict(cls,value):
        project_json=json.dumps(value['project'],sort_keys=True,separators=(',',':'));settings_json=json.dumps(value['settings'],sort_keys=True,separators=(',',':'))
        identity=hashlib.sha256((project_json+settings_json).encode()).hexdigest()
        if identity!=value.get('request_id'):raise ValueError('The immutable checkpoint request was changed')
        # Revalidate the serialized request without adding duplicate fitted inputs.
        checked=cls.create(Project.from_dict(value['project']),value['settings'])
        if checked.request_id!=identity:raise ValueError('The checkpoint request is incompatible with this optimizer contract')
        source_json=json.dumps(value.get('source_project',value['project']),sort_keys=True,separators=(',',':'))
        return cls(project_json,settings_json,identity,source_json)

    @property
    def settings(self):return json.loads(self.settings_json)
    def project(self):return Project.from_dict(json.loads(self.project_json))
    def to_dict(self):return {'project':json.loads(self.project_json),'source_project':json.loads(self.source_project_json or self.project_json),'settings':self.settings,'request_id':self.request_id,'contract':1}


@dataclass(frozen=True)
class JitterResult:
    candidate_json:str
    report_json:str
    @property
    def report(self):return json.loads(self.report_json)
    def candidate(self):return Project.from_dict(json.loads(self.candidate_json))
    def to_dict(self):return {'candidate':json.loads(self.candidate_json),'report':self.report,'contract':1}
