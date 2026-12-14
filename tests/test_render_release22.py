"""Release artifacts must retain working guides and their validated payload."""
from pathlib import Path
import json
import subprocess
import zipfile

import pytest

import scripts.seal_release as sealer
from scripts.seal_release import (current_gate_proofs, digest, payload_files,
                                  validate_candidate, write_verified_archive)


ROOT = Path(__file__).resolve().parents[1]


def test_source_archive_retains_build_inputs_without_binaries_or_git_history(tmp_path):
    from scripts.package_source import package_source
    root = tmp_path / 'checkout'
    (root / 'studio').mkdir(parents=True)
    (root / 'LICENSE').write_text('License fixture')
    (root / 'studio/app.py').write_text('print(1)')
    (root / 'studio/lens_gpu.dll').write_bytes(b'compiled')
    (root / 'studio/_core.pyd').write_bytes(b'compiled')
    (root / 'studio/query.ptx').write_bytes(b'compiled')
    (root / 'studio/view.frag.qsb').write_bytes(b'compiled')
    (root / 'native').mkdir()
    (root / 'native/query.cu').write_text('source')
    (root / 'docs/plans').mkdir(parents=True)
    (root / 'docs/plans/retired.png').write_bytes(b'old chart')
    (root / 'private.log').write_text('outside the inventory')
    destination = tmp_path / 'source.zip'
    package_source(destination, root)
    with zipfile.ZipFile(destination) as archive:
        assert set(archive.namelist()) == {'LICENSE', 'studio/app.py', 'native/query.cu'}
        assert archive.read('studio/app.py') == b'print(1)'
    with pytest.raises(FileExistsError):
        package_source(destination, root)


def test_source_archive_rejects_untracked_inputs(tmp_path):
    from scripts.package_source import package_source
    subprocess.run(['git', 'init', '-q'], cwd=tmp_path, check=True)
    (tmp_path / 'studio').mkdir()
    (tmp_path / 'studio/local.py').write_text('print(1)')
    with pytest.raises(ValueError, match='studio/local.py'):
        package_source(tmp_path / 'source.zip', tmp_path)
    assert not (tmp_path / 'source.zip').exists()


def _ps_literal(path):
    return "'" + str(path).replace("'", "''") + "'"


def test_package_guide_links_resolve_from_the_package_root_and_keep_anchors(tmp_path):
    source = tmp_path / 'source'
    package = tmp_path / 'package'
    (source / 'docs/images').mkdir(parents=True)
    package.mkdir()
    (source / 'README.md').write_text('Read me')
    (source / 'docs/user-guide.md').write_text('# Preview\n')
    (source / 'docs/images/chart.png').write_bytes(b'image fixture')
    (source / 'docs/TESTER-QUICKSTART.md').write_text(
        '[Guide](user-guide.md#preview) ![Chart](images/chart.png) '
        '[Website](https://example.com/page) [Section](#section)')
    command = (
        "$ErrorActionPreference='Stop'; . " + _ps_literal(ROOT / 'package.ps1') + '; '
        'Copy-StudioPackageDocumentation -SourceRoot ' + _ps_literal(source)
        + ' -PackageRoot ' + _ps_literal(package))
    subprocess.run(['pwsh', '-NoProfile', '-Command', command], check=True,
                   capture_output=True, text=True, timeout=20)
    guide = (package / 'START-HERE.md').read_text()
    assert '[Guide](docs/user-guide.md#preview)' in guide
    assert '![Chart](docs/images/chart.png)' in guide
    assert (package / 'docs/user-guide.md').is_file()
    assert (package / 'docs/images/chart.png').is_file()
    assert '[Website](https://example.com/page)' in guide
    assert '[Section](#section)' in guide


def test_package_documentation_excludes_internal_plans(tmp_path):
    source = tmp_path / 'source'
    package = tmp_path / 'package'
    (source / 'docs/plans').mkdir(parents=True)
    package.mkdir()
    (source / 'README.md').write_text('Read me')
    (source / 'docs/TESTER-QUICKSTART.md').write_text('Start here')
    (source / 'docs/plans/internal.md').write_text('Internal build plan')
    command = (
        "$ErrorActionPreference='Stop'; . " + _ps_literal(ROOT / 'package.ps1') + '; '
        'Copy-StudioPackageDocumentation -SourceRoot ' + _ps_literal(source)
        + ' -PackageRoot ' + _ps_literal(package))
    subprocess.run(['pwsh', '-NoProfile', '-Command', command], check=True,
                   capture_output=True, text=True, timeout=20)
    assert (package / 'docs/TESTER-QUICKSTART.md').read_text() == 'Start here'
    assert not (package / 'docs/plans').exists()


@pytest.fixture
def release_payload(tmp_path):
    package = tmp_path / 'dist/candidate/LensStudio'
    (package / '_internal/studio').mkdir(parents=True)
    (package / 'LensStudio.exe').write_bytes(b'GUI executable')
    (package / 'LensStudio-cli.exe').write_bytes(b'CLI executable')
    (package / '_internal/studio/lens_gpu.dll').write_bytes(b'qualified native payload')
    (package / 'release-manifest.json').write_text('{}')
    source = 'a' * 64
    frozen = {'passed': True, 'source_sha256_before': source, 'source_sha256_after': source,
              'executable_sha256': digest(package / 'LensStudio.exe'),
              'modules': ['studio.app', 'studio.render'],
              'native_and_asset_hashes': {'studio/lens_gpu.dll': digest(package / '_internal/studio/lens_gpu.dll')}}
    payload = {'source_sha256': source, 'executable_sha256': frozen['executable_sha256'],
               'files': payload_files(package)}
    return package, frozen, payload, source


def test_seal_preflight_accepts_exact_validated_payload(release_payload):
    package, frozen, payload, source = release_payload
    assert validate_candidate(package, frozen, payload, source) == payload['files']


@pytest.mark.parametrize('relative', ['LensStudio.exe', 'LensStudio-cli.exe', '_internal/studio/lens_gpu.dll'])
def test_seal_rejects_runtime_changes_after_validation(release_payload, relative):
    package, frozen, payload, source = release_payload
    (package / relative).write_bytes(b'modified after validation')
    with pytest.raises(ValueError, match='changed|mismatch'):
        validate_candidate(package, frozen, payload, source)


def test_seal_checks_native_hashes_against_frozen_proof_not_just_payload_inventory(release_payload):
    package, frozen, payload, source = release_payload
    (package / '_internal/studio/lens_gpu.dll').write_bytes(b'modified before payload inventory')
    payload['files'] = payload_files(package)
    with pytest.raises(ValueError, match='native/asset'):
        validate_candidate(package, frozen, payload, source)


@pytest.mark.parametrize('record', ['frozen', 'inventory'])
def test_seal_rejects_evidence_from_another_source(release_payload, record):
    package, frozen, payload, source = release_payload
    if record == 'frozen':
        frozen['source_sha256_after'] = 'b' * 64
    else:
        payload['source_sha256'] = 'b' * 64
    with pytest.raises(ValueError, match='source'):
        validate_candidate(package, frozen, payload, source)


def test_seal_rejects_unexpected_package_additions(release_payload):
    package, frozen, payload, source = release_payload
    (package / 'unvalidated.dat').write_bytes(b'new payload')
    with pytest.raises(ValueError, match='payload changed'):
        validate_candidate(package, frozen, payload, source)


def test_archive_readback_matches_every_member_including_release_manifest(release_payload, tmp_path):
    package, _, _, _ = release_payload
    (package / 'release-manifest.json').write_text(json.dumps({'qualification': {'release_ready': False}}))
    expected = payload_files(package, include_release_manifest=True)
    archive = tmp_path / 'release.zip'
    actual = write_verified_archive(package, archive, expected)
    assert actual == {'LensStudio/' + name: value for name, value in expected.items()}
    with zipfile.ZipFile(archive) as bundle:
        assert len(bundle.namelist()) == len(expected)
        assert bundle.read('LensStudio/_internal/studio/lens_gpu.dll') == b'qualified native payload'
        assert json.loads(bundle.read('LensStudio/release-manifest.json'))['qualification']['release_ready'] is False


def test_archive_refuses_to_overwrite_a_previous_release(release_payload, tmp_path):
    package, _, _, _ = release_payload
    archive = tmp_path / 'release.zip'
    archive.write_bytes(b'previous release')
    with pytest.raises(FileExistsError):
        write_verified_archive(package, archive, payload_files(package, include_release_manifest=True))
    assert archive.read_bytes() == b'previous release'


def test_archive_rejects_payload_that_changed_since_preflight(release_payload, tmp_path):
    package, _, _, _ = release_payload
    expected = payload_files(package, include_release_manifest=True)
    (package / '_internal/studio/lens_gpu.dll').write_bytes(b'modified after preflight')
    with pytest.raises(ValueError, match='payload changed'):
        write_verified_archive(package, tmp_path / 'release.zip', expected)


def test_gate_proofs_keep_current_results_without_reusing_an_archive_gate():
    source = 'a' * 64
    proofs = {'tests': {'passed': True, 'source_sha256': source},
              'clean_machine': {'passed': False, 'source_sha256': source},
              'archive': {'passed': True, 'source_sha256': source}}
    result = current_gate_proofs(proofs, source)
    assert set(result) == {'tests', 'clean_machine'}
    assert result['tests']['passed'] is True
    assert result['clean_machine']['passed'] is False
    assert 'archive' in proofs
    with pytest.raises(ValueError, match='source'):
        current_gate_proofs({'tests': {'passed': True, 'source_sha256': 'b' * 64}}, source)


def test_complete_seal_retains_pending_external_gates_and_publishes_verified_checksums(
        release_payload, tmp_path, monkeypatch):
    import studio.release as release
    package, frozen, payload, _ = release_payload
    # Use the real manifest and ledger logic against an isolated project root.
    manifest_function = release.source_manifest
    monkeypatch.setattr(sealer, 'ROOT', tmp_path)
    monkeypatch.setattr(release, 'source_manifest', lambda root=None: manifest_function(root or tmp_path))
    source = manifest_function(tmp_path)['source_sha256']
    frozen.update(source_sha256_before=source, source_sha256_after=source)
    payload['source_sha256'] = source
    evidence = tmp_path / 'validation/evidence'
    evidence.mkdir(parents=True)
    inputs = {'frozen.json': frozen, 'payload.json': payload,
              'proofs.json': {'tests': {'passed': True, 'source_sha256': source}}}
    for name, data in inputs.items():
        (evidence / name).write_text(json.dumps(data))
    archive = tmp_path / 'dist/release.zip'
    report = evidence / 'sealed/archive.json'
    result = sealer.seal_release(package, archive, evidence / 'frozen.json', evidence / 'payload.json',
                                 evidence / 'proofs.json', report)
    assert result['passed'] is True
    assert result['qualification']['gates']['archive']['status'] == 'passed'
    assert result['qualification']['gates']['clean_machine']['status'] == 'pending'
    assert result['qualification']['release_ready'] is False
    embedded = json.loads((package / 'release-manifest.json').read_text())
    assert embedded['package']['directory'] == 'LensStudio'
    assert result['archive'] == archive.name
    assert embedded['qualification']['gates']['archive']['status'] == 'pending'
    assert json.loads(report.read_text()) == json.loads(archive.with_suffix('.zip.verification.json').read_text())
    assert archive.with_suffix('.zip.sha256').read_text().split()[0] == digest(archive)
