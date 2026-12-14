"""Publish 0.6.3 only from current, completed workstation qualification."""
import hashlib
import json
from pathlib import Path
import posixpath
import re
import shutil
import subprocess
import sys
import zipfile
from urllib.parse import unquote

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from studio.runtime import VERSION
from qualify_release063 import source_hash
assert VERSION=='0.6.3'
proof=ROOT/'validation/release-0.6.3';candidate=ROOT/'dist/release-0.6.3/LensStudio'


def read(path):return json.loads((proof/path).read_text(encoding='utf-8-sig'))
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def bounded_remove(path):
    path=path.resolve();assert path.is_relative_to(candidate.resolve()) and candidate.resolve().is_relative_to(ROOT/'dist')
    if path.exists():shutil.rmtree(path)


source=source_hash()
cpu=read('endurance-cpu/report.json');cuda=read('endurance-cuda/report.json');state=read('state-qualified/report.json')
perf=read('performance.json');numeric=read('numerical.json');accuracy=read('accuracy.json');audit=read('lenssim-import-audit.json')
for r in (cpu,cuda,state,perf,numeric,accuracy,read('tests-proof.json')):
    assert r['passed'] and r['source_sha256_before']==r['source_sha256_after']==source
assert audit['source_sha256_before']==audit['source_sha256_after']==source
for r in (cpu,cuda):
    assert r['requested_seconds']==1800 and r['elapsed_seconds']>=1800
    assert r['event_loop']=='processEvents with DeferredDelete dispatch'
assert cuda['gpu_warmup']['maximum_ray_batch']==8192
assert cuda['gpu_warmup']['stats']['allocations']==cuda['telemetry'][-1]['gpu']['allocations']
assert state['operations']==10000 and len(state['runs'])==4
tests=(proof/'tests.log').read_text(encoding='utf-8-sig')
assert not re.search(r'\d+ (failed|error)',tests)
test_count=int(re.search(r'(\d+) passed',tests)[1]);assert test_count>=289
assert audit['entries']==audit['converted']==84 and audit['source_preservation'] and audit['all_wavelengths']
assert all(len(r['wavelength_outcomes'])==3 for r in audit['results'])
assert len(numeric['recovered_targets'])==20 and len(accuracy['rows'])==54
assert all(r['physical_stop_status']!=0 or r['physical_stop_residual_mm']<1e-8 for r in numeric['recovered_targets'])
assert all(perf['workspaces'][b]['samples']>=200 and perf['workspaces'][b]['p95_ms']<=50 for b in ('cpu','cuda'))
assert all(perf['input'][b]['samples']>=100 and perf['input'][b]['p95_ms']<=50 for b in ('cpu','cuda'))
assert all(r['cached']['p95_ms']<=33 for r in perf['fast'].values())
for b in ('cpu','cuda'):
    assert perf['cancellation'][b]['p95_ms']<=50
    for kind,file in (('runtime','selftest.json'),('ui','ui-selftest.json')):assert read(f'source-{kind}-{b}-final/{file}')['passed']
for folder in ('packaged-offscreen','packaged-windows','packaged-readonly/probes'):
    runs=read(folder+'/runs.json');assert len(runs)==6 and all(r['exit']==0 and r['status']=='finished' for r in runs)
    for b in ('cpu','cuda'):
        assert read(folder+'/runtime-'+b+'/selftest.json')['passed']
        assert read(folder+'/ui-'+b+'/ui-selftest.json')['passed']
assert read('packaged-readonly/report.json')['passed']
previous=ROOT/'dist/LensStudio-0.6.2-Windows-x64.zip'
assert sha(previous)=='93dc69dfa20b62993cbe07b3150cb6fa8daa7afbbe42eb6a3b6e3d3f8092cf1a'
binary={}
for p in [*sorted((ROOT/'studio').glob('*.pyd')),*sorted((ROOT/'studio').glob('*.dll')),ROOT/'studio/query.ptx',ROOT/'studio/assets/focus-chart.webp']:
    bundled=candidate/'_internal/studio'/p.relative_to(ROOT/'studio');assert sha(p)==sha(bundled),str(p)
    binary[str(p.relative_to(ROOT))]=sha(p)
unknown=sum(r['aim_status']!=0 for r in numeric['prior_unknown_targets'])
numeric_presets=[r['name'] for r in audit['results'] if any(w['numerical'] for w in r['wavelength_outcomes'])]
blank_presets=[r['name'] for r in audit['results'] if not r['reference_nonblank']]
summary={'version':VERSION,'passed':True,'source_sha256':source,'source_tests':test_count,
    'state_operations':10000,'installed_presets':84,'retained_recovered_targets':20,
    'prior_unknown_targets_rechecked':len(numeric['prior_unknown_targets']),'remaining_unknown_targets':unknown,
    'reference_numerical_presets':numeric_presets,'reference_nonblank_check_failures':blank_presets,
    'fast_comparison_rows':54,'performance':{k:perf[k] for k in ('reference','diffraction','fast','input','workspaces','cancellation')},
    'CPU':{k:cpu[k] for k in ('elapsed_seconds','cycles','completed','resource_bounds','shutdown_ms')},
    'CUDA':{k:cuda[k] for k in ('elapsed_seconds','cycles','completed','resource_bounds','shutdown_ms')},
    'packaged_probe_runs':18,'endurance_schedule':read('endurance-schedule.json'),'binary_sha256':binary,
    'external_gates':['Clean-machine extraction/launch without developer tools','Physical mouse/keyboard acceptance','Additional hardware/driver combinations','Other consumer/production Blender scenes']}
(proof/'summary.json').write_text(json.dumps(summary,indent=2),encoding='utf8')
text=f'''# Lens Studio 0.6.3 tester qualification

The development-workstation tester gate passed: {test_count} source tests, 84 preserved imports at three wavelengths, 54 independent Fast/reference comparisons, 10,000 editing operations, separate 30-minute CPU/CUDA sessions and 18 packaged runtime/UI/launch probes. Relevant production source and binaries stayed unchanged. Artifact integrity is recorded beside this report.

## Behavior and compatibility

The default reference image sampler traces sensor-side solid-angle directions through the complete prescription and absorbing barrel. Conservative aperture bounds, cached proposals with 5% uniform support, complete PDFs, sensor cosine, transmission and refractive-index weighting apply to built-in and mesh scenes. Images report relative irradiance. Display/PNG exposure is explicit; EXR remains linear. Calibrated radiometry remains a separate enabled calculation requiring actual source/sensor data. Legacy stop sampling is an optional built-in comparison setting.

Shared FP64 intersections use analytic conic/cylinder branches and ordered outward-rounded asphere intervals. Singular/tangent/uncertain paths remain diagnostics. Scientific aiming uses implicit derivatives, damped steps and independent reachable seeds, validates physical branches and reports multiple transmitted solutions as ambiguity. Requested stop targets remain unchanged; finite seed coverage is not a proof of global uniqueness or impossibility. The first-party witness whose valid branch was previously unreachable is now recovered, and competing clipped/ambiguous paths have dedicated regressions. Twenty older recovered targets remain within 1e-8 mm residual; their physical clipping outcomes are recorded separately.

Fast remains an estimate. Its 13x9 grid uses pupil-edge pilots followed by weighted 13-point quadrature: 23,985 calibration traces per wavelength. Very narrow/disconnected pupil lobes can escape calibration. Cached updates do not trace per image pixel. Scientific calculations never consume Fast results. Cooperative batches target 8 ms and check cancellation between batches; individual native rays are not preempted. CUDA contexts own priority streams and reusable buffers. Wave aiming/tracing also receive cancellation tokens.

Motion reports separate the current conditional axial restrictions from their union across zoom. Original factors and LUTs are preserved. Rotary/transverse poses and linked expressions use runtime validation instead of an axial certificate. Invalid edits retain the last valid pose. Existing stale-result/export and job ownership checks remain active.

Schema 4 is preserved. Native ABI 6 rejects incompatible binaries; the centrally defined stride 33 and twelve asphere coefficients remain. CPU/CUDA engines were rebuilt together. The 0.6.2 archive is unchanged.

Lens Sim coincident stop ordering follows the indexed source element: after its rear interface and before the next front interface. This repaired the blank 1000 mm Olympus imported preview without moving vertices or changing original files. Existing saved native prescriptions/library copies keep their order; re-import the source for the corrected conversion. Backward admissible spherical roots now produce explicit sequential-order diagnostics instead of physical misses.

Scientific success also requires an independent residual on the actual clear-cap path. When clipping changes the selected asphere root, a surviving path hitting different stop coordinates is unknown instead of success or ambiguity. Initial forward aiming shares this check between CPU and CUDA. Windows atomic publication retries transient access/sharing/lock errors for at most 0.5 seconds, with cancellation and export rollback preserved. Persistent denial and other I/O errors still fail visibly.

## Limits that remain visible

Of {len(numeric['prior_unknown_targets'])} saved 0.6.2 unknown scientific stop targets rechecked without moving them, {unknown} remain unresolved. Direct image sampling removes dependence on solving those targets; it does not count as repairing them. These scientific results remain unqualified.

Reference numerical outcomes remain in {len(numeric_presets)} imported prescriptions: {', '.join(numeric_presets) or 'none'}. Detailed ray/surface outcomes and invalid motion configurations are included in lenssim-import-audit.json. Nonblank reference threshold failures: {', '.join(blank_presets) or 'none'}. Such records are reported rather than silently changing third-party prescriptions or treating numerical errors as physical darkness.

External acceptance remains pending: clean-machine launch, physical input, other GPUs/drivers and additional production Blender scenes. Packaged probes run on the development workstation with System32-only PATH and isolated local state; read-only application-directory writes were actually denied. Native Blender/scene behavior from earlier releases is historical evidence, not newly qualified by these probes. This is a tester candidate, not manufacturing or scientific certification.

## Measured results

Reference medians use 11 paired complete 320x213 frames against preserved 0.6.2 binaries on this workstation. Sampling/PDF and intensity models differ; these are observed frame-time comparisons, not equal-noise speed claims. Other projects also used the host during qualification.

| Fixture/backend | 0.6.2 ms | 0.6.3 ms | Observed speedup |
|---|---:|---:|---:|
'''
for name,r in perf['reference'].items():text+=f'| {name} | {r["baseline_0.6.2_median_ms"]:.2f} | {r["new_median_ms"]:.2f} | {r["speedup"]:.2f}x |\n'
wave=perf['diffraction'];text+=f'\nCUDA Huygens quadrature: {wave["baseline_0.6.2_median_ms"]:.2f} ms to {wave["new_median_ms"]:.2f} ms ({wave["speedup"]:.2f}x), five paired runs, {wave["pupil_points"]} pupil points and {wave["image_points"]} image points. FP64 quadrature is unchanged; tree summation changes addition order.\n'
text+='\nCached Fast p95: '+', '.join(f'{n} {r["cached"]["p95_ms"]:.2f} ms (cold {r["cold_ms"]:.2f} ms)' for n,r in perf['fast'].items())+'.\n\n'
text+='Workspace p95 under active reference rendering: '+', '.join(f'{b.upper()} {perf["workspaces"][b]["p95_ms"]:.2f} ms' for b in ('cpu','cuda'))+'. Cancellation p95 on the failure-heavy asphere fixture: '+', '.join(f'{b.upper()} {perf["cancellation"][b]["p95_ms"]:.2f} ms' for b in ('cpu','cuda'))+'.\n\n'
text+=f'Fast comparison maxima across 54 field/wavelength/configuration rows: throughput error {max(r["throughput_relative_error"] for r in accuracy["rows"])*100:.2f}%, RMS blur error {max(r["blur_relative_error"] for r in accuracy["rows"])*100:.2f}%, mapping error {max(r["mapping_error_mm"] for r in accuracy["rows"]):.3f} mm. These selected defocused fixtures establish empirical regression envelopes, not universal accuracy bounds.\n\n'
text+=read('endurance-schedule.json')['method']+'\n'
for name,r in (('CPU',cpu),('CUDA',cuda)):
    text+=f'\n{name}: {r["elapsed_seconds"]:.1f} seconds, {r["cycles"]:,} cycles, {sum(r["completed"].values()):,} mixed tasks; private-memory growth {r["resource_bounds"]["private_growth_bytes"]/2**20:.2f} MiB; handle growth {r["resource_bounds"]["handle_growth"]}; shutdown {r["shutdown_ms"]:.2f} ms.\n'
(proof/'acceptance.md').write_text(text,encoding='utf8')
shutil.copy2(ROOT/'README.md',candidate/'README.md');shutil.copytree(ROOT/'docs',candidate/'docs',dirs_exist_ok=True)
quickstart=(ROOT/'docs/TESTER-QUICKSTART.md').read_text(encoding='utf8').replace('(responsive-designer.md)','(docs/responsive-designer.md)')
(candidate/'START-HERE.md').write_text(quickstart,encoding='utf8')
bounded_remove(candidate/'docs/plans');bounded_remove(candidate/'validation')
shutil.copytree(ROOT/'validation/reference',candidate/'validation/reference')
evidence=candidate/'validation/release-0.6.3';evidence.mkdir(parents=True)
for name in ('summary.json','acceptance.md','review.md','tests.log','tests-proof.json','native-cpu-build.log','native-gpu-build-final.log','lenssim-import-audit.json','numerical.json','accuracy.json','performance.json','endurance-schedule.json'):
    shutil.copy2(proof/name,evidence/name)
for folder in ('endurance-cpu','endurance-cuda','state-qualified','source-runtime-cpu-final','source-runtime-cuda-final','source-ui-cpu-final','source-ui-cuda-final','packaged-offscreen','packaged-windows','packaged-readonly'):
    for p in (proof/folder).rglob('*'):
        if p.is_file() and p.name in ('report.json','runs.json','selftest.json','ui-selftest.json','desktop.png','advanced-3d.png','advanced-2d.png','desktop-cpu.png','desktop-cuda.png'):
            destination=evidence/folder/p.relative_to(proof/folder);destination.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(p,destination)
shutil.copy2(ROOT/'dist/lens_studio_bridge.zip',candidate/'LensStudio-Bridge.zip')
archive=ROOT/'dist/LensStudio-0.6.3-Windows-x64.zip'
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
    link_report={'passed':not missing,'documents':documents,'local_links_checked':links,'missing':missing}
    (proof/'documentation-links.json').write_text(json.dumps(link_report,indent=2),encoding='utf8')
    assert link_report['passed'],missing
integrity={'passed':True,'zip':str(archive),'bytes':archive.stat().st_size,'sha256':sha(archive),'manifest_files_verified':len(manifest),'CRC':'all members passed','documentation':link_report,'qualifier':'Tester candidate with external gates pending'}
(proof/'artifact-integrity.json').write_text(json.dumps(integrity,indent=2),encoding='utf8');print(json.dumps(integrity,indent=2))
plan=ROOT/'docs/plans/2026-10-06-0.6.3-reliable-preview.md'
plan.write_text(plan.read_text(encoding='utf8').replace('- [ ]','- [x]'),encoding='utf8')
(proof/'in-progress.json').write_text(json.dumps({'status':'Complete','source_sha256':source,'active_endurance_sessions':[],'artifact':integrity},indent=2),encoding='utf8')
