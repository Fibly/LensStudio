from ..editing import table_dialog
from ..parameters import get,dimension


def reference(p,text,prop,axis=0):
    ref={'property':prop,'axis':int(axis)}
    text=str(text).strip()
    if ':' in text:
        kind,name=text.split(':',1)
        if kind not in ('assembly','material','control','group'):raise ValueError('Reference must be a surface number or assembly:/material:/control:/group: name')
        if kind=='group' and '@' in name:name,configuration=name.rsplit('@',1);ref['configuration']=int(configuration)
        ref[kind]=name
    elif int(text)>0:
        if not 1<=int(text)<=len(p.surfaces):raise ValueError('Parameter surface is outside the prescription')
        ref['surface_uid']=p.surfaces[int(text)-1].uid
    dimension(ref);get(p,ref);return ref


def address(p,ref):
    for kind in ('assembly','material','control','group'):
        if ref.get(kind):return kind+':'+ref[kind]+('@'+str(ref.get('configuration',0)) if kind=='group' else '')
    return str(next((i+1 for i,s in enumerate(p.surfaces) if s.uid==ref.get('surface_uid')),0))


def relationships(parent,p):
    rows=[]
    for link in p.links:
        target=link['target'];inputs=';'.join(name+'='+address(p,ref)+'.'+ref['property']+('.'+str(ref['axis']) if 'axis' in ref else '') for name,ref in link.get('inputs',{}).items())
        rows.append([address(p,target),target['property'],target.get('axis',0),link['expression'],inputs])
    def parse(rows):
        q=p.clone();q.links=[]
        for surface,prop,axis,expression,inputs in rows:
            refs={}
            for entry in inputs.split(';'):
                if not entry.strip():continue
                name,value=entry.split('=',1);parts=value.strip().rsplit('.',1);input_axis=0
                if parts[-1].isdigit():input_axis=int(parts[-1]);parts=parts[0].rsplit('.',1)
                refs[name.strip()]=reference(q,parts[0],parts[1],input_axis)
            q.links.append({'target':reference(q,surface,prop,axis),'expression':expression,'inputs':refs})
        q.validate();return q
    return table_dialog(parent,'Parameter links',['Target (surface, 0=system, or named entity)','Property','Axis 0/1/2','Expression','Inputs name=entity.property'],rows,parse,'Entities: 1, 0, assembly:Cell, material:Glass, control:front, group:Zoom. Examples: target radius, expression -r, input r=1.radius. Offsets: r+2*mm. Angles: 45*deg. Coefficients: A0 through A11 (A4 through A26). Inputs are saved as stable identities. Cycles and incompatible dimensions are rejected; linked targets follow their independent inputs.')


def parameter_bounds(parent,p):
    rows=[[address(p,v),v['property'],v.get('axis',0),'fixed' if v.get('fixed') else 'bounded',v.get('value',get(p,v)),v.get('lower',''),v.get('upper','')] for v in p.parameter_rules]
    def parse(rows):
        q=p.clone();q.parameter_rules=[]
        for surface,prop,axis,mode,value,lo,hi in rows:
            rule=reference(q,surface,prop,axis)
            if mode not in ('fixed','bounded'):raise ValueError('Mode must be fixed or bounded')
            if mode=='fixed':rule.update(fixed=True,value=float(value))
            if lo:rule['lower']=float(lo)
            if hi:rule['upper']=float(hi)
            if lo and hi and float(lo)>float(hi):raise ValueError('Bounds must be ordered')
            q.parameter_rules.append(rule)
        q.validate();return q
    return table_dialog(parent,'Parameter limits',['Surface (0=system)','Property','Axis','Mode','Fixed value','Lower','Upper'],rows,parse,'Empty limits are unbounded. Values use native units (mm, degrees, coefficient powers of mm). Rules apply to editing, optimization, tolerance trials and configuration changes.')


def constraint_profiles(parent,p):
    keys=('enabled','min_edge_thickness_mm','min_clearance_mm','max_surface_slope','max_asphere_departure_mm','refinement_tolerance_mm','motion_limits')
    labels=dict(zip(keys,('Enabled','Minimum edge thickness (mm)','Minimum clearance (mm)','Maximum surface slope','Maximum asphere departure (mm)','Refinement tolerance (mm)','Motion limits')))
    import json
    rows=[[labels[key],json.dumps(p.constraints.get(key,[])) if key=='motion_limits' else p.constraints.get(key,'') if key not in ('enabled','motion_limits') else int(p.constraints.get('enabled',False))] for key in keys]
    def parse(rows):
        q=p.clone();q.constraints={}
        for label,value in rows:
            key=next((k for k,v in labels.items() if v==label),label)
            if key not in keys:raise ValueError('Unknown constraint')
            if value:q.constraints[key]=json.loads(value) if key=='motion_limits' else bool(int(value)) if key=='enabled' else float(value)
        if any(value<0 for key,value in q.constraints.items() if key not in ('enabled','motion_limits')):raise ValueError('Constraint limits must be nonnegative')
        q.validate();return q
    return table_dialog(parent,'Manufacturing limits',['Constraint','Value (empty = disabled limit)'],rows,parse,'Enabled: 0 or 1. Thickness, clearance and departure in mm; slope is dimensionless. Adaptive sampling reports minima and empirical refinement uncertainty; it does not certify unsampled geometry. Motion limits: JSON list with control, type (rotation/axial), lower, upper in deg/mm. Ordinary designs do not require a manufacturing profile.')


def tolerance_correlation(parent,p):
    import numpy as np
    from ..tolerancing import correlation_matrix
    count=len(p.tolerancing.get('variables',[]))
    if not count:raise ValueError('Define tolerance variables first')
    matrix=p.tolerancing.get('correlation',np.eye(count).tolist())
    def parse(rows):
        q=p.clone();q.tolerancing['correlation']=[[float(v) for v in row] for row in rows];correlation_matrix(q,count);return q
    return table_dialog(parent,'Tolerance Gaussian-copula correlations',[str(i+1) for i in range(count)],matrix,parse,'Rows/columns follow the tolerance variable order. Matrix must be symmetric, positive semidefinite, unit diagonal. These are latent Gaussian correlations; achieved correlations of bounded offsets are reported separately.')
