"""Managed, transactional project and shape copies independent of open documents."""
from pathlib import Path
import copy
import hashlib
import json
import os
import shutil
import time
import uuid
from .model import Project,Surface,Material
from .importing import import_project
from .storage import atomic_json,file_lock,replace_file


class Library:
    def __init__(self,root=None):
        if root is None:
            from .runtime import user_directory
            settings=user_directory()/'library-settings.json'
            root=json.loads(settings.read_text(encoding='utf-8')).get('root') if settings.exists() else None
            root=root or user_directory()/'library'
        self.root=Path(root).resolve();self.root.mkdir(parents=True,exist_ok=True);self.lock=file_lock(self.root/'.catalog.lock')
        self.catalog=self.root/'catalog.json'
        self._catalog_stamp=None;self._catalog_entries=[];self._catalog_by_id={}

    def _read_catalog(self):
        if not self.catalog.exists():
            self._catalog_stamp=None;self._catalog_entries=[];self._catalog_by_id={}
            return []
        stat=self.catalog.stat();stamp=(stat.st_mtime_ns,stat.st_size,stat.st_ino)
        if stamp!=self._catalog_stamp:
            try:
                entries=json.loads(self.catalog.read_text(encoding='utf8'))
                import re
                if not isinstance(entries,list):raise ValueError('Catalog must be a list')
                ids=set()
                for entry in entries:
                    identity=entry.get('id')
                    if not isinstance(identity,str) or not re.fullmatch('[0-9a-f]{32}',identity) or identity in ids:raise ValueError('Invalid or duplicate identity')
                    ids.add(identity)
                    if entry.get('kind') not in ('shape','project','preset') or not isinstance(entry.get('name'),str) or not isinstance(entry.get('surfaces'),int) or entry['surfaces']<1 or not isinstance(entry.get('tags',[]),list) or any(not isinstance(t,str) for t in entry.get('tags',[])):raise ValueError('Invalid entry metadata')
            except (ValueError,TypeError,AttributeError) as exc:raise ValueError('Library catalog is unreadable; original entries are preserved at '+str(self.catalog)) from exc
            self._catalog_stamp=stamp;self._catalog_entries=entries;self._catalog_by_id={e['id']:e for e in entries}
        return self._catalog_entries

    def entries(self):
        with self.lock:
            return copy.deepcopy(self._read_catalog())

    def _register(self,entry):
        with self.lock:
            entries=self.entries()
            if entry.get('hash'):
                duplicate=next((e for e in entries if e.get('hash')==entry['hash'] and e['kind']==entry['kind']),None)
                if duplicate:
                    folder=(self.root/entry['id']).resolve()
                    if folder.parent==self.root and folder.exists():shutil.rmtree(folder)
                    return duplicate
            entries.append(entry);atomic_json(self.catalog,entries,indent=2)
            return entry

    def _entry(self,identity):
        with self.lock:
            self._read_catalog();entry=copy.deepcopy(self._catalog_by_id.get(identity))
        if entry is None:raise ValueError('Library entry not found')
        if not (self.root/entry['id']).resolve().is_relative_to(self.root):raise ValueError('Unsafe library identity')
        return entry

    def _relocate(self,p,old,new):
        data=p.to_dict()
        def visit(value):
            if isinstance(value,dict):return {k:visit(v) for k,v in value.items()}
            if isinstance(value,list):return [visit(v) for v in value]
            if isinstance(value,str):
                try:
                    path=Path(value)
                    if path.is_absolute() and path.is_relative_to(old):return str(new/path.relative_to(old))
                except (ValueError,OSError):pass
            return value
        return Project.from_dict(visit(data))

    def save_project(self,p,name=None,kind='preset',source=None,tags=None):
        from .project_bundle import save_bundle,load_bundle
        if kind not in ('project','preset'):raise ValueError('Unknown library category')
        identity=uuid.uuid4().hex;stage=self.root/('.stage-'+identity);stage.mkdir();destination=self.root/identity
        try:
            save_bundle(p,stage/'document.lenspack');managed=load_bundle(stage/'document.lenspack')
            raw_files=[];report={}
            if source:
                raw,filename,report,companions=source
                folder=stage/'source';folder.mkdir();(folder/Path(filename).name).write_bytes(raw)
                raw_files.append(raw)
                for filename,data in companions:
                    (folder/Path(filename).name).write_bytes(data);raw_files.append(data)
            # Include canonical content and copied assets; file names alone never define identity.
            payload=p.to_dict();payload.pop('provenance',None)
            seed=(b'conversion-1:'+str(p.provenance.get('configuration',0)).encode()+b''.join(raw_files)) if raw_files else json.dumps(payload,sort_keys=True).encode()
            digest=hashlib.sha256(seed)
            for asset in sorted((stage/'document.assets').rglob('*')) if (stage/'document.assets').exists() else []:
                if asset.is_file():digest.update(asset.read_bytes())
            content_hash=digest.hexdigest()
            duplicate=next((e for e in self.entries() if e.get('hash')==content_hash and e['kind']==kind),None)
            if duplicate:return duplicate
            managed=self._relocate(managed,stage,destination);managed.save(stage/'project.lens')
            (stage/'import-report.json').write_text(json.dumps(report,indent=2),encoding='utf8')
            replace_file(stage,destination)
            entry={'id':identity,'name':name or p.name,'kind':kind,'tags':tags or [],'hash':content_hash,'created':time.time(),'opened':0.,'surfaces':len(p.surfaces),'sensor_mm':[p.sensor_width,p.sensor_height],'source':report.get('source'),'warnings':report.get('warnings',[])}
            try:return self._register(entry)
            except BaseException:
                # An entry the catalog could not record is removed, so no unreachable copy remains.
                shutil.rmtree(destination,ignore_errors=True);raise
        finally:
            if stage.exists():shutil.rmtree(stage)

    def import_file(self,source,kind='preset'):
        # Stage before bundle extraction so the source folder is never modified.
        identity=uuid.uuid4().hex;stage=self.root/('.import-'+identity);stage.mkdir()
        try:
            companions=[]
            if str(source).startswith(('http://','https://')):result=import_project(source)
            else:
                path=Path(source);copy_path=stage/path.name;shutil.copy2(path,copy_path)
                for suffix in ('.agf','.agf.identity.json'):
                    companion=path.with_suffix(suffix)
                    if companion.exists():shutil.copy2(companion,stage/companion.name);companions.append((companion.name,companion.read_bytes()))
                # Native external dependencies remain resolved from their original file location.
                result=import_project(copy_path if path.suffix.lower() in ('.lenspack','.zmx','.txt') else path)
                result.report['source']=str(path.resolve())
            entries=[]
            for p in result.projects:entries.append(self.save_project(p,kind=kind,source=(result.raw,result.source_name,result.report,companions)))
            return entries[0]
        finally:
            if stage.exists():shutil.rmtree(stage)

    def open(self,identity):
        with self.lock:
            entry=self._entry(identity)
            if entry['kind']=='shape':raise ValueError('Insert this shape into a prescription')
            p=Project.load(self.root/entry['id']/'project.lens')
            from .motion_validation import refresh_motion_findings
            derived=p.clone();findings=refresh_motion_findings(derived)
            entries=self.entries()
            for e in entries:
                if e['id']==identity:e.update(opened=time.time(),motion_validation=findings,warnings=derived.provenance.get('warnings',[]))
            atomic_json(self.catalog,entries,indent=2)
            return p

    def motion_findings(self,identity):
        """Refresh derived catalog warnings without modifying managed prescriptions."""
        entry=self._entry(identity)
        if entry['kind']=='shape':return None
        p=Project.load(self.root/identity/'project.lens')
        from .motion_validation import refresh_motion_findings
        findings=refresh_motion_findings(p)
        if entry.get('motion_validation')==findings:return findings
        with self.lock:
            entries=self.entries()
            for item in entries:
                if item['id']==identity:item.update(motion_validation=findings,warnings=p.provenance.get('warnings',[]))
            atomic_json(self.catalog,entries,indent=2)
        return findings

    def update_metadata(self,identity,name,tags):
        with self.lock:
            entries=self.entries();self._entry(identity)
            for entry in entries:
                if entry['id']==identity:entry.update(name=name.strip() or entry['name'],tags=list(dict.fromkeys(tags)))
            atomic_json(self.catalog,entries,indent=2)

    def thumbnail(self,identity):
        from .exchange import surface_sag
        from .geometry import frames
        import numpy as np
        entry=self._entry(identity);folder=self.root/identity;target=folder/'thumbnail-v2.svg'
        if target.exists():return str(target)
        try:(folder/'thumbnail.svg').unlink(missing_ok=True)
        except OSError:pass
        if entry['kind']=='shape':
            data=json.loads((folder/'shape.json').read_text(encoding='utf-8'));p=Project(surfaces=[Surface(**s) for s in data['surfaces']],materials={k:Material(**v) for k,v in data['materials'].items()},assemblies=data.get('assemblies',[]))
        else:p=Project.load(folder/'project.lens')
        poses=frames(p);curves=[]
        for s,(rotation,origin) in zip(p.surfaces,poses):
            y=np.linspace(-s.aperture,s.aperture,75)
            try:
                local=np.column_stack([np.zeros_like(y),y,surface_sag(s,np.zeros_like(y),y)]);curves.append(local@rotation.T+origin)
            except ValueError:curves.append(np.column_stack([np.zeros(2),[-s.aperture,s.aperture],[origin[2],origin[2]]]))
        points=np.concatenate(curves);lo=np.min(points[:,[2,1]],axis=0);span=np.maximum(np.ptp(points[:,[2,1]],axis=0),1.);scale=min(144/span[0],74/span[1]);paths=[]
        # Centered in the tile, like the caption below it.
        dx=8+(144-span[0]*scale)/2;dy=8+(74-span[1]*scale)/2
        for curve in curves:
            xy=(curve[:,[2,1]]-lo)*scale;xy[:,1]=90-dy-xy[:,1];xy[:,0]+=dx
            paths.append('<polyline points="'+' '.join(f'{x:.3f},{y:.3f}' for x,y in xy)+'" fill="none" stroke="#72c8c4" stroke-width="1.5"/>')
        target.write_text('<svg xmlns="http://www.w3.org/2000/svg" width="160" height="90">'+''.join(paths)+'</svg>')
        return str(target)

    def optical_summary(self,identity):
        """Background-only reference first-order summary; never touches the editor."""
        entry=self._entry(identity)
        if entry.get('optical_summary') or entry['kind']=='shape':return entry.get('optical_summary')
        from .optics import PreparedOptics,focal_lengths,pupil_info
        p=Project.load(self.root/identity/'project.lens');p.analysis['backend']='cpu';prepared=None
        try:
            prepared=PreparedOptics(p);summary={'efl_xy_mm':list(focal_lengths(p,prepared)),'f_number_xy':list(pupil_info(p,prepared).get('f_number_xy',[None,None])),'zoom':p.zoom,'distance_mm':p.preview['distance'],'method':'Reference paraxial estimate at saved conditions'}
            from .analysis_runs import serial
            summary=serial(summary)
        except ValueError as exc:summary={'error':str(exc)}
        finally:
            if prepared:prepared.close()
        with self.lock:
            entries=self.entries()
            for item in entries:
                if item['id']==identity:item['optical_summary']=summary
            atomic_json(self.catalog,entries,indent=2)
        return summary

    def save_shape(self,p,indices,name,shape_kind='assembly',tags=None):
        if shape_kind not in ('profile','element','assembly'):raise ValueError('Unknown shape type')
        indices=sorted(set(indices))
        if not indices:raise ValueError('Select something to save')
        if shape_kind=='profile':indices=indices[:1]
        elif indices!=list(range(indices[0],indices[-1]+1)):raise ValueError('Select a contiguous assembly')
        chosen={p.surfaces[i].uid for i in indices}
        if shape_kind!='profile':
            from .physical_models import media
            _,after=media(p)
            for i,s in enumerate(p.surfaces[:-1]):
                if after[i]!='Air' and ((s.uid in chosen)!=(p.surfaces[i+1].uid in chosen)):raise ValueError('Save complete glass elements')
        data=p.to_dict();surfaces=[copy.deepcopy(data['surfaces'][i]) for i in indices]
        if shape_kind=='profile':
            payload={'shape_kind':'profile','surfaces':surfaces,'materials':{surfaces[0]['material']:data['materials'][surfaces[0]['material']]}}
            identity=uuid.uuid4().hex;folder=self.root/identity;folder.mkdir();(folder/'shape.json').write_text(json.dumps(payload,indent=2),encoding='utf8')
            return self._register({'id':identity,'name':name,'kind':'shape','shape_kind':'profile','surfaces':1,'tags':tags or [],'created':time.time(),'opened':0.})
        origin=sum(s.thickness for s in p.surfaces[:indices[0]])
        # Store the base prescription; retaining active motion in both gaps and
        # laws would apply a selected control twice after insertion.
        surfaces[-1]['thickness']=5.
        assembly_names={a['name'] for a in data['assemblies'] if set(a['surfaces'])<=chosen}
        if shape_kind!='profile' and any(set(a['surfaces'])&chosen and not set(a['surfaces'])<=chosen for a in data['assemblies']):raise ValueError('Save all members of a rigid assembly')
        group_names={s['group'] for s in surfaces if s['group']}
        material_names={s['material'] for s in surfaces}
        from .motion import members
        laws=[]
        for source_law in data['motion'].get('laws',[]):
            affected=members(p,source_law)
            if source_law.get('type','axial')=='rotation':
                if not affected&chosen:continue
                if not affected<=chosen:raise ValueError('Save all members of a rotary mechanism')
                laws.append(copy.deepcopy(source_law));continue
            # Compile the source's global anchor into local, explicit translations.
            # This retains effective motion even when the anchor is not selected.
            anchored=data['motion'].get('anchor_uid') in affected
            for sign,selected in ((1,chosen&affected if not anchored else set()),(-1,chosen-affected if anchored else set())):
                if not selected:continue
                law=copy.deepcopy(source_law);law['after_uid']=surfaces[0]['uid'];law['affected_uids']=sorted(selected)
                law['min']*=sign;law['max']*=sign
                if law.get('samples'):law['samples']=[[f,sign*v] for f,v in law['samples']]
                laws.append(law)
        for law in laws:
            law['enabled']=bool(data['motion'].get('enabled',False)) and law.get('enabled',True)
            if 'pivot' in law:law['pivot'][2]-=origin
        control_names={law['control'] for law in laws}
        def local(ref):
            return ref.get('surface_uid') in chosen or ref.get('assembly') in assembly_names or ref.get('group') in group_names or ref.get('material') in material_names or ref.get('control') in control_names
        internal_links=[copy.deepcopy(link) for link in data['links'] if local(link.get('target',{}))]
        # Include dependency materials and any pickups targeting those materials.
        previous=None
        while previous!=material_names:
            previous=set(material_names)
            for link in internal_links:
                material_names.update(ref['material'] for ref in link.get('inputs',{}).values() if ref.get('material'))
            internal_links=[copy.deepcopy(link) for link in data['links'] if local(link.get('target',{}))]
        for link in internal_links:
            for ref in link.get('inputs',{}).values():
                if ref.get('surface_uid') and ref['surface_uid'] not in chosen or ref.get('assembly') and ref['assembly'] not in assembly_names:raise ValueError('Shape has a parameter dependency outside the selection; include that element or remove the pickup before saving')
                if ref.get('control') and ref['control'] not in control_names:raise ValueError('Shape depends on an external mechanism control')
                if ref.get('group') and ref['group'] not in group_names:raise ValueError('Shape depends on an external configuration group')
                if not any(k in ref for k in ('surface_uid','assembly','material','control','group')):raise ValueError('Shape has a system parameter dependency; make it local before saving')
        payload={'shape_kind':shape_kind,'surfaces':surfaces,'materials':{s['material']:data['materials'][s['material']] for s in surfaces},'assemblies':[a for a in data['assemblies'] if set(a['surfaces'])<=chosen],'links':[link for link in data['links'] if link.get('target',{}).get('surface_uid') in chosen],'motion':laws,'motion_controls':data['motion'].get('controls',{}),'coatings':{s['coating']:data['coatings'][s['coating']] for s in surfaces if s['coating'] in data['coatings']}}
        payload['materials']={name:data['materials'][name] for name in material_names}
        payload['links']=internal_links;payload['parameter_rules']=[r for r in data['parameter_rules'] if local(r)]
        payload['configurations']=[{**c,'groups':{name:value for name,value in c['groups'].items() if name in {s['group'] for s in surfaces}}} for c in data['configurations']]
        focus=copy.deepcopy(data['focusing']);selected_focus=[]
        for group in focus.get('groups',[]):
            overlap=set(group['surfaces'])&set(indices)
            if overlap and not set(group['surfaces'])<=set(indices):raise ValueError('Save all members of a focus section')
            if overlap:
                group['surfaces']=[p.surfaces[i].uid for i in group['surfaces']];selected_focus.append(group)
        focus['groups']=selected_focus
        focus['samples']=[{**sample,'offsets':{g['name']:sample['offsets'].get(g['name'],0.) for g in selected_focus}} for sample in focus.get('samples',[])]
        payload['focusing']=focus
        source_stop=data.get('stop_uid') or next((s.uid for s in p.surfaces if s.kind=='stop'),None)
        payload['stop_uid']=source_stop if source_stop in chosen else None
        identity=uuid.uuid4().hex;folder=self.root/identity;folder.mkdir();(folder/'shape.json').write_text(json.dumps(payload,indent=2),encoding='utf8')
        return self._register({'id':identity,'name':name,'kind':'shape','shape_kind':shape_kind,'surfaces':len(surfaces),'tags':tags or [],'created':time.time(),'opened':0.})

    def insert_shape(self,p,identity,slot,apply_profile=False):
        self._entry(identity);data=json.loads((self.root/identity/'shape.json').read_text(encoding='utf-8'));q=p.clone()
        if apply_profile or data['shape_kind']=='profile':
            s=q.surfaces[slot];profile=data['surfaces'][0]
            for key in ('kind','radius','aperture','aperture_unbounded','conic','coefficients','angle'):setattr(s,key,copy.deepcopy(profile[key]))
            q.validate();return q,[slot]
        if not 0<=slot<=len(q.surfaces):raise ValueError('Invalid insertion slot')
        existing_stop=q.stop_uid or next((s.uid for s in q.surfaces if s.kind=='stop'),None)
        if data.get('stop_uid') and existing_stop:raise ValueError('Shape has a designated aperture stop that conflicts with the destination stop; resolve the stop selection before insertion')
        remap={s['uid']:uuid.uuid4().hex for s in data['surfaces']};materials={}
        if data.get('stop_uid'):q.stop_uid=remap[data['stop_uid']]
        for name,value in data['materials'].items():
            candidate=name
            while candidate in q.materials and q.materials[candidate]!=Material(**value):candidate+=' copy'
            materials[name]=candidate;value=copy.deepcopy(value);value['name']=candidate;q.materials[candidate]=Material(**value)
        def references(value):
            if isinstance(value,dict):return {k:references(v) for k,v in value.items()}
            if isinstance(value,list):return [references(v) for v in value]
            return remap.get(value,value) if isinstance(value,str) else value
        new=[];groups={}
        for value in data['surfaces']:
            value=references(copy.deepcopy(value));value['material']=materials[value['material']]
            old=value['group']
            if old:
                if old not in groups:
                    name=old
                    while name in {s.group for s in q.surfaces}|set(groups.values()):name+=' copy'
                    groups[old]=name
                value['group']=groups[old]
            new.append(Surface(**value))
        if slot>0 and q.surfaces[slot-1].thickness==0:q.surfaces[slot-1].thickness=5.
        q.surfaces[slot:slot]=new
        assembly_names={}
        for a in references(data.get('assemblies',[])):
            old_name=a['name']
            while a['name'] in {g['name'] for g in q.assemblies}:a['name']+=' copy'
            assembly_names[old_name]=a['name']
            q.assemblies.append(a)
        control_names={}
        for name,value in data.get('motion_controls',{}).items():
            candidate=name
            while candidate in q.motion.get('controls',{}):candidate+=' copy'
            control_names[name]=candidate;q.motion.setdefault('controls',{})[candidate]=copy.deepcopy(value)
        laws=references(data.get('motion',[]))
        for law in laws:
            law['control']=control_names.get(law['control'],law['control'])
            if 'pivot' in law:law['pivot'][2]+=q.positions()[slot]
        import numpy as np
        configs=data.get('configurations',[]);old_configs=copy.deepcopy(q.configurations)
        positions=sorted({c['position'] for c in configs+old_configs})
        def configuration_values(source,position):
            ordered=sorted(source,key=lambda c:c['position']);names={name for c in ordered for name in c['groups']}
            return {name:float(np.interp(position,[c['position'] for c in ordered],[c['groups'].get(name,0.) for c in ordered])) for name in names}
        q.configurations=[{'name':next((c['name'] for c in old_configs+configs if c['position']==position and c.get('name')),f'Zoom {position:g}'),'position':position,'groups':{**configuration_values(old_configs,position),**{groups[name]:value for name,value in configuration_values(configs,position).items() if name in groups}}} for position in positions]
        def configuration_references(values,source):
            if isinstance(values,dict):
                if values.get('property')=='group_position':values['configuration']=positions.index(source[values.get('configuration',0)]['position'])
                for value in values.values():configuration_references(value,source)
            elif isinstance(values,list):
                for value in values:configuration_references(value,source)
            return values
        configuration_references(q.links,old_configs);configuration_references(q.parameter_rules,old_configs)
        configuration_references(q.optimization,old_configs);configuration_references(q.tolerancing,old_configs)
        def remap_parameters(values):
            values=configuration_references(references(copy.deepcopy(values)),configs)
            def visit(v):
                if isinstance(v,dict):
                    for key,mapping in [('material',materials),('assembly',assembly_names),('group',groups),('control',control_names)]:
                        if key in v:v[key]=mapping.get(v[key],v[key])
                    for item in v.values():visit(item)
                elif isinstance(v,list):
                    for item in v:visit(item)
            visit(values);return values
        q.links.extend(remap_parameters(data.get('links',[])));q.parameter_rules.extend(remap_parameters(data.get('parameter_rules',[])));q.motion['laws'].extend(laws);q.motion['enabled']=q.motion.get('enabled',False) or any(law.get('enabled',True) for law in laws)
        # Synthesized knots stay dependent on their original neighbors, so future
        # pickups/optimization edits preserve each group's piecewise-linear cam.
        for source,mapping in ((old_configs,{name:name for c in old_configs for name in c['groups']}),(configs,groups)):
            ordered=sorted(source,key=lambda c:c['position']);original_positions=[c['position'] for c in ordered]
            for position in positions:
                if not ordered or position in original_positions:continue
                hi=int(np.searchsorted(original_positions,position));lo=max(0,hi-1);hi=min(hi,len(ordered)-1)
                a,b=original_positions[lo],original_positions[hi];fraction=0. if a==b else (position-a)/(b-a)
                for name in mapping.values():
                    inputs={'a':{'group':name,'property':'group_position','configuration':positions.index(a)},'b':{'group':name,'property':'group_position','configuration':positions.index(b)}}
                    q.links.append({'target':{'group':name,'property':'group_position','configuration':positions.index(position)},'inputs':inputs,'expression':f'{1-fraction:.17g}*a+{fraction:.17g}*b'})
        coating_names={}
        for name,value in data.get('coatings',{}).items():
            candidate=name
            while candidate in q.coatings and q.coatings[candidate]!=value:candidate+=' copy'
            coating_names[name]=candidate;q.coatings[candidate]=copy.deepcopy(value)
        for s in new:s.coating=coating_names.get(s.coating,s.coating)
        # Keep legacy index-based controls attached to their original surfaces.
        for group in q.focusing.get('groups',[]):group['surfaces']=[i+len(new) if i>=slot else i for i in group['surfaces']]
        focus=references(copy.deepcopy(data.get('focusing',{})))
        if focus.get('groups'):
            old_focus=copy.deepcopy(q.focusing);names={g['name'] for g in old_focus.get('groups',[])};focus_names={}
            if old_focus.get('groups') and old_focus.get('samples') and focus.get('samples') and bool(old_focus.get('enabled'))!=bool(focus.get('enabled')):raise ValueError('Cannot combine enabled and disabled solved focus sections; align their focus enable settings before insertion')
            for group in focus['groups']:
                original=group['name']
                while group['name'] in names:group['name']+=' copy'
                names.add(group['name']);focus_names[original]=group['name'];group['surfaces']=[next(i for i,s in enumerate(q.surfaces) if s.uid==uid) for uid in group['surfaces']]
            for sample in focus.get('samples',[]):sample['offsets']={focus_names[name]:value for name,value in sample['offsets'].items() if name in focus_names}
            def focus_offset(source,name,zoom,distance):
                samples=source.get('samples',[])
                if not samples:return 0.
                zooms=sorted({s.get('zoom',0.) for s in samples});values=[]
                for z in zooms:
                    plane=sorted((s for s in samples if s.get('zoom',0.)==z),key=lambda s:1/s['distance_mm'])
                    values.append(float(np.interp(1/distance,[1/s['distance_mm'] for s in plane],[s['offsets'].get(name,0.) for s in plane])))
                return float(np.interp(zoom,zooms,values))
            all_samples=old_focus.get('samples',[])+focus.get('samples',[])
            q.focusing['groups'].extend(focus['groups']);q.focusing['enabled']=old_focus.get('enabled',False) or focus.get('enabled',False)
            q.focusing['samples']=[{'zoom':z,'distance_mm':d,'offsets':{g['name']:focus_offset(source,g['name'],z,d) for source in (old_focus,focus) for g in source.get('groups',[])}} for z in sorted({s.get('zoom',0.) for s in all_samples}) for d in sorted({s['distance_mm'] for s in all_samples})]
        for v in q.optimization.get('variables',[]):
            if 'surface' in v and v['surface']>=slot:v['surface']+=len(new)
        q.validate();return q,list(range(slot,slot+len(new)))


def lenssim_folders():
    base=Path(os.environ.get('APPDATA',''))/'Blender Foundation'/'Blender';found=[]
    if base.exists():
        for version in base.iterdir():
            addon=version/'extensions'/'user_default'/'lens_sim'
            for name in ('lens_sim_data','LensSim_Data'):
                folder=addon/name/'lenses'
                if folder.exists():found.append(folder)
    return found
