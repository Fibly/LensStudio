"""Run in independent processes against the checkpoint and current application."""
import sys,os,time,json,statistics
from pathlib import Path
root=Path(sys.argv[1]).resolve();destination=Path(sys.argv[2]).resolve();sys.path.insert(0,str(root));os.environ['QT_QPA_PLATFORM']='offscreen';sys.argv.append('--smoke')
import numpy as np
from studio.model import example
from studio.optics import trace,analyze,wave_analysis
from studio.render import GPU
from studio.app import Window
from studio.construction import move_selection
from PySide6.QtWidgets import QApplication

def measure(fn,repeats=5):
    fn();values=[]
    for _ in range(repeats):
        start=time.perf_counter();fn();values.append((time.perf_counter()-start)*1000)
    return float(statistics.median(values))
p=example();p.wavelengths=[.5875618];rng=np.random.default_rng(23);o=np.column_stack([rng.uniform(-5,5,(100000,2)),np.full(100000,-20.)]);d=np.tile([0.,0.,1.],(len(o),1));gpu=GPU();report={}
report['trace_100k_cpu_ms']=measure(lambda:trace(p,o,d));report['trace_100k_cuda_ms']=measure(lambda:gpu.trace(p,o,d))
report['render_640x360_cuda_ms']=measure(lambda:gpu.render(p,640,360,3));report['analysis_grid31_ms']=measure(lambda:analyze(p,n=31))
for s in p.surfaces:s.aperture=2
report['wave_grid31_pixels65_ms']=measure(lambda:wave_analysis(p,n=31,pixels=65),3)
app=QApplication([]);w=Window();w.render_timer.stop();w.auto_timer.stop();w.jobs.cancel();w.jobs.pool.waitForDone();w.show();app.processEvents()
report['table_refresh_ms']=measure(w.refresh,20);frame=rng.random((360,640,3),dtype=np.float32);report['presentation_ms']=measure(lambda:w.preview_image.show_array(frame),20)
z=example('Zoom study');report['group_draft_ms']=measure(lambda:w.lens_view.set_project(move_selection(z,[2,3],.01)),20)
w.dirty=False;w.close();gpu.close();report['notes']='Trace inputs identical. New analysis/render use physical-stop aiming, so those workloads have improved sampling semantics; do not attribute differences only to kernel speed.'
destination.write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))
