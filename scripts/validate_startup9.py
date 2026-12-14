"""Real contained capability probes, owned worker fault injection and relaunch."""
import argparse,json,os,subprocess,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))


def main():
    from PySide6.QtWidgets import QApplication
    from studio import startup
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--output',type=Path,default=Path('validation/stability9/startup'));args=parser.parse_args()
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=True)
    os.environ['LOCALAPPDATA']=str(out/'user');os.environ.pop('QT_QPA_PLATFORM',None)
    os.environ['LENSSTUDIO_GRAPHICS']='vulkan';os.environ['LENSSTUDIO_BACKEND']='cuda'
    app=QApplication([]);report={'probes':[],'launches':[],'checks':{}}
    for kind in ('graphics:vulkan','graphics:d3d11','compute:cuda'):
        output=out/(kind.replace(':','-')+'.json');record=startup.run_child(startup.command(['--capability-probe',kind,'--probe-output',str(output)]),output,20,app.processEvents)
        report['probes'].append(record);assert record['passed'],record
    original_command=startup.command;original_popen=subprocess.Popen;owned=[];workers=[0]
    def owned_popen(*args,**kwargs):
        child=original_popen(*args,**kwargs);owned.append(child);return child
    def fault_command(arguments):
        if '--startup-worker' in arguments:
            workers[0]+=1
            if workers[0]==1:return [sys.executable,'-c','import os;os._exit(19)']
        return original_command(arguments)
    startup.command=fault_command;subprocess.Popen=owned_popen
    try:
        for index in range(3):
            if index:
                # Exercise remembered fallback and corrupt fallback persistence.
                if index==2:startup.fallback_file().write_text('{broken')
            result=startup.supervise(['--smoke','--smoke-output',str(out/f'launch-{index}.png')]);assert result==0
            records=sorted((startup.user_directory()/'startup').glob('*/startup.json'),key=lambda p:p.stat().st_mtime)
            row=json.loads(records[-1].read_text());report['launches'].append(row)
            os.environ.pop('LENSSTUDIO_GRAPHICS',None);os.environ.pop('LENSSTUDIO_BACKEND',None)
            for child in owned:
                if child.poll() is None:
                    deadline=time.monotonic()+20
                    while child.poll() is None and time.monotonic()<deadline:app.processEvents();time.sleep(.02)
                    if child.poll() is None:child.terminate();child.wait(timeout=3);raise RuntimeError('Owned launch did not close cleanly')
            assert all(child.returncode in (0,19) for child in owned)
        first=report['launches'][0]
        assert first['recovery_attempts']==1 and first['failed_workers'][0]['exit_code']==19
        assert first['desktop']['graphics']=='cpu'
        assert report['launches'][1]['desktop']['graphics']=='cpu' and not report['launches'][1]['probes']
        assert report['launches'][2]['desktop']['graphics']=='vulkan'
        report['checks'].update(isolated_gpu_probes=True,one_cpu_recovery=True,fallback_persistence=True,corrupt_fallback_recovery=True,rapid_close_relaunch=True)
    finally:
        startup.command=original_command;subprocess.Popen=original_popen
        for child in owned:
            if child.poll() is None:child.terminate();child.wait(timeout=3)
        report['passed']=bool(report['checks']) and all(report['checks'].values());(out/'report.json').write_text(json.dumps(report,indent=2))
    print(json.dumps({'passed':report['passed'],'checks':report['checks']},indent=2),flush=True)


if __name__=='__main__':main()
