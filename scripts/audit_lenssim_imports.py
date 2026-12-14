"""Read installed presets, validate conversion and render; never redistribute sources."""
import sys,json,time,hashlib,argparse
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from studio.library import lenssim_folders
from studio.importing import import_project
from studio.fast_preview import FastPreview
from studio.render import cpu_preview
from studio.optics import packed,RAY_STATUSES


def run(destination,all_wavelengths=False):
    from qualify_release063 import source_hash
    source_before=source_hash()
    folder=next((p for p in lenssim_folders() if '5.2' in str(p)),None)
    if folder is None:raise RuntimeError('No installed Lens Sim 5.2 preset folder')
    rows=[];fast=FastPreview()
    for path in sorted(folder.glob('*.txt')):
        original=path.read_bytes();start=time.perf_counter();row={'name':path.name,'sha256':hashlib.sha256(original).hexdigest()}
        try:
            result=import_project(path);p=result.project;p.analysis['backend']='cpu'
            invalid_conditions=[]
            for zoom in (0,.25,.5,.75,1):
                for focus in (0,.25,.5,.75,1):
                    q=p.clone();q.zoom=zoom;q.motion['focus_factor']=focus
                    for control in q.motion.get('controls',{}).values():control['value']=focus
                    try:q.validate()
                    except ValueError as exc:invalid_conditions.append({'zoom':zoom,'focus_factor':focus,'error':str(exc)})
            estimate,est=fast.render(p,80,53);reference,ref=cpu_preview(p,80,53,diagnostics=True)
            if not np.isfinite(estimate).all() or not np.isfinite(reference).all():raise ValueError('Nonfinite preview')
            row.update(imported=True,surfaces=len(p.surfaces),warnings=result.report['warnings'],motion_laws=len(p.motion['laws']),fast_numerical=est['numerical'],reference_numerical=ref['numerical'],reference_nonblank=bool(reference.max()>.01),fast_nonblank=bool(estimate.max()>.01),reference_barrel_clipped=ref['barrel_clipped'])
            row['invalid_motion_conditions']=invalid_conditions;row['reference_outcomes']=ref
            row['motion_validation']=result.report.get('motion_validation',{})
            if all_wavelengths:
                row['wavelength_outcomes']=[]
                for wavelength in p.wavelengths:
                    q=p.clone();q.wavelengths=[wavelength]
                    image,outcomes=cpu_preview(q,80,53,diagnostics=True)
                    assert np.isfinite(image).all()
                    row['wavelength_outcomes'].append({'wavelength_um':wavelength,**outcomes})
            if ref['numerical']:
                from studio.pupil_sampling import sensor_origins,sample_rays,batch_slices
                from studio.optics import system_trace
                surfaces=packed(p,p.wavelengths[0]);origins=sensor_origins(p,80,53)
                directions,_,_=sample_rays(p,surfaces,origins)
                detail=np.concatenate([system_trace(p,surfaces,origins[tile],directions[tile],float('nan'),reverse=True,wavelength=p.wavelengths[0])[0] for tile in batch_slices(len(origins))])
                failed=np.flatnonzero(~np.isin(detail[:,9],[0,1,2,7,11]))
                row['numerical_stage']='direct sequential surface trace; no stop aiming in reference preview'
                row['failure_examples']=[{'pixel':[int(i%80),int(i//80)],'sensor_origin_mm':origins[i].tolist(),'sensor_direction':directions[i].tolist(),'wavelength_um':p.wavelengths[0],'surface':int(detail[i,10]),'outcome':str(RAY_STATUSES[int(detail[i,9])])} for i in failed[:5]]
        except Exception as exc:row.update(imported=False,error=str(exc))
        row.update(source_unchanged=path.read_bytes()==original,elapsed_ms=(time.perf_counter()-start)*1000);rows.append(row)
    report={'installed_folder':str(folder),'entries':len(rows),'converted':sum(r['imported'] for r in rows),'source_preservation':all(r['source_unchanged'] for r in rows),'method':'Every installed preset converted, all zoom/focus quarter-step combinations validated, then 80-pixel Fast and CPU reference preview at saved conditions. Records with optical/numerical limitations are reported; image success does not certify imported optical correction. Raw third-party prescriptions are not bundled.','results':rows}
    report['all_wavelengths']=all_wavelengths
    report.update(source_sha256_before=source_before,source_sha256_after=source_hash())
    assert report['source_sha256_before']==report['source_sha256_after'],'Source changed during import audit'
    destination.parent.mkdir(parents=True,exist_ok=True);destination.write_text(json.dumps(report,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in report.items() if k!='results'},indent=2))
    print('Numerical preview cases:',[r['name'] for r in rows if r.get('reference_numerical')])
    assert report['source_preservation'] and report['converted']==report['entries']


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=Path('validation/lenssim-import-audit.json'));parser.add_argument('--all-wavelengths',action='store_true');args=parser.parse_args();run(args.output,args.all_wavelengths)
