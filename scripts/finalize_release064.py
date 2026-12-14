"""Publish the tester candidate only after current workstation qualification."""
import hashlib,json,posixpath,re,shutil,subprocess,sys,zipfile
from pathlib import Path
from urllib.parse import unquote
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from studio.runtime import VERSION
from qualify_release063 import source_hash
assert VERSION=='0.6.4'
proof=ROOT/'validation/release-0.6.4';candidate=ROOT/'dist/release-0.6.4/LensStudio'
def read(name):return json.loads((proof/name).read_text(encoding='utf-8-sig'))
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()

source=source_hash();cpu=read('endurance-cpu/report.json');cuda=read('endurance-cuda/report.json')
state=read('state-qualified/report.json');perf=read('performance.json');workflow=read('workflow.json')
audit=read('lenssim-import-audit.json');cases=read('scientific-cases.json');forward=read('forward-audit.json')
numeric=read('numerical.json');accuracy=read('accuracy.json');tests=read('tests-proof.json')
physical=read('physical-stress.json')
ancestry=read('live-pause-provenance.json');viewport=read('live-viewport/report.json');viewport_gpu=read('live-viewport-cuda/report.json')
frozen_source=read('packaged-source.json')
assert frozen_source['passed'] and frozen_source['source_sha256_before']==frozen_source['source_sha256_after']==source
assert frozen_source['executable_sha256']==sha(candidate/'LensStudio.exe')
assert ancestry['passed'] and ancestry['exact_original_source_reconstructed']
assert ancestry['source_sha256_before']==ancestry['source_sha256_after']==source
# Reuse long optical qualification only after exact source ancestry verification.
for name,digest in ancestry['unchanged_file_sha256'].items():assert sha(ROOT/name)==digest,name
for row in (cpu,cuda,perf,audit,cases,forward,numeric,accuracy,physical):
    assert row.get('passed',True) and row['source_sha256_before']==row['source_sha256_after']==ancestry['retained_optical_qualification_source']
for row in (state,workflow,tests,viewport,viewport_gpu):
    assert row.get('passed',True) and row['source_sha256_before']==row['source_sha256_after']==source
assert tests['passed_tests']>=330 and tests['returncode']==0
assert viewport['blender']['gui'] and viewport_gpu['blender']['gui']
assert viewport['blender']['companion_version']==[0,1,1] and len(viewport['rows'])==len(viewport_gpu['rows'])==7
assert viewport_gpu['studio_backend']=='CUDA / NVIDIA' and viewport_gpu['blender']['cycles_device']=='GPU'
for row in (viewport,viewport_gpu):assert row['rows'][5]['fast_mode'] is False
assert state['operations']==10000 and len(state['runs'])==4
for row in (cpu,cuda):assert row['requested_seconds']==1800 and row['elapsed_seconds']>=1800
assert cuda['gpu_warmup']['maximum_ray_batch']==8192
assert cuda['telemetry'][-1]['gpu']['allocations']==cuda['gpu_warmup']['stats']['allocations']
assert audit['entries']==audit['converted']==84 and audit['source_preservation'] and audit['all_wavelengths']
assert len(cases['rows'])==243 and cases['source_preservation'] and forward['source_preservation']
assert len(forward['rows'])==53 and len(forward['warning_prescriptions'])==5
assert len(numeric['recovered_targets'])==20 and len(accuracy['rows'])==54
assert len(physical['rows'])==64 and sum(row['ray_count'] for row in physical['rows'])==8192
accelerated_defaults=('Studio singlet / CUDA','Double Gauss study / CUDA','Zoom study / CUDA',
                      'Textured scene / CUDA OptiX','Scene visibility / CPU BVH','Physical trace / compiled CPU')
for name in accelerated_defaults:assert perf['rows'][name]['default_acceleration_gate'],name
for name,row in perf['rows'].items():
    if ' / Fast ' in name:assert row['passed_33ms'],name
for backend in ('cpu','cuda'):
    row=workflow['rows'][backend]
    assert row['workspaces']['p95_ms']<50 and row['input']['p95_ms']<50 and row['cancellation']['p95_ms']<25
    for kind,name in (('runtime','selftest.json'),('ui','ui-selftest.json')):assert read(f'source-{kind}-{backend}/{name}')['passed']
for folder in ('packaged-offscreen','packaged-windows','packaged-readonly/probes'):
    runs=read(folder+'/runs.json');assert len(runs)==6 and all(r['exit']==0 and r['status']=='finished' for r in runs)
    for backend in ('cpu','cuda'):
        assert read(folder+'/runtime-'+backend+'/selftest.json')['passed']
        assert read(folder+'/ui-'+backend+'/ui-selftest.json')['passed']
assert read('packaged-readonly/report.json')['passed']
preserved={'0.6.2':'93dc69dfa20b62993cbe07b3150cb6fa8daa7afbbe42eb6a3b6e3d3f8092cf1a',
           '0.6.3':'43855ede890106bb88a2d9c1fefeef3dbfeabff24d76356084ae8609ac1f98d4'}
for version,digest in preserved.items():assert sha(ROOT/f'dist/LensStudio-{version}-Windows-x64.zip')==digest
binary={}
for path in [*sorted((ROOT/'studio').glob('*.pyd')),*sorted((ROOT/'studio').glob('*.dll')),ROOT/'studio/query.ptx',ROOT/'studio/assets/focus-chart.webp']:
    bundled=candidate/'_internal/studio'/path.relative_to(ROOT/'studio');assert sha(path)==sha(bundled),str(path)
    binary[str(path.relative_to(ROOT))]=sha(path)
unknown=sum(row['classification']!='verified_stop_hit' for row in cases['rows'])
summary={'version':VERSION,'passed':True,'source_sha256':source,'source_tests':tests['passed_tests'],
         'installed_presets':84,'state_operations':10000,'scientific_case_counts':cases['counts'],
         'remaining_unqualified_historical_targets':unknown,'accuracy_rows':54,'binary_sha256':binary,
         'physical_stress_cases':64,'physical_stress_rays':8192,
         'live_viewport':{'CPU':viewport,'CUDA':viewport_gpu},'qualification_provenance':ancestry,
         'performance':perf['rows'],'workflow':workflow['rows'],
         'CPU':{k:cpu[k] for k in ('elapsed_seconds','cycles','completed','resource_bounds','shutdown_ms')},
         'CUDA':{k:cuda[k] for k in ('elapsed_seconds','cycles','completed','resource_bounds','shutdown_ms')},
         'packaged_probe_runs':18,'preserved_packages':preserved,
         'external_gates':['Clean machine without developer tools','Physical mouse/keyboard acceptance','Lower-memory RTX GPUs and additional drivers','Additional production Blender scenes']}
(proof/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf8')
text=f'''# Lens Studio 0.6.4 tester qualification

The development-workstation gate passed: {tests['passed_tests']} source tests,
84 preserved imports at every configured wavelength, 54 independent Fast/reference
comparisons, 10,000 editing operations, full 30-minute CPU and CUDA sessions,
and 18 rebuilt packaged runtime/UI/launch probes. Relevant source and binaries
stayed unchanged during each qualification run. The live viewport pause followed
the long optical qualification. Exact reconstruction of the prior source hash
proves all native/optical engines and scientific regressions remain identical;
live-pause-provenance.json lists their unchanged file hashes. Current full
regressions, editing/workflow/source probes, real Blender GUI mode transitions
and rebuilt packaged probes qualify the final UI and companion. Schema 4 remains compatible;
native CPU/CUDA and scene PTX use ABI 7. Both older tester ZIPs are unchanged.

## Scientific scope

The actual later-clear-cap branch witness is recovered and its implicit
derivatives match independent finite differences. Twenty older recovered
targets remain within the existing residual limits. The complete historical
corpus retains original sources and all 243 targets. {unknown} remain unqualified;
their affected calculations report explicit failure. Finite indexed or bounded
surface searches do not prove impossibility, global coverage or uniqueness.
The independent Decimal verifier checks supplied paths rather than certifying
which physical intersection is first. The five original backward warning
prescriptions and completed path prefixes are replayed separately.

Forward operations are audited separately on 53 affected prescriptions. Wave
completion still requires the reported sampling and convergence qualification.
Original source files, converted snapshots and raw analysis runs stay in local
audit staging and are excluded from this package. Per-item public diagnostics
appear in scientific-cases.json and forward-audit.json.

## Acceleration and limits

The comparisons below alternate complete jobs against preserved 0.6.3 code and
binaries with identical samples, precision, units and physical settings on an
RTX 3090. Full jobs include transfers and shading. Optical tracing and physical
transport retain FP64; illustrative OptiX triangle visibility retains its
existing float precision. Compiled CPU physical transport remains automatic
because it outperformed CUDA on these bundles. Explicit CUDA transport and
complex wave quadrature remain available. CPU FFT is retained; CUDA graphs
are not enabled. Fast remains an estimate and cannot qualify scientific results.
An additional seeded 64-case/8192-ray stress run varies 1-8 absorbing coating
layers, source polarization, wavelength, poses, zoom, reverse and reflection
paths. Compiled CPU and CUDA transport match independent Python transport within
5e-11 absolute/relative tolerance on those cases.

| Job | 0.6.3 median ms | 0.6.4 median ms | Speedup |
|---|---:|---:|---:|
'''
for name,row in perf['rows'].items():
    if 'baseline_median_ms' in row:text+=f'| {name} | {row["baseline_median_ms"]:.2f} | {row["new_median_ms"]:.2f} | {row["speedup"]:.2f}x |\n'
text+='\nFast cold calibration clears both sampling caches for each backend; cached updates are measured separately.\n\n'
for name,row in perf['rows'].items():
    if ' / Fast ' in name:text+=f'- {name}: cold {row["cold_calibration_ms"]:.1f} ms; cached p95 {row["cached_p95_ms"]:.2f} ms.\n'
text+='\nActual Qt workspace and input events are measured during reference rendering. Cancellation begins after native batch entry; kernels are not preempted.\n\n'
for backend,row in workflow['rows'].items():text+=f'- {backend.upper()}: workspace p95 {row["workspaces"]["p95_ms"]:.2f} ms; input p95 {row["input"]["p95_ms"]:.2f} ms; cancellation p95 {row["cancellation"]["p95_ms"]:.2f} ms.\n'
text+='\n## Live Blender viewport\n\nCompanion 0.1.1 automatically pauses the built-in image preview, Fast calibration and flare while a connected Lens Sim viewport is Rendered. The last image remains visible; edits and explicit scientific analyses continue. Solid/Material Preview, disconnect and heartbeat expiry resume the current design. Factory-startup hidden GUI Blender with actual Cycles/Lens Sim and Studio Qt/HTTP integration passed repeated mode changes and live edits on CPU and CUDA/OptiX. Older companions require updating for viewport reporting.\n'
text+='\n## Endurance and packaging\n\n'+read('endurance-schedule.json')['method']+'\n\n'
for name,row in (('CPU',cpu),('CUDA',cuda)):
    text+=f'- {name}: {row["elapsed_seconds"]:.1f} seconds, {row["cycles"]:,} cycles; private-memory growth {row["resource_bounds"]["private_growth_bytes"]/2**20:.2f} MiB; handle growth {row["resource_bounds"]["handle_growth"]}; shutdown {row["shutdown_ms"]:.2f} ms.\n'
text+='''
Packaged probes used isolated user state and System32-only PATH on both offscreen
and Windows Qt platforms. Read-only directory probes actually denied writes.
They exercised real CPU/CUDA/OptiX rendering and UI self-tests, not import-only
smoke tests. Review repairs and regression details are in review.md.

External clean-machine launch, physical input, lower-memory GPUs/other drivers
and additional production Blender scenes remain pending. This is a tester
candidate, not scientific or manufacturing certification.
'''
(proof/'acceptance.md').write_text(text,encoding='utf8')
work=ROOT/'docs/scientific-acceleration-work.md'
work.write_text(work.read_text(encoding='utf8').replace('- [ ] Full regressions/imports, packaged actual renders, endurance and documentation.','- [x] Full regressions/imports, packaged actual renders, endurance and documentation.'),encoding='utf8')
shutil.copy2(ROOT/'README.md',candidate/'README.md');shutil.copytree(ROOT/'docs',candidate/'docs',dirs_exist_ok=True)
(candidate/'START-HERE.md').write_text((ROOT/'docs/TESTER-QUICKSTART.md').read_text(encoding='utf8').replace('(responsive-designer.md)','(docs/responsive-designer.md)'),encoding='utf8')
evidence=candidate/'validation/release-0.6.4';evidence.mkdir(parents=True,exist_ok=True)
for name in ('summary.json','acceptance.md','review.md','tests.log','tests-proof.json','native-cpu-build.log','native-gpu-build.log','lenssim-import-audit.json','scientific-cases.json','forward-audit.json','numerical.json','accuracy.json','physical-stress.json','performance.json','workflow.json','endurance-schedule.json','live-pause-provenance.json','packaged-source.json'):
    shutil.copy2(proof/name,evidence/name)
for folder in ('endurance-cpu','endurance-cuda','state-qualified','source-runtime-cpu','source-runtime-cuda','source-ui-cpu','source-ui-cuda','packaged-offscreen','packaged-windows','packaged-readonly','live-viewport','live-viewport-cuda'):
    for path in (proof/folder).rglob('*'):
        if path.is_file() and path.name in ('report.json','runs.json','selftest.json','ui-selftest.json','desktop.png','advanced-3d.png','advanced-2d.png','desktop-cpu.png','desktop-cuda.png'):
            target=evidence/folder/path.relative_to(proof/folder);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(path,target)
shutil.copy2(ROOT/'dist/lens_studio_bridge.zip',candidate/'LensStudio-Bridge.zip')
with zipfile.ZipFile(candidate/'LensStudio-Bridge.zip') as bridge_archive:
    assert bridge_archive.read('lens_studio_bridge/__init__.py')==(ROOT/'blender_addon/lens_studio_bridge/__init__.py').read_bytes()
# Keep supporting historical reports linked by the retained design documents.
historical=candidate/'validation/release-0.6.3';historical.mkdir(parents=True,exist_ok=True)
for name in ('tests.log','accuracy.json','acceptance.md','lenssim-import-audit.json','performance.json'):
    shutil.copy2(ROOT/'validation/release-0.6.3'/name,historical/name)
archive=ROOT/'dist/LensStudio-0.6.4-Windows-x64.zip'
subprocess.run([sys.executable,str(ROOT/'scripts/make_tester_zip.py'),str(candidate),str(archive)],check=True)
with zipfile.ZipFile(archive) as z:
    assert z.testzip() is None
    manifest=json.loads(z.read('LensStudio/manifest-sha256.json'));assert len(manifest)>1000
    for name,digest in manifest.items():assert hashlib.sha256(z.read('LensStudio/'+name)).hexdigest()==digest,name
    names=set(z.namelist());missing=[];links=0;documents=0
    for name in sorted(names):
        if name not in ('LensStudio/README.md','LensStudio/START-HERE.md') and not (name.startswith('LensStudio/docs/') and name.endswith('.md')):continue
        documents+=1
        for target in re.findall(r'\]\(([^)]+)\)',z.read(name).decode('utf8')):
            target=target.strip().strip('<>')
            if re.match(r'^[a-zA-Z][a-zA-Z0-9+.-]*:',target) or target.startswith('#'):continue
            target=unquote(target.split('#')[0]);links+=1
            if posixpath.normpath(posixpath.join(posixpath.dirname(name),target)) not in names:missing.append({'document':name,'target':target})
    assert not missing,missing
integrity={'passed':True,'zip':str(archive),'bytes':archive.stat().st_size,'sha256':sha(archive),'manifest_files_verified':len(manifest),'CRC':'all members passed','documentation':{'documents':documents,'links':links,'missing':missing},'qualifier':'Tester candidate; external gates pending'}
(proof/'artifact-integrity.json').write_text(json.dumps(integrity,indent=2),encoding='utf8');print(json.dumps(integrity,indent=2))
(proof/'in-progress.json').write_text(json.dumps({'status':'Complete','source_sha256':source,'active_endurance_sessions':[],'artifact':integrity},indent=2),encoding='utf8')
