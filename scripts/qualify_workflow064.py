"""Actual Qt input/workspace latency and cooperative native cancellation."""
import argparse,json,os,sys,threading,time
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def timing(fn,n):
    values=[]
    for _ in range(n):
        start=time.perf_counter();fn();values.append((time.perf_counter()-start)*1000)
    return {'samples':n,'median_ms':float(np.median(values)),'p95_ms':float(np.percentile(values,95)),'max_ms':max(values)}


def run(output):
    from PySide6.QtCore import QSettings,QEvent,Qt
    from PySide6.QtWidgets import QApplication
    from PySide6.QtTest import QTest
    from studio.app import Window
    from studio.model import example
    from studio.render import cpu_preview
    from studio.optics import _core
    from qualify_release063 import source_hash
    QSettings.setDefaultFormat(QSettings.IniFormat);QSettings.setPath(QSettings.IniFormat,QSettings.UserScope,str(output.parent/'workflow-settings'))
    app=QApplication.instance() or QApplication([]);rows={};source=source_hash()
    def pump():app.processEvents();app.sendPostedEvents(None,QEvent.DeferredDelete)
    for backend in ('cpu','cuda'):
        os.environ['LENSSTUDIO_BACKEND']=backend;w=Window();w.analyze=lambda:None;w.auto_timer.stop();w.render_timer.stop();w.show();pump()
        assert (w.gpu is not None)==(backend=='cuda')
        w.p=example('Double Gauss study');w.p.preview['render_samples']=100000;w.fast_mode=False;w.refresh();w.restart_render();w.render_next()
        counter=[0]
        def switch():w.switch_workspace(w.workspaces.NAMES[counter[0]%len(w.workspaces.NAMES)]);counter[0]+=1;pump()
        workspaces=timing(switch,200);assert workspaces['p95_ms']<50,(backend,workspaces)
        w.switch_workspace('Design');w.lens_view.setFocus();pump();before=w.p.to_dict();undo=len(w.undo_stack)
        def input_event():QTest.keyClick(w.lens_view,Qt.Key_G);QTest.keyClick(w.lens_view,Qt.Key_Escape);pump()
        inputs=timing(input_event,100);assert inputs['p95_ms']<50,(backend,inputs);assert w.p.to_dict()==before and len(w.undo_stack)==undo
        w.jobs.cancel();end=time.monotonic()+30
        while w.jobs.pending:pump();time.sleep(.001);assert time.monotonic()<end
        p=example();p.surfaces[-1].kind='asphere';p.surfaces[-1].radius=-5.;p.surfaces[-1].coefficients[0]=1e-5
        # Warm the exact proposal; cancellation latency begins at native entry.
        cpu_preview(p,32,21)
        owner=w.gpu.lib if w.gpu else _core;name='render_sampled_tile_context_gpu' if w.gpu else 'trace_events';original=getattr(owner,name)
        def cancelled():
            entered=threading.Event();cancel=threading.Event();terminal=[]
            # Cancel at native entry: tiles now cover whole frames, so a later
            # cancel can arrive after the last tile has already returned.
            stamp=[]
            def hook(*args):
                if not stamp:stamp.append(time.perf_counter());cancel.set()
                entered.set();return original(*args)
            setattr(owner,name,hook)
            def worker():
                try:w.gpu.render(p,640,400,cancel=cancel) if w.gpu else cpu_preview(p,640,400,cancel=cancel);terminal.append('completed')
                except InterruptedError:terminal.append('cancelled')
                except BaseException as exc:terminal.append(str(exc))
            thread=threading.Thread(target=worker);thread.start()
            try:
                assert entered.wait(10);thread.join(10);start=stamp[0]
                assert not thread.is_alive() and terminal==['cancelled'],terminal
                return (time.perf_counter()-start)*1000
            finally:cancel.set();thread.join(10);setattr(owner,name,original)
        values=[cancelled() for _ in range(20)];cancellation={'samples':20,'median_ms':float(np.median(values)),'p95_ms':float(np.percentile(values,95)),'max_ms':max(values)}
        assert cancellation['p95_ms']<25,(backend,cancellation)
        rows[backend]={'workspaces':workspaces,'input':inputs,'cancellation':cancellation};w.dirty=False;w.close();end=time.monotonic()+30
        while w.isVisible():pump();time.sleep(.001);assert time.monotonic()<end
        w.deleteLater();pump();print(backend+' workflow passed',flush=True)
    assert source_hash()==source
    return {'passed':True,'source_sha256_before':source,'source_sha256_after':source_hash(),'rows':rows,'method':'Real Qt input and workspace switches during reference work; cancellation measured after actual native batch entry. Bounded batches cooperate; no GPU preemption claim.'}


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args();args.output.parent.mkdir(parents=True,exist_ok=True)
    os.environ.update(QT_QPA_PLATFORM='offscreen',LOCALAPPDATA=str(args.output.parent/'workflow-user'));sys.argv.append('--smoke');report={}
    try:report=run(args.output)
    except BaseException:
        import traceback
        report={'passed':False,'error':traceback.format_exc()};raise
    finally:args.output.write_text(json.dumps(report,indent=2),encoding='utf8');print(json.dumps(report,indent=2),flush=True)
