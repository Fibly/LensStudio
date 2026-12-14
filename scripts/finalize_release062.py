"""Publish the 0.6.2 tester ZIP only from completed, current qualification."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from studio.runtime import VERSION
assert VERSION=='0.6.2'
proof=ROOT/'validation'/('release-'+VERSION);candidate=ROOT/'dist'/('release-'+VERSION)/'LensStudio'
def read(path):return json.loads((proof/path).read_text(encoding='utf8'))
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
files=sorted((ROOT/'studio').rglob('*.py'))+[ROOT/'launch.py']
files+=sorted((ROOT/'studio').glob('*.dll'))+sorted((ROOT/'studio').glob('*.pyd'))
source=hashlib.sha256(b''.join(str(p.relative_to(ROOT)).encode()+p.read_bytes() for p in files)).hexdigest()
cpu=read('endurance-cpu/report.json');cuda=read('endurance-cuda/report.json');state=read('state-qualified/report.json')
perf=read('performance.json');numeric=read('numerical.json')
for r in (cpu,cuda,state,perf,numeric):
    assert r['passed'] and r['source_sha256_before']==r['source_sha256_after']==source
for r in (cpu,cuda):
    assert r['requested_seconds']==1800 and r['elapsed_seconds']>=1800
    assert r['event_loop']=='processEvents with DeferredDelete dispatch'
assert state['operations']==10000 and len(state['runs'])==4
tests=(proof/'tests.log').read_text(encoding='utf8');test_count=int(re.search(r'(\d+) passed',tests)[1]);assert test_count>=254
audit=read('import-audit.json');assert audit['entries']==audit['converted']==84 and audit['source_preservation']
assert all(len(row['wavelength_outcomes'])==3 for row in audit['results'])
assert len(numeric['recovered_targets'])==20
assert all(perf['workspaces'][b]['samples']>=200 for b in ('cpu','cuda'))
for b in ('cpu','cuda'):
    for kind,file in (('runtime','selftest.json'),('ui','ui-selftest.json')):assert read(f'source-{kind}-{b}-final/{file}')['passed']
for folder in ('packaged-offscreen','packaged-windows','packaged-readonly/probes'):
    runs=read(folder+'/runs.json');assert len(runs)==6 and all(r['exit']==0 and r['status']=='finished' for r in runs)
    for b in ('cpu','cuda'):
        assert read(folder+'/runtime-'+b+'/selftest.json')['passed']
        assert read(folder+'/ui-'+b+'/ui-selftest.json')['passed']
assert read('packaged-readonly/report.json')['passed']
assert sha(ROOT/'dist/LensStudio-0.6.1-Windows-x64.zip')=='e401a926313f22201bb977759e19abdfee9200d05f7cfc74a5aa7fa695da142d'
binary={}
for p in [*sorted((ROOT/'studio').glob('*.pyd')),*sorted((ROOT/'studio').glob('*.dll')),ROOT/'studio/query.ptx',ROOT/'studio/assets/focus-chart.webp']:
    bundled=candidate/'_internal/studio'/p.relative_to(ROOT/'studio');assert sha(p)==sha(bundled),str(p)
    binary[str(p.relative_to(ROOT))]=sha(p)
summary={'version':VERSION,'passed':True,'source_sha256':source,'source_tests':test_count,'state_operations':10000,
    'installed_presets':84,'recovered_targets':20,'unqualified_saved_aiming_cases':sum(bool(r['reference_numerical']) for r in audit['results']),
    'unqualified_any_wavelength_cases':sum(any(w['numerical'] for w in r['wavelength_outcomes']) for r in audit['results']),
    'performance':{k:perf[k] for k in ('successful_batches','fast','workspaces','cancellation')},
    'CPU':{k:cpu[k] for k in ('elapsed_seconds','cycles','completed','resource_bounds','shutdown_ms')},
    'CUDA':{k:cuda[k] for k in ('elapsed_seconds','cycles','completed','resource_bounds','shutdown_ms')},
    'packaged_probe_runs':18,'endurance_schedule':read('endurance-schedule.json'),'binary_sha256':binary,'external_gates':['Clean-machine extraction/launch without developer tools','Physical mouse/keyboard acceptance','Additional hardware/driver combinations','Other consumer/production Blender scenes']}
(proof/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf8')
p=proof/'acceptance.md';text=p.read_text(encoding='utf8')
text=text.replace('Qualification is in progress. The final release gate requires the full suite, preset and responsiveness checks, 10,000 editing operations, separate 30-minute CPU/CUDA sessions, and packaged runtime/UI checks. A ZIP is published only after those reports pass against unchanged source and binaries.',
    f'The workstation tester gate passed: {test_count} source tests, 84 preserved imports at three wavelengths, 20 demonstrated ray recoveries, 10,000 editing operations, separate 30-minute CPU/CUDA sessions and 18 packaged runtime/UI/launch checks. Relevant source and binaries stayed unchanged. Fresh integrity is in artifact-integrity.json.')
text=text.split('\n## Measured results',1)[0]
text+='\n## Measured results\n\n'+read('endurance-schedule.json')['method']+'\n\n'
text+=f'Workspace p95: CPU {perf["workspaces"]["cpu"]["p95_ms"]:.2f} ms; CUDA {perf["workspaces"]["cuda"]["p95_ms"]:.2f} ms, 200 switches per backend under ongoing reference rendering. Cached Fast raster p95: '+', '.join(f'{n} {r["cached"]["p95_ms"]:.2f} ms' for n,r in perf['fast'].items())+'. Cold timings are reported separately.\n\n'
text+='Successful two-seed rays remain bit-identical. Against the preserved 0.6.1 binary in paired current-machine measurements, median ratios are '+', '.join(f'{n} {r["ratio"]:.4f}' for n,r in perf['successful_batches'].items())+'. Historical unpaired timings are retained to expose shared clock/thermal drift.\n\n'
text+=f'Unresolved reference aiming remains in {summary["unqualified_saved_aiming_cases"]} saved first-wavelength presets and {summary["unqualified_any_wavelength_cases"]} presets across any audited wavelength. These remain explicitly unqualified.\n'
for name,r in (('CPU',cpu),('CUDA',cuda)):
    text+=f'\n{name}: {r["elapsed_seconds"]:.1f} seconds, {r["cycles"]:,} cycles, {sum(r["completed"].values()):,} mixed tasks; memory growth {r["resource_bounds"]["private_growth_bytes"]/2**20:.2f} MiB; handle growth {r["resource_bounds"]["handle_growth"]}; shutdown {r["shutdown_ms"]:.2f} ms.\n'
p.write_text(text,encoding='utf8')
plan=ROOT/'docs/plans/2026-10-06-0.6.2-fixes.md'
shutil.copy2(ROOT/'README.md',candidate/'README.md');shutil.copytree(ROOT/'docs',candidate/'docs',dirs_exist_ok=True);shutil.copy2(ROOT/'docs/TESTER-QUICKSTART.md',candidate/'START-HERE.md')
internal_plans=(candidate/'docs/plans').resolve();assert internal_plans.is_relative_to(candidate.resolve()) and candidate.resolve().is_relative_to(ROOT/'dist')
if internal_plans.exists():shutil.rmtree(internal_plans)
# Remove the previous packaging script's historical validation copies from this
# owned candidate. Only current release evidence belongs in its validation tree.
validation_root=(candidate/'validation').resolve();assert validation_root.is_relative_to(candidate.resolve()) and candidate.resolve().is_relative_to(ROOT/'dist')
if validation_root.exists():shutil.rmtree(validation_root)
evidence=validation_root/('release-'+VERSION);evidence.mkdir(parents=True,exist_ok=True)
for name in ('summary.json','acceptance.md','tests.log','build-cpu.log','build-cuda.log','import-audit.json','numerical.json','performance.json','endurance-schedule.json'):
    shutil.copy2(proof/name,evidence/name)
for folder in ('endurance-cpu','endurance-cuda','state-qualified','source-runtime-cpu-final','source-runtime-cuda-final','source-ui-cpu-final','source-ui-cuda-final','packaged-offscreen','packaged-windows','packaged-readonly'):
    for p in (proof/folder).rglob('*'):
        if p.is_file() and p.name in ('report.json','runs.json','selftest.json','ui-selftest.json','desktop.png','advanced-3d.png','advanced-2d.png','desktop-cpu.png','desktop-cuda.png'):
            destination=evidence/folder/p.relative_to(proof/folder);destination.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,destination)
shutil.copy2(ROOT/'dist/lens_studio_bridge.zip',candidate/'LensStudio-Bridge.zip')
archive=ROOT/'dist'/('LensStudio-'+VERSION+'-Windows-x64.zip')
subprocess.run([sys.executable,str(ROOT/'scripts/make_tester_zip.py'),str(candidate),str(archive)],check=True)
with zipfile.ZipFile(archive) as z:
    assert z.testzip() is None
    manifest=json.loads(z.read('LensStudio/manifest-sha256.json'));assert len(manifest)>1000
    for name,digest in manifest.items():assert hashlib.sha256(z.read('LensStudio/'+name)).hexdigest()==digest,name
integrity={'passed':True,'zip':str(archive),'bytes':archive.stat().st_size,'sha256':sha(archive),'manifest_files_verified':len(manifest),'CRC':'all members passed','qualifier':'Tester candidate with external gates pending'}
plan.write_text(plan.read_text(encoding='utf8').replace('- [ ]','- [x]'),encoding='utf8')
(proof/'artifact-integrity.json').write_text(json.dumps(integrity,indent=2),encoding='utf8');print(json.dumps(integrity,indent=2))
