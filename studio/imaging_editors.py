"""Native table editors for imaging, merit, alignment and manufacturing settings."""
from .editing import table_dialog
from .optimize import operands_for

OPERANDS={'focal_length':'Focal length','magnification':'Magnification','squeeze':'Squeeze','rms_spot':'RMS spot radius','wavefront':'RMS wavefront',
          'distortion':'Distortion','mtf':'MTF','transmission':'Transmission','total_length':'Total length','sensor_distance':'Sensor gap'}
_OPERAND_KEYS={label.lower():key for key,label in OPERANDS.items()}|{key:key for key in OPERANDS}|{'sensor distance':'sensor_distance'}


def merit_editor(parent,p):
    rows=[[OPERANDS.get(o['type'],o['type']),o.get('target',0),o.get('weight',1),o.get('tolerance',1),o.get('relation','equal'),o.get('frequency',30),o.get('axis','tangential'),o.get('reduction',''),';'.join(':'.join(map(str,f)) for f in o.get('selector',{}).get('fields',[])),','.join(map(str,o.get('selector',{}).get('wavelengths',[]))),','.join(map(str,o.get('selector',{}).get('zooms',[]))),','.join(map(str,o.get('selector',{}).get('distances',[]))),','.join(map(str,o.get('limits',[]))),__import__('json').dumps(o.get('selector',{}).get('controls',{}))] for o in operands_for(p)]
    def parse(rows):
        q=p.clone();ops=[]
        for kind,target,weight,tolerance,relation,frequency,axis,reduction,fields,wavelengths,zooms,distances,limits,controls in rows:
            kind=_OPERAND_KEYS.get(kind.strip().lower())
            if kind is None:raise ValueError('Unknown operand. Use one of: '+', '.join(OPERANDS.values()))
            if relation not in ('equal','min','max'):raise ValueError('Relation must be equal, min or max')
            o=dict(type=kind,target=float(target),weight=float(weight),tolerance=float(tolerance),relation=relation,frequency=float(frequency or 30),axis=axis or 'tangential')
            if reduction:o['reduction']=reduction
            selector={}
            if fields:selector['fields']=[[float(v) for v in f.split(':')] for f in fields.split(';')]
            for key,value in [('wavelengths',wavelengths),('zooms',zooms)]:
                if value:selector[key]=[float(v) for v in value.split(',')]
            if distances:selector['distances']=['infinity' if v.strip()=='infinity' else float(v) for v in distances.split(',')]
            if controls:selector['controls']=__import__('json').loads(controls)
            if selector:o['selector']=selector
            if limits:
                o['limits']=[float(v) for v in limits.split(',')]
                if len(o['limits'])!=2 or o['limits'][0]>o['limits'][1]:raise ValueError('Limits need lower,upper')
            if o['weight']<0 or o['tolerance']<=0:raise ValueError('Nonnegative weights and positive tolerances required')
            ops.append(o)
        if not ops:raise ValueError('At least one operand required')
        q.optimization['operands']=ops;return q
    return table_dialog(parent,'Merit function',['Operand','Target','Weight','Tolerance','Relation','Frequency cycles/mm','MTF axis','Reduction','Fields X:Y;X:Y','Wavelengths (µm)','Zoom factors','Distances mm','Limits lower,upper','Control factors JSON'],rows,parse,'Empty selectors use declared conditions. Reduction: mean, worst, or empty for separate configuration residuals. Limits define an allowed interval. Fields and wavelengths must occur in the system conditions; zoom/distance selectors define their own conditions. Solver termination and target achievement are reported separately.')

def alignment(parent,p):
    lookup={s.uid:i+1 for i,s in enumerate(p.surfaces)}
    rows=[['Surface',str(i+1),'',*s.decenter,*s.tilt,0,0,0] for i,s in enumerate(p.surfaces)]
    rows += [['Assembly',a['name'],','.join(str(lookup[x]) for x in a['surfaces']),*a.get('decenter',[0]*3),*a.get('tilt',[0]*3),*a.get('pivot',[0]*3)] for a in p.assemblies]
    def parse(rows):
        q=p.clone();q.assemblies=[]
        for kind,name,members,*values in rows:
            kind=kind.strip().lower()
            numbers=list(map(float,values));decenter=numbers[:3];tilt=numbers[3:6];pivot=numbers[6:]
            if kind=='surface':s=q.surfaces[int(name)-1];s.decenter=decenter;s.tilt=tilt
            elif kind=='assembly':q.assemblies.append({'name':name,'surfaces':[q.surfaces[int(i)-1].uid for i in members.split(',')],'decenter':decenter,'tilt':tilt,'pivot':pivot})
            else:raise ValueError('Kind must be Surface or Assembly')
        q.validate();return q
    return table_dialog(parent,'Alignment and rigid assemblies',['Kind','Surface or name','Member surfaces','Decenter X (mm)','Decenter Y (mm)','Decenter Z (mm)','Tilt X (°)','Tilt Y (°)','Tilt Z (°)','Pivot X (mm)','Pivot Y (mm)','Pivot Z (mm)'],rows,parse,'Rigid assembly pivot is relative to its first nominal vertex. Zoom/focus motion is applied first, then assembly rotation Rz Ry Rx and translation, then surface-local perturbations. Add an assembly row with comma-separated surface numbers.')

def tolerance_editor(parent,p):
    lookup={s.uid:i+1 for i,s in enumerate(p.surfaces)}
    rows=[[v['property'],lookup.get(v.get('surface_uid'),0),v.get('material',''),v.get('assembly',v.get('control','')),v.get('axis',0),v['lower'],v['upper'],v.get('distribution','uniform')] for v in p.tolerancing.get('variables',[])]
    def parse(rows):
        q=p.clone();variables=[]
        for prop,surface,material,assembly,axis,lo,hi,distribution in rows:
            if prop not in ('radius','thickness','index','dispersion','decenter','tilt','angle','control','focus_factor','sensor_distance'):raise ValueError('Unsupported tolerance property')
            v={'property':prop,'lower':float(lo),'upper':float(hi),'distribution':distribution or 'uniform','axis':int(axis or 0)}
            if prop in ('index','dispersion'):
                if material not in q.materials:raise ValueError('Unknown material')
                v['material']=material
            elif prop=='control':
                if assembly not in q.motion.get('controls',{}):raise ValueError('Unknown mechanism control')
                v['control']=assembly
            elif prop in ('focus_factor','sensor_distance'):pass
            elif assembly:
                if prop not in ('decenter','tilt'):raise ValueError('Assembly tolerances support decenter and tilt only')
                v['assembly']=assembly
            else:
                if not 1<=int(surface)<=len(q.surfaces):raise ValueError('Tolerance surface is outside the prescription')
                v['surface_uid']=q.surfaces[int(surface)-1].uid
            variables.append(v)
        q.tolerancing['variables']=variables
        if variables:
            from .tolerancing import definitions
            definitions(q)
        return q
    return table_dialog(parent,'Manufacturing tolerances',['Property','Surface 1-based','Material','Assembly / control','Axis 0/1/2','Lower deviation','Upper deviation','Distribution'],rows,parse,'No tolerances are assumed. Specify signed deviations around nominal: radius/thickness/decenter/sensor_distance in mm, tilt/cylinder angle in degrees, control/focus_factor in normalized factors, index in refractive-index units; dispersion adds delta*(1/lambda²-1/reference²). Thickness covers glass thickness or the following air gap. Assembly rows accept decenter and tilt. Distribution: uniform or truncated normal.')

COMPENSATORS={'sensor_distance':'Sensor gap','group_position':'Group position'}


def tolerance_run_settings(parent,p):
    """Trial count, seed and sampling as a form; the table holds compensators only."""
    from PySide6.QtWidgets import QFormLayout
    from .ui.controls import integer
    form=QFormLayout();trials=integer(1,100000);trials.setValue(int(p.tolerancing.get('trials',100)));form.addRow('Trials',trials)
    seed=integer(0,2147483647);seed.setValue(int(p.tolerancing.get('seed',42)));form.addRow('Seed',seed)
    grid=integer(3,101);grid.setValue(int(p.tolerancing.get('sample_grid',13)));form.addRow('Pupil grid',grid)
    rows=[[COMPENSATORS.get(v['property'],v['property']),v.get('group',''),v['lower'],v['upper'],v.get('configuration',0)+1] for v in p.tolerancing.get('compensators',[])]
    keys={label.lower():key for key,label in COMPENSATORS.items()}|{key:key for key in COMPENSATORS}|{'sensor distance':'sensor_distance'}
    def parse(rows):
        q=p.clone();q.tolerancing.update(trials=trials.value(),seed=seed.value(),sample_grid=grid.value());q.tolerancing['compensators']=[]
        for kind,group,lo,hi,config in rows:
            key=keys.get(kind.strip().lower())
            if key is None:raise ValueError('Compensator must be Sensor gap or Group position')
            q.tolerancing['compensators'].append(dict(property=key,surface=-1,group=group,lower=float(lo),upper=float(hi),configuration=int(config or 1)-1))
        return q
    return table_dialog(parent,'Tolerance trials and compensators',['Compensator','Group','Lower (mm)','Upper (mm)','Configuration'],rows,parse,'Compensators are adjusted during each trial: Sensor gap or Group position. Bounds specify absolute parameter values. Tolerance deviations are defined separately. Configurations are numbered from 1.',form)
