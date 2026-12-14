import os,sys,time,json,statistics
from pathlib import Path
os.environ['QT_QPA_PLATFORM']='offscreen'
sys.path.insert(0,str(Path(__file__).resolve().parents[1]));sys.argv.append('--smoke')
import numpy as np
from PySide6.QtWidgets import QApplication
from studio.app import Window
from studio.model import example
app=QApplication([]);w=Window();w.render_timer.stop();w.auto_timer.stop();w.show();app.processEvents()
def ms(fn,n=30):
    values=[]
    for _ in range(n):
        t=time.perf_counter();fn();values.append((time.perf_counter()-t)*1000)
    return statistics.median(values)
r={}
for name in ['Studio singlet','Double Gauss study']:
    w.p=example(name);w.refresh()
    r[name]={'refresh_ms':ms(w.refresh),'presentation_ms':ms(lambda:w.preview_image.show_array(np.ones((400,640,3),np.float32)))}
w.p=example();w.p.preview['render_samples']=24;w.restart_render();start=time.perf_counter();w.render_next()
while w.sample<24 and time.perf_counter()-start<30:app.processEvents();time.sleep(.001)
r['24_samples_seconds']=time.perf_counter()-start
from studio.construction import move_selection
from studio.app import ImageView
from PySide6.QtGui import QPixmap
w.jobs.cancel();w.jobs.pool.waitForDone();app.processEvents()
p=example('Zoom study');w.p=p;w.refresh();v=w.lens_view
r['validated_group_draft_ms']=ms(lambda:v.set_project(move_selection(p,[2,3],.01)))
# Include the deferred image paint in a like-for-like comparison to the checkpoint.
import importlib.util
spec=importlib.util.spec_from_file_location('studio._designer_old',Path('.build-tmp/designer-baseline/studio/app.py'))
old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
frame=np.random.default_rng(12).random((400,640,3),dtype=np.float32)
r['presentation_with_paint_ms']={}
for name,cls in [('before',old.ImageView),('after',ImageView)]:
    view=cls();view.resize(800,500);target=QPixmap(view.size())
    def present():view.show_array(frame);view.render(target)
    r['presentation_with_paint_ms'][name]=ms(present)

print(json.dumps(r,indent=2));Path('validation/designer-after.json').write_text(json.dumps(r,indent=2));w.dirty=False;w.close()
