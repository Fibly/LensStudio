"""Run one owned native feature check with isolated application data."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--executable', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--cpu', action='store_true')
    parser.add_argument('--graphics', choices=('cpu', 'vulkan', 'd3d11'), default='vulkan')
    parser.add_argument('--mode', choices=('defaults', 'help'), default='defaults')
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.pop('QT_QPA_PLATFORM', None)
    env.update(LOCALAPPDATA=str(out / 'profile' / 'local'),
               LENSSTUDIO_SETTINGS_DIR=str(out / 'profile' / 'settings'),
               LENSSTUDIO_GRAPHICS=args.graphics)
    if args.cpu:
        env['LENSSTUDIO_BACKEND'] = 'cpu'
    else:
        env.pop('LENSSTUDIO_BACKEND', None)
    command = [str(args.executable.resolve())] if args.executable else [sys.executable, 'launch.py']
    command += ['--defaults16-validate' if args.mode == 'defaults' else '--help15-validate', str(out)]
    if args.cpu:
        command.append('--cpu')
    started = time.monotonic()
    with (out / 'stdout.log').open('w') as stdout, (out / 'stderr.log').open('w') as stderr:
        child = subprocess.Popen(command, env=env, stdout=stdout, stderr=stderr,
                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        try:
            code = child.wait(timeout=300)
        except subprocess.TimeoutExpired:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=10)
            code = 124
    (out / 'process.json').write_text(json.dumps({'command': command, 'pid': child.pid,
        'exit_code': code, 'seconds': time.monotonic() - started}, indent=2), encoding='utf8')
    report_file = out / ('defaults.json' if args.mode == 'defaults' else 'help.json')
    passed = code == 0 and report_file.is_file() and json.loads(report_file.read_text()).get('passed') is True
    print(args.mode, args.graphics, 'exit', code, 'passed', passed, flush=True)
    return code if code else 0 if passed else 1


if __name__ == '__main__':
    raise SystemExit(main())
