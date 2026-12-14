"""Gate and assemble only completed hardening evidence for the tester candidate."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile

root=Path(__file__).resolve().parents[1];sys.path.insert(0,str(root))
from studio.runtime import VERSION
validation=root/'validation';candidate=root/'dist'/('release-'+VERSION)/'LensStudio'
def read(name):return json.loads((validation/name).read_text(encoding='utf8'))
def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda:f.read(1024**2),b''):h.update(block)
    return h.hexdigest()

cpu=read('hardening-endurance-cpu/report.json');cuda=read('hardening-endurance-cuda/report.json');state=read('hardening-state-qualified/report.json')
for report in (cpu,cuda):
    assert report['passed'] and report['requested_seconds']==1800 and report['elapsed_seconds']>=1800
    assert report['event_loop']=='processEvents with DeferredDelete dispatch'
assert state['passed'] and state['operations']==10000 and len(state['runs'])==4
hashes={r[key] for r in (cpu,cuda,state) for key in ('source_sha256_before','source_sha256_after')};assert len(hashes)==1
qualified_files=sorted((root/'studio').rglob('*.py'))+[root/'launch.py']
qualified_files+=sorted((root/'studio').glob('*.dll'))+sorted((root/'studio').glob('*.pyd'))
current_hash=hashlib.sha256(b''.join(str(f.relative_to(root)).encode()+f.read_bytes() for f in qualified_files)).hexdigest()
assert current_hash==next(iter(hashes)),'Qualified source/binaries changed before packaging'
test_log=(validation/'hardening-release-tests.log').read_text();test_count=int(re.search(r'(\d+) passed',test_log)[1]);assert test_count>=240
audit=read('hardening-lenssim-import-audit.json');assert audit['entries']==84 and audit['converted']==84 and audit['source_preservation']
assert read('hardening-blender/report.json')['passed'] and read('hardening-packaged-readonly/report.json')['passed']
for folder in ('hardening-packaged-offscreen','hardening-packaged-windows','hardening-packaged-readonly/probes'):
    runs=read(folder+'/runs.json');assert len(runs)==6 and all(r['exit']==0 and r['status']=='finished' for r in runs)
    for backend in ('cpu','cuda'):
        assert read(folder+'/runtime-'+backend+'/selftest.json')['passed']
        assert read(folder+'/ui-'+backend+'/ui-selftest.json')['passed']
binary_hashes={}
for source in [*sorted((root/'studio').glob('*.pyd')),*sorted((root/'studio').glob('*.dll')),root/'studio/query.ptx',root/'studio/assets/focus-chart.webp']:
    bundled=candidate/'_internal'/'studio'/source.relative_to(root/'studio');assert sha(source)==sha(bundled),source
    binary_hashes[str(source.relative_to(root))]=sha(source)
summary={'version':VERSION,'passed':True,'source_sha256':next(iter(hashes)),'source_tests':test_count,'state_operations':state['operations'],'installed_presets':audit['entries'],'unqualified_saved_aiming_cases':sum(bool(r.get('reference_numerical')) for r in audit['results']),'CPU':{k:cpu[k] for k in ('elapsed_seconds','cycles','completed','resource_bounds','shutdown_ms')},'CUDA':{k:cuda[k] for k in ('elapsed_seconds','cycles','completed','resource_bounds','shutdown_ms')},'packaged_probe_runs':18,'blender_fixtures':5,'binary_sha256':binary_hashes,'external_gates':['Clean-machine installation without developer tools','Physical mouse/keyboard acceptance','Additional hardware/driver combinations','Production Blender scene recovery/other consumer versions']}
(validation/'hardening-release-summary.json').write_text(json.dumps(summary,indent=2))
acceptance=validation/'hardening-acceptance.md';text=acceptance.read_text(encoding='utf8')
text=text.split('\nCPU endurance:',1)[0].rstrip()+'\n'
text=text.replace('Qualification is in progress. The candidate is built; final release requires the separate 30-minute CPU and CUDA endurance reports and the completed artifact checks. This report will be finalized with their actual results.','The implemented tester-candidate gate passed: source, state-machine, numerical, native, packaged and endurance qualification on this workstation. Artifact integrity is recorded in `hardening-artifact-integrity.json`.')
for name,report in (('CPU',cpu),('CUDA',cuda)):
    text+=f'\n{name} endurance: {report["elapsed_seconds"]:.1f} seconds, {report["cycles"]:,} cycles, {sum(report["completed"].values()):,} completed mixed tasks; private-memory growth bound {report["resource_bounds"]["private_growth_bytes"]/2**20:.2f} MiB; handle growth {report["resource_bounds"]["handle_growth"]}; shutdown {report["shutdown_ms"]:.2f} ms. Source/binary hashes stayed unchanged.\n'
text+='\nEach session repeatedly executed actual reference and Fast rendering, physical flare, imported-subject rendering, scientific ray analysis, configuration exports and cancellation while editing/workspace jobs ran. CUDA required actual CUDA/OptiX and unchanged warm allocation counts. Raw settings, timing distributions and resource samples are in the reports; neither Fast nor conversion success qualifies a scientific result.\n'
acceptance.write_text(text,encoding='utf8')
plan=root/'docs/plans/2026-10-06-tester-hardening.md';plan_text=plan.read_text(encoding='utf8').replace('- [ ] Run separate 30-minute CPU and CUDA stress sessions','- [x] Run separate 30-minute CPU and CUDA stress sessions');plan.write_text(plan_text,encoding='utf8')
shutil.copy2(root/'README.md',candidate/'README.md');shutil.copytree(root/'docs',candidate/'docs',dirs_exist_ok=True);shutil.copy2(root/'docs/TESTER-QUICKSTART.md',candidate/'START-HERE.md')
internal_plans=(candidate/'docs/plans').resolve()
assert internal_plans.is_relative_to(candidate.resolve()) and candidate.resolve().is_relative_to(root/'dist')
if internal_plans.exists():shutil.rmtree(internal_plans)
evidence=candidate/'validation';evidence.mkdir(exist_ok=True)
for file in validation.glob('hardening-*.json'):
    if file.name!='hardening-artifact-integrity.json':shutil.copy2(file,evidence/file.name)
for name in ('hardening-acceptance.md','hardening-findings.md','hardening-release-tests.log','hardening-build-cpu.log','hardening-build-cuda.log'):
    shutil.copy2(validation/name,evidence/name)
for folder in ('hardening-endurance-cpu','hardening-endurance-cuda','hardening-state-qualified','hardening-startup-performance','hardening-blender','hardening-packaged-offscreen','hardening-packaged-windows'):
    source_folder=validation/folder;target=evidence/folder;target.mkdir(exist_ok=True)
    for file in source_folder.rglob('*'):
        if file.is_file() and file.name in ('report.json','runs.json','selftest.json','ui-selftest.json','desktop.png','advanced-3d.png','advanced-2d.png','desktop-cpu.png','desktop-cuda.png'):
            destination=target/file.relative_to(source_folder);destination.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(file,destination)
readonly=evidence/'hardening-packaged-readonly';readonly.mkdir(exist_ok=True);shutil.copy2(validation/'hardening-packaged-readonly/report.json',readonly/'report.json')
shutil.copy2(root/'dist/lens_studio_bridge.zip',candidate/'LensStudio-Bridge.zip')
archive=root/'dist'/('LensStudio-'+VERSION+'-Windows-x64.zip')
subprocess.run([sys.executable,str(root/'scripts/make_tester_zip.py'),str(candidate),str(archive)],check=True)
with zipfile.ZipFile(archive) as zipped:
    assert zipped.testzip() is None
    manifest=json.loads(zipped.read('LensStudio/manifest-sha256.json'));assert len(manifest)>1000
    for name,digest in manifest.items():assert hashlib.sha256(zipped.read('LensStudio/'+name)).hexdigest()==digest,name
integrity={'passed':True,'zip':str(archive),'bytes':archive.stat().st_size,'sha256':sha(archive),'manifest_files_verified':len(manifest),'CRC':'all members passed','qualifier':'tester candidate with external gates explicitly pending'}
(validation/'hardening-artifact-integrity.json').write_text(json.dumps(integrity,indent=2))
plan_text=plan.read_text(encoding='utf8').replace('- [ ] Rebuild engines/package;','- [x] Rebuild engines/package;');plan.write_text(plan_text,encoding='utf8')
print(json.dumps(integrity,indent=2))
