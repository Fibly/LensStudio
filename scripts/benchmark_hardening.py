"""Fresh-process startup and actual asynchronous large-mesh UI handoff timings."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
start=time.perf_counter()
root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);parser.add_argument('--child',action='store_true');args=parser.parse_args()
output=args.output.resolve();output.mkdir(parents=True,exist_ok=True)
os.environ.update(LOCALAPPDATA=str(output/'user'),LENSSTUDIO_BACKEND='cpu',QT_QPA_PLATFORM='offscreen');sys.argv.append('--smoke')

if not args.child:
    reports=[]
    for i in range(3):
        run=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--child','--output',str(output/f'run-{i}')],capture_output=True,text=True,timeout=60)
        if run.returncode:raise RuntimeError(run.stdout+run.stderr)
        reports.append(json.loads((output/f'run-{i}'/'report.json').read_text()))
    (output/'report.json').write_text(json.dumps({'method':'Three fresh Python processes, CPU backend, offscreen real Qt event loop. Startup includes imports and Window construction, not OS process creation. First-party 120000-triangle glTF subject; large-mesh timing uses actual worker and document handoff. Input updates are timed during loading.','runs':reports},indent=2))
    print(json.dumps(reports,indent=2));raise SystemExit()

import numpy as np
import trimesh
from PySide6.QtWidgets import QApplication,QMessageBox
from studio.app import Window
app=QApplication([]);errors=[];QMessageBox.warning=lambda *a:errors.append(str(a))
w=Window();w.render_timer.stop();w.auto_timer.stop();w.show();app.processEvents();w.jobs.failed=lambda *a:errors.append(str(a))
report={'imports_and_window_ms':(time.perf_counter()-start)*1000};w.render_next();deadline=time.monotonic()+30
while w.last_image is None and time.monotonic()<deadline:app.processEvents();time.sleep(.001)
assert w.last_image is not None and np.isfinite(w.last_image).all() and not errors
report['first_image_from_script_start_ms']=(time.perf_counter()-start)*1000
w.jobs.cancel()
while w.jobs.pending:app.processEvents();time.sleep(.001)
# A first-party disconnected triangle mesh makes file size and triangle count explicit.
n=120000;triangles=np.tile(np.array([[[-1.,-1.,0.],[1.,-1.,0.],[0.,1.,0.]]]),(n,1,1))
triangles[:,:,0]+=np.arange(n)[:,None]%400;triangles[:,:,1]+=np.arange(n)[:,None]//400
mesh=trimesh.Trimesh(vertices=triangles.reshape(-1,3),faces=np.arange(n*3).reshape(-1,3),process=False)
path=output/'first-party-large.glb';path.write_bytes(mesh.export(file_type='glb'))
q=w.p.clone();q.preview['scene_path']=str(path);begin=time.perf_counter();w.commit(q);report['large_subject_request_ms']=(time.perf_counter()-begin)*1000
assert w.mesh_scene is None,'Mesh loading unexpectedly ran synchronously'
latencies=[];deadline=time.monotonic()+30
while w.scene_path!=str(path) and time.monotonic()<deadline:
    begin_input=time.perf_counter();w.switch_workspace('Layout' if w.workspaces.current!='Layout' else 'Design');app.processEvents();latencies.append((time.perf_counter()-begin_input)*1000)
    time.sleep(.001)
assert w.scene_path==str(path) and w.p.preview['scene_path']==str(path) and not errors
report.update(large_subject_ready_ms=(time.perf_counter()-begin)*1000,large_subject_bytes=path.stat().st_size,large_subject_triangles=n,input_during_loading_ms=latencies)
w.jobs.cancel();w.dirty=False;close_start=time.perf_counter();w.close()
while w.isVisible() and time.perf_counter()-close_start<30:app.processEvents();time.sleep(.001)
assert not w.isVisible() and w.jobs.drained() and not w.jobs.pending
report['shutdown_ms']=(time.perf_counter()-close_start)*1000
(output/'report.json').write_text(json.dumps(report,indent=2))
