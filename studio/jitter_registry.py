"""Stable optimization references, availability explanations and metric definitions."""
import math
from types import MappingProxyType
from .parameters import reference_key


# These units describe measured solver output, never a surrogate prediction.
GOALS=MappingProxyType({key:{'label':label,'units':units,'family':family,'minimum_grid':grid} for key,label,units,family,grid in [
 ('rms_spot','Geometric RMS spot radius','mm','quality',7),('spot_circle','Smallest enclosing spot circle radius','mm','quality',7),
 ('polychromatic_rms','Polychromatic RMS in shared coordinates','mm','quality',7),('coma_proxy','Geometric coma proxy (not wavefront coma)','factor','quality',7),
 ('focal_length','Focal length X','mm','focal',5),('focal_length_y','Focal length Y','mm','focal',5),('squeeze','Anamorphic squeeze Y/X','factor','focal',5),
 ('distortion','Chief-mapping distortion vector','%','quality',7),('chromatic_displacement','Chromatic centroid displacement','mm','quality',7),
 ('field_curvature','Best-focus offset from center field','mm','focus',11),('directional_focus_x','Directional RMS focus X','mm','focus',11),('directional_focus_y','Directional RMS focus Y','mm','focus',11),
 ('transmission','Weighted pupil transmission','fraction','light',7),('illumination','Sensor irradiance per unit radiance','relative irradiance','light',11),('clipping','Geometric pupil clipping','fraction','light',7),
 ('wavefront','Wavefront RMS','waves','wave',17),('wavefront_coma','Fitted wavefront coma','waves','wave',17),('mtf','Modulation transfer','contrast','wave',17),
 ('bokeh_axis_ratio','Bokeh major/minor RMS ratio','factor','bokeh',11),('bokeh_encircled_energy','Bokeh energy inside a physical radius','fraction','bokeh',11),
 ('bokeh_image_mse','Point-source image matching','linear MSE','bokeh',17),('image_mse','Simulated scene image matching','linear MSE','image',17),
 ('flare_energy','Reflection path energy','relative irradiance','flare',17),('flare_x','Reflection path centroid X','mm','flare',17),('flare_y','Reflection path centroid Y','mm','flare',17),
 ('flare_width','Reflection path width','mm','flare',17),('flare_height','Reflection path height','mm','flare',17),('flare_image_mse','Flare image matching','linear MSE','flare',17),
 ('total_length','Front surface to sensor','mm','package',3),('package_diameter','Maximum lens/barrel diameter','mm','package',3),('element_count','Glass assembly count','count','package',3),
 ('motion_span','Mechanism travel','mm or degrees','motion',3),('motion_error','Mechanism pose target error','mm','motion',3),
 ('tolerance_robustness','Worst perturbed RMS spot','mm','tolerance',11)]})


# Artist goals: presets of the goal types above, in the terms camera lens and VFX
# artists use. 'fields' is 'center', 'edge' or 'all' and is resolved against the
# design's analysis fields when the goal is added; 'keep' targets the current value.
ARTIST_GOALS=MappingProxyType({key:{'label':label,'goal':goal,'fields':fields,'keep':keep,'description':description} for key,label,goal,fields,keep,description in [
 ('sharper_center','Sharper center','rms_spot','center',False,'Smaller geometric spot at the center of the frame'),
 ('sharper_corners','Sharper corners','rms_spot','edge',False,'Smaller geometric spot at the edge of the frame'),
 ('sharper_overall','Sharper overall','polychromatic_rms','all',False,'Smaller spot across the frame and the spectrum'),
 ('more_contrast','More contrast','mtf','all',False,'Higher MTF at 30 cycles/mm'),
 ('less_distortion','Less distortion','distortion','all',False,'Straighter lines across the frame'),
 ('less_fringing','Less color fringing','chromatic_displacement','all',False,'Smaller color shift between wavelengths'),
 ('flatter_focus','Flatter focus','field_curvature','all',False,'Edges in focus with the center'),
 ('keep_focal_length','Keep focal length','focal_length','all',True,'Hold the current focal length'),
 ('keep_squeeze','Keep squeeze','squeeze','all',True,'Hold the current anamorphic squeeze'),
 ('rounder_bokeh','Rounder bokeh','bokeh_axis_ratio','all',False,'Bokeh closer to round across the frame'),
 ('weaker_flare','Weaker flare','flare_energy','all',False,'Less energy in reflection paths'),
 ('brighter_corners','Brighter corners','illumination','edge',False,'More light at the edge of the frame'),
 ('shorter_lens','Shorter lens','total_length','all',False,'Shorter from the front surface to the sensor'),
 ('smaller_diameter','Smaller diameter','package_diameter','all',False,'Smaller largest lens or barrel diameter')]})


def artist_goal(key,project,measured=None,fields=None):
    """The engineering goal of an artist goal for a design; `measured` gives current values for 'keep' goals.
    `fields` are the run's condition fields; center and edge goals choose among them."""
    from .optics import field_specs,field_xy
    preset=ARTIST_GOALS[key];kind=preset['goal']
    goal={'type':kind,'target':1. if kind in ('squeeze','transmission','mtf','bokeh_axis_ratio') else 0.,'relation':'min' if kind in ('transmission','mtf','illumination') else 'max',
          'weight':1.,'tolerance':.01 if GOALS[kind]['units']=='mm' else .1,'reduction':'mean','artist':key}
    if kind=='mtf':goal['frequency']=30.
    fields=[tuple(map(float,f)) for f in fields] if fields else [field_xy(f) for f in field_specs(project)]
    if fields and preset['fields'] in ('center','edge'):
        size=lambda f:math.hypot(math.tan(math.radians(f[0])),math.tan(math.radians(f[1])))
        chosen=min(fields,key=size) if preset['fields']=='center' else max(fields,key=size)
        goal['selector']={'fields':[list(chosen)]}
        if preset['fields']=='edge':goal['reduction']='worst'
    if preset['keep']:
        goal['relation']='equal'
        value=(measured or {}).get(kind)
        if value is not None and math.isfinite(value):goal['target']=float(value)
        goal['tolerance']=.001*abs(goal['target']) if goal['target'] else .01
    if kind=='illumination':goal['target']=1.
    if kind=='field_curvature':
        # Signed offsets: an equal-to-zero target penalizes either sign; worst avoids cancellation.
        goal.update(relation='equal',target=0.,reduction='worst')
    return goal


def artist_goals(key,project,measured=None,fields=None):
    """Every engineering goal of an artist goal: Keep focal length holds X and, on anamorphic designs, Y."""
    goals=[artist_goal(key,project,measured,fields)]
    if key=='keep_focal_length':
        fx,fy=(measured or {}).get('focal_length'),(measured or {}).get('focal_length_y')
        if fx and fy and math.isfinite(fx) and math.isfinite(fy) and abs(fy/fx-1)>1e-6:
            second=dict(goals[0]);second['type']='focal_length_y';second['target']=float(fy);second['tolerance']=.001*abs(fy)
            goals.append(second)
    return goals


def canonical(ref):
    ref=dict(ref)
    if ref['property']=='curvature':ref['property']='radius'
    return ref


def get_value(p,ref):
    prop=ref['property']
    if prop=='curvature':
        radius=get_value(p,{**ref,'property':'radius'});return 1/radius if radius else 0.
    if prop=='material':return next(s.material for s in p.surfaces if s.uid==ref['surface_uid'])
    if prop.startswith('coating_'):
        return p.coatings[ref['coating']]['layers'][ref['layer']][{'coating_thickness':'thickness_um','coating_n':'n','coating_k':'k'}[prop]]
    if prop.startswith('barrel_'):return p.barrel['sections'][ref['section']][prop[7:]]
    if prop.startswith('law_'):
        law=p.motion['laws'][ref['law']]
        if ref.get('anchor') and law.get('after_uid')!=ref['anchor']:raise ValueError('Mechanism reference changed')
        return law['samples'][ref['sample']][1] if prop=='law_sample' else law[prop[4:]]
    if prop=='focus_sample':return p.focusing['samples'][ref['sample']]['offsets'].get(ref['group'],0.)
    from .optimize import get_parameter
    return get_parameter(p,ref)


def independent(p,ref):
    normalized=canonical(ref);key=reference_key(normalized)
    if any(reference_key(link['target'])==key for link in p.links):return False,'Derived by a parameter relationship; select its independent inputs.'
    if any(rule.get('fixed') and reference_key(rule)==key for rule in p.parameter_rules):return False,'Locked by a fixed parameter rule.'
    if 'surface_uid' in ref:
        s=next((s for s in p.surfaces if s.uid==ref['surface_uid']),None)
        if s is None:return False,'The referenced surface was removed.'
        if ref['property'].startswith('A') or ref['property']=='conic':
            if s.kind!='asphere':return False,'Requires an asphere surface; enable permitted surface-type changes first.'
        if ref['property']=='angle' and s.kind!='cylinder':return False,'Cylinder angle applies only to cylindrical surfaces.'
        if ref['property'] in ('radius','curvature') and s.kind in ('stop','plane'):return False,'A plane or stop has no variable base curvature.'
    return True,''


def put_value(p,ref,value):
    ok,reason=independent(p,ref)
    if not ok:raise ValueError(reason)
    prop=ref['property']
    if prop=='material':
        if value not in p.materials:raise ValueError('Material is not in the loaded offline catalog')
        for w in p.wavelengths:p.materials[value].index(w)
        next(s for s in p.surfaces if s.uid==ref['surface_uid']).material=value;return
    value=float(value)
    if not math.isfinite(value):raise ValueError('Nonfinite optimization parameter')
    if prop=='curvature':
        from .optimize import put_parameter
        put_parameter(p,{**ref,'property':'radius'},1/value if value else 0.);return
    if prop.startswith('coating_'):
        p.coatings[ref['coating']]['layers'][ref['layer']][{'coating_thickness':'thickness_um','coating_n':'n','coating_k':'k'}[prop]]=value;return
    if prop.startswith('barrel_'):p.barrel['sections'][ref['section']][prop[7:]]=value;return
    if prop.startswith('law_'):
        get_value(p,ref);law=p.motion['laws'][ref['law']]
        if prop=='law_sample':law['samples'][ref['sample']][1]=value
        else:law[prop[4:]]=value
        return
    if prop=='focus_sample':p.focusing['samples'][ref['sample']]['offsets'][ref['group']]=value;return
    from .optimize import put_parameter
    put_parameter(p,ref,value)


def variables(p):
    from .parameter_catalog import parameters
    entries=parameters(p)
    def add(label,ref,units='mm',choices=None):
        try:value=get_value(p,ref)
        except (ValueError,KeyError,StopIteration,IndexError):return
        entries.append({'label':label,'reference':ref,'value':value,'dimension':units,'independent':True,**({'choices':choices} if choices else {})})
    for i,s in enumerate(p.surfaces):
        add(f'Surface {i+1} · curvature',{'surface_uid':s.uid,'property':'curvature'},'1/mm')
        add(f'Surface {i+1} · cylinder angle',{'surface_uid':s.uid,'property':'angle'},'degrees')
        if s.material!='Air':add(f'Surface {i+1} · medium',{'surface_uid':s.uid,'property':'material'},'catalog',[name for name in p.materials if name!='Air'])
    for index,c in enumerate(p.configurations):
        for name in sorted({s.group for s in p.surfaces if s.group}):add(f'{c["name"]} · {name} position',{'property':'group_position','group':name,'configuration':index})
    for name,coating in p.coatings.items():
        for index,layer in enumerate(coating.get('layers',[])):
            for prop in ('coating_thickness',*(() if 'nk' in layer else ('coating_n','coating_k'))):
                add(f'{name} layer {index+1} · {prop[8:]}',{'property':prop,'coating':name,'layer':index},'um' if prop=='coating_thickness' else 'factor')
    for index,section in enumerate(p.barrel.get('sections',[])):
        for prop in ('z_min','z_max','inner_radius','outer_radius'):add(f'Barrel {index+1} · {prop}',{'property':'barrel_'+prop,'section':index})
    for index,law in enumerate(p.motion.get('laws',[])):
        ref={'law':index,'anchor':law.get('after_uid')};unit='degrees' if law.get('type')=='rotation' else 'mm'
        for prop in ('min','max'):add(f'{law["control"]} law {index+1} · {prop}',{**ref,'property':'law_'+prop},unit)
        for sample in range(len(law.get('samples',[]))):add(f'{law["control"]} law {index+1} · sample {sample+1}',{**ref,'property':'law_sample','sample':sample},unit)
    for entry in entries:
        ok,reason=independent(p,entry['reference']);entry.update(independent=ok,reason=reason)
    return entries


def default_variables(p,settings=None):
    settings=settings or {};result=[]
    for entry in variables(p):
        ref=entry['reference'];prop=ref['property'];value=entry['value']
        if prop not in ('radius','thickness') or not entry['independent'] or not value:continue
        surface=next(s for s in p.surfaces if s.uid==ref['surface_uid'])
        if prop=='thickness' and surface is p.surfaces[-1]:continue
        fraction=settings.get('radius_fraction',.1) if prop=='radius' else settings.get('air_gap_fraction',.15) if surface.material=='Air' else settings.get('glass_thickness_fraction',.1)
        span=max(abs(value)*fraction,1e-4)
        result.append({'reference':ref,'lower':value-span,'upper':value+span})
    return result
