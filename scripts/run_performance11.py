"""Owned desktop and continuous GPU telemetry; reports cold frames separately."""
import argparse,os,subprocess,sys,json,time
from pathlib import Path

def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--executable',type=Path);p.add_argument('--runs',type=int,default=5);p.add_argument('--frames',type=int,default=61);p.add_argument('--compute',default='cuda');p.add_argument('--graphics',default='vulkan');p.add_argument('--core-only',action='store_true',help='Repeat the Zoom/Double Gauss 33ms gates; private complex presets have their separate probe.');args=p.parse_args()
    out=args.output.resolve();out.mkdir(parents=True,exist_ok=True);environment=os.environ.copy()
    environment.update(LENSSTUDIO_GRAPHICS=args.graphics,LENSSTUDIO_STRESS_PRESETS='0' if args.core_only else '1',LENSSTUDIO_PERF_RUNS=str(args.runs),LENSSTUDIO_PERF_FRAMES=str(args.frames),LENSSTUDIO_PERF_COMPUTE=args.compute,
                       LOCALAPPDATA=str(out/'user'),LENSSTUDIO_SETTINGS_DIR=str(out/'settings'),
                       LENSSTUDIO_PRESENTATION_FENCE='1',LENSSTUDIO_ACCEPTANCE14='1',QT_QPA_PLATFORM='windows')
    from performance14_common import identity
    (out/'identity.json').write_text(json.dumps(identity(),indent=2))
    telemetry=None;started=time.time();flags=getattr(subprocess,'CREATE_NO_WINDOW',0)
    with (out/'gpu.csv').open('w') as samples,(out/'gpu-errors.txt').open('w') as errors:
        try:
            telemetry=subprocess.Popen(['nvidia-smi','--query-gpu=timestamp,name,driver_version,pstate,temperature.gpu,utilization.gpu,utilization.memory,clocks.sm,clocks.mem,power.draw,memory.used','--format=csv','-lms','100'],stdout=samples,stderr=errors,creationflags=flags)
        except OSError:pass
        command=[str(args.executable)] if args.executable else [sys.executable,'launch.py']
        try:result=subprocess.run([*command,'--preview8-validate',str(out)],env=environment,creationflags=flags)
        finally:
            if telemetry:
                telemetry.terminate()
                try:telemetry.wait(timeout=10)
                except subprocess.TimeoutExpired:telemetry.kill();telemetry.wait(timeout=10)
    manifest={'started_unix':started,'finished_unix':time.time(),'exit_code':result.returncode,'runs':args.runs,'frames_per_run':args.frames,'compute':args.compute,'graphics':args.graphics,'telemetry':'gpu.csv','protocol':'Whole window: commit source edit, queued preparation/tracing/raster/diagnostics, raw transfer, both inspectors, submitted RHI frame and QRhi.finish GPU completion. First frame per case/run is cold; requested sampling/path coverage unchanged. GPU completion excludes DWM/monitor scanout. Concurrency/export runs separately after the timing samples.'}
    (out/'protocol.json').write_text(json.dumps(manifest,indent=2))
    return result.returncode
if __name__=='__main__':raise SystemExit(main())
