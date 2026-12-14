"""Isolated capability probes and one bounded recovery before the desktop is ready."""
import hashlib
import json
import logging
import os
from pathlib import Path
import platform
import subprocess
import sys
import time
import uuid
from functools import lru_cache
from .runtime import user_directory
from .storage import atomic_json


def command(arguments):
    return [sys.executable,*arguments] if getattr(sys,'frozen',False) else [sys.executable,str(Path(__file__).resolve().parents[1]/'launch.py'),*arguments]


def _identity_paths(root):
    paths=[root/name for name in ('assets/release.json','lens_gpu.dll','lens_scene.dll','query.ptx')]+list(root.glob('*.pyd'))
    for directory in ('jitter-model-v1','jitter-model-v2','jitter-model-v3','shaders'):
        paths.extend((root/'assets'/directory).rglob('*'))
    sources=[Path(sys.executable)] if getattr(sys,'frozen',False) else sorted(root.rglob('*.py'))
    return [path for path in paths if path.is_file()],sources


@lru_cache(maxsize=1)
def build_identity():
    """Content hashes of every runtime input. Hashing is skipped when no input
    changed size or modification time since the cached identity was computed."""
    from .release import configuration
    root=Path(__file__).parent
    assets,sources=_identity_paths(root)
    stats=[[str(path),path.stat().st_size,path.stat().st_mtime_ns] for path in assets+sources]
    signature=hashlib.sha256(json.dumps([stats,platform.platform(),platform.python_version(),configuration()['version']]).encode()).hexdigest()
    cache=user_directory()/'build-identity.json'
    try:
        cached=json.loads(cache.read_text(encoding='utf-8'))
        if isinstance(cached,dict) and cached.get('signature')==signature and isinstance(cached.get('identity'),dict):return cached['identity']
    except (OSError,ValueError):pass
    files={}
    for path in assets:files[path.relative_to(root).as_posix()]=hashlib.sha256(path.read_bytes()).hexdigest()
    if getattr(sys,'frozen',False):files['executable']=hashlib.sha256(Path(sys.executable).read_bytes()).hexdigest()
    else:
        for path in sources:files[path.relative_to(root).as_posix()]=hashlib.sha256(path.read_bytes()).hexdigest()
    identity={'version':configuration()['version'],'native_abi':configuration()['native_abi'],
            'platform':platform.platform(),'python':platform.python_version(),'files':files,
            'id':hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()}
    try:atomic_json(cache,{'signature':signature,'identity':identity})
    except OSError:pass
    return identity


def driver_signature():
    """Cheap identity of the installed NVIDIA user-mode driver; a driver update
    invalidates cached capability probes."""
    path=Path(os.environ.get('SystemRoot','C:/Windows'))/'System32'/'nvcuda.dll'
    try:info=path.stat();return f'{info.st_size}:{info.st_mtime_ns}'
    except OSError:return 'none'


def enable_fault_log(directory=None):
    import faulthandler
    directory=directory or user_directory();directory.mkdir(parents=True,exist_ok=True)
    path=directory/f'native-fault-{os.getpid()}.log'
    stream=path.open('a',encoding='utf8');faulthandler.enable(file=stream,all_threads=True)
    return stream


def run_child(args,output,timeout,pump=None,env=None):
    """Run an owned helper, capture native exit/stderr, and terminate only it on timeout."""
    output=Path(output);output.parent.mkdir(parents=True,exist_ok=True)
    output.unlink(missing_ok=True)
    stderr=output.with_suffix('.stderr.log');stdout=output.with_suffix('.stdout.log')
    begin=time.monotonic();timed_out=False
    with stdout.open('wb') as out,stderr.open('wb') as err:
        child=subprocess.Popen(args,stdout=out,stderr=err,env=env,
                               creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        while child.poll() is None:
            if pump:pump()
            if time.monotonic()-begin>=timeout:
                timed_out=True;child.terminate()
                try:child.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    child.kill()
                    try:child.wait(timeout=5)
                    except subprocess.TimeoutExpired:pass
                break
            time.sleep(.02)
        code=child.poll() if timed_out else child.wait()
    try:record=json.loads(output.read_text(encoding='utf8'))
    except (OSError,ValueError):record={}
    record.update(exit_code=code,timed_out=timed_out,pid=child.pid,elapsed_seconds=time.monotonic()-begin,
                  stderr=str(stderr),stdout=str(stdout))
    record['passed']=record.get('passed') is True and code==0 and not timed_out
    if not record['passed']:record.setdefault('error','Capability helper timed out' if timed_out else f'Capability helper exited {code}; see its stderr/native-fault log')
    return record


def probe(kind,output):
    """The helper entry point. Native failures stay in this process."""
    output=Path(output);fault=enable_fault_log(output.parent)
    record={'kind':kind,'build':build_identity(),'passed':False,'native_fault_log':str(fault.name)}
    try:
        group,api=kind.split(':',1)
        if group=='graphics':
            os.environ['LENSSTUDIO_GRAPHICS']=api
            from PySide6.QtWidgets import QApplication
            from PySide6.QtCore import Qt
            from .ui import graphics
            app=QApplication.instance() or QApplication([]);graphics._backend=api
            canvas=graphics.RhiCanvas();canvas.resize(256,160)
            canvas.setWindowFlag(Qt.Tool);canvas.setAttribute(Qt.WA_ShowWithoutActivating);canvas.show()
            deadline=time.monotonic()+3
            while not canvas.failed and canvas.rendered_serial<0 and time.monotonic()<deadline:app.processEvents()
            record.update(passed=canvas.initialized and not canvas.failed and canvas.rendered_serial>=0,
                          error=canvas.error,graphics=api)
            if record['passed']:
                driver=canvas.rhi().driverInfo()
                record['adapter']={name:str(getattr(driver,name,'')) for name in ('deviceName','deviceId','vendorId','deviceType')}
            canvas.close();canvas.deleteLater();app.processEvents()
        elif group=='compute' and api=='cuda':
            from .render import GPU
            from .model import example
            gpu=GPU()
            try:
                from .frame import prepare,render_frame
                frame,report=render_frame(prepare(example(),8,8,'draft'),gpu)
                record['renderer']=report['backend']
                record.update(passed=True,compute='cuda',shape=list(frame.shape),telemetry=gpu.telemetry())
            finally:gpu.close()
            try:
                result=subprocess.run(['nvidia-smi','--query-gpu=name,driver_version,uuid','--format=csv,noheader'],capture_output=True,text=True,timeout=2,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                if result.returncode==0:record['adapter_driver']=result.stdout.strip()
            except (OSError,subprocess.TimeoutExpired):pass
        else:raise ValueError('Unsupported capability probe')
    except Exception as error:
        logging.exception('Capability probe failed: %s',kind);record['error']=str(error)
    atomic_json(output,record,indent=2)
    return 0 if record['passed'] else 1


def fallback_file():return user_directory()/'startup-fallback.json'


def clear_fallback():
    fallback_file().unlink(missing_ok=True)


def ready(window):
    output=os.environ.get('LENSSTUDIO_STARTUP_READY')
    if not output:return
    from PySide6.QtCore import QTimer
    from .ui.graphics import RhiCanvas
    canvases=[canvas for canvas in window.findChildren(RhiCanvas) if canvas.isVisible()]
    if any(not canvas.failed and canvas.rendered_serial<0 for canvas in canvases):
        QTimer.singleShot(100,lambda:ready(window));return
    from .ui.graphics import backend
    record={'passed':True,'pid':os.getpid(),'graphics':backend(),'compute':window.backend,
            'build':build_identity(),'stage':'first stable desktop window',
            'fallback_reason':getattr(window,'backend_reason',None)}
    atomic_json(Path(output),record,indent=2)


def supervise(arguments):
    """A CPU-only opening window owns probes and the single startup recovery."""
    from PySide6.QtWidgets import QApplication,QWidget,QVBoxLayout,QLabel,QProgressBar
    from PySide6.QtCore import Qt
    app=QApplication.instance() or QApplication(sys.argv)
    status=QWidget();status.setWindowTitle('Opening Lens Studio');status.setWindowFlag(Qt.WindowStaysOnTopHint)
    layout=QVBoxLayout(status);label=QLabel('Checking graphics and optical backends…');layout.addWidget(label)
    bar=QProgressBar();bar.setRange(0,0);layout.addWidget(bar);status.resize(430,105);status.show();app.processEvents()
    identity=build_identity();directory=user_directory()/'startup'/uuid.uuid4().hex;directory.mkdir(parents=True)
    report={'build':identity,'started':time.time(),'directory':str(directory),'probes':[],'recovery_attempts':0,'passed':False}
    def checkpoint(stage):
        report['stage']=stage;atomic_json(directory/'startup.json',report,indent=2)
        logging.info('Startup stage %s; build %s',stage,identity['id'])
    checkpoint('capability probes')
    try:
        try:cached=json.loads(fallback_file().read_text(encoding='utf-8'))
        except (OSError,ValueError):cached={}
        if not isinstance(cached,dict) or cached.get('build_id')!=identity['id']:cached={}
        driver=driver_signature();timed_out=False
        verified=cached.get('verified') is True and cached.get('driver')==driver and not {'LENSSTUDIO_GRAPHICS','LENSSTUDIO_BACKEND'}&set(os.environ) and '--cpu' not in arguments
        if verified:
            # These capabilities opened a stable desktop for this build and driver.
            graphics=cached.get('graphics','vulkan');compute=cached.get('compute') or 'cuda'
            report['probes_skipped']='verified for this build and driver'
        else:
            graphics=os.environ.get('LENSSTUDIO_GRAPHICS',cached.get('graphics','vulkan'))
            if graphics not in ('vulkan','d3d11','cpu'):graphics='vulkan'
            for api in dict.fromkeys([graphics,'d3d11','cpu']):
                if api=='cpu':graphics='cpu';break
                label.setText(f'Checking {api.upper()} presentation…');app.processEvents()
                result=run_child(command(['--capability-probe','graphics:'+api,'--probe-output',str(directory/f'graphics-{api}.json')]),directory/f'graphics-{api}.json',8,app.processEvents)
                report['probes'].append(result)
                if result['passed']:graphics=api;break
            compute=os.environ.get('LENSSTUDIO_BACKEND',cached.get('compute') or 'cuda')
            if '--cpu' in arguments:compute='cpu'
            if compute!='cpu':
                # Without a cached result the driver may first compile kernels for this GPU.
                first=not cached.get('compute')
                label.setText('Compiling CUDA kernels for this GPU (first launch only)…' if first else 'Checking CUDA optical transport…');app.processEvents()
                result=run_child(command(['--capability-probe','compute:cuda','--probe-output',str(directory/'compute-cuda.json')]),directory/'compute-cuda.json',120 if first else 30,app.processEvents)
                report['probes'].append(result);compute='cuda' if result['passed'] else 'cpu';timed_out=result.get('timed_out',False)
        checkpoint('opening desktop')
        for attempt in range(2):
            output=directory/f'desktop-{attempt}.json';env=os.environ.copy()
            env.update(LENSSTUDIO_GRAPHICS=graphics,LENSSTUDIO_BACKEND=compute,LENSSTUDIO_STARTUP_READY=str(output))
            args=command([*arguments,'--startup-worker'])
            with (directory/f'desktop-{attempt}.stderr.log').open('wb') as err:
                child=subprocess.Popen(args,stderr=err,stdout=subprocess.DEVNULL,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                label.setText('Opening desktop…' if attempt==0 else 'Opening diagnostics with GPU rendering disabled…')
                deadline=time.monotonic()+35
                while child.poll() is None and not output.exists() and time.monotonic()<deadline:
                    app.processEvents();time.sleep(.02)
                if output.exists() and child.poll() is None:
                    report.update(passed=True,desktop=json.loads(output.read_text(encoding='utf-8')),worker_pid=child.pid)
                    checkpoint('ready')
                    clean=not attempt and all(r['passed'] for r in report['probes'])
                    # A timed-out probe is retried next launch instead of pinning the build to CPU.
                    atomic_json(fallback_file(),{'build_id':identity['id'],'graphics':graphics,'compute':None if timed_out else compute,'verified':clean,'driver':driver},indent=2)
                    status.close();return 0
                if child.poll() is None:
                    child.terminate()
                    try:child.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        try:child.wait(timeout=5)
                        except subprocess.TimeoutExpired:logging.error('Desktop worker %s did not exit after kill',child.pid)
                report.setdefault('failed_workers',[]).append({'pid':child.pid,'exit_code':child.returncode,'graphics':graphics,'compute':compute})
                graphics=compute='cpu';report['recovery_attempts']=1;checkpoint('CPU recovery' if attempt==0 else 'failed')
        atomic_json(fallback_file(),{'build_id':identity['id'],'graphics':'cpu','compute':'cpu'},indent=2)
        bar.hide();label.setText('Lens Studio could not open.\nStartup diagnostics: '+str(directory));status.setWindowFlag(Qt.WindowStaysOnTopHint,False);status.show()
        app.exec();return 1
    except Exception:
        logging.exception('Startup supervisor failed');checkpoint('supervisor exception');status.close();raise
