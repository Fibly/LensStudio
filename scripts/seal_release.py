"""Seal a current validated Lens Studio payload and read back every ZIP member."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from studio.release import configuration, qualification_ledger, source_manifest
from studio.storage import atomic_json


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def payload_files(package, *, include_release_manifest=False):
    """Inventory ordinary contained files, rejecting links before traversal."""
    package = Path(package)
    require(package.is_dir() and not package.is_symlink() and not package.is_junction(),
            'Package must be an ordinary directory')
    files = {}
    pending = [package]
    while pending:
        for path in pending.pop().iterdir():
            require(not path.is_symlink() and not path.is_junction(),
                    'Package contains a link or junction: ' + str(path))
            if path.is_dir():
                pending.append(path)
            else:
                require(path.is_file(), 'Package contains a non-file entry: ' + str(path))
                if path == package / 'release-manifest.json' and not include_release_manifest:
                    continue
                files[path.relative_to(package).as_posix()] = digest(path)
    return dict(sorted(files.items()))


def validate_candidate(package, frozen, inventory, source_sha256):
    """Bind the complete pre-validation payload and frozen native proof."""
    package = Path(package)
    require(frozen.get('passed') is True, 'Frozen source verification did not pass')
    require(frozen.get('source_sha256_before') == frozen.get('source_sha256_after') == source_sha256,
            'Frozen proof describes a different source state')
    require(inventory.get('source_sha256') == source_sha256,
            'Payload inventory describes a different source state')
    actual = payload_files(package)
    require('LensStudio.exe' in actual and 'LensStudio-cli.exe' in actual,
            'Package is missing the GUI or CLI executable')
    executable_sha = actual['LensStudio.exe']
    require(frozen.get('executable_sha256') == inventory.get('executable_sha256') == executable_sha,
            'GUI executable changed or its proof has a hash mismatch')
    require(actual == inventory.get('files'), 'Validated runtime payload changed')
    modules = frozen.get('modules', [])
    require('studio.app' in modules and 'studio.render' in modules,
            'Frozen proof is missing the app or renderer')
    native = frozen.get('native_and_asset_hashes')
    require(isinstance(native, dict) and native, 'Frozen proof is missing native/asset hashes')
    for relative, wanted in native.items():
        parts = PurePosixPath(relative)
        require(not parts.is_absolute() and '..' not in parts.parts and '\\' not in relative,
                'Invalid frozen native/asset path: ' + relative)
        require(actual.get('_internal/' + relative) == wanted,
                'Frozen native/asset mismatch: ' + relative)
    return actual


def current_gate_proofs(proofs, source_sha256):
    """Only current evidence is admissible; this archive is verified separately."""
    require(isinstance(proofs, dict), 'Gate proofs must be a mapping')
    gates = set(configuration()['gates'])
    result = {}
    for name, proof in proofs.items():
        require(name in gates, 'Unknown release gate: ' + name)
        require(isinstance(proof, dict) and type(proof.get('passed')) is bool,
                'Malformed release gate: ' + name)
        require(proof.get('source_sha256') == source_sha256,
                'Release gate describes a different source state: ' + name)
        if name != 'archive':
            result[name] = proof.copy()
    return result


def write_verified_archive(package, archive, expected):
    """Create exclusively; stream CRC and SHA256 readback for every member."""
    package, archive = Path(package), Path(archive)
    require(not archive.resolve().is_relative_to(package.resolve()),
            'Archive must be outside the package')
    require(payload_files(package, include_release_manifest=True) == expected,
            'Runtime payload changed before ZIP creation')
    members = {'LensStudio/' + name: wanted for name, wanted in expected.items()}
    with zipfile.ZipFile(archive, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
        for relative in expected:
            bundle.write(package / relative, 'LensStudio/' + relative)
    with zipfile.ZipFile(archive) as bundle:
        require(len(bundle.namelist()) == len(members) and set(bundle.namelist()) == set(members),
                'Archive member inventory differs from the candidate')
        for name, wanted in members.items():
            # Fully consuming ZipExtFile verifies CRC as well as the SHA256 here.
            with bundle.open(name) as stream:
                require(hashlib.file_digest(stream, 'sha256').hexdigest() == wanted,
                        'Archive member hash mismatch: ' + name)
    require(payload_files(package, include_release_manifest=True) == expected,
            'Runtime payload changed while writing the archive')
    return members


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def seal_release(package, archive, frozen_proof, payload_proof, proofs, output, *, require_qualified=False):
    package, archive, output = (Path(path).resolve() for path in (package, archive, output))
    require(package.is_relative_to(ROOT / 'dist') and package.name == 'LensStudio',
            'Package must be a LensStudio directory under dist')
    require(archive.is_relative_to(ROOT / 'dist') and archive.suffix.lower() == '.zip',
            'Archive must be a ZIP under dist')
    require(output.is_relative_to(ROOT / 'validation') and not output.is_relative_to(package),
            'Verification output must be under validation')
    checksum = archive.with_suffix('.zip.sha256')
    verification = archive.with_suffix('.zip.verification.json')
    for path in (archive, checksum, verification, output):
        if path.exists():
            raise FileExistsError('Preserve the existing release artifact: ' + str(path))

    manifest = source_manifest(ROOT)
    source_sha = manifest['source_sha256']
    frozen, inventory = read_json(frozen_proof), read_json(payload_proof)
    original = validate_candidate(package, frozen, inventory, source_sha)
    gates = current_gate_proofs(read_json(proofs) if proofs else {}, source_sha)
    ledger = qualification_ledger(gates)
    require(ledger['source_sha256'] == source_sha, 'Source changed during release preflight')
    if require_qualified:
        # The archive gate belongs to the artifact about to be built. All other
        # configured gates must already have matching, passing source evidence.
        require(all(gate['status'] == 'passed' for name, gate in ledger['gates'].items()
                    if name != 'archive'), 'Required release qualification is incomplete')
    output.parent.mkdir(parents=True, exist_ok=True)
    embedded = {'manifest': manifest, 'qualification': ledger,
                'package': {'directory': package.name, 'files': len(original),
                            'bytes': sum((package / name).stat().st_size for name in original),
                            'excludes': ['release-manifest.json']},
                'archive_note': 'Adjacent ZIP verification records the completed archive gate; '
                                'the embedded archive gate remains pending to avoid a self hash.'}
    atomic_json(package / 'release-manifest.json', embedded, indent=2)
    require(source_manifest(ROOT)['source_sha256'] == source_sha,
            'Source changed before ZIP creation')
    validate_candidate(package, frozen, inventory, source_sha)
    expected = payload_files(package, include_release_manifest=True)
    archive.parent.mkdir(parents=True, exist_ok=True)
    members = write_verified_archive(package, archive, expected)
    require(source_manifest(ROOT)['source_sha256'] == source_sha,
            'Source changed while sealing the release')
    gates['archive'] = {'passed': True, 'source_sha256': source_sha,
                        'scope': 'Every member passed CRC and SHA256 readback against the exact validated payload.',
                        'records': [verification.name]}
    final_ledger = qualification_ledger(gates)
    require(final_ledger['source_sha256'] == source_sha, 'Source changed before verification publication')
    result = {'passed': True, 'archive': archive.name, 'archive_sha256': digest(archive),
              'archive_bytes': archive.stat().st_size, 'files': len(members),
              'source_sha256': source_sha, 'executable_sha256': original['LensStudio.exe'],
              'qualification': final_ledger, 'member_sha256': members,
              'frozen_proof_sha256': digest(frozen_proof), 'payload_proof_sha256': digest(payload_proof)}
    atomic_json(output, result, indent=2)
    atomic_json(verification, result, indent=2)
    checksum.write_text(result['archive_sha256'] + '  ' + archive.name + '\n', encoding='ascii')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--package', type=Path, required=True)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--frozen-proof', type=Path, required=True)
    parser.add_argument('--payload-proof', type=Path, required=True)
    parser.add_argument('--proofs', type=Path)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--require-qualified', action='store_true')
    args = parser.parse_args()
    result = seal_release(args.package, args.archive, args.frozen_proof, args.payload_proof,
                          args.proofs, args.output, require_qualified=args.require_qualified)
    print(json.dumps({key: result[key] for key in ('passed', 'archive', 'archive_sha256',
                                                  'archive_bytes', 'files', 'source_sha256')}, indent=2))
    print('release_ready:', result['qualification']['release_ready'])


if __name__ == '__main__':
    main()
