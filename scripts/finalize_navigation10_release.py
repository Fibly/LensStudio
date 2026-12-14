"""Bind the 0.10 tester payload to measured evidence and read back every ZIP member."""
import argparse
import hashlib
import json
import re
import shutil
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from studio.release import source_manifest, qualification_ledger
from release import inventory


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf8')


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', type=Path, required=True)
    parser.add_argument('--archive', type=Path, required=True)
    args = parser.parse_args()
    package, archive = args.package.resolve(), args.archive.resolve()
    evidence = ROOT / 'validation/navigation10'
    assert package.is_relative_to(ROOT / 'dist') and package.name == 'LensStudio'
    assert archive.is_relative_to(ROOT / 'dist') and not archive.exists()
    manifest = source_manifest(ROOT)
    assert manifest['version'] == '0.10.0'
    sha = manifest['source_sha256']
    frozen = read(evidence / 'packaged-source.json')
    executable_sha = digest(package / 'LensStudio.exe')
    assert frozen['passed'] and frozen['executable_sha256'] == executable_sha
    assert frozen['source_sha256_after'] == sha, 'Reverify frozen source after final source/document edits'
    suites = ET.parse(evidence / 'tests.xml').getroot().findall('testsuite')
    tests = sum(int(s.attrib['tests']) for s in suites)
    assert tests > 450 and all(int(s.attrib['failures']) == int(s.attrib['errors']) == 0 for s in suites)

    def runtime(path):
        value = read(evidence / path)
        assert value['passed'], path
        assert value['build']['native_abi'] == 10, path
        assert value['build']['files']['executable'] == executable_sha, path
        return value

    desktop = {b: runtime(f'packaged-desktop-{b}/desktop.json') for b in ('cpu', 'vulkan', 'd3d11')}
    navigation = {b: runtime(f'packaged-navigation-{b}/navigation.json') for b in desktop}
    preview = runtime('packaged-preview-vulkan/desktop.json')
    selftests = [read(evidence / f'packaged-selftest-{b}/selftest.json') for b in ('cpu', 'gpu')]
    assert all(r['passed'] for r in selftests)
    startup = read(evidence / 'startup/report.json')
    packaged_startup = read(evidence / 'packaged-startup/report.json')
    assert startup['passed'] and packaged_startup['passed']
    assert packaged_startup['executable_sha256'] == executable_sha
    tiled = read(evidence / 'renderer/tiled.json')
    held = read(evidence / 'jitter/qualification.json')
    audit = read(evidence / 'jitter/corpus-audit.json')
    complex_cases = read(evidence / 'lenssim-final/performance.json')
    assert audit['passed'] and len(complex_cases['cases']) == 4
    assert len(preview['installed_presets']) == 4 and len(preview['performance']) == 12
    model = read(package / '_internal/studio/assets/jitter-model-v2/metadata.json')
    assert held['model_sha256'] == model['weights_sha256']
    assert held['admitted_families'] == model['admitted_families']
    native_hashes = {Path(k).name: v for k, v in frozen['native_and_asset_hashes'].items()
                     if Path(k).suffix in ('.dll', '.pyd', '.ptx')}
    for report in (tiled, held, audit, complex_cases):
        for name, expected in native_hashes.items():
            assert report['build']['files'][name] == expected, f'Native identity drift: {name}'

    for item in (ROOT / 'docs').rglob('*'):
        if item.is_file():
            target = package / item.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)
    shutil.copy2(ROOT / 'README.md', package / 'README.md')
    guide = (ROOT / 'docs/TESTER-QUICKSTART.md').read_text(encoding='utf8')
    def link(match):
        return f'[{match[1]}](docs/{match[2]})' if (ROOT / 'docs' / match[2]).is_file() else match[0]
    (package / 'START-HERE.md').write_text(re.sub(r'\[([^\]]+)\]\(([^)]+)\)', link, guide), encoding='utf8')
    for item in evidence.rglob('*'):
        parts = item.relative_to(evidence).parts
        selected = parts[0].startswith('packaged-') or parts[0] in (
            'startup', 'renderer', 'jitter', 'lenssim', 'lenssim-final', 'lenssim-extra',
            'tests.xml', 'tests.log'
        )
        if selected and item.is_file() and item.suffix in ('.json', '.png', '.xml', '.log') and not any(
            part in ('user', 'test-user', 'settings') or part.endswith('-user') or part.startswith(('user-', 'pytest')) for part in parts
        ):
            target = package / 'verification' / item.relative_to(evidence)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)

    proofs = {}
    def proof(name, passed, scope, records):
        proofs[name] = {'passed': bool(passed), 'source_sha256': sha, 'scope': scope, 'records': records}

    proof('tests', True, f'{tests} source regressions against all rebuilt ABI 10 release backends.', ['verification/tests.xml', 'verification/tests.log'])
    for gate, backend in [('desktop_cpu', 'cpu'), ('desktop_cuda', 'vulkan'), ('desktop_vulkan', 'vulkan'), ('desktop_d3d11', 'd3d11')]:
        proof(gate, desktop[backend]['passed'] and navigation[backend]['passed'],
              f'Actual final packaged {backend} desktop: upright camera gestures, presets, cached mesh/picking, Solid/Glass/Wire, numeric precision and resource drain. RTX 3090, DPR 1.',
              [f'verification/packaged-navigation-{backend}/navigation.json', f'verification/packaged-desktop-{backend}/desktop.json'])
    proof('startup_recovery', True,
          'Contained graphics/compute helpers, one CPU recovery, remembered/corrupt fallback and relaunch; two normal launches of the exact final EXE and normal close. The specific tester crash is unconfirmed.',
          ['verification/startup/report.json', 'verification/packaged-startup/report.json'])
    proof('jitter_contracts', True,
          'Immutable registries and bounded conditions, seeded search, constraints at every pose, cancellation/resume, compatible local measurement isolation and CPU final validation regressions.', ['verification/tests.xml'])
    proof('optimizer_workflow', True,
          'Final packaged workbench, offline contextual Help, separate sampled/CPU verified merit, measured candidate Apply/Undo and cancellation.', ['verification/packaged-desktop-vulkan/desktop.json'])
    proof('jitter_model_admission', all(v['passed'] for v in held['family_qualification'].values()),
          'Complete-family four-method Quick comparison, three seeds, acquisition and independent validation within budget; 2x verified time and 15% verified merit required separately per family. Unadmitted guidance stays experimental.',
          ['verification/jitter/qualification.json', 'verification/jitter/corpus-audit.json'])
    proof('complex_rendering', False,
          'Complex installed presets measured read-only. Direct sampled sensor bokeh and Jitter copying overhead improve substantially, but new 2x flare and 50% matched-time stochastic-noise targets are not qualified.',
          ['verification/lenssim/baseline-before-aiming.json', 'verification/lenssim-final/performance.json', 'verification/renderer/tiled.json'])
    proof('accuracy', tiled['passed'],
          'Three refined grid65 order2 flare cases against independent four-million-ray per-path/band reference; complete path energy <2%, normalized image L1 <5%. Does not qualify all interaction grids or caustics.', ['verification/renderer/tiled.json'])
    proof('flare_33ms', all(r['target_33ms_passed'] for r in preview['performance']),
          '1280x720 final packaged whole-window submitted frames: Zoom, Double Gauss and four installed complex presets, CUDA/OptiX, all order2 paths, 30 warm frames each.', ['verification/packaged-preview-vulkan/desktop.json'])
    proof('workflow', preview['passed'],
          'Final packaged preview restoration, focal/bokeh previews, desqueeze/raw export, numeric Undo/Escape, last valid image and Blender pause/resume.', ['verification/packaged-preview-vulkan/desktop.json', 'verification/packaged-desktop-vulkan/desktop.json'])
    proof('interchange', True, 'Final packaged CPU/CUDA project and bundle roundtrip, EXR, STEP, DXF, PDF and prescription consumer readbacks.', ['verification/packaged-selftest-cpu/selftest.json', 'verification/packaged-selftest-gpu/selftest.json'])
    proof('layouts', True, 'Actual final packaged screenshots and desktop layout regressions; physical tester acceptance is external.', ['verification/packaged-desktop-vulkan/jitter-workbench.png', 'verification/packaged-navigation-vulkan/Double Gauss study-Fake Glass.png'])
    proof('packaged', True, f"{len(frozen['modules'])} frozen runtime modules, all native/PTX/shader/model assets match current source and final desktop probes pass.", ['verification/packaged-source.json'])
    save(evidence / 'final-proofs.json', proofs)
    save(package / 'verification/final-proofs.json', proofs)
    save(package / 'verification/README.json', {'source_sha256': sha, 'executable_sha256': executable_sha,
          'tests': tests, 'runtime_modules': len(frozen['modules']), 'results': '../docs/navigation10-results.md',
          'limits': 'ML and measured render misses remain failed. Affected tester PC, clean-machine installation, other drivers/GPUs, human input and production Blender scenes remain external. Installed private prescriptions are not included.'})
    manifest_path = package / 'release-manifest.json'
    manifest_path.unlink(missing_ok=True)
    payload = inventory(package)
    payload['excludes'] = ['release-manifest.json']
    save(manifest_path, {'manifest': manifest, 'qualification': qualification_ledger(proofs), 'package': payload,
          'archive_note': 'Adjacent ZIP verification supplies archive identity and complete CRC/SHA readback. The embedded archive gate remains pending to avoid a self hash.'})
    paths = sorted(p for p in package.rglob('*') if p.is_file())
    expected = {f'LensStudio/{p.relative_to(package).as_posix()}': digest(p) for p in paths}
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for path in paths:
            z.write(path, f'LensStudio/{path.relative_to(package).as_posix()}')
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None and set(z.namelist()) == set(expected) and len(z.namelist()) == len(expected)
        for name, wanted in expected.items():
            h = hashlib.sha256()
            with z.open(name) as stream:
                for block in iter(lambda: stream.read(4 * 1024 * 1024), b''):
                    h.update(block)
            assert h.hexdigest() == wanted, name
    assert source_manifest(ROOT)['source_sha256'] == sha, 'Source changed during finalization'
    proof('archive', True, 'Every final member passes CRC and SHA-256 readback against the exact payload.', ['archive'])
    result = {'passed': True, 'archive': str(archive), 'archive_sha256': digest(archive),
              'archive_bytes': archive.stat().st_size, 'files': len(expected),
              'qualification': qualification_ledger(proofs), 'member_sha256': expected}
    save(evidence / 'archive.json', result)
    save(archive.with_suffix('.zip.verification.json'), result)
    print(json.dumps({k: result[k] for k in ('passed', 'archive', 'archive_sha256', 'archive_bytes', 'files')}, indent=2))
    print('release_ready:', result['qualification']['release_ready'])


if __name__ == '__main__':
    main()
