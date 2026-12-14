"""Run the full release suite with streamed logs and source freshness proof."""
import argparse
import json
from pathlib import Path
import re
import subprocess
import sys
import time
from qualify_release063 import ROOT,source_hash

parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
output=args.output.resolve();output.mkdir(parents=True,exist_ok=True)
report={'source_sha256_before':source_hash(),'passed':False};start=time.monotonic()
command=[sys.executable,'-u','-m','pytest','tests','-vv','-p','no:cacheprovider','-o','faulthandler_timeout=120',
         '--basetemp='+str(output/'pytest-qualified')]
with (output/'tests.log').open('w',encoding='utf8') as log:
    process=subprocess.Popen(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT)
    report.update(pid=process.pid,command=command)
    (output/'tests-proof.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    print('Owned regression process:',process.pid,flush=True)
    code=process.wait()
report.update(returncode=code,elapsed_seconds=time.monotonic()-start,source_sha256_after=source_hash())
match=re.search(r'(\d+) passed',(output/'tests.log').read_text(encoding='utf8'))
report['passed_tests']=int(match[1]) if match else 0
report['passed']=code==0 and report['passed_tests']>0 and report['source_sha256_before']==report['source_sha256_after']
(output/'tests-proof.json').write_text(json.dumps(report,indent=2),encoding='utf8');print(json.dumps(report,indent=2),flush=True)
raise SystemExit(0 if report['passed'] else 1)
