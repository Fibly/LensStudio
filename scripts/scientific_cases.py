"""Freeze and replay historical targets without changing their prescription data."""
import argparse,hashlib,json,sys,time,threading
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))

def freeze(destination):
    if destination.exists():raise FileExistsError('Frozen corpus already exists; choose a new output path')
    from studio.library import lenssim_folders
    from studio.importing import import_project
    from studio.optics import packed,stop_index
    folders=lenssim_folders();folder=next((p for p in folders if '5.2' in str(p)),folders[0])
    previous=json.loads((ROOT/'validation/release-0.6.2/import-audit.json').read_text(encoding='utf-8'))
    cases=[]
    for row in previous['results']:
        if not row.get('failure_examples'):continue
        path=folder/row['name'];data=path.read_bytes();project=import_project(path).project
        for j,witness in enumerate(row['failure_examples']):
            cases.append({'id':f'{row["name"]}:{j}','source_name':row['name'],'source_sha256':hashlib.sha256(data).hexdigest(),
                          'source_path':str(path),'project':project.to_dict(),'surfaces':packed(project,witness['wavelength_um']).tolist(),
                          'stop':stop_index(project),'witness':witness,'conversion':'Frozen current conversion of original source; historical origins and targets retained unchanged'})
    assert len(cases)==243,len(cases)
    warnings=json.loads((ROOT/'validation/release-0.6.3/lenssim-import-audit.json').read_text(encoding='utf-8'))
    warning_rows=[]
    for row in warnings['results']:
        if not row.get('reference_numerical'):continue
        path=folder/row['name'];project=import_project(path).project
        warning_rows.append({'name':row['name'],'source_path':str(path),'source_sha256':row['sha256'],'project':project.to_dict(),
                             'failure_examples':row.get('failure_examples',[]),
                             'outcomes':row['reference_outcomes']})
    assert len(warning_rows)==5,len(warning_rows)
    destination.parent.mkdir(parents=True,exist_ok=True)
    destination.write_text(json.dumps({'units':{'length':'mm','wavelength':'um'},'cases':cases,'warning_rows':warning_rows},indent=2),encoding='utf-8')
    return {'cases':len(cases),'corpus_sha256':hashlib.sha256(destination.read_bytes()).hexdigest(),'path':str(destination)}

def replay(corpus,output,robust=False,certification_seconds=120.,certification_budget=30000000):
    from studio.optics import _core
    from studio.release import source_manifest
    def source_hash():return source_manifest()['source_sha256']
    source_before=source_hash()
    source=json.loads(corpus.read_text(encoding='utf-8'));rows=[]
    for case in source['cases']:
        assert hashlib.sha256(Path(case['source_path']).read_bytes()).hexdigest()==case['source_sha256']
        s=np.array(case['surfaces']);w=case['witness'];o=np.array([w['sensor_origin_mm']]);xy=np.array([w['stop_target_mm']]);start=time.perf_counter()
        aim=_core.aim_reverse(s,o,xy,case['stop']);status=int(aim[0,3]);row={'id':case['id'],'aim_status':status,'elapsed_ms':(time.perf_counter()-start)*1000,'coverage_complete':False}
        if status==0:
            prefix=_core.trace_detailed(s[case['stop']:].copy(),o,aim[:,:3].copy(),float('nan'),True,True)[0]
            row['physical_status']=int(prefix[9]);row['direction']=aim[0,:3].tolist()
            if prefix[8]:
                a=s[case['stop']];local=(prefix[:3]-a[22:25])@a[13:22].reshape(3,3);error=float(np.linalg.norm(local[:2]-xy[0]));row['physical_stop_residual_mm']=error
                row['classification']='verified_stop_hit' if error<1e-8 else 'physical_target_mismatch'
                if error>=1e-8:raise AssertionError(row)
            else:row['classification']='observed_physical_loss' if prefix[9] in (1,2,7,11) else 'unresolved_physical_path'
        else:
            row['classification']='ambiguous' if status==12 else 'unresolved'
            if robust and status==10:
                from studio.path_solver import recover_reverse,certify_absence,CERTIFIED_ABSENT
                proof=certify_absence(s,o[0],xy[0],case['stop'],budget=certification_budget,time_budget=certification_seconds)
                row['proof']=proof
                if proof['classification']=='certified_absent':
                    row.update(classification='certified_absent',initial_aim_status=status,aim_status=CERTIFIED_ABSENT,coverage_complete=True)
                else:
                    direction,recovery=recover_reverse(s,o[0],xy[0],case['stop'])
                    row['recovery']=recovery
                    if direction is not None:
                        row.update(direction=direction.tolist(),classification='verified_stop_hit',physical_stop_residual_mm=recovery['physical_stop_residual_mm'],aim_status=0)
        if row['classification']=='verified_stop_hit':
            from studio.scientific_reference import verify_path
            direction=np.array([row['direction']]);prefix=s[case['stop']:].copy()
            detail,events,counts=_core.trace_events(prefix,o,direction,float('nan'),[],True,np.empty((0,4)),True)
            row['independent_verification']=verify_path(prefix,o[0],direction[0],events[0,:counts[0],1],True)
        rows.append(row)
        if len(rows)%20==0:print(f'{len(rows)}/{len(source["cases"])} cases',flush=True)
    counts={name:sum(r['classification']==name for r in rows) for name in sorted({r['classification'] for r in rows})}
    assert source_before==source_hash()
    qualified=all(r['classification']=='certified_absent' or r['classification']=='verified_stop_hit' and r['independent_verification']['intersection_order_certified'] for r in rows)
    report={'passed':qualified,'completed':True,'source_sha256_before':source_before,'source_sha256_after':source_hash(),'source_preservation':True,'corpus_sha256':hashlib.sha256(corpus.read_bytes()).hexdigest(),'counts':counts,'rows':rows,'qualified_scope':'Complete physical-cap exclusions or independently verified first-intersection paths. Exhausted search remains unresolved; no tolerance or source conversion changes.'}
    output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(report,indent=2),encoding='utf-8');return counts


def audit(corpus,output,operation_seconds=120.,grid=9,wave_grid=13,pixels=33):
    """Forward science and independent replay of the original backward warnings."""
    if not np.isfinite(operation_seconds) or operation_seconds<=0:raise ValueError('Audit time budget must be positive')
    from studio.model import Project
    from studio.optics import analyze,wave_analysis,packed,_core
    from studio.imaging import relative_illumination
    from studio.analysis_runs import serial,save_run
    from qualify_release063 import source_hash
    source_before=source_hash()
    source=json.loads(corpus.read_text());prescriptions={r['source_name']:r for r in source['cases']}
    for warning in source['warning_rows']:prescriptions[warning['name']]=warning
    rows=[];raw_root=output.parent/'analysis-runs'
    output.parent.mkdir(parents=True,exist_ok=True)
    for name,case in prescriptions.items():
        p=Project.from_dict(case['project']);p.analysis['backend']='cpu';row={'source_name':name,'source_sha256':case['source_sha256'],'operations':[]}
        original=Path(case['source_path']).read_bytes();assert hashlib.sha256(original).hexdigest()==case['source_sha256']
        distance=np.inf if p.analysis.get('conjugate')=='infinity' else p.preview['distance'];wavelength=p.analysis.get('reference_wavelength',.5875618)
        for kind,settings,operation in [('spots',{'grid':grid,'distance_mm':distance},lambda cancel:analyze(p,n=grid,distance=distance,cancel=cancel)),('reverse_illumination',{'grid':grid,'distance_mm':distance},lambda cancel:relative_illumination(p,n=grid,cancel=cancel)),('monochromatic_wave',{'grid':wave_grid,'pixels':pixels,'field':0.,'wavelength_um':wavelength,'distance_mm':distance},lambda cancel:wave_analysis(p,n=wave_grid,pixels=pixels,wavelength=wavelength,distance=distance,cancel=cancel))]:
            start=time.perf_counter();cancel=threading.Event();timer=threading.Timer(operation_seconds,cancel.set);timer.daemon=True;timer.start()
            try:
                result=operation(cancel)
                if cancel.is_set():raise InterruptedError('Audit operation time budget exhausted; scientific result remains unqualified')
                path=save_run(p,kind,settings,result,raw_root)
                item={'kind':kind,'calculation_completed':True,'raw_run':str(path),'backend':result.get('backend'),'sampling_sufficient':result.get('sampling_sufficient')}
            except (ValueError,RuntimeError,InterruptedError) as exc:item={'kind':kind,'calculation_completed':False,'qualified':False,'reason':str(exc),'budget_exhausted':cancel.is_set()}
            finally:timer.cancel()
            row['operations'].append({**item,'elapsed_ms':(time.perf_counter()-start)*1000})
        assert Path(case['source_path']).read_bytes()==original
        rows.append(row);print(f'Forward audit {len(rows)}/{len(prescriptions)}: {name}',flush=True)
        output.with_suffix('.partial.json').write_text(json.dumps(serial({'completed':False,'source_sha256':source_before,'rows':rows}),indent=2),encoding='utf8')
    warnings=[]
    for case in source['warning_rows']:
        p=Project.from_dict(case['project']);events=[]
        for witness in case['failure_examples']:
            s=packed(p,witness['wavelength_um']);o=np.array([witness['sensor_origin_mm']]);d=np.array([witness['sensor_direction']])
            detail,path,count=_core.trace_events(s,o,d,float('nan'),[],True,np.empty((0,4)),True)
            actual={'witness':witness,'outcome':int(detail[0,9]),'surface':int(detail[0,10]),'traced_event_count':int(count[0])}
            if count[0]>0:
                from studio.scientific_reference import verify_path
                prefix=s[-int(count[0]):].copy()
                try:actual['independent_completed_prefix']=verify_path(prefix,o[0],d[0],path[0,:count[0],1],True)
                except ValueError as exc:actual['independent_prefix_reason']=str(exc)
            events.append(actual)
        warnings.append({'source_name':case['name'],'original_outcomes':case['outcomes'],'witnesses':events,'qualified':False,'scope':'Backward sequential trace warning remains visible. Completed-prefix verification cannot certify the failed next intersection.'})
    assert source_before==source_hash()
    report={'passed':True,'completed':True,'operation_time_budget_seconds':operation_seconds,'source_sha256_before':source_before,'source_sha256_after':source_hash(),'source_preservation':True,'corpus_sha256':hashlib.sha256(corpus.read_bytes()).hexdigest(),'prescriptions':len(rows),'rows':rows,'warning_prescriptions':warnings,'scope':'Per-operation forward audit. Completed calculations require sampling/convergence qualification; timeouts and unresolved reverse calculations remain unqualified and do not block unrelated operations.'}
    output.parent.mkdir(parents=True,exist_ok=True);output.write_text(json.dumps(serial(report),indent=2),encoding='utf8');return {'prescriptions':len(rows),'warning_prescriptions':len(warnings)}

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['freeze','replay','audit']);parser.add_argument('--corpus',type=Path,default=ROOT/'.build-tmp/scientific-cases/corpus-v2.json');parser.add_argument('--output',type=Path,default=ROOT/'validation/scientific-acceleration/cases.json');parser.add_argument('--robust',action='store_true');parser.add_argument('--certification-seconds',type=float,default=120.);parser.add_argument('--certification-budget',type=int,default=30000000);parser.add_argument('--operation-seconds',type=float,default=120.);parser.add_argument('--grid',type=int,default=9);parser.add_argument('--wave-grid',type=int,default=13);parser.add_argument('--pixels',type=int,default=33);args=parser.parse_args()
    print(freeze(args.corpus) if args.mode=='freeze' else audit(args.corpus,args.output,args.operation_seconds,args.grid,args.wave_grid,args.pixels) if args.mode=='audit' else replay(args.corpus,args.output,args.robust,args.certification_seconds,args.certification_budget))
