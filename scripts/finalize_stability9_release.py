"""Attach exact final-runtime evidence; create and fully read back a fresh ZIP."""
import argparse,hashlib,json,re,shutil,sys,zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from studio.release import source_manifest,qualification_ledger
from release import inventory


def read(path):return json.loads(path.read_text(encoding='utf8'))
def save(path,value):path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value,indent=2)+'\n',encoding='utf8')
def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(4*1024*1024),b''):h.update(block)
    return h.hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--package',type=Path,required=True);parser.add_argument('--archive',type=Path,required=True);args=parser.parse_args()
    package,archive=args.package.resolve(),args.archive.resolve();evidence=ROOT/'validation/stability9'
    assert package.is_relative_to(ROOT/'dist') and package.name=='LensStudio'
    assert archive.is_relative_to(ROOT/'dist') and not archive.exists()
    frozen=read(evidence/'packaged-source.json');assert frozen['passed'] and frozen['executable_sha256']==digest(package/'LensStudio.exe')
    assert frozen['source_sha256_after']==source_manifest(ROOT)['source_sha256'],'Verify frozen source again after final documentation edits'
    suites=ET.parse(evidence/'tests.xml').getroot().findall('testsuite')
    tests=sum(int(s.attrib['tests']) for s in suites);assert tests>400 and all(int(s.attrib['failures'])==int(s.attrib['errors'])==0 for s in suites)
    for item in (ROOT/'docs').rglob('*'):
        if item.is_file():target=package/item.relative_to(ROOT);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(item,target)
    shutil.copy2(ROOT/'README.md',package/'README.md')
    guide=(ROOT/'docs/TESTER-QUICKSTART.md').read_text(encoding='utf8')
    def link(m):return f'[{m[1]}](docs/{m[2]})' if (ROOT/'docs'/m[2]).is_file() else m[0]
    (package/'START-HERE.md').write_text(re.sub(r'\[([^\]]+)\]\(([^)]+)\)',link,guide),encoding='utf8')
    for item in evidence.rglob('*'):
        if item.is_file() and not any(part in ('user','test-user') or part.startswith('user-') for part in item.relative_to(evidence).parts) and item.suffix in ('.json','.png','.xml','.log') and not any(part.startswith('pytest') for part in item.parts):
            target=package/'verification'/item.relative_to(evidence);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(item,target)
    manifest=source_manifest(ROOT);sha=manifest['source_sha256'];proofs={}
    def proof(name,passed,scope,records):proofs[name]={'passed':bool(passed),'source_sha256':sha,'scope':scope,'records':records}
    proof('tests',True,f'{tests} tests against the final ABI 9 release binaries; independent physics, runtime contracts and UI regressions.', ['verification/tests.xml','verification/tests.log'])
    desktop={b:read(evidence/f'packaged-desktop-{b}/desktop.json') for b in ('vulkan','d3d11','cpu')}
    preview=read(evidence/'packaged-preview-vulkan/desktop.json');selftests=[read(evidence/f'packaged-selftest-{b}/selftest.json') for b in ('cpu','gpu')]
    for gate,b in [('desktop_cpu','cpu'),('desktop_cuda','vulkan'),('desktop_vulkan','vulkan'),('desktop_d3d11','d3d11')]:proof(gate,desktop[b]['passed'],f'Owned final packaged {b} desktop on Windows/RTX 3090; Fake Glass, selection, precision, Jitter, exports, cleanup and resource drain.',[f'verification/packaged-desktop-{b}/desktop.json'])
    startup=read(evidence/'startup/report.json');packaged_startup=read(evidence/'packaged-startup/report.json')
    assert packaged_startup['executable_sha256']==frozen['executable_sha256']
    proof('startup_recovery',startup['passed'] and packaged_startup['passed'],'Real contained graphics/compute probes, owned worker fault injection, one CPU recovery, remembered/corrupt fallback and rapid relaunch; two normal packaged launches and close; helper timeout/native failure regressions. Specific tester crash remains unconfirmed.',['verification/startup/report.json','verification/packaged-startup/report.json','verification/tests.xml'])
    proof('jitter_contracts',True,'Immutable settings/assets; parameter/goal registry, conditions, bounds, atomic structural permissions/remapping, deterministic evaluation-limited search, cancellation/checkpoint and independent validation regressions.',['verification/tests.xml','verification/jitter/baseline-comparison.json'])
    proof('optimizer_workflow',all(d['passed'] for d in desktop.values()),'Final packaged modeless workbench, contextual Help, measured objectives, validated Apply/Undo and cancellation.',['verification/packaged-desktop-vulkan/desktop.json'])
    held=read(evidence/'jitter/held-out.json');proof('jitter_model_admission',held['performance_admitted'],'Pilot remains experimental: median verified merit improvement 0%, below 15%; time to verified threshold not established. Supported predictions only rank candidates.',['verification/jitter/held-out.json','verification/jitter/corpus-audit.json'])
    renderer=read(evidence/'renderer/benchmarks.json');noise=read(evidence/'noise/report.json');flare_noise=read(evidence/'flare-noise/report.json');complex_flare=[r for r in renderer['cases'] if r['physical_models']]
    proof('complex_rendering',noise['complex_case_target_passed'] and flare_noise['passed'] and all(r['speedup']>=2 for r in complex_flare),'Matched-time physical Reference throughput/seed variance; alternating flare policies and dense accuracy on documented cases only. Footprint seed variance is deterministic; dense errors separately qualify bias. Inspect ordinary-case misses.',['verification/noise/report.json','verification/renderer/benchmarks.json','verification/flare-noise/report.json'])
    proof('accuracy',renderer['dense_accuracy_passed'],'Three refined 320x180 grid-65/refinement-2 order-2 cases against independent four-million-ray per-path/band dense bins; separate from interaction sampling.',['verification/renderer/benchmarks.json'])
    proof('flare_33ms',bool(preview['performance']) and all(r['target_33ms_passed'] for r in preview['performance']),'Final packaged 1280x720 whole-window submitted-frame p95; external WDDM load varies. Only measured cases qualify.',['verification/packaged-preview-vulkan/desktop.json'])
    proof('workflow',preview['passed'] and all(r['passed'] for r in desktop.values()),'Packaged preview restoration, focal/bokeh, desqueeze/raw export, numeric Undo/Escape and Blender lease pause/resume.',['verification/packaged-preview-vulkan/desktop.json','verification/packaged-desktop-vulkan/desktop.json'])
    proof('interchange',all(r['passed'] for r in selftests),'Packaged CPU/CUDA project/bundle, EXR, CAD STEP/DXF, PDF and prescription consumer readbacks.',['verification/packaged-selftest-cpu/selftest.json','verification/packaged-selftest-gpu/selftest.json'])
    proof('layouts',all(r['passed'] for r in desktop.values()),'Owned final packaged screenshots and UI layout regressions; physical tester acceptance remains external.',['verification/packaged-desktop-vulkan/jitter-workbench.png','verification/packaged-desktop-vulkan/fake-glass-selected.png'])
    proof('packaged',frozen['passed'] and preview['passed'] and all(r['passed'] for r in selftests) and all(r['passed'] for r in desktop.values()),f"{len(frozen['modules'])} runtime modules plus native binaries, PTX, shader bundles and all assets match current source; final runtime probes pass.",['verification/packaged-source.json'])
    save(evidence/'final-proofs.json',proofs)
    save(package/'verification/final-proofs.json',proofs)
    save(package/'verification/README.json',{'source_sha256':sha,'tests':tests,'runtime_modules':len(frozen['modules']),'results':'../docs/stability9-results.md','external_gates':'Affected tester/clean machine, CPU-only/lower-memory GPUs, other drivers and production Blender. ML admission and any measured performance misses remain failed.'})
    manifest_path=package/'release-manifest.json';manifest_path.unlink(missing_ok=True)
    payload=inventory(package);payload['excludes']=['release-manifest.json']
    save(manifest_path,{'manifest':manifest,'qualification':qualification_ledger(proofs),'package':payload,'archive_note':'Adjacent ZIP verification records exact archive identity and full member readback, including this manifest.'})
    paths=sorted(p for p in package.rglob('*') if p.is_file());expected={f'LensStudio/{p.relative_to(package).as_posix()}':digest(p) for p in paths}
    with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for path in paths:z.write(path,f'LensStudio/{path.relative_to(package).as_posix()}')
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None and len(z.namelist())==len(expected) and set(z.namelist())==set(expected)
        for name,wanted in expected.items():
            h=hashlib.sha256()
            with z.open(name) as stream:
                for block in iter(lambda:stream.read(4*1024*1024),b''):h.update(block)
            assert h.hexdigest()==wanted,name
    assert source_manifest(ROOT)['source_sha256']==sha,'Source changed during finalization'
    proof('archive',True,'Every final member passes full CRC and SHA-256 readback against the exact packaged payload. Embedded archive gate stays pending to avoid a self-hash.',['archive'])
    result={'passed':True,'archive':str(archive),'archive_sha256':digest(archive),'archive_bytes':archive.stat().st_size,'files':len(expected),'qualification':qualification_ledger(proofs),'member_sha256':expected}
    save(evidence/'archive.json',result);save(archive.with_suffix('.zip.verification.json'),result)
    print(json.dumps({k:result[k] for k in ('passed','archive','archive_sha256','archive_bytes','files')},indent=2));print('release_ready:',result['qualification']['release_ready'])


if __name__=='__main__':main()
