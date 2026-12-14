"""Targeted 0.6.2 qualification; no third-party prescriptions are redistributed."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
parser=argparse.ArgumentParser();parser.add_argument('kind',choices=('numerical','performance'));parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args();output=args.output.resolve();output.parent.mkdir(parents=True,exist_ok=True)
os.environ.update(QT_QPA_PLATFORM='offscreen',LOCALAPPDATA=str(output.parent/'targeted-user'))
sys.argv.append('--smoke')
import numpy as np
from studio.model import example
from studio.optics import _core,packed,stop_index
from studio.render import GPU,cpu_preview
from studio.runtime import VERSION

def source_hash():
    files=sorted((ROOT/'studio').rglob('*.py'))+[ROOT/'launch.py']
    files+=sorted((ROOT/'studio').glob('*.dll'))+sorted((ROOT/'studio').glob('*.pyd'))
    return hashlib.sha256(b''.join(str(f.relative_to(ROOT)).encode()+f.read_bytes() for f in files)).hexdigest()

def timing(fn,n=15):
    values=[]
    for _ in range(n):
        begin=time.perf_counter();fn();values.append((time.perf_counter()-begin)*1000)
    return {'samples':n,'median_ms':statistics.median(values),'p95_ms':float(np.percentile(values,95)),'max_ms':max(values)}

def numerical():
    from studio.library import lenssim_folders
    from studio.importing import import_project
    from studio.geometry import frames
    folder=next(p for p in lenssim_folders() if '5.2' in str(p))
    old=json.loads((ROOT/'validation/hardening-lenssim-import-audit.json').read_text(encoding='utf8'))
    names=('18-200mm f3.5 Samsung ED OIS.txt','28mm f2.8 Leica Elmarit.txt','50-135mm f3.5 Konica Minolta MD Zoom.txt','85mm f2.8 Zhong Yi 1-5X Super Macro.txt')
    recovered=[];comparisons=[];gpu=GPU()
    try:
        for row in old['results']:
            if row['name'] not in names:continue
            path=folder/row['name'];before=hashlib.sha256(path.read_bytes()).hexdigest();p=import_project(path).project;stop=stop_index(p)
            for witness in row['failure_examples']:
                s=packed(p,witness['wavelength_um']);o=np.array([witness['sensor_origin_mm']]);xy=np.array([witness['stop_target_mm']]);aim=_core.aim_reverse(s,o,xy,stop)
                assert aim[0,3]==0,(row['name'],witness)
                residual=_core.trace_detailed(s[stop:].copy(),o,aim[:,:3].copy(),float('nan'),True,False)
                rotation,origin=frames(p)[stop];local=(residual[0,:3]-origin)@rotation;error=float(np.linalg.norm(local[:2]-xy[0]))
                assert residual[0,9]==0 and error<1e-8
                physical=_core.reverse_trace(s,o,xy,stop);status=int(physical[0,9])
                assert status==(0 if row['name'].startswith('85mm') else 1),(row['name'],status)
                recovered.append({'preset':row['name'],'pixel':witness['pixel'],'residual_mm':error,'physical_status':status})
            for sample in range(len(p.wavelengths)):
                image,cpu=cpu_preview(p,80,53,sample,True);device,cuda=gpu.render(p,80,53,sample,True)
                keys=('valid','clipped','tir','aim_path','numerical','barrel_clipped')
                assert {k:cpu[k] for k in keys}=={k:cuda[k] for k in keys},(row['name'],cpu,cuda)
                np.testing.assert_allclose(image,device,atol=2e-4,rtol=2e-4)
                comparisons.append({'preset':row['name'],'wavelength_um':p.wavelengths[sample],'outcomes':{k:cpu[k] for k in keys},'max_image_difference':float(np.max(abs(image-device)))})
            assert hashlib.sha256(path.read_bytes()).hexdigest()==before
    finally:gpu.close()
    assert len(recovered)==20
    return {'passed':True,'recovered_targets':recovered,'backend_comparisons':comparisons}

def performance():
    from studio.fast_preview import FastPreview
    from PySide6.QtCore import QSettings,QEvent
    from PySide6.QtWidgets import QApplication
    from studio.app import Window
    QSettings.setDefaultFormat(QSettings.IniFormat);QSettings.setPath(QSettings.IniFormat,QSettings.UserScope,str(output.parent/'targeted-settings'))
    app=QApplication.instance() or QApplication([])
    def pump():app.processEvents();app.sendPostedEvents(None,QEvent.DeferredDelete)
    baseline=json.loads((ROOT/'validation/release-0.6.2/aim-baseline.json').read_text(encoding='utf8'))
    import importlib.util,zipfile
    old_folder=output.parent/'baseline-engine';old_folder.mkdir(exist_ok=True)
    with zipfile.ZipFile(ROOT/'validation/release-0.6.2/checkpoint/source.zip') as archive:
        name=next(n for n in archive.namelist() if n.endswith('.pyd'));old_path=old_folder/Path(name).name;old_path.write_bytes(archive.read(name))
    spec=importlib.util.spec_from_file_location('baseline._core',old_path);old_core=importlib.util.module_from_spec(spec);spec.loader.exec_module(old_core)
    result={'successful_batches':{},'fast':{},'workspaces':{},'cancellation':{}}
    for name in ('Studio singlet','Double Gauss study','Zoom study'):
        frozen=np.load(ROOT/'validation/release-0.6.2'/(name.replace(' ','-')+'.npz'))
        fn=lambda:_core.aim_reverse(frozen['s'],frozen['o'],frozen['targets'],int(frozen['stop']))
        np.testing.assert_array_equal(fn(),frozen['aimed']);fn();after=timing(fn,21)
        # Pair the preserved old binary with the new one in the current thermal/
        # clock environment; keep historical timings rather than mistaking drift
        # shared by both engines for a product regression.
        old_fn=lambda:old_core.aim_reverse(frozen['s'],frozen['o'],frozen['targets'],int(frozen['stop']))
        np.testing.assert_array_equal(old_fn(),frozen['aimed']);old_fn()
        before=timing(old_fn,21);after=timing(fn,21)
        after['historical_median_ms']=baseline[name]['median_ms'];after['baseline']=before
        after['baseline_binary_sha256']=hashlib.sha256(old_path.read_bytes()).hexdigest();after['ratio']=after['median_ms']/before['median_ms']
        assert after['ratio']<=1.1,(name,after)
        result['successful_batches'][name]=after
        p=example(name);fast=FastPreview();begin=time.perf_counter();fast.render(p);cold=(time.perf_counter()-begin)*1000
        def redraw():fast.images.clear();fast.render(p)
        row={'cold_ms':cold,'cached':timing(redraw,25)};assert row['cached']['p95_ms']<=33,(name,row)
        result['fast'][name]=row
    for backend in ('cpu','cuda'):
        os.environ['LENSSTUDIO_BACKEND']=backend;w=Window();w.analyze=lambda:None;w.auto_timer.stop();w.render_timer.stop();w.show();pump()
        assert (w.gpu is not None)==(backend=='cuda')
        w.p=example('Double Gauss study');w.p.preview['render_samples']=100000;w.fast_mode=False;w.refresh();w.restart_render()
        for name in w.workspaces.NAMES:w.switch_workspace(name);pump()
        counter=[0]
        def switch():
            counter[0]+=1;w.render_next();assert w.sample<100000;w.switch_workspace(w.workspaces.NAMES[counter[0]%len(w.workspaces.NAMES)]);pump()
        row=timing(switch,200);row['reference_samples_completed']=w.sample;assert row['p95_ms']<=50 and w.sample>0,(backend,row);result['workspaces'][backend]=row
        w.jobs.cancel();w.jobs.pool.waitForDone();w.jobs.preview_pool.waitForDone();pump()
        # Exercise expensive aspheres and failed guesses as well as valid optics.
        p=example('Double Gauss study');p.surfaces[-2].kind='asphere';p.surfaces[-2].conic=2.
        def cancelled():
            event=threading.Event();errors=[];finished=threading.Event();entered=threading.Event()
            owner=w.gpu.lib if w.gpu else _core
            name='render_tile_context_gpu' if w.gpu else 'reverse_trace'
            original=getattr(owner,name)
            def optical_batch(*args):entered.set();return original(*args)
            setattr(owner,name,optical_batch)
            def worker():
                try:w.gpu.render(p,640,400,cancel=event) if w.gpu else cpu_preview(p,640,400,cancel=event)
                except InterruptedError:pass
                except Exception as exc:errors.append(str(exc))
                finally:finished.set()
            thread=threading.Thread(target=worker);thread.start()
            try:
                assert entered.wait(5),'Renderer did not enter an optical batch'
                time.sleep(.001);start=time.perf_counter();event.set();thread.join(10)
                assert finished.is_set() and not errors,errors
                return (time.perf_counter()-start)*1000
            finally:
                event.set();thread.join(10);setattr(owner,name,original)
        rows={}
        for case in ('asphere','continuation'):
            if case=='continuation':
                from studio.model import Surface
                p=example();p.surfaces=[Surface(0,3.0813169758604815,8.339196808728717,'Air','stop'),
                    Surface(-68.87544101101449,4.170596774810348,15,'Glass'),
                    Surface(-18.360787093998695,7.795416422398494,8.03511578259491,'Air'),
                    Surface(45.82733770263303,10.993265896379615,15,'Glass'),
                    Surface(19.53632081023879,0,10.379065244111334,'Air')];p.sensor_distance=18.335154733958817
            values=[cancelled() for _ in range(20)];row={'samples':20,'median_ms':statistics.median(values),'p95_ms':float(np.percentile(values,95)),'max_ms':max(values)}
            assert row['p95_ms']<=250,(backend,case,row);rows[case]=row
        result['cancellation'][backend]=rows
        w.dirty=False;w.close();end=time.monotonic()+30
        while w.isVisible():
            pump();time.sleep(.001);assert time.monotonic()<end
        w.deleteLater();pump()
    return {'passed':True,**result}

report={'version':VERSION,'source_sha256_before':source_hash(),'kind':args.kind}
try:
    report.update(numerical() if args.kind=='numerical' else performance())
    report['source_sha256_after']=source_hash();assert report['source_sha256_before']==report['source_sha256_after']
except BaseException:
    import traceback
    report.update(passed=False,error=traceback.format_exc());raise
finally:
    output.write_text(json.dumps(report,indent=2),encoding='utf8');print(json.dumps(report,indent=2),flush=True)
