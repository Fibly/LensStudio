"""Run one owned native acceptance process with isolated settings and logs."""
import argparse,json,os,subprocess,sys,time
from pathlib import Path

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--executable',type=Path);parser.add_argument('--output',type=Path,required=True);parser.add_argument('--graphics',default='vulkan');parser.add_argument('--cpu',action='store_true');parser.add_argument('--mode',choices=('desktop','navigation','selftest'),default='desktop');args=parser.parse_args()
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=True);env=os.environ.copy();env.pop('QT_QPA_PLATFORM',None)
    env.update(LENSSTUDIO_GRAPHICS=args.graphics,LOCALAPPDATA=str(out/'user'))
    if args.cpu:env['LENSSTUDIO_BACKEND']='cpu'
    else:env.pop('LENSSTUDIO_BACKEND',None)
    command=[str(args.executable.resolve())] if args.executable else [sys.executable,'launch.py']
    command+=['--self-test',str(out)] if args.mode=='selftest' else ['--stability9-validate' if args.mode=='desktop' else '--navigation10-validate',str(out)]
    if args.cpu:command+=['--cpu']
    with (out/'stdout.log').open('w') as stdout,(out/'stderr.log').open('w') as stderr:
        child=subprocess.Popen(command,env=env,stdout=stdout,stderr=stderr,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0));started=time.time()
        try:code=child.wait(timeout=300)
        except subprocess.TimeoutExpired:child.kill();child.wait(timeout=10);code=124
    (out/'process.json').write_text(json.dumps({'command':command,'pid':child.pid,'exit_code':code,'seconds':time.time()-started},indent=2));print(args.mode,args.graphics,'exit',code,flush=True)
    return code
if __name__=='__main__':raise SystemExit(main())
