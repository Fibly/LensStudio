"""Wait for the owned GUI executable and retain actual completion evidence."""
import argparse
import json
import os
from pathlib import Path
import subprocess

from performance14_common import identity, telemetry, sha


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--executable',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--mode',choices=('navigation','cpu'),required=True)
    parser.add_argument('--graphics',choices=('vulkan','d3d11'),default='vulkan')
    args=parser.parse_args()
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    exe=args.executable.resolve()
    env={**os.environ,'LOCALAPPDATA':str(out/'user'),'LENSSTUDIO_SETTINGS_DIR':str(out/'settings'),
         'QT_QPA_PLATFORM':'windows','LENSSTUDIO_GRAPHICS':args.graphics,'LENSSTUDIO_PRESENTATION_FENCE':'1'}
    env.pop('LENSSTUDIO_BACKEND',None)
    if args.mode=='cpu':env.update(LENSSTUDIO_BACKEND='cpu',LENSSTUDIO_ACCEPTANCE14='1')
    extra=['--navigation10-validate',str(out)] if args.mode=='navigation' else ['--cpu','--preview8-validate',str(out),'--quick']
    (out/'identity.json').write_text(json.dumps({'source':identity(),'executable_sha256':sha(exe)},indent=2))
    with telemetry(out), (out/'process.log').open('w') as log:
        result=subprocess.run([str(exe),*extra],env=env,stdout=log,stderr=subprocess.STDOUT,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    path=out/('navigation.json' if args.mode=='navigation' else 'desktop.json')
    record=json.loads(path.read_text()) if path.is_file() else {}
    passed=result.returncode==0 and record.get('passed') is True
    (out/'completion.json').write_text(json.dumps({'passed':passed,'exit_code':result.returncode,
        'report':path.name,'executable_sha256':sha(exe),'scope':'Explicitly waited for owned GUI process exit; never use PowerShell GUI invocation return as completion.'},indent=2))
    print(args.mode,args.graphics,'passed',passed,flush=True)
    return 0 if passed else 1


if __name__=='__main__':raise SystemExit(main())
