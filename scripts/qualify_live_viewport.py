"""End-to-end Studio Qt / companion HTTP / real Blender GUI mode transitions."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from qualify_release063 import ROOT,source_hash

extensions = Path(os.environ.get('LENSSTUDIO_BLENDER_EXTENSIONS', Path(os.environ['APPDATA']) / 'Blender Foundation/Blender/5.2/extensions/user_default'))
backend=os.environ.get('LENSSTUDIO_VIEWPORT_BACKEND','cpu')
assert backend in ('cpu','cuda')
output=ROOT/('validation/release-0.6.4/live-viewport'+('-cuda' if backend=='cuda' else ''));output.mkdir(parents=True,exist_ok=True)
for name in ('ready','blender-report.json','blender-error.txt',*[f'phase-{i}.{suffix}' for i in range(8) for suffix in ('request','done')]):
    (output/name).unlink(missing_ok=True)
os.environ.update(LOCALAPPDATA=str(output/'studio-user'),QT_QPA_PLATFORM='offscreen',LENSSTUDIO_BACKEND=backend)
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from studio.app import Window
from studio.bridge import Bridge
QSettings.setDefaultFormat(QSettings.IniFormat)
QSettings.setPath(QSettings.IniFormat,QSettings.UserScope,str(output/'settings'))
sys.argv.append('--smoke');app=QApplication([]);w=Window();w.analyze=lambda:None;w.auto_timer.stop()
assert (w.gpu is not None)==(backend=='cuda'),w.backend
w.bridge=Bridge(w);w.bridge.schedule(w.p,w.revision)
before=source_hash()
# Credentials are local to this owned probe; never printed or shipped in evidence.
(output/'connection.json').write_text(json.dumps({'port':w.bridge.server.server.server_port,'token':w.bridge.server.token}))
env=os.environ.copy();env.update(LENSSTUDIO_BLENDER_EXTENSIONS=str(extensions),LENSSTUDIO_VIEWPORT_PROBE=str(output),APPDATA=str(output/'blender-appdata'),LOCALAPPDATA=str(output/'blender-local'),BLENDER_USER_CONFIG=str(output/'config'),BLENDER_USER_SCRIPTS=str(output/'scripts'),OPTIX_CACHE_PATH=str(output/'optix-cache'))
for key in ('APPDATA','LOCALAPPDATA','BLENDER_USER_CONFIG','BLENDER_USER_SCRIPTS'):Path(env[key]).mkdir(parents=True,exist_ok=True)
import shutil
exe = os.environ.get('BLENDER_EXE') or shutil.which('blender')
if not exe:
    raise FileNotFoundError('Set BLENDER_EXE to your Blender executable or add it to PATH.')
exe = Path(exe)
startup=subprocess.STARTUPINFO();startup.dwFlags|=subprocess.STARTF_USESHOWWINDOW;startup.wShowWindow=0
rows=[];child=None;started=time.monotonic()
def wait_until(check,timeout=30):
    deadline=time.monotonic()+timeout
    while not check():
        app.processEvents()
        if (output/'blender-error.txt').exists():raise AssertionError((output/'blender-error.txt').read_text())
        if child and child.poll() is not None:raise AssertionError('Blender exited early')
        if time.monotonic()>deadline:raise TimeoutError('Viewport transition timed out')
        time.sleep(.01)
try:
    with (output/'blender.log').open('w',encoding='utf8') as log:
        child=subprocess.Popen([str(exe),'--factory-startup','--python',str(ROOT/'scripts/blender_viewport_probe.py')],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,startupinfo=startup)
        wait_until(lambda:(output/'ready').exists(),60)
        for phase,(action,pause) in enumerate([('connect',False),('RENDERED',True),('SOLID',False),('RENDERED',True),('MATERIAL',False),('RENDERED',True),('disconnect',False)]):
            if phase==5:w.fast_mode=False;w.restart_render()
            start=time.monotonic();(output/f'phase-{phase}.request').write_text(action)
            wait_until(lambda:(output/f'phase-{phase}.done').exists() and w.blender_preview_paused==pause and (action!='connect' or w.bridge.server.connected))
            elapsed=(time.monotonic()-start)*1000
            assert w.render_timer.isActive()!=pause
            if pause:
                # A live edit must be published but must not queue the built-in renderer.
                q=w.p.clone();q.sensor_distance+=.01;w.commit(q)
                identity=w.jobs.identity
                until=time.monotonic()+.45
                while time.monotonic()<until:app.processEvents();time.sleep(.01)
                assert w.jobs.identity==identity and w.blender_preview_paused
            rows.append({'action':action,'paused':pause,'transition_ms':elapsed,'revision':w.revision,'fast_mode':w.fast_mode})
            print(action,'pause='+str(pause),'passed',flush=True)
        (output/'phase-7.request').write_text('quit')
        wait_until(lambda:(output/'blender-report.json').exists())
        assert child.wait(timeout=30)==0
    assert source_hash()==before
    report={'passed':True,'backend':backend,'studio_backend':w.backend,'source_sha256_before':before,'source_sha256_after':source_hash(),'elapsed_seconds':time.monotonic()-started,'method':'Factory-startup hidden GUI Blender with actual View3D/Cycles/Lens Sim, companion main-thread timer, authenticated HTTP, Studio Qt monitoring. Rendered/Solid/Material/disconnect, Fast and reference modes, live edits while paused. Isolated user state; no saved preferences.','rows':rows,'blender':json.loads((output/'blender-report.json').read_text())}
    (output/'report.json').write_text(json.dumps(report,indent=2))
finally:
    if child and child.poll() is None:child.terminate();child.wait(timeout=10)
    (output/'connection.json').unlink(missing_ok=True)
    w.close();deadline=time.monotonic()+5
    while not w.jobs.drained() and time.monotonic()<deadline:app.processEvents();time.sleep(.01)
    app.processEvents()
