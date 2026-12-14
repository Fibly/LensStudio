"""Source-bound benchmark identity and owned GPU telemetry."""
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import time
from contextlib import contextmanager

ROOT = Path(__file__).resolve().parents[1]


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def identity(root=ROOT):
    root = Path(root)
    paths = [p for folder in ('studio', 'native', 'scripts')
             for p in (root / folder).rglob('*')
             if p.is_file() and '__pycache__' not in p.parts and
             p.suffix in ('.py', '.cpp', '.h', '.cu', '.pyd', '.dll', '.ptx', '.json', '.npz', '.qsb')]
    files = {str(p.relative_to(root)).replace('\\', '/'): sha(p) for p in sorted(paths)}
    def git(*args):
        result = subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True)
        return result.stdout.strip() if result.returncode == 0 else None
    try:
        gpu = subprocess.run(['nvidia-smi', '--query-gpu=name,driver_version,memory.total,memory.used,utilization.gpu',
                              '--format=csv,noheader'], capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        gpu = None
    cpu=platform.processor()
    if os.name=='nt':
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as key:
                cpu=winreg.QueryValueEx(key,'ProcessorNameString')[0].strip()
        except OSError:pass
    return {'recorded_unix': time.time(), 'platform': platform.platform(), 'python': platform.python_version(),
            'cpu': cpu, 'logical_cpus': os.cpu_count(), 'gpu_snapshot': gpu,
            'commit': git('rev-parse', 'HEAD'), 'status': git('status', '--short'),
            'diff_sha256': hashlib.sha256((git('diff', '--binary') or '').encode()).hexdigest(),
            'files': files, 'source_identity': hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()}


@contextmanager
def telemetry(output):
    output = Path(output)
    output.mkdir(parents=True, exist_ok=True)
    process = None
    with (output / 'gpu.csv').open('w') as samples, (output / 'gpu-errors.txt').open('w') as errors:
        try:
            process = subprocess.Popen(['nvidia-smi', '--query-gpu=timestamp,name,driver_version,utilization.gpu,memory.used,power.draw',
                                        '--format=csv', '-lms', '100'], stdout=samples, stderr=errors,
                                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except OSError:
            pass
        try:
            yield
        finally:
            if process is not None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
