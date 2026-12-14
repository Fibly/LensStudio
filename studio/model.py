from dataclasses import dataclass, field, asdict
from pathlib import Path
import copy, json, math, uuid
from .render_settings import DEFAULT_REFERENCE_SAMPLES


DOCUMENT_LIMIT=64*1024*1024


def malformed_message(error):
    """A readable sentence for a document whose values have the wrong shape."""
    detail=str(error).strip().strip("'\"")
    if isinstance(error,KeyError):return f'The design is missing a required value: {detail}'
    if isinstance(error,RecursionError):return 'The design is nested too deeply to read'
    if isinstance(error,OverflowError):return 'The design contains a number too large to use'
    if isinstance(error,ZeroDivisionError):return 'The design contains a value that divides by zero'
    return 'The design contains a value of the wrong kind'+(f' ({detail})' if detail else '')


@dataclass
class Material:
    name: str
    formula: str = 'constant'
    coefficients: list = field(default_factory=lambda:[1.5])
    wavelength_range: list = field(default_factory=lambda:[.38,.78])
    catalog: str = 'User'
    metadata: dict = field(default_factory=dict)

    index_offset: float = 0.
    dispersion_offset: float = 0.
    absorption: list = field(default_factory=list)
    thermooptic: dict = field(default_factory=dict)

    def index(self, wavelength):
        if not self.wavelength_range[0] <= wavelength <= self.wavelength_range[1]:
            raise ValueError(f'{self.name}: wavelength outside material range')
        c=self.coefficients; l2=wavelength*wavelength
        if self.formula=='constant': n=c[0]
        elif self.formula=='sellmeier': n=math.sqrt(1+sum(c[i]*l2/(l2-c[i+1]) for i in range(0,len(c),2)))
        elif self.formula=='schott': n=math.sqrt(c[0]+c[1]*l2+sum(c[i]*l2**(-(i-1)) for i in range(2,6)))
        elif self.formula=='cauchy': n=c[0]+c[1]/l2
        else: raise ValueError(f'Unsupported dispersion: {self.formula}')
        n+=self.index_offset+self.dispersion_offset*(1/l2-1/.5875618**2)
        if not math.isfinite(n) or n<=0: raise ValueError('Invalid refractive index')
        return n

    @classmethod
    def from_abbe(cls,name,nd,vd):
        if vd<=0: raise ValueError('Abbe number must be positive')
        b=(nd-1)/vd/(1/.4861327**2-1/.6562725**2)
        return cls(name,'cauchy',[nd-b/.5875618**2,b])

@dataclass
class Surface:
    radius: float = 50.
    thickness: float = 5.
    aperture: float = 12.5
    material: str = 'Glass'
    kind: str = 'sphere'
    conic: float = 0.
    coefficients: list = field(default_factory=lambda:[0.]*12)
    angle: float = 0.
    group: str = ''
    reflectance: list = field(default_factory=list)
    uid: str = field(default_factory=lambda:uuid.uuid4().hex)
    decenter: list = field(default_factory=lambda:[0.,0.,0.])
    tilt: list = field(default_factory=lambda:[0.,0.,0.])
    coating: str = ''
    aperture_unbounded: bool = False

_ATOMIC=frozenset((str,int,float,bool,type(None)))


def _copy_data(value):
    """Copy JSON-like project data and its dataclasses without deepcopy's memo
    and reduce machinery; anything else falls back to copy.deepcopy."""
    kind=type(value)
    if kind in _ATOMIC:return value
    if kind is list:return [_copy_data(item) for item in value]
    if kind is dict:return {key:_copy_data(item) for key,item in value.items()}
    if kind is tuple:return tuple(_copy_data(item) for item in value)
    if kind is Surface or kind is Material:
        result=object.__new__(kind);result.__dict__.update({k:_copy_data(v) for k,v in value.__dict__.items()});return result
    return copy.deepcopy(value)


@dataclass
class Project:
    name: str = 'Untitled lens'
    surfaces: list = field(default_factory=list)
    materials: dict = field(default_factory=dict)
    sensor_distance: float = 49.15254237
    sensor_offset: float = 0.
    sensor_width: float = 36.
    sensor_height: float = 24.
    wavelengths: list = field(default_factory=lambda:[.4861327,.5875618,.6562725])
    fields: list = field(default_factory=lambda:[0.,5.,10.])
    configurations: list = field(default_factory=lambda:[{'name':'Wide','position':0.,'groups':{}},{'name':'Tele','position':1.,'groups':{}}])
    zoom: float = 0.
    preview: dict = field(default_factory=lambda:{'scene':'Focus chart','distance':2000.,'light_x':.1,'light_y':.05,'exposure':0.,'mode':'Fast preview','render_samples':DEFAULT_REFERENCE_SAMPLES})
    optimization: dict = field(default_factory=lambda:{'focal_target':50.,'variables':[]})
    snapshots: dict = field(default_factory=dict)
    adapters: dict = field(default_factory=dict)
    provenance: dict = field(default_factory=dict)
    focusing: dict = field(default_factory=lambda:{'enabled':False,'groups':[],'samples':[]})
    jitter: dict = field(default_factory=lambda:{'iterations':300,'seed':42,'radius_fraction':.1,'glass_thickness_fraction':.1,'air_gap_fraction':.15,'max_new_aspheres':2,'asphere_penalty':.05,'max_asphere_departure_mm':.05,'min_edge_thickness_mm':.5,'min_air_gap_mm':.05,'max_surface_slope':1.,'sample_grid':11})

    assemblies: list = field(default_factory=list)
    analysis: dict = field(default_factory=lambda:{'conjugate':'finite','fields':[], 'wavelength_weights':[], 'reference_wavelength':.5875618,'backend':'auto','pupil_grid':25,'wave_pixels':65})
    stop_uid: str | None = None
    tolerancing: dict = field(default_factory=lambda:{'variables':[],'compensators':[],'trials':100,'seed':42})
    links: list = field(default_factory=list)
    parameter_rules: list = field(default_factory=list)
    constraints: dict = field(default_factory=lambda:{'enabled':False})
    motion: dict = field(default_factory=lambda:{'enabled':False,'focus_factor':0.,'laws':[]})
    coatings: dict = field(default_factory=dict)
    physics: dict = field(default_factory=lambda:{'coatings':False,'polarization':False,'absorption':False,'thermal':False,'radiometry':False,'temperature_C':20.,'pressure_Pa':101325.})
    sensor_response: dict = field(default_factory=dict)
    barrel: dict = field(default_factory=lambda:{'enabled':False,'visible':True,'sections':[]})

    # Named design snapshots are immutable once stored, so copies share them
    # instead of deep-copying every saved design on each edit and Undo step.
    def clone(self):
        result=object.__new__(type(self))
        result.__dict__.update({k:_copy_data(v) for k,v in self.__dict__.items() if k!='snapshots'})
        result.snapshots=dict(self.snapshots);return result
    def to_dict(self):
        import dataclasses
        data={'schema':4,**asdict(dataclasses.replace(self,snapshots={}))}
        data['snapshots']=dict(self.snapshots);return data
    @classmethod
    def from_dict(cls,d):
        # A malformed document is reported as one readable error rather than
        # whatever Python error its shape happens to raise first.
        if not isinstance(d,dict):raise ValueError('This file is not a Lens Studio design')
        try:return cls._from_dict(d)
        except (TypeError,AttributeError,KeyError,IndexError,RecursionError,OverflowError,ZeroDivisionError) as error:raise ValueError(malformed_message(error)) from error
    @classmethod
    def _from_dict(cls,d):
        d=copy.deepcopy(d)
        version=d.pop('schema',None)
        if version not in (1,2,3,4): raise ValueError('Unsupported native project schema')
        for index,surface in enumerate(d['surfaces']):
            surface.setdefault('uid',uuid.uuid5(uuid.NAMESPACE_URL,'lens-studio-legacy:'+str(index)+json.dumps(surface,sort_keys=True)).hex)
        d['surfaces']=[Surface(**s) for s in d['surfaces']]
        for variable in d.get('optimization',{}).get('variables',[]):
            index=variable.get('surface',-1)
            if version<3 and 0<=index<len(d['surfaces']) and variable.get('property')!='group_position':variable.setdefault('surface_uid',d['surfaces'][index].uid)
        d['materials']={k:Material(**v) for k,v in d['materials'].items()}
        p=cls(**d); p.validate(); return p
    def save(self,path):
        from .storage import atomic_json
        self.validate();atomic_json(path,self.to_dict(),indent=2)
    @classmethod
    def load(cls,path):
        if Path(path).stat().st_size>DOCUMENT_LIMIT:raise ValueError('The design file is larger than 64 MiB; it is not a Lens Studio design')
        try:return cls.from_dict(json.loads(Path(path).read_text(encoding='utf8')))
        except RecursionError as error:raise ValueError('The design file is nested too deeply to be a Lens Studio design') from error
    def positions(self,zoom=None,distance=None):
        import numpy as np
        if self.links and not getattr(self,'_thermal_applied',False):
            from .parameters import evaluate_links
            evaluate_links(self)
        z=0.; result=[]; configs=sorted(self.configurations,key=lambda c:c['position'])
        samples=self.focusing.get('samples',[]) if self.focusing.get('enabled') else []
        focus_offsets={}
        if samples:
            inverse=1/(self.preview.get('distance',2000.) if distance is None else distance)
            zoom_values=sorted({c.get('zoom',0.) for c in samples})
            for group in self.focusing['groups']:
                offsets=[]
                for focus_zoom in zoom_values:
                    plane=sorted([c for c in samples if c.get('zoom',0.)==focus_zoom],key=lambda c:1/c['distance_mm'])
                    offsets.append(float(np.interp(inverse,[1/c['distance_mm'] for c in plane],[c['offsets'].get(group['name'],0.) for c in plane])))
                offset=float(np.interp(self.zoom if zoom is None else zoom,zoom_values,offsets))
                for index in group['surfaces']:focus_offsets[index]=offset
        for index,s in enumerate(self.surfaces):
            offset=np.interp(self.zoom if zoom is None else zoom,[c['position'] for c in configs],[c['groups'].get(s.group,0.) for c in configs]) if configs and s.group else 0.
            result.append(z+offset+focus_offsets.get(index,0.)); z+=s.thickness
        if self.motion.get('enabled'):
            nominal=list(result)
            for law in self.motion.get('laws',[]):
                if law.get('type','axial')!='axial':continue
                from .motion import law_value
                axis=np.asarray(law.get('axis',[0.,0.,1.]),float);axis/=np.linalg.norm(axis)
                offset=law_value(self,law,zoom)*axis[2]
                start=next((i for i,s in enumerate(self.surfaces) if s.uid==law['after_uid']),None)
                if start is None:raise ValueError('Motion law references a missing surface')
                affected=set(law.get('affected_uids',[]))
                for i,s in enumerate(self.surfaces):
                    if s.uid in affected if affected else i>start:result[i]+=offset
            anchor=self.motion.get('anchor_uid')
            if anchor:
                index=next(i for i,s in enumerate(self.surfaces) if s.uid==anchor)
                offset=result[index]-nominal[index];result=[v-offset for v in result]
        return result
    def image_plane(self):
        if self.links and not getattr(self,'_thermal_applied',False):
            from .parameters import evaluate_links
            evaluate_links(self)
        return sum(s.thickness for s in self.surfaces[:-1])+self.sensor_distance+self.sensor_offset
    def validate(self):
        try:
            # Counts far beyond any real design would make analysis run for
            # hours; they are rejected before any calculation.
            for name,values,limit in (('surfaces',self.surfaces,4096),('wavelengths',self.wavelengths,256),('fields',self.fields,1024),
                                      ('analysis fields',self.analysis.get('fields') or [],1024),('configurations',self.configurations,256)):
                if len(values)>limit:raise ValueError(f'A design can have at most {limit} {name}')
            return self._validate()
        except (TypeError,AttributeError,KeyError,IndexError,RecursionError,OverflowError,ZeroDivisionError) as error:raise ValueError(malformed_message(error)) from error
    def _validate(self):
        for surface in self.surfaces:
            if not 0<=len(surface.coefficients)<=12:raise ValueError('At most twelve even-asphere coefficients supported')
            surface.coefficients=list(surface.coefficients)+[0.]*(12-len(surface.coefficients))
        if (self.links or self.parameter_rules) and not getattr(self,'_thermal_applied',False):
            from .parameters import evaluate_links,validate_rules
            evaluate_links(self);validate_rules(self)
        if not self.surfaces: raise ValueError('A lens needs at least one surface')
        ids=[s.uid for s in self.surfaces]
        if len(set(ids))!=len(ids) or any(not v for v in ids):raise ValueError('Surface identities must be unique')
        if self.stop_uid is not None and self.stop_uid not in ids:raise ValueError('Aperture stop references a missing surface')
        members=set();assembly_names=set()
        for assembly in self.assemblies:
            if not assembly.get('name') or assembly['name'] in assembly_names:raise ValueError('Assembly names must be nonempty and unique')
            assembly_names.add(assembly['name'])
            if not assembly.get('surfaces') or not set(assembly['surfaces'])<=set(ids):raise ValueError('Assembly references missing surfaces')
            if members&set(assembly['surfaces']):raise ValueError('Rigid assemblies cannot overlap')
            indices=sorted(ids.index(uid) for uid in assembly['surfaces'])
            if indices!=list(range(indices[0],indices[-1]+1)):raise ValueError('Rigid assemblies must remain contiguous')
            for config in self.configurations:
                if len({config['groups'].get(self.surfaces[i].group,0.) for i in indices})>1:raise ValueError('Rigid assembly members must share zoom motion')
            members.update(assembly['surfaces'])
            for key in ('pivot','decenter','tilt'):
                values=assembly.get(key,[0,0,0])
                if len(values)!=3 or not all(math.isfinite(v) for v in values):raise ValueError('Invalid assembly transform')
        for surface in self.surfaces:
            if any(len(v)!=3 or not all(math.isfinite(x) for x in v) for v in (surface.decenter,surface.tilt)):raise ValueError('Invalid surface transform')
        from .motion import validate_motion
        validate_motion(self)
        from .barrel import validate_barrel
        validate_barrel(self)
        if self.analysis.get('conjugate','finite') not in ('finite','infinity'):raise ValueError('Invalid object conjugate')
        if self.analysis.get('backend','auto') not in ('auto','cuda','cpu'):raise ValueError('Invalid optical backend')
        from .validation import validate_analysis_settings
        validate_analysis_settings({key:self.analysis[name] for name,key in (('pupil_grid','grid'),('wave_pixels','pixels')) if name in self.analysis},'analysis')
        for f in self.analysis.get('fields',[]):
            if not all(math.isfinite(f.get(k,0)) for k in ('x','y','weight')) or f.get('weight',1)<0:raise ValueError('Invalid field or weight')
        if self.analysis.get('fields') and sum(f.get('weight',1) for f in self.analysis['fields'])<=0:raise ValueError('At least one positive field weight required')
        weights=self.analysis.get('wavelength_weights',[])
        if weights and (len(weights)!=len(self.wavelengths) or any(not math.isfinite(w) or w<0 for w in weights) or sum(weights)<=0):raise ValueError('Invalid spectral weights')
        if not all(math.isfinite(v) for v in [self.sensor_distance,self.sensor_offset,self.sensor_width,self.sensor_height,self.zoom,*self.wavelengths,*self.fields]):raise ValueError('Non-finite system settings')
        if not 0<=self.zoom<=1:raise ValueError('Zoom position must be in [0,1]')
        if not self.configurations:raise ValueError('At least one configuration required')
        if not math.isfinite(self.preview.get('distance',0)) or self.preview.get('distance',0)<=0:raise ValueError('Subject distance must be positive and finite')
        if any(not math.isfinite(v) for v in self.preview.values() if isinstance(v,(int,float))):raise ValueError('Preview settings must be finite')
        if self.preview.get('sampler','direct_solid_angle') not in ('direct_solid_angle','legacy_stop'):raise ValueError('Unknown preview sampler')
        if abs(self.preview.get('exposure',0))>32:raise ValueError('Display exposure must be within -32 to +32 EV')
        if self.preview.get('chart_width_mm',1200)<=0 or self.preview.get('chart_scale',1)<=0:raise ValueError('Chart size must be positive')
        if self.preview.get('subject_scale',1)<=0:raise ValueError('Subject scale must be positive')
        if not 1<=self.preview.get('desqueeze',1.)<=4:raise ValueError('Desqueeze must be within 1 to 4')
        if self.preview.get('bokeh_scene'):
            from .bokeh import scene_settings
            scene_settings(self)
        from .render_settings import validate_settings
        validate_settings(self)
        for key,default in [('reflection_order',2),('path_budget',2048),('flare_grid',33),('flare_refinement',2),('flare_width',1280),('flare_height',720)]:
            value=self.preview.get(key,default)
            if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or int(value)!=value:raise ValueError(key+' must be a finite whole number')
        if int(self.preview.get('reflection_order',2)) not in (2,4,6,8):raise ValueError('Reflection order must be 2, 4, 6, or 8')
        if not 1<=int(self.preview.get('path_budget',2048))<=2048:raise ValueError('Path budget must be within 1 to 2048')
        if self.preview.get('flare_backend','cuda') not in ('cuda','optix','cpu'):raise ValueError('Unknown flare backend')
        if self.preview.get('bokeh_backend','cuda') not in ('cuda','optix','cpu'):raise ValueError('Unknown bokeh backend')
        if not 9<=int(self.preview.get('flare_grid',33))<=129:raise ValueError('Flare grid must be within 9 to 129')
        if int(self.preview.get('flare_refinement',2)) not in (0,1,2,3):raise ValueError('Flare refinement must be 0 to 3')
        fw,fh=int(self.preview.get('flare_width',1280)),int(self.preview.get('flare_height',720))
        if fw<16 or fh<16 or fw*fh>4096*4096:raise ValueError('Flare width and height must each be at least 16 pixels; total pixel count must not exceed 16,777,216')
        groups=self.focusing.get('groups',[]);used=set();names=set()
        if len(groups)>5:raise ValueError('At most five independent focusing groups')
        for g in groups:
            if g['name'] in names:raise ValueError('Focusing group names must be unique')
            names.add(g['name'])
            if len(g['travel'])!=2 or not all(math.isfinite(v) for v in g['travel']) or g['travel'][0]>=g['travel'][1]:raise ValueError('Invalid focusing travel bounds')
            if not g['surfaces']:raise ValueError('Empty focusing group')
            for index in g['surfaces']:
                if index in used:raise ValueError('Focusing groups overlap')
                if not 0<=index<len(self.surfaces):raise ValueError('Focusing surface index out of range')
                used.add(index)
            indices=sorted(g['surfaces'])
            if indices!=list(range(indices[0],indices[-1]+1)):raise ValueError('Each focus section must contain contiguous surfaces')
        for sample in self.focusing.get('samples',[]):
            if not math.isfinite(sample.get('zoom',0.)) or not 0<=sample.get('zoom',0.)<=1:raise ValueError('Invalid focus sample zoom')
            if not math.isfinite(sample['distance_mm']) or sample['distance_mm']<=0:raise ValueError('Invalid focus sample distance')
            for g in groups:
                offset=sample['offsets'].get(g['name'],0.)
                if not math.isfinite(offset) or not g['travel'][0]<=offset<=g['travel'][1]:raise ValueError('Focus offset exceeds travel bounds')
        membership={i:g['name'] for g in groups for i in g['surfaces']}
        for i,s in enumerate(self.surfaces[:-1]):
            if s.material!='Air' and membership.get(i)!=membership.get(i+1):raise ValueError('A focusing section cannot split a glass element or cemented assembly')
        positions=[c['position'] for c in self.configurations]
        if any(not 0<=x<=1 for x in positions):raise ValueError('Configuration positions must be in [0,1]')
        if len(set(positions))!=len(positions) or not all(math.isfinite(x) for x in positions):raise ValueError('Configuration positions must be unique finite values')
        for c in self.configurations:
            if not all(math.isfinite(x) for x in c['groups'].values()):raise ValueError('Non-finite group position')
        if self.sensor_distance<=0 or self.sensor_width<=0 or self.sensor_height<=0: raise ValueError('Sensor dimensions and distance must be positive')
        if not self.wavelengths or not self.fields: raise ValueError('At least one wavelength and field required')
        for s in self.surfaces:
            if s.kind not in ('sphere','plane','asphere','cylinder','stop'): raise ValueError('Unsupported surface')
            if s.aperture<=0 or s.thickness<0: raise ValueError('Aperture must be positive; spacing cannot be negative')
            if not 0<=len(s.coefficients)<=12: raise ValueError('At most twelve even-asphere coefficients supported')
            s.coefficients=list(s.coefficients)+[0.]*(12-len(s.coefficients))
            if s.material not in self.materials: raise ValueError(f'Unknown material: {s.material}')
            for v in [s.radius,s.thickness,s.aperture,s.conic,s.angle,*s.coefficients]:
                if not math.isfinite(v): raise ValueError('Non-finite prescription')
            for w in self.wavelengths: self.materials[s.material].index(w)
            for w,r in s.reflectance:
                if w<=0 or not 0<=r<=1: raise ValueError('Reflectance must be in [0,1]')
        for z in sorted({0.,.25,.5,.75,1.,self.zoom,*positions,*[s.get('zoom',0.) for s in self.focusing.get('samples',[])]}):
            positions=self.positions(z)
            if any(b<a for a,b in zip(positions,positions[1:])): raise ValueError('Moving groups cross at a sampled configuration')
            if positions[-1]>=self.image_plane():raise ValueError('Rear group crosses the sensor')
        from .geometry import transformed,frames,sampled_clearance
        if transformed(self) and self.constraints.get('enabled'):
            poses=frames(self);vertices=[o[2] for r,o in poses]
            if any(b<a for a,b in zip(vertices,vertices[1:])) or vertices[-1]>=self.image_plane():raise ValueError('Transformed vertices cross each other or the sensor')
            for i in range(len(self.surfaces)-1):sampled_clearance(self,i)

def example(name='Studio singlet'):
    p=Project(name=name,materials={'Air':Material('Air',coefficients=[1.]),'Glass':Material('Glass',coefficients=[1.5])},surfaces=[Surface(),Surface(-50,0,12.5,'Air')])
    if name=='Counterrotating anamorphic study':
        pair=lambda gap:[Surface(500,2,10,'Glass','cylinder',angle=45),Surface(0,3,10,'Air','plane'),Surface(-500,2,10,'Glass','cylinder',angle=45),Surface(0,gap,10,'Air','plane')]
        p.surfaces=pair(8)+[Surface(50,5,10,'Glass'),Surface(-50,8,10,'Air')]+pair(0)
        from .motion import couple_rotators
        p=couple_rotators(p,[0],[2],'front_corrector');p=couple_rotators(p,[6],[8],'rear_corrector')
        p.provenance={'design_family':'Counterrotating cylindrical anamorphic study','source':'Original study geometry inspired by the mechanism topology in Gottschalk US3428398A; not a patent prescription or a corrected production lens','reference':'https://patents.google.com/patent/US3428398A/en','notes':'Independent equal-and-opposite rotary controls; evaluate full 2D ray performance across distance and rotation before claiming astigmatism correction.'}
        from .optics import autofocus
        p=autofocus(p,p.preview['distance'])
    elif name=='Achromatic doublet':
        p.materials['Crown']=Material.from_abbe('Crown',1.5168,64.17)
        p.materials['Flint']=Material.from_abbe('Flint',1.6200,36.37)
        p.surfaces=[Surface(40,5,10,'Crown'),Surface(-30,2,10,'Flint'),Surface(-100,0,10,'Air')]
    elif name=='Anamorphic study':
        p.surfaces=[Surface(70,4,10,'Glass','cylinder'),Surface(-70,8,10,'Air','cylinder'),Surface(45,4,10,'Glass'),Surface(-45,0,10,'Air')]
    elif name=='Zoom study':
        p.surfaces=[Surface(60,4,10,'Glass',group='Front'),Surface(-60,15,10,'Air',group='Front'),Surface(-100,3,10,'Glass',group='Rear'),Surface(100,0,10,'Air',group='Rear')]
        p.configurations[1]['groups']={'Rear':10.}
    elif name=='Double Gauss study':
        p.materials['Crown']=Material.from_abbe('Crown',1.62,60)
        p.materials['Flint']=Material.from_abbe('Flint',1.70,32)
        pairs=[(55,180,4,2,'Crown'),(30,80,5,.2,'Crown'),(80,24,2,12,'Flint'),(-24,-80,2,.2,'Flint'),(-80,-30,5,2,'Crown'),(-180,-55,4,0,'Crown')]
        p.surfaces=[]
        for a,b,t,g,m in pairs:p.surfaces.extend([Surface(a,t,9,m),Surface(b,g,9,'Air')])
        # The aperture stop sits in the central air gap, as in a Double Gauss; 7.4 mm gives f/8 at the
        # 9 mm clear radii without vignetting on axis, so f-number and stop controls work on this example.
        gap=p.surfaces[5].thickness;p.surfaces[5].thickness=gap/2
        stop=Surface(0,gap/2,7.4,'Air','stop');p.surfaces.insert(6,stop);p.stop_uid=stop.uid
        p.provenance={'design_family':'Double Gauss','source':'Original symmetric study template; not a commercial prescription','patent':'','notes':'Starting topology for optimization. Manufacturing readiness is unverified.'}
    return p
