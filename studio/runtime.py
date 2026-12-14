"""Writable per-user state and explicitly requested diagnostic export."""
from pathlib import Path
import os,json,platform,zipfile,hashlib
from .release import configuration
VERSION=configuration()['version']
def user_directory():
    path=Path(os.environ.get('LOCALAPPDATA',Path.home()/'.local/share'))/'LensStudio'
    path.mkdir(parents=True,exist_ok=True);return path

def app_settings(name):
    """Per-user QSettings group; LENSSTUDIO_SETTINGS_DIR or an INI default keeps tests out of the registry."""
    from PySide6.QtCore import QSettings
    root=os.environ.get('LENSSTUDIO_SETTINGS_DIR');ini=getattr(QSettings,'IniFormat',None)
    if root and ini is not None:return QSettings(str(Path(root)/(name+'.ini')),ini)
    if ini is not None and hasattr(QSettings,'defaultFormat') and QSettings.defaultFormat()==ini:return QSettings(ini,QSettings.UserScope,'LensStudio',name)
    return QSettings('LensStudio',name)

def export_diagnostics(path,backend,reason=None,cancel=None):
    report={'version':VERSION,'platform':platform.platform(),'python':platform.python_version(),'backend':backend,'fallback_reason':reason,'automatic_uploads':False,'files':{}}
    from .startup import build_identity
    report['build']=build_identity()
    for name in ('lens_gpu.dll','_core.cp313-win_amd64.pyd','assets/focus-chart.webp'):
        file=Path(__file__).parent/name
        if file.exists():report['files'][name]=hashlib.sha256(file.read_bytes()).hexdigest()
    from .storage import atomic_destination
    with atomic_destination(path,cancel) as temporary:
        with zipfile.ZipFile(temporary,'w',zipfile.ZIP_DEFLATED) as archive:
            archive.writestr('diagnostics.json',json.dumps(report,indent=2))
            for file in user_directory().glob('*.log'):
                if cancel is not None and cancel.is_set():raise InterruptedError('Diagnostic export cancelled')
                archive.write(file,'logs/'+file.name)
            starts=sorted((user_directory()/'startup').glob('*'),key=lambda item:item.stat().st_mtime,reverse=True)[:8]
            for directory in starts:
                for file in sorted(directory.glob('*')):
                    if cancel is not None and cancel.is_set():raise InterruptedError('Diagnostic export cancelled')
                    if file.is_file() and file.stat().st_size<=8_000_000:archive.write(file,'startup/'+directory.name+'/'+file.name)
            fallback=user_directory()/'startup-fallback.json'
            if fallback.is_file():archive.write(fallback,'startup-fallback.json')
    return path

def configure_logging():
    import logging
    from logging.handlers import RotatingFileHandler
    handler=RotatingFileHandler(user_directory()/'application.log',maxBytes=2_000_000,backupCount=2,encoding='utf-8')
    logging.basicConfig(level=logging.INFO,handlers=[handler],format='%(asctime)s %(levelname)s %(message)s')
    logging.getLogger('LensStudio').info('Starting Lens Studio %s; PID %s; executable %s; platform %s',VERSION,os.getpid(),__import__('sys').executable,platform.platform())
