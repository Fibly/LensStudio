"""Reproducible reference-analysis records and headless condition sweeps."""
import csv,hashlib,json,platform,uuid
from datetime import datetime,timezone
from pathlib import Path
import numpy as np
from .storage import atomic_json,atomic_destination
from .validation import validate_run,validate_batch,result_qualification


def serial(value):
    kind=type(value)
    # Plain JSON values dominate large reports; dispatch on the exact type first.
    if kind is str or kind is int or kind is bool or value is None:return value
    if kind is float:return value if value-value==0 else 'infinity' if value>0 else '-infinity' if value<0 else 'unavailable'
    if kind is dict:return {str(k):serial(v) for k,v in value.items()}
    if kind is list or kind is tuple:return [serial(v) for v in value]
    if isinstance(value,np.ndarray):return serial(value.tolist())
    if isinstance(value,np.generic):return serial(value.item())
    if isinstance(value,float) and not np.isfinite(value):return 'infinity' if value>0 else '-infinity' if value<0 else 'unavailable'
    if isinstance(value,dict):return {str(k):serial(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)):return [serial(v) for v in value]
    return value


def save_run(p,kind,settings,result,root=None,cancel=None,*,completion='done'):
    from .runtime import user_directory
    root=Path(root or user_directory()/'analysis-runs');identity=uuid.uuid4().hex;folder=root/identity;folder.mkdir(parents=True)
    try:return _write_run(p,kind,settings,result,folder,identity,cancel,completion)
    except BaseException:
        # A cancelled or failed save leaves no partial run behind.
        import shutil
        shutil.rmtree(folder,ignore_errors=True);raise


def _write_run(p,kind,settings,result,folder,identity,cancel,completion):
    from .runtime import VERSION
    from .optical_layout import ABI_VERSION
    from .project_bundle import save_bundle
    save_bundle(p,folder/'prescription.lenspack',cancel=cancel)
    snapshot=p.to_dict();fingerprint=hashlib.sha256(json.dumps(snapshot,sort_keys=True,allow_nan=False).encode()).hexdigest()
    record={'schema':1,'id':identity,'created_utc':datetime.now(timezone.utc).isoformat(),'kind':kind,'prescription':snapshot,'prescription_sha256':fingerprint,'settings':settings,'units':{'length':'mm','wavelength':'um','angle':'deg'},'seed':settings.get('seed',p.tolerancing.get('seed')),'engine':{'version':VERSION,'abi':ABI_VERSION,'python':platform.python_version(),'platform':platform.platform(),'requested_backend':settings.get('backend',p.analysis.get('backend','auto')),'reported_backend':result.get('backend') if isinstance(result,dict) else None},'result':result}
    from .provenance import calculation_provenance
    record['schema']=2;record['provenance']=calculation_provenance(p,record['engine']['requested_backend'],result)
    record['provenance']['completion']=completion;record['engine'].update(record['provenance']);record['completion']=completion;record['qualified']=record['provenance']['qualification'];record['freshness']='immutable snapshot'
    path=folder/'run.json';atomic_json(path,serial(record),cancel=cancel,indent=2)
    stat=path.stat();summary={key:record[key] for key in ('id','created_utc','kind','units','settings','completion','qualified')}
    summary.update(index_schema=1,record_size=stat.st_size,record_mtime_ns=stat.st_mtime_ns,backend=record['provenance']['effective_backend'] or 'Not reported',state='Healthy',error='')
    atomic_json(folder/'summary.json',serial(summary),cancel=cancel,indent=2);return path


def read_run(path):
    return validate_run(json.loads(Path(path).read_text(encoding='utf8')))


def leaves(value,path=''):
    if isinstance(value,dict):
        for key,item in value.items():yield from leaves(item,path+'.'+str(key) if path else str(key))
    elif isinstance(value,(tuple,list,np.ndarray)):
        for index,item in enumerate(value):yield from leaves(item,path+'['+str(index)+']')
    else:yield path,value


def export_csv(record,path):
    if isinstance(record,(str,Path)):record=json.loads(Path(record).read_text(encoding='utf8'))
    with atomic_destination(path) as temporary:
        with temporary.open('w',newline='',encoding='utf8') as stream:
            writer=csv.writer(stream);writer.writerow(['data_path','value']);writer.writerows(leaves(record))


def compare(first,second):
    def read(value):return read_run(value) if isinstance(value,(str,Path)) else validate_run(value)
    a,b=read(first),read(second)
    if a['kind']!=b['kind'] or a['units']!=b['units']:raise ValueError('Compare matching analysis types and units')
    aa,bb=dict(leaves(a['result'])),dict(leaves(b['result']));rows=[]
    for key in aa.keys()&bb.keys():
        x,y=aa[key],bb[key]
        if type(x) in (int,float) and type(y) in (int,float):rows.append({'metric':key,'first':x,'second':y,'delta':y-x})
    return {'first_run':a['id'],'second_run':b['id'],'kind':a['kind'],'units':a['units'],'metrics':sorted(rows,key=lambda row:row['metric']),'settings_match':a['settings']==b['settings']}


def execute(p,kind,settings=None,cancel=None):
    if cancel is not None and cancel.is_set():raise InterruptedError('Analysis cancelled')
    from .analysis_cache import reference_results
    if kind in ('tolerances','sensitivity'):return _execute(p,kind,settings,cancel)
    key=reference_results.key(p,kind,settings or {})
    cached=reference_results.get(key,cancel)
    if cached is not None:return cached
    result=_execute(p,kind,settings,cancel);reference_results.put(key,result,cancel);return result


def _execute(p,kind,settings=None,cancel=None):
    settings=settings or {};q=p.clone();q.analysis['backend']=settings.get('backend',q.analysis.get('backend','auto'));q.validate()
    from . import optics,imaging,tolerancing,engineering
    if kind=='system':return engineering.system_report(q,int(settings.get('grid',17)),cancel=cancel)
    if kind=='constraints':return engineering.constraint_report(q,settings.get('zooms'),settings.get('distances'),cancel=cancel)
    if kind=='radiometry':
        from .radiometry import report
        return report(q,int(settings.get('grid',25)),settings.get('sensor_points'),cancel)
    if kind=='spots':return optics.analyze(q,int(settings.get('grid',25)),cancel)
    if kind=='wave':return imaging.polychromatic_wave(q,n=int(settings.get('grid',25)),pixels=int(settings.get('pixels',65)),cancel=cancel)
    if kind=='sensitivity':return tolerancing.sensitivity(q,cancel)
    if kind=='tolerances':return tolerancing.monte_carlo(q,cancel,resume=settings.get('resume'),checkpoint=settings.get('checkpoint'))
    raise ValueError('Unsupported reference analysis: '+kind)


def batch(specification,root,cancel=None):
    import itertools
    from .importing import import_project
    validate_batch(specification);rows=[]
    for job in specification['jobs']:
        if cancel is not None and cancel.is_set():raise InterruptedError('Batch analysis cancelled')
        try:p=import_project(job['project']).project
        except InterruptedError:raise
        except (ValueError,OSError) as exc:
            rows.append({'source':job['project'],'success':False,'completed':False,'qualified':None,'error':str(exc)});continue
        conditions=job.get('conditions',{})
        controls=conditions.get('controls',{});names=list(controls)
        factors=itertools.product(conditions.get('zooms',[p.zoom]),conditions.get('distances',[p.preview['distance']]),*controls.values())
        for values in factors:
            if cancel and cancel.is_set():raise InterruptedError('Batch analysis cancelled')
            q=p.clone();q.zoom=float(values[0]);distance=float(values[1]);setting=dict(job.get('settings',{}))
            q.analysis['conjugate']='finite' if np.isfinite(distance) else 'infinity'
            if np.isfinite(distance):q.preview['distance']=distance
            setting['condition']={'zoom':q.zoom,'distance_mm':distance,'controls':dict(zip(names,values[2:]))}
            try:
                for name,value in zip(names,values[2:]):
                    if name not in q.motion.get('controls',{}):raise ValueError('Unknown batch motion control: '+name)
                    q.motion['controls'][name]['value']=float(value)
                result=execute(q,job['kind'],setting,cancel);path=save_run(q,job['kind'],setting,result,root,cancel);qualification=result_qualification(serial(result));rows.append({'source':job['project'],'condition':values,'success':qualification is not False,'completed':True,'qualified':qualification,'run':str(path)})
            except InterruptedError:raise
            except (ValueError,OSError,RuntimeError) as exc:
                row={'source':job['project'],'condition':values,'success':False,'completed':False,'qualified':False,'error':str(exc)}
                if hasattr(exc,'diagnostics'):row['run']=str(save_run(q,job['kind'],setting,{'error':str(exc),'diagnostics':exc.diagnostics,'qualified':False},root,cancel,completion='failed'))
                rows.append(row)
    Path(root).mkdir(parents=True,exist_ok=True);atomic_json(Path(root)/'batch-results.json',serial(rows),cancel=cancel,indent=2);return rows
