"""Exercise the real Qt workspace and capture layout evidence."""
import sys,time,json,os
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]));sys.argv.append('--smoke')
from PySide6.QtWidgets import QApplication
from studio.app import Window,STYLE
from studio.optics import autofocus

app=QApplication(sys.argv);app.setStyle('Fusion');app.setStyleSheet(STYLE)
w=Window();w.auto_timer.stop();w.show()
out=Path('validation/designer-ui');out.mkdir(parents=True,exist_ok=True)
def pump(seconds):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:app.processEvents();time.sleep(.002)
scale=os.environ.get('QT_SCALE_FACTOR','1');report=[]
for width,height in [(1500,960),(1280,800)]:
    w.resize(width,height);w.workspaces.restore_factory();w.switch_workspace('Layout');pump(.2);w.lens_view.fit_view();pump(2)
    w.grab().save(str(out/f'workspace-{width}-{scale}.png'))
    report.append({'window':[w.width(),w.height()],'areas':[a.leaf.editor for a in w.workspaces.view.areas.values()],'backend':w.backend,'samples':w.sample})
w.switch_workspace('Analyze');pump(.2);w.grab().save(str(out/f'diagnostics-{scale}.png'))
w.switch_workspace('Layout')
p=w.p.clone()
for surface in p.surfaces:surface.aperture=4
w.commit(autofocus(p,p.preview['distance']));pump(3)
w.grab().save(str(out/f'focused-chart-{scale}.png'))
(out/f'layout-{scale}.json').write_text(json.dumps(report,indent=2))
w.dirty=False;w.close();app.processEvents()
