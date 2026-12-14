"""Derived nominal axial travel diagnostics; original motion laws remain intact."""
import copy
from functools import lru_cache
import hashlib
import json


def _document(p):
    from .fingerprints import computational_document
    data=computational_document(p)
    return json.dumps(data,sort_keys=True,separators=(',',':'),allow_nan=False)


def motion_signature(p):
    return hashlib.sha256(_document(p).encode()).hexdigest()


def _set_control(p,name,value):
    if name=='zoom':p.zoom=value
    elif name=='focus':p.motion['focus_factor']=value
    else:p.motion['controls'][name]['value']=value


def _zoom_knots(p):
    values={0.,1.,p.zoom,*[c['position'] for c in p.configurations],
            *[s.get('zoom',0.) for s in p.focusing.get('samples',[])]}
    for law in p.motion.get('laws',[]):
        if law['control']=='zoom':values.update(s[0] for s in law.get('samples',[]))
    return sorted(values)


@lru_cache(maxsize=32)
def _report(document,current_only=False):
    from .model import Project
    p=Project.from_dict(json.loads(document));p.motion['enabled']=True
    result={'signature':hashlib.sha256(document.encode()).hexdigest(),
            'qualification':'Current ranges hold zoom and other controls at their saved values. Across-zoom restrictions are the union over piecewise-linear zoom configurations, with other controls fixed. Nominal sequential vertex order and sensor clearance only; not manufacturing or optical qualification.',
            'controls':{},'warnings':[]}
    names=sorted({law['control'] for law in p.motion.get('laws',[]) if law.get('enabled',True)})
    for name in names:
        laws=[law for law in p.motion['laws'] if law['control']==name and law.get('enabled',True)]
        info={'status':'exact_axial','invalid_intervals':[],'laws':[law.get('name',name) for law in laws]}
        result['controls'][name]=info
        transformed=any(any(s.decenter) or any(s.tilt) for s in p.surfaces) or any(any(a.get('decenter',[0]*3)) or any(a.get('tilt',[0]*3)) for a in p.assemblies)
        nonaxial=any(law.get('type','axial')!='axial' or any(law.get('axis',[0,0,1])[:2]) for law in p.motion['laws'] if law.get('enabled',True))
        if p.links or transformed or nonaxial:
            info.update(status='runtime_validation',note='Nonlinear pickups or rotary poses require runtime validation; no full-range validity is claimed.')
            continue
        knots={0.,1.}
        for law in laws:knots.update(s[0] for s in law.get('samples',[]))
        if name=='zoom':knots.update(_zoom_knots(p))
        knots=sorted(knots);zooms=[None] if name=='zoom' else [p.zoom] if current_only else _zoom_knots(p)
        def margins(value):
            q=p.clone();_set_control(q,name,value);rows=[]
            for zoom in zooms:
                z=q.positions(zoom);condition=q.zoom if zoom is None else zoom
                for i,(a,b) in enumerate(zip(z,z[1:])):
                    rows.append((float(b-a),False,i,condition))
                rows.append((float(q.image_plane()-z[-1]),True,len(z)-1,condition))
            return rows
        edges={v:margins(v) for v in knots}
        def invalid_at(value):
            return next((r for r in margins(value) if r[0]<0 or r[1] and r[0]<=0),None)
        for left,right in zip(knots,knots[1:]):
            points={left,right}
            for a,b in zip(edges[left],edges[right]):
                if a[0]*b[0]<0:points.add(left+(right-left)*(-a[0])/(b[0]-a[0]))
            points=sorted(points)
            for a,b in zip(points,points[1:]):
                failure=invalid_at((a+b)/2)
                if failure is None:continue
                gap,strict,index,zoom=failure
                reason=(f'Rear surface crosses sensor ({gap:.6g} mm clearance)' if strict else
                        f'Negative gap after surface {index+1} ({gap:.6g} mm)')
                row={'start':float(a),'end':float(b),'start_inclusive':invalid_at(a) is not None,
                     'end_inclusive':invalid_at(b) is not None,'reason':reason,'zoom':float(zoom),
                     'surface_uids':[p.surfaces[index].uid]+([] if strict else [p.surfaces[index+1].uid])}
                intervals=info['invalid_intervals']
                if intervals and abs(intervals[-1]['end']-a)<1e-12 and (intervals[-1]['end_inclusive'] or row['start_inclusive']):
                    intervals[-1]['end']=row['end'];intervals[-1]['end_inclusive']=row['end_inclusive']
                else:intervals.append(row)
        # Sensor contact is invalid even when it occurs only at a LUT endpoint.
        for value in knots:
            failure=invalid_at(value)
            if failure is None:continue
            if any(r['start']<=value<=r['end'] for r in info['invalid_intervals']):continue
            gap,strict,index,zoom=failure
            info['invalid_intervals'].append({'start':float(value),'end':float(value),
                'start_inclusive':True,'end_inclusive':True,'reason':'Rear surface touches sensor' if strict else 'Negative surface gap',
                'zoom':float(zoom),'surface_uids':[p.surfaces[index].uid]+([] if strict else [p.surfaces[index+1].uid])})
        info['invalid_intervals'].sort(key=lambda r:r['start'])
        if info['invalid_intervals']:
            ranges=', '.join(f'{r["start"]:.5g} to {r["end"]:.5g}' for r in info['invalid_intervals'])
            result['warnings'].append(f'Motion range {name}: invalid source travel {ranges}; {info["invalid_intervals"][0]["reason"]}. Original factors and LUT retained; invalid poses are rejected.')
    if not current_only:
        conditional=_report(document,True)
        result['warnings']=[]
        for name,info in result['controls'].items():
            current=conditional['controls'][name]['invalid_intervals']
            info['current_invalid_intervals']=current
            info['across_zoom_invalid_intervals']=copy.deepcopy(info['invalid_intervals'])
            info['condition']={'zoom':p.zoom,'focus_factor':p.motion.get('focus_factor',0.),'controls':{k:v['value'] for k,v in p.motion.get('controls',{}).items() if k!=name}}
            rows=current or info['invalid_intervals']
            if rows:
                ranges=', '.join(f'{r["start"]:.5g} to {r["end"]:.5g}' for r in rows)
                where='in the current condition' if current else 'across zoom configurations'
                result['warnings'].append(f'Motion range {name}: invalid source travel {ranges} {where}; {rows[0]["reason"]}. Original factors and LUT retained; each candidate pose is validated.')
    return result


def motion_range_report(p):
    return copy.deepcopy(_report(_document(p)))


def refresh_motion_findings(p):
    report=motion_range_report(p)
    if not p.motion.get('laws'):
        p.provenance.pop('motion_validation',None)
        if 'warnings' in p.provenance:
            p.provenance['warnings'][:]=[w for w in p.provenance['warnings'] if not w.startswith('Motion range ')]
        return report
    p.provenance['motion_validation']=report
    warnings=p.provenance.setdefault('warnings',[])
    warnings[:]=[w for w in warnings if not w.startswith('Motion range ')]
    warnings.extend(report['warnings'])
    return report
