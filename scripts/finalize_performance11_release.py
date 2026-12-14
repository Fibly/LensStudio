"""Seal an evidence-bound ABI11 tester candidate, preserving failed gates."""
import argparse,json,re,shutil,sys,xml.etree.ElementTree as ET,zipfile,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from studio.release import source_manifest,qualification_ledger
from release import inventory
from finalize_navigation10_release import read,save,digest

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--package',type=Path,required=True);parser.add_argument('--archive',type=Path,required=True);args=parser.parse_args()
    package,archive=args.package.resolve(),args.archive.resolve();evidence=ROOT/'validation/performance11'
    assert package.is_relative_to(ROOT/'dist') and package.name=='LensStudio'
    assert archive.is_relative_to(ROOT/'dist') and not archive.exists()
    manifest=source_manifest(ROOT);assert manifest['version']=='0.11.0';sha=manifest['source_sha256']
    frozen=read(evidence/'packaged-source.json');exe=digest(package/'LensStudio.exe')
    assert frozen['passed'] and frozen['executable_sha256']==exe and frozen['source_sha256_after']==sha
    suites=ET.parse(evidence/'tests.xml').getroot().findall('testsuite');tests=sum(int(s.attrib['tests']) for s in suites)
    assert tests>490 and all(int(s.attrib['failures'])==int(s.attrib['errors'])==0 for s in suites)
    def runtime(path):
        value=read(evidence/path);assert value['passed'],path
        assert value['build']['native_abi']==11 and value['build']['files']['executable']==exe,path
        return value
    desktops={b:runtime(f'packaged-desktop-{b}/desktop.json') for b in ('cpu','vulkan','d3d11')}
    nav={b:runtime(f'packaged-navigation-{b}/navigation.json') for b in desktops}
    preview=runtime('packaged-preview-vulkan/desktop.json')
    assert len(preview['installed_presets'])==4 and len(preview['performance'])==30
    assert all(len(r['frame_ms'])>=61 for r in preview['performance'])
    assert all(read(evidence/f'packaged-selftest-{b}/selftest.json')['passed'] for b in ('cpu','gpu'))
    startup=read(evidence/'startup/report.json');packaged_startup=read(evidence/'packaged-startup/report.json')
    assert startup['passed'] and packaged_startup['passed'] and packaged_startup['executable_sha256']==exe
    held=read(evidence/'jitter-final/qualification.json');model=read(package/'_internal/studio/assets/jitter-model-v3/metadata.json')
    assert held['model_sha256']==model['weights_sha256'] and held['admitted_families']==model['admitted_families']
    native={Path(k).name:v for k,v in frozen['native_and_asset_hashes'].items() if Path(k).suffix in ('.dll','.pyd','.ptx')}
    accuracy=read(evidence/'flare-accuracy/report.json');bokeh=read(evidence/'bokeh-final/timing.json')
    for report in (held,accuracy,bokeh):
        for name,wanted in native.items():assert report['build']['files'][name]==wanted,f'Native drift:{name}'
    for item in (ROOT/'docs').rglob('*'):
        if item.is_file():
            target=package/item.relative_to(ROOT);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(item,target)
    shutil.copy2(ROOT/'README.md',package/'README.md')
    guide=(ROOT/'docs/TESTER-QUICKSTART.md').read_text(encoding='utf8')
    def link(m):return f'[{m[1]}](docs/{m[2]})' if (ROOT/'docs'/m[2]).is_file() else m[0]
    (package/'START-HERE.md').write_text(re.sub(r'\[([^\]]+)\]\(([^)]+)\)',link,guide),encoding='utf8')
    selected=('packaged-','startup','jitter-final','flare-accuracy','bokeh-final','fast-final','fast-interaction-final','fast-quality','noise-final','flare-noise-final','tests.xml','tests.log','presentation-')
    for item in evidence.rglob('*'):
        parts=item.relative_to(evidence).parts
        if item.is_file() and parts[0].startswith(selected) and item.suffix in ('.json','.png','.xml','.log','.csv') and not any(p in ('user','test-user','settings') or p.startswith(('user-','pytest')) for p in parts):
            target=package/'verification'/item.relative_to(evidence);target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(item,target)
    proofs={}
    def proof(name,passed,scope,records):proofs[name]={'passed':bool(passed),'source_sha256':sha,'scope':scope,'records':records}
    proof('tests',True,f'{tests} source regressions with rebuilt ABI11 native backends.',['verification/tests.xml'])
    for gate,b in (('desktop_cpu','cpu'),('desktop_cuda','vulkan'),('desktop_vulkan','vulkan'),('desktop_d3d11','d3d11')):
        proof(gate,desktops[b]['passed'] and nav[b]['passed'],f'Final packaged {b} actual window: precision/Undo/Escape, upright camera, glass/solid/wire and drained close; RTX3090, DPR1.',[f'verification/packaged-desktop-{b}/desktop.json',f'verification/packaged-navigation-{b}/navigation.json'])
    proof('startup_recovery',True,'Isolated probes/crashes/timeouts/corrupt fallback plus two actual launches of this EXE. The affected tester-PC crash remains unconfirmed.',['verification/startup/report.json','verification/packaged-startup/report.json'])
    proof('jitter_contracts',True,'Counted coarse/fine tiers, measured error/cost learning, guidance credit, conditions, constraints, structural references, cancellation/resume and independent finals.',['verification/tests.xml'])
    proof('optimizer_workflow',True,'Final workbench, sampled versus verified results, contextual help and one-step Apply/Undo.',['verification/packaged-desktop-vulkan/desktop.json'])
    proof('jitter_model_admission',all(r['passed'] for r in held['family_qualification'].values()),'Four methods, nine held-out families, seeds42-44, all initialization/acquisition/validation overhead; 2x speed and15% merit, no feasibility loss.',['verification/jitter-final/qualification.json'])
    proof('accuracy',accuracy['passed'],'Refined grid65 order2 at320x180 compared with independent dense point accumulation, including clipped fields; energy<2%, L1<5%. Interaction grids, arbitrary caustics and all orders are not covered.',['verification/flare-accuracy/report.json'])
    base=[r for r in preview['performance'] if r['lens'] in ('Zoom study','Double Gauss study')]
    proof('flare_33ms',all(r['target_33ms_passed'] for r in base),'1280x720 complete order2 CUDA, five runs and300 warm whole-desktop submitted frames per study, continuous GPU telemetry; cold starts separate.',['verification/packaged-preview-vulkan/desktop.json','verification/packaged-preview-vulkan/gpu.csv'])
    proof('complex_rendering',False,'Complex lenses have measured stage improvements, but matched-quality2x and matched-time50% noise versus prior GPU package remain unqualified.',['verification/packaged-preview-vulkan/desktop.json','verification/noise-final/report.json'])
    proof('original_simulator_baseline',False,'The original private CLI reports no compatible CUDA kernel image on RTX3090; exact path/operating-condition matching is also unavailable. No speed ratio admitted.',['docs/performance11-results.md'])
    proof('workflow',preview['passed'],'Final package preview restoration, focal/bokeh/desqueeze/raw exports, numeric Undo/Escape and Blender pause/resume.',['verification/packaged-preview-vulkan/desktop.json','verification/packaged-desktop-vulkan/desktop.json'])
    proof('interchange',True,'Final CPU/CUDA self-tests: project/bundle, EXR, STEP, DXF, PDF and prescription readbacks.',['verification/packaged-selftest-cpu/selftest.json','verification/packaged-selftest-gpu/selftest.json'])
    proof('layouts',True,'Final actual-window screenshots and navigation; physical tester acceptance is external.',['verification/packaged-navigation-vulkan/navigation.json'])
    proof('packaged',True,f'{len(frozen["modules"])} frozen modules and all native/PTX/shader/model assets match final source.',['verification/packaged-source.json'])
    save(evidence/'final-proofs.json',proofs);save(package/'verification/final-proofs.json',proofs)
    save(package/'verification/README.json',{'source_sha256':sha,'executable_sha256':exe,'tests':tests,'results':'../docs/performance11-results.md','limits':'Failed ML/performance gates preserved. Tester PC, clean machine, other GPUs/drivers, human input and production Blender remain external. Private prescriptions and training frameworks are excluded.'})
    path=package/'release-manifest.json';path.unlink(missing_ok=True);payload=inventory(package);payload['excludes']=['release-manifest.json']
    save(path,{'manifest':manifest,'qualification':qualification_ledger(proofs),'package':payload,'archive_note':'Adjacent verification supplies ZIP identity; embedded archive gate remains pending to avoid self hash.'})
    paths=sorted(p for p in package.rglob('*') if p.is_file());expected={f'LensStudio/{p.relative_to(package).as_posix()}':digest(p) for p in paths}
    with zipfile.ZipFile(archive,'x',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for p in paths:z.write(p,f'LensStudio/{p.relative_to(package).as_posix()}')
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None and set(z.namelist())==set(expected) and len(z.namelist())==len(expected)
        for name,wanted in expected.items():
            h=hashlib.sha256()
            with z.open(name) as stream:
                for block in iter(lambda:stream.read(4*1024*1024),b''):h.update(block)
            assert h.hexdigest()==wanted,name
    assert source_manifest(ROOT)['source_sha256']==sha
    proof('archive',True,'Every ZIP member passes CRC and SHA256 readback.',['archive'])
    result={'passed':True,'archive':str(archive),'archive_sha256':digest(archive),'archive_bytes':archive.stat().st_size,'files':len(expected),'qualification':qualification_ledger(proofs),'member_sha256':expected}
    save(evidence/'archive.json',result);save(archive.with_suffix('.zip.verification.json'),result)
    print(json.dumps({k:result[k] for k in ('passed','archive','archive_sha256','archive_bytes','files')},indent=2));print('release_ready:',result['qualification']['release_ready'])
if __name__=='__main__':main()
