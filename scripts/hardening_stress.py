"""Reproducible desktop state sequences and separately run CPU/CUDA endurance tests.

All state, generated subjects and telemetry stay in the requested output directory.
Never reads or writes the user's normal library, recovery or layout preferences.
"""
import argparse
import ctypes
import json
import os
from pathlib import Path
import random
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
parser=argparse.ArgumentParser()
parser.add_argument('kind',choices=('state','soak'))
parser.add_argument('--backend',choices=('cpu','cuda'),default='cpu')
parser.add_argument('--seconds',type=float,default=1800)
parser.add_argument('--operations',type=int,default=2500)
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args();output=args.output.resolve();output.mkdir(parents=True,exist_ok=True)
os.environ.update(LOCALAPPDATA=str(output/'user'),QT_QPA_PLATFORM='offscreen',LENSSTUDIO_BACKEND=args.backend)
sys.argv.append('--smoke')
import numpy as np
from PySide6.QtCore import Qt,QSettings,QEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication,QMessageBox,QLineEdit
from studio.app import Window
from studio.jobs import Jobs
from studio.model import example,Project
from studio.runtime import VERSION
from studio.storage import atomic_json

QSettings.setDefaultFormat(QSettings.IniFormat)
QSettings.setPath(QSettings.IniFormat,QSettings.UserScope,str(output/'settings'))
app=QApplication.instance() or QApplication([])
failures=[]
QMessageBox.warning=lambda *a:failures.append(str(a[-1]))
QMessageBox.question=lambda *a:QMessageBox.No


def source_hash():
    from qualify_release063 import source_hash as qualified_source_hash
    return qualified_source_hash()


def telemetry():
    class Memory(ctypes.Structure):
        _fields_=[('cb',ctypes.c_ulong),('PageFaultCount',ctypes.c_ulong),
                  *[(name,ctypes.c_size_t) for name in ('PeakWorkingSetSize','WorkingSetSize','QuotaPeakPagedPoolUsage','QuotaPagedPoolUsage','QuotaPeakNonPagedPoolUsage','QuotaNonPagedPoolUsage','PagefileUsage','PeakPagefileUsage')]]
    kernel=ctypes.windll.kernel32;kernel.GetCurrentProcess.restype=ctypes.c_void_p
    process=kernel.GetCurrentProcess();memory=Memory();memory.cb=ctypes.sizeof(memory)
    ctypes.windll.psapi.GetProcessMemoryInfo.argtypes=[ctypes.c_void_p,ctypes.c_void_p,ctypes.c_ulong]
    if not ctypes.windll.psapi.GetProcessMemoryInfo(process,ctypes.byref(memory),memory.cb):raise ctypes.WinError()
    handles=ctypes.c_ulong();kernel.GetProcessHandleCount.argtypes=[ctypes.c_void_p,ctypes.c_void_p]
    if not kernel.GetProcessHandleCount(process,ctypes.byref(handles)):raise ctypes.WinError()
    return {'rss_bytes':memory.WorkingSetSize,'private_bytes':memory.PagefileUsage,'handles':handles.value}


def pump(seconds=0):
    end=time.monotonic()+seconds
    while True:
        app.processEvents()
        # Match exec()'s deferred QObject disposal. processEvents() alone in a
        # hand-driven loop retains deleteLater objects and invalidates telemetry.
        app.sendPostedEvents(None,QEvent.DeferredDelete)
        if failures:raise AssertionError('UI failure: '+failures[0])
        if time.monotonic()>=end:return
        time.sleep(.001)


def drain(jobs,timeout=30):
    end=time.monotonic()+timeout
    while jobs.pending or not jobs.drained():
        pump(.001)
        if time.monotonic()>end:raise TimeoutError('Jobs did not drain within '+str(timeout)+' seconds')


def window():
    w=Window();w.render_timer.stop();w.auto_timer.stop();w.draft_timer.stop();w.show();pump()
    w.jobs.failed=lambda *a:failures.append(str(a))
    assert (w.gpu is not None)==(args.backend=='cuda'),w.backend
    return w


def close(w):
    w.dirty=False;start=time.monotonic();w.close()
    while w.isVisible():
        pump(.001)
        if time.monotonic()-start>30:raise TimeoutError('Window shutdown exceeded 30 seconds')
    assert not w.jobs.pending and w.jobs.drained()
    assert w.recovery.closed and (w.gpu is None or w.gpu.handle is None)
    elapsed=(time.monotonic()-start)*1000
    w.deleteLater();app.sendPostedEvents(None,QEvent.DeferredDelete)
    return elapsed


def state():
    from studio.library import Library
    from studio.geometry import frames
    from studio.project_bundle import save_bundle,load_bundle
    records=[]
    for seed in (7,41,2026,104729):
        rng=random.Random(seed);w=window();library=Library(output/f'library-{seed}');counts={};start=time.monotonic()
        try:
            for index in range(args.operations):
                op=rng.randrange(12);counts[str(op)]=counts.get(str(op),0)+1
                before=w.p.to_dict();history=len(w.undo_stack);v=w.lens_view
                if op==0:
                    q=w.p.clone();q.surfaces[0].radius+=rng.choice((-.01,.01));w.commit(q)
                    assert w.undo_stack[-1]==before;w.undo();assert w.p.to_dict()==before;w.redo();assert w.p.to_dict()==q.to_dict()
                elif op==1:
                    QTest.keyClick(v,Qt.Key_G);QTest.keyClick(v,Qt.Key_X);QTest.keyClicks(v,str(rng.choice((-.1,.1))));QTest.keyClick(v,Qt.Key_Return)
                    assert w.undo_stack[-1]==before;w.undo();assert w.p.to_dict()==before
                elif op==2:
                    QTest.keyClick(v,Qt.Key_R);QTest.keyClick(v,Qt.Key_Z);QTest.keyClicks(v,'5');QTest.keyClick(v,Qt.Key_Escape)
                    assert w.p.to_dict()==before and len(w.undo_stack)==history and v.gesture is None
                elif op==3:
                    w.switch_workspace(rng.choice(w.workspaces.NAMES))
                    assert w.p.to_dict()==before and len(w.undo_stack)==history
                elif op==4:
                    v.set_view(rng.choice(('XZ','YZ','3D')))
                    for a,b in zip(frames(w.p),frames(v.p)):np.testing.assert_array_equal(a[1],b[1])
                    assert w.p.to_dict()==before
                elif op==5:
                    w.construct('palette_drop',{'kind':'element','slot':len(w.p.surfaces),'pose':{'z':w.p.positions()[-1]+10,'transverse':0.}})
                    assert len(w.p.surfaces)==len(before['surfaces'])+2 and w.undo_stack[-1]==before
                    w.undo();assert w.p.to_dict()==before
                elif op==6:
                    path=output/f'state-{seed}.lens';w.p.save(path);assert Project.load(path).to_dict()==before
                elif op==7:
                    entry=library.save_project(w.p);assert library.open(entry['id']).to_dict()==before
                elif op==8:
                    w.render_next();w.cancel_calculations();q=w.p.clone();q.preview['chart_scale']=rng.uniform(.95,1.05);w.commit(q)
                elif op==9:
                    field=QLineEdit(w);field.show();field.setFocus();QTest.keyClicks(field,'grs');assert field.text()=='grs' and v.gesture is None;field.close();field.deleteLater();v.setFocus()
                elif op==10:
                    QTest.keyClick(v,Qt.Key_G);QTest.keyClick(v,Qt.Key_X);QTest.keyClicks(v,'2')
                    q=example();q.name=f'Seed {seed} document {index}';w.replace_document(q)
                    QTest.keyClick(v,Qt.Key_Return);assert w.p.to_dict()==q.to_dict() and not w.undo_stack and v.gesture is None
                else:
                    path=output/f'state-{seed}.lenspack';save_bundle(w.p,path);assert load_bundle(path).to_dict()==before
                w.p.validate();assert len({s.uid for s in w.p.surfaces})==len(w.p.surfaces)
                pump()
                if index%100==0:
                    w.jobs.cancel();drain(w.jobs);atomic_json(output/'progress.json',{'kind':'state','seed':seed,'operation':index,'pid':os.getpid(),'telemetry':telemetry()},indent=2)
            w.jobs.cancel();drain(w.jobs);records.append({'seed':seed,'operations':args.operations,'operation_counts':counts,'seconds':time.monotonic()-start,'telemetry':telemetry(),'shutdown_ms':close(w)})
        finally:
            if not w.closing:close(w)
    return {'runs':records,'operations':sum(r['operations'] for r in records),'passed':True}


def soak():
    from studio.fast_preview import FastPreview
    from studio.flare_preview import PhysicalFlarePreview
    from studio.render import cpu_preview,physical_flare
    from studio.optics import analyze
    from studio.scene import MeshScene,render_scene
    from studio.exchange import write_zmx_configurations
    w=window();fast=FastPreview();adaptive=PhysicalFlarePreview();samples=[];counts={};timings={};completed=[];terminal=[];start=time.monotonic();cycle=0;last_sample=-10
    scene=MeshScene(np.array([[[-100,-100,0],[100,-100,0],[0,100,0]]]),np.ones((1,3)),np.zeros((1,3,2)),[None])
    assert scene.backend==('OptiX' if args.backend=='cuda' else 'CPU')
    jobs=Jobs(lambda revision,kind,result:completed.append((kind,result)),lambda *a:failures.append(str(a)),finished=lambda *a:terminal.append(a[-1]))
    names=('Studio singlet','Double Gauss study','Zoom study')
    lights=(.1,.105,.11,.115,.12)
    def physical_project(p):
        q=p.clone();q.physics.update(coatings=True,polarization=True,absorption=True,source_stokes=[1.,.2,.3,-.1])
        q.coatings={'stress-stack':{'layers':[{'n':1.7,'k':.01,'thickness_um':.13},{'n':1.3,'thickness_um':.07}]}}
        q.surfaces[0].coating='stress-stack'
        for material in q.materials.values():material.absorption=[[.38,.03],[.78,.09]]
        return q
    def physical_trace(p,cancel=None):
        from studio.optics import packed,system_trace
        q=physical_project(p);s=packed(q);x=np.linspace(-7,7,1024);o=np.column_stack([x,x*.13,np.full(len(x),-10.)]);d=np.tile([.01,.005,1.],(len(x),1))
        if w.gpu:rays,jones,stokes=w.gpu.trace_weighted(q,s,o,d,float('nan'),.5875618,cancel=cancel)
        else:rays=system_trace(q,s,o,d,float('nan'))[0]
        assert np.isfinite(rays).all() and np.count_nonzero(rays[:,8])>0
        if w.gpu:assert np.isfinite(jones).all() and np.isfinite(stokes).all()
    gpu_warmup=None
    if w.gpu:
        # Adaptive submissions can reach larger *bounded* tiles when host load
        # changes. Warm those declared limits, not just whichever tile happened
        # to be selected during the first minute, before testing allocation reuse.
        from studio import pupil_sampling
        normal_batches=pupil_sampling.batch_slices
        def maximum_batches(count,cancel=None,size=64,max_size=256,min_size=1,**_options):
            for first in range(0,count,max_size):
                if cancel is not None and cancel.is_set():raise InterruptedError('Warmup cancelled')
                yield slice(first,min(count,first+max_size))
        pupil_sampling.batch_slices=maximum_batches
        try:
            for name in names:
                p=example(name);w.gpu.render(p,128,80)
                pupil_sampling._sparse.clear();pupil_sampling._importance.clear();fast.entries.clear();fast.images.clear()
                fast.render(p,320,213,gpu=w.gpu);physical_trace(p)
                # Warm the complete declared adaptive workload before testing
                # allocation reuse. A new sparse-mesh high-water mark is not a leak.
                for light in lights:
                    p.preview['light_x']=light
                    adaptive.render(p,80,53,w.gpu,grid=9,refinement=2)
            physical_flare(example('Double Gauss study'),80,53,samples=128,limit=256,gpu=w.gpu,diagnostics=True)
            render_scene(example('Double Gauss study'),scene,80,53,0,gpu=w.gpu)
            drain(w.jobs)
            gpu_warmup={'method':'Real rendering/Fast calibration/physical transport/flare/scene at maximum configured batch sizes before the timed session',
                        'maximum_ray_batch':8192,'stats':w.gpu.stats()}
        finally:pupil_sampling.batch_slices=normal_batches
    start=time.monotonic()
    try:
        while time.monotonic()-start<args.seconds:
            if (output/'stop.request').is_file():raise InterruptedError('Qualification stopped by supervisor')
            p=example(names[(cycle+cycle//6)%3]);p.analysis['backend']=args.backend;p.preview['render_samples']=1
            p.preview['chart_scale']=1+(cycle%5)*.001;p.preview['light_x']=lights[cycle%len(lights)];w.replace_document(p)
            w.switch_workspace('Layout' if cycle%2 else 'Design');w.render_next()
            selected=cycle%7;kind=('reference','fast','flare','scene','analysis','export','physical')[selected]
            def work(cancel,p=p,kind=kind,cycle=cycle):
                begin=time.perf_counter()
                if kind=='reference':result=(w.gpu.render(p,128,80,cycle,True,cancel) if w.gpu else cpu_preview(p,128,80,cycle,True,cancel))[0];assert np.isfinite(result).all() and result.max()>.001
                elif kind=='fast':
                    result,report=fast.render(p,320,213,cancel);assert report['estimate'] and np.isfinite(result).all() and result.max()>.001
                elif kind=='flare':
                    result=physical_flare(p,80,53,samples=128,seed=cycle,limit=256,gpu=w.gpu,cancel=cancel,diagnostics=True)[0];assert np.isfinite(result).all()
                    image,_,report=adaptive.render(p,80,53,w.gpu,cancel,grid=9,refinement=2)
                    assert np.isfinite(image).all()
                    if w.gpu and w.gpu.resident_refinement:assert report['adaptive_device_states']
                elif kind=='scene':result=render_scene(p,scene,80,53,cycle,w.gpu,cancel,True)[0];assert np.isfinite(result).all()
                elif kind=='analysis':
                    result=analyze(p,n=9,cancel=cancel)
                    # Vignetted fields refine on the CPU by design; a device failure is never accepted.
                    assert result['backend'] in (('CUDA','Mixed CPU/CUDA') if args.backend=='cuda' else ('CPU',)) and not result.get('fallback_reason')
                elif kind=='physical':physical_trace(p,cancel)
                else:write_zmx_configurations(p,output/'soak-export.zmx',cancel)
                return (time.perf_counter()-begin)*1000
            jobs.submit(w.revision,kind,work)
            if cycle%11==0:jobs.cancel(kind)
            drain(jobs);drain(w.jobs)
            for completed_kind,duration in completed:counts[completed_kind]=counts.get(completed_kind,0)+1;timings.setdefault(completed_kind,[]).append(duration)
            completed.clear()
            assert w.last_image is not None and np.isfinite(w.last_image).all()
            elapsed=time.monotonic()-start
            if elapsed-last_sample>=10:
                row={'seconds':elapsed,'cycle':cycle,**telemetry(),'window_pending':len(w.jobs.pending),'worker_pending':len(jobs.pending),'window_retired_jobs':len(w.jobs.retired),'worker_retired_jobs':len(jobs.retired),'gpu':w.gpu.stats() if w.gpu else None,'fast_cache_entries':len(fast.entries),'fast_image_entries':len(fast.images)}
                samples.append(row);last_sample=elapsed
                atomic_json(output/'progress.json',{'pid':os.getpid(),'kind':'soak','backend':args.backend,'requested_seconds':args.seconds,'completed':counts,'latest':row,'telemetry':samples},indent=2)
                warm_rows=[r for r in samples if r['seconds']>=60]
                if warm_rows:
                    assert row['private_bytes']-min(r['private_bytes'] for r in warm_rows)<128*1024**2,'Private memory continues growing after warmup'
                    assert row['handles']-min(r['handles'] for r in warm_rows)<=64,'Handle count continues growing after warmup'
            cycle+=1
        warm=[s for s in samples if s['seconds']>=min(60,args.seconds/3)]
        # A short preflight must not count a pre-warmup allocation peak as
        # growth after warmup. Full sessions already end well beyond this point.
        tail=warm[-min(6,len(warm)):]
        resource={}
        if warm:
            resource={'private_growth_bytes':max(s['private_bytes'] for s in tail)-min(s['private_bytes'] for s in warm),'handle_growth':max(s['handles'] for s in tail)-min(s['handles'] for s in warm)}
            assert resource['private_growth_bytes']<128*1024**2,resource
            assert resource['handle_growth']<=64,resource
            if w.gpu:assert tail[-1]['gpu']['allocations']==warm[0]['gpu']['allocations'],'CUDA allocations grew after warmup'
        assert all(counts.get(k,0)>0 for k in ('reference','fast','flare','scene','analysis','export','physical'))
        jobs.begin_close();drain(jobs);jobs.close();scene.close()
        shutdown=close(w)
        return {'passed':True,'backend':args.backend,'gpu_warmup':gpu_warmup,'requested_seconds':args.seconds,'elapsed_seconds':time.monotonic()-start,'cycles':cycle,'completed':counts,'terminal_counts':{s:terminal.count(s) for s in set(terminal)},'telemetry':samples,'resource_bounds':resource,'shutdown_ms':shutdown,'timings':{k:{'median_ms':float(np.median(v)),'p95_ms':float(np.percentile(v,95))} for k,v in timings.items()}}
    finally:
        failures.clear();jobs.begin_close();drain(jobs);jobs.close();scene.close()
        if not w.closing:close(w)


report={'version':VERSION,'kind':args.kind,'pid':os.getpid(),'source_sha256_before':source_hash(),'platform':app.platformName(),'event_loop':'processEvents with DeferredDelete dispatch'}
try:
    report.update(state() if args.kind=='state' else soak())
    report['source_sha256_after']=source_hash()
    assert report['source_sha256_before']==report['source_sha256_after'],'Relevant source/binaries changed during qualification'
except BaseException:
    import traceback
    report.update(passed=False,error=traceback.format_exc());raise
finally:
    atomic_json(output/'report.json',report,indent=2)
    print(json.dumps({k:v for k,v in report.items() if k not in ('telemetry','runs')},indent=2),flush=True)
