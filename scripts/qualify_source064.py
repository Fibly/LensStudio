"""Run actual source renderer and Qt probes with isolated user state."""
import argparse,json,os,subprocess,sys
from pathlib import Path
from qualify_release063 import ROOT,source_hash
parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args();output=args.output.resolve();output.mkdir(parents=True,exist_ok=True);before=source_hash();rows=[]
for kind in ('runtime','ui'):
    for backend in ('cpu','cuda'):
        folder=output/f'source-{kind}-{backend}';folder.mkdir(parents=True,exist_ok=True)
        env={**os.environ,'LOCALAPPDATA':str(folder/'user'),'QT_QPA_PLATFORM':'offscreen','LENSSTUDIO_BACKEND':backend}
        command=[sys.executable,str(ROOT/'launch.py')]
        if backend=='cpu':command.append('--cpu')
        command.extend(['--self-test' if kind=='runtime' else '--ui-self-test',str(folder)])
        with (folder/'probe.log').open('w',encoding='utf8') as log:
            code=subprocess.run(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=180).returncode
        report=json.loads((folder/('selftest.json' if kind=='runtime' else 'ui-selftest.json')).read_text())
        assert code==0 and report['passed'],(kind,backend,code)
        if kind=='runtime' and backend=='cuda':assert report['analysis_backend']=='CUDA' and report['scene_backend']=='OptiX'
        rows.append({'kind':kind,'backend':backend,'exit':code});print(kind+' '+backend+' passed',flush=True)
assert source_hash()==before
(output/'source-probes.json').write_text(json.dumps({'passed':True,'source_sha256_before':before,'source_sha256_after':source_hash(),'rows':rows},indent=2),encoding='utf8')
