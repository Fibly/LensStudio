"""Transactional prescription edits shared by schematic and table commands."""
import copy
import math
import uuid
from .model import Surface


def selection(p, indices):
    ids=sorted(set(indices))
    if not ids or ids[0]<0 or ids[-1]>=len(p.surfaces):raise ValueError('Select a surface first')
    if ids!=list(range(ids[0],ids[-1]+1)):raise ValueError('Select a contiguous section')
    return ids


def move_selection(p, indices, delta):
    ids=selection(p,indices)
    if not math.isfinite(delta):raise ValueError('Movement must be finite')
    # Only the gap before the section and the gap after it change, so every other
    # spacing keeps its exact value. Surface 1 stays at the origin, so moving a
    # section that starts there moves everything behind it instead.
    q=p.clone();first,last=ids[0],ids[-1]
    if first>0:q.surfaces[first-1].thickness+=delta
    if last<len(q.surfaces)-1:q.surfaces[last].thickness-=delta
    else:q.sensor_distance-=delta
    q.validate();return q


def unique_group(p,base='Group'):
    used={s.group for s in p.surfaces}|{g['name'] for g in p.focusing.get('groups',[])}
    name=base;n=2
    while name in used:name=f'{base} {n}';n+=1
    return name


def restructure(p,action,indices,slot=None,kind='sphere',name=None):
    ids=selection(p,indices);q=p.clone();entries=[(i,copy.deepcopy(s)) for i,s in enumerate(p.surfaces)]
    removed_constraints=0;removed_groups=0
    # A solved focus assembly must remain contiguous and intact.
    if action in ('delete','reorder'):
        for g in p.focusing.get('groups',[]):
            overlap=set(g['surfaces'])&set(ids)
            if overlap and overlap!=set(g['surfaces']):raise ValueError('Select the entire focus assembly for this operation')
    if action=='delete':
        entries=[entry for entry in entries if entry[0] not in ids]
    elif action=='reorder':
        if slot is None or not 0<=slot<=len(entries):raise ValueError('Invalid insertion position')
        selected=[entry for entry in entries if entry[0] in ids]
        slot-=sum(i<slot for i in ids)
        entries=[entry for entry in entries if entry[0] not in ids];entries[slot:slot]=selected
    elif action=='duplicate':
        copies=[(None,copy.deepcopy(p.surfaces[i])) for i in ids];names={}
        duplicate_ids={}
        for _,s in copies:
            old_uid=s.uid;s.uid=uuid.uuid4().hex;duplicate_ids[old_uid]=s.uid
            if s.group:
                if s.group not in names:names[s.group]=unique_group(q,s.group+' copy')
                s.group=names[s.group]
        for assembly in p.assemblies:
            overlap=set(assembly['surfaces'])&set(duplicate_ids)
            if overlap and overlap!=set(assembly['surfaces']):raise ValueError('Duplicate the entire rigid assembly')
            if overlap:
                clone=copy.deepcopy(assembly);clone['surfaces']=[duplicate_ids[u] for u in assembly['surfaces']];clone['name']=assembly['name']+' copy'
                while clone['name'] in {a['name'] for a in q.assemblies}:clone['name']+=' copy'
                q.assemblies.append(clone)
        entries[ids[-1]+1:ids[-1]+1]=copies
    elif action=='insert':
        slot=ids[-1]+1 if slot is None else slot
        if not 0<=slot<=len(entries):raise ValueError('Invalid insertion position')
        aperture=min(p.surfaces[ids[-1]].aperture,12.5)
        if kind=='element':
            glass=next((k for k in p.materials if k!='Air'),None)
            if glass is None:raise ValueError('Add a glass material before inserting an element')
            group=unique_group(q,'Element')
            new=[Surface(50,5,aperture,glass,group=group),Surface(-50,5,aperture,'Air',group=group)]
        else:
            new=[Surface(50 if kind in ('sphere','asphere','cylinder') else 0,5,aperture,'Air',kind)]
        entries[slot:slot]=[(None,s) for s in new]
    elif action in ('group','ungroup'):
        group=(name or unique_group(q)) if action=='group' else ''
        old_names={p.surfaces[i].group for i in ids}
        profiles={tuple(c['groups'].get(old,0.) for c in p.configurations) for old in old_names}
        if len(profiles)>1:raise ValueError('Selected groups have different zoom motion; align their configuration offsets before grouping')
        profile=next(iter(profiles))
        if action=='ungroup' and any(profile):raise ValueError('Clear the selected group zoom offsets in Zoom configurations before ungrouping')
        if group:
            for config,offset in zip(q.configurations,profile):
                if offset:config['groups'][group]=offset
        for i in ids:entries[i][1].group=group
        remaining={s.group for _,s in entries}
        if group:
            for variable in q.optimization.get('variables',[]):
                if variable.get('property')=='group_position' and variable.get('group') in old_names-remaining:variable['group']=group
    else:raise ValueError('Unknown construction command')
    if not entries:raise ValueError('A lens needs at least one surface')
    mapping={old:i for i,(old,s) in enumerate(entries) if old is not None}
    q.surfaces=[s for _,s in entries]
    if action in ('duplicate','insert'):
        # New boundaries need an air gap even when the former rear surface's
        # unused trailing thickness was zero. Internal cemented gaps stay intact.
        for i in range(len(entries)-1):
            old,next_old=entries[i][0],entries[i+1][0]
            boundary=(old is None)!=(next_old is None)
            if boundary and q.surfaces[i].material=='Air' and q.surfaces[i].thickness==0:q.surfaces[i].thickness=5.
    groups=[]
    for g in q.focusing.get('groups',[]):
        g['surfaces']=sorted(mapping[i] for i in g['surfaces'] if i in mapping)
        if g['surfaces']:groups.append(g)
        else:removed_groups+=1
    q.focusing['groups']=groups
    keep={g['name'] for g in groups}
    for sample in q.focusing.get('samples',[]):sample['offsets']={k:v for k,v in sample['offsets'].items() if k in keep}
    variables=[];group_names={s.group for s in q.surfaces if s.group}
    for v in q.optimization.get('variables',[]):
        prop=v.get('property')
        if prop=='group_position':valid=v.get('group') in group_names
        elif prop=='sensor_distance':valid=True
        else:
            valid=v.get('surface_uid') in {s.uid for s in q.surfaces} if v.get('surface_uid') else v.get('surface') in mapping
            if valid and 'surface' in v:v['surface']=mapping[v['surface']]
        if valid:variables.append(v)
        else:removed_constraints+=1
    q.optimization['variables']=variables
    for config in q.configurations:config['groups']={k:v for k,v in config['groups'].items() if k in group_names}
    selected_count=len(ids);ids={s.uid for s in q.surfaces}
    # Deleting every surface a motion law moves removes that law with them.
    if action=='delete':
        q.motion['laws']=[law for law in q.motion.get('laws',[]) if not law.get('affected_uids') or set(law['affected_uids'])&ids]
        # A motion limit whose laws were all removed would otherwise match no law.
        kinds={(law['control'],law.get('type','axial')) for law in q.motion['laws']}
        if q.constraints.get('motion_limits'):q.constraints['motion_limits']=[limit for limit in q.constraints['motion_limits'] if (limit['control'],limit.get('type','axial')) in kinds]
    removed_stop=q.stop_uid is not None and q.stop_uid not in ids
    if removed_stop:q.stop_uid=None
    for assembly in q.assemblies:
        if set(assembly['surfaces'])&ids and not set(assembly['surfaces'])<=ids:raise ValueError('Select the entire rigid assembly for deletion')
    q.assemblies=[g for g in q.assemblies if set(g['surfaces'])<=ids]
    before_tolerances=len(q.tolerancing.get('variables',[]))
    q.tolerancing['variables']=[v for v in q.tolerancing.get('variables',[]) if (not v.get('surface_uid') or v['surface_uid'] in ids) and (not v.get('assembly') or v['assembly'] in {a['name'] for a in q.assemblies})]
    removed_constraints+=before_tolerances-len(q.tolerancing['variables'])
    q.validate()
    note=f'{action.capitalize()}: {selected_count} selected surface(s)'
    if removed_stop:note+='; removed designated stop reference'
    if removed_constraints or removed_groups:note+=f'; removed {removed_constraints} constraint(s), {removed_groups} focus group(s)'
    return q,note
