"""0.6.3 measurements and independent reference checks, in isolated user state."""
import argparse
import hashlib
import importlib
import json
import os
from pathlib import Path
import sys
import threading
import time
import zipfile

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def source_hash():
    # Retain this import for historical harness compatibility; current release
    # qualification uses the complete shared manifest rather than a hand list.
    from studio.release import source_manifest
    return source_manifest(ROOT)['source_sha256']


def timing(fn,n=15):
    import numpy as np
    values=[]
    for _ in range(n):
        start=time.perf_counter();fn();values.append((time.perf_counter()-start)*1000)
    return {'samples':n,'median_ms':float(np.median(values)),'p95_ms':float(np.percentile(values,95)),'max_ms':max(values)}


def numerical():
    import numpy as np
    from studio.importing import import_project
    from studio.library import lenssim_folders
    from studio.geometry import frames
    from studio.optics import _core,packed,stop_index,system_trace
    from studio.render import GPU,cpu_preview
    folder=next(p for p in lenssim_folders() if '5.2' in str(p))
    old=json.loads((ROOT/'validation/hardening-lenssim-import-audit.json').read_text(encoding='utf-8'))
    names=('18-200mm f3.5 Samsung ED OIS.txt','28mm f2.8 Leica Elmarit.txt','50-135mm f3.5 Konica Minolta MD Zoom.txt','85mm f2.8 Zhong Yi 1-5X Super Macro.txt')
    recovered=[];comparisons=[];gpu=GPU()
    try:
        for row in old['results']:
            if row['name'] not in names:continue
            path=folder/row['name'];original=hashlib.sha256(path.read_bytes()).hexdigest();p=import_project(path).project;stop=stop_index(p)
            for witness in row['failure_examples']:
                wave=witness['wavelength_um'];s=packed(p,wave);o=np.array([witness['sensor_origin_mm']]);xy=np.array([witness['stop_target_mm']])
                aimed=_core.aim_reverse(s,o,xy,stop);assert aimed[0,3]==0,(row['name'],aimed)
                residual=_core.trace_detailed(s[stop:].copy(),o,aimed[:,:3].copy(),float('nan'),True,False)
                R,v=frames(p)[stop];local=(residual[0,:3]-v)@R;error=float(np.linalg.norm(local[:2]-xy[0]))
                assert residual[0,9]==0 and error<1e-8
                physical_stop=_core.trace_detailed(s[stop:].copy(),o,aimed[:,:3].copy(),float('nan'),True,True)
                physical_error=None
                if physical_stop[0,8]:
                    physical_local=(physical_stop[0,:3]-v)@R;physical_error=float(np.linalg.norm(physical_local[:2]-xy[0]))
                    assert physical_error<1e-8,('Physical stop target mismatch',row['name'],physical_error)
                physical=system_trace(p,s,o,aimed[:,:3],float('nan'),reverse=True,wavelength=wave)[0]
                recovered.append({'preset':row['name'],'pixel':witness['pixel'],'residual_mm':error,'physical_stop_status':int(physical_stop[0,9]),'physical_stop_residual_mm':physical_error,'physical_status':int(physical[0,9])})
            for sample,wave in enumerate(p.wavelengths):
                image,cpu=cpu_preview(p,80,53,sample,True);device,cuda=gpu.render(p,80,53,sample,True)
                keys=('valid','clipped','no_intersection','tir','numerical','barrel_clipped')
                assert {k:cpu[k] for k in keys}=={k:cuda[k] for k in keys},(row['name'],cpu,cuda)
                np.testing.assert_allclose(image,device,atol=2e-5,rtol=2e-4)
                comparisons.append({'preset':row['name'],'wavelength_um':wave,'outcomes':{k:cpu[k] for k in keys},'max_image_difference':float(np.max(abs(image-device)))})
            assert hashlib.sha256(path.read_bytes()).hexdigest()==original
        # Recheck saved unknowns at their original physical stop targets. Changes
        # in preview sampling alone cannot be counted as an aiming repair.
        audit=json.loads((ROOT/'validation/release-0.6.2/import-audit.json').read_text(encoding='utf-8'));unknown=[]
        for row in audit['results']:
            if not row.get('failure_examples'):continue
            p=import_project(folder/row['name']).project
            for witness in row['failure_examples']:
                s=packed(p,witness['wavelength_um']);o=np.array([witness['sensor_origin_mm']]);xy=np.array([witness['stop_target_mm']]);a=_core.aim_reverse(s,o,xy,stop_index(p))
                entry={'preset':row['name'],'pixel':witness['pixel'],'aim_status':int(a[0,3])}
                if a[0,3]==0:entry['physical_status']=int(system_trace(p,s,o,a[:,:3],float('nan'),reverse=True,wavelength=witness['wavelength_um'])[0][0,9])
                unknown.append(entry)
    finally:gpu.close()
    assert len(recovered)==20
    return {'passed':True,'recovered_targets':recovered,'backend_comparisons':comparisons,'prior_unknown_targets':unknown,'method':'Same saved stop targets, independent stop-local residual <1e-8 mm, physical trace separately; direct renderer CPU/CUDA comparisons use identical mixture samples.'}


def accuracy():
    import numpy as np
    from studio.model import example
    from studio.optics import packed,system_trace
    from studio.pupil_sampling import sparse_calibration,domain,batch_slices
    rows=[]
    for name in ('Studio singlet','Double Gauss study','Zoom study','Counterrotating anamorphic study'):
        for condition in ([0.,.5,1.] if name=='Zoom study' else [.35] if name=='Counterrotating anamorphic study' else [0.]):
            p=example(name);p.sensor_distance+=2
            if name=='Zoom study':p.zoom=condition
            if name=='Counterrotating anamorphic study':
                for v in p.motion['controls'].values():v['value']=condition
            for wave in p.wavelengths:
                s=packed(p,wave);d,r,valid,powers,metadata=sparse_calibration(p,s,wave)
                for field in (58,59,71):
                    iy,ix=divmod(field,13);origin=np.array([(0.5-ix/12)*p.sensor_width,(iy/8-.5)*p.sensor_height,p.image_plane()])
                    n=128;u,v=np.meshgrid((np.arange(n)+.5)/n,(np.arange(n*2)+.5)/(n*2));o=np.tile(origin,(u.size,1));dirs,pdf=domain(s).sample(o,u.ravel(),v.ravel())
                    dense=np.concatenate([system_trace(p,s,o[tile],dirs[tile],float('nan'),reverse=True,wavelength=wave)[0] for tile in batch_slices(len(o))])
                    assert np.all(np.isin(dense[:,9],[0,1,2,7,11])),(name,condition,field,'reference uncertainty')
                    w=(dense[:,8]>0)*dense[:,7]*np.maximum(0,-dirs[:,2])/pdf*(s[-1,11]/s[0,10])**2
                    def moments(ray,weights):
                        t=(-p.preview['distance']-ray[:,2])/ray[:,5];xy=ray[:,:2]+t[:,None]*ray[:,3:5]
                        xy=np.where(np.isfinite(xy),xy,0);mean=np.average(xy,weights=weights,axis=0);delta=xy-mean
                        return mean,(delta.T*weights)@delta/weights.sum()
                    mean,cov=moments(dense,w);estimate,estimated_cov=moments(r[field*13:field*13+13],powers[field])
                    row={'fixture':name,'condition':condition,'field_xy_mm':origin[:2].tolist(),'wavelength_um':wave,'dense_rays':len(o),'calibration_rays':metadata['traced_rays'],
                         'throughput_relative_error':float(abs(powers[field].sum()/w.mean()-1)),
                         'mapping_error_mm':float(np.linalg.norm(mean-estimate)),
                         'reference_blur_rms_mm':np.sqrt(np.diag(cov)).tolist(),'estimated_blur_rms_mm':np.sqrt(np.diag(estimated_cov)).tolist()}
                    row['blur_relative_error']=float(np.max(abs(np.sqrt(np.diag(estimated_cov)/np.diag(cov))-1)))
                    # These are engineering regression envelopes for an estimate,
                    # not scientific accuracy claims or manufacturing tolerances.
                    assert row['throughput_relative_error']<.2 and row['blur_relative_error']<.3,(name,row)
                    assert row['mapping_error_mm']<max(2.,.2*np.sqrt(np.trace(cov))),(name,row)
                    rows.append(row)
    return {'passed':True,'method':'Independent uniform solid-angle midpoint integration; actual FP64 physical traces; final sparse pupil mapping/throughput/defocus moments at field nodes. Empirical Fast estimate regression envelopes: 20% throughput, 30% RMS blur, max(2mm,20% blur) mapping. No scientific qualification implied.','rows':rows}


def performance(output):
    import numpy as np
    from studio.model import example
    from studio.render import GPU,cpu_preview
    from studio.fast_preview import FastPreview
    from studio.optics import _core
    # Load the preserved release in a distinct package namespace, including its
    # ABI-5 binaries. Paired timings include shading/packing in both renderers.
    legacy=output.parent/'legacy';legacy.mkdir(exist_ok=True);(legacy/'__init__.py').touch()
    with zipfile.ZipFile(ROOT/'validation/release-0.6.3/checkpoint/source.zip') as z:
        for name in z.namelist():
            if name.startswith('studio/') and '__pycache__' not in name:
                target=legacy/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(z.read(name))
    sys.path.insert(0,str(output.parent));old=importlib.import_module('legacy.studio.render')
    result={'reference':{},'diffraction':{},'fast':{},'workspaces':{},'cancellation':{}};gpu=GPU();old_gpu=old.GPU()
    try:
        from studio.optics import pupil
        xy=pupil(41,1.);positions=np.column_stack([xy,np.zeros(len(xy))]);center=np.array([0.,0.,100.])
        directions=center-positions;length=np.linalg.norm(directions,axis=1);directions/=length[:,None]
        rays=np.column_stack([positions,directions,np.zeros(len(xy)),np.ones(len(xy)),length])
        coordinates=np.linspace(-.3,.3,129);xx,yy=np.meshgrid(coordinates,coordinates)
        targets=np.column_stack([xx.ravel(),yy.ravel(),np.full(xx.size,100.)]);k=2*np.pi/.00055
        baseline=old_gpu.huygens(rays,targets,k);current=gpu.huygens(rays,targets,k)
        np.testing.assert_allclose(current,baseline,rtol=1e-10,atol=1e-9)
        old_times=[];new_times=[]
        for _ in range(5):
            start=time.perf_counter();old_gpu.huygens(rays,targets,k);old_times.append((time.perf_counter()-start)*1000)
            start=time.perf_counter();gpu.huygens(rays,targets,k);new_times.append((time.perf_counter()-start)*1000)
        result['diffraction']={'baseline_0.6.2_median_ms':float(np.median(old_times)),'new_median_ms':float(np.median(new_times)),
                              'speedup':float(np.median(old_times)/np.median(new_times)),'paired_samples':5,
                              'pupil_points':len(rays),'image_points':len(targets),'quadrature_unchanged':True,'summation_order_changed':True,
                              'max_absolute_difference':float(np.max(abs(current-baseline)))}
        for name in ('Studio singlet','Double Gauss study','Zoom study'):
            p=example(name);fast=FastPreview();start=time.perf_counter();fast.render(p);cold=(time.perf_counter()-start)*1000
            def redraw():fast.images.clear();fast.render(p)
            cached=timing(redraw,25);assert cached['p95_ms']<=33,(name,cached)
            result['fast'][name]={'cold_ms':cold,'cached':cached}
            for backend,new_fn,old_fn in [('cpu',lambda:cpu_preview(p,320,213),lambda:old.cpu_preview(p,320,213)),('cuda',lambda:gpu.render(p,320,213),lambda:old_gpu.render(p,320,213))]:
                new_fn();old_fn();before=[];after=[]
                for _ in range(11):
                    start=time.perf_counter();old_fn();before.append((time.perf_counter()-start)*1000)
                    start=time.perf_counter();new_fn();after.append((time.perf_counter()-start)*1000)
                result['reference'][name+' / '+backend]={'baseline_0.6.2_median_ms':float(np.median(before)),'new_median_ms':float(np.median(after)),'speedup':float(np.median(before)/np.median(after)),'sampling_changed':True,'paired_samples':11}
        from PySide6.QtCore import QSettings,QEvent
        from PySide6.QtWidgets import QApplication
        from studio.app import Window
        QSettings.setDefaultFormat(QSettings.IniFormat);QSettings.setPath(QSettings.IniFormat,QSettings.UserScope,str(output.parent/'performance-settings'))
        app=QApplication.instance() or QApplication([])
        def pump():app.processEvents();app.sendPostedEvents(None,QEvent.DeferredDelete)
        for backend in ('cpu','cuda'):
            os.environ['LENSSTUDIO_BACKEND']=backend;w=Window();w.analyze=lambda:None;w.auto_timer.stop();w.render_timer.stop();w.show();pump()
            assert (w.gpu is not None)==(backend=='cuda');w.p=example('Double Gauss study');w.p.preview['render_samples']=100000;w.fast_mode=False;w.refresh();w.restart_render()
            for name in w.workspaces.NAMES:w.switch_workspace(name);pump()
            counter=[0]
            def switch():
                w.switch_workspace(w.workspaces.NAMES[counter[0]%len(w.workspaces.NAMES)]);counter[0]+=1;pump()
            row=timing(switch,200);assert row['p95_ms']<50,(backend,row);result['workspaces'][backend]=row
            from PySide6.QtCore import Qt
            from PySide6.QtTest import QTest
            w.switch_workspace('Design');w.lens_view.setFocus();pump();before=w.p.to_dict();undo=len(w.undo_stack)
            def input_event():
                QTest.keyClick(w.lens_view,Qt.Key_G);QTest.keyClick(w.lens_view,Qt.Key_Escape);pump()
            response=timing(input_event,100);assert response['p95_ms']<50,(backend,response)
            assert w.p.to_dict()==before and len(w.undo_stack)==undo
            result.setdefault('input',{})[backend]=response
            w.jobs.cancel();end=time.monotonic()+30
            while w.jobs.pending:pump();time.sleep(.001);assert time.monotonic()<end
            p=example();p.surfaces[-1].kind='asphere';p.surfaces[-1].radius=-5.;p.surfaces[-1].coefficients[0]=1e-5
            _,failure_report=cpu_preview(p,80,53,diagnostics=True);assert failure_report['numerical']>0
            owner=w.gpu.lib if w.gpu else _core;key='render_direct_tile_context_gpu' if w.gpu else 'trace_events';original=getattr(owner,key)
            def cancel_once():
                entered=threading.Event();cancel=threading.Event();errors=[];terminal=[]
                def hook(*args):entered.set();return original(*args)
                setattr(owner,key,hook)
                def worker():
                    try:w.gpu.render(p,640,400,cancel=cancel) if w.gpu else cpu_preview(p,640,400,cancel=cancel);terminal.append('completed')
                    except InterruptedError:terminal.append('cancelled')
                    except Exception as exc:errors.append(str(exc))
                thread=threading.Thread(target=worker);thread.start()
                try:
                    assert entered.wait(10);time.sleep(.001);start=time.perf_counter();cancel.set();thread.join(10)
                    assert not thread.is_alive() and not errors and terminal==['cancelled'],(errors,terminal)
                    return (time.perf_counter()-start)*1000
                finally:cancel.set();thread.join(10);setattr(owner,key,original)
            values=[cancel_once() for _ in range(20)];row={'samples':20,'median_ms':float(np.median(values)),'p95_ms':float(np.percentile(values,95)),'max_ms':max(values)}
            assert row['p95_ms']<=50,(backend,row);row['failure_fixture_outcomes']=failure_report;result['cancellation'][backend]=row
            w.dirty=False;w.close();end=time.monotonic()+30
            while w.isVisible():pump();time.sleep(.001);assert time.monotonic()<end
            w.deleteLater();pump()
    finally:gpu.close();old_gpu.close()
    return {'passed':True,**result,'method':'Paired complete reference frames at 320x213, cached sparse proposals, compared with preserved 0.6.2 source/binaries on this machine. Different sampling and intensity model; not an equal-noise speed claim. Cold calibration separate. 200 active-render workspace switches and actual-native-entry cancellation measurements per backend.'}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('kind',choices=('numerical','accuracy','performance'));parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    output=args.output.resolve();output.parent.mkdir(parents=True,exist_ok=True)
    os.environ.update(QT_QPA_PLATFORM='offscreen',LOCALAPPDATA=str(output.parent/'qualification-user'))
    sys.argv.append('--smoke')
    report={'kind':args.kind,'source_sha256_before':source_hash()}
    try:
        report.update(performance(output) if args.kind=='performance' else numerical() if args.kind=='numerical' else accuracy())
        report['source_sha256_after']=source_hash();assert report['source_sha256_before']==report['source_sha256_after']
    except BaseException:
        import traceback
        report.update(passed=False,error=traceback.format_exc());raise
    finally:
        output.write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps({k:v for k,v in report.items() if k not in ('rows','recovered_targets','prior_unknown_targets','backend_comparisons')},indent=2),flush=True)
