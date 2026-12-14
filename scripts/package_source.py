"""Package the current build inputs without workstation history or native binaries."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from studio.release import source_manifest


def package_source(destination, root=ROOT):
    files = source_manifest(root)['files']
    # Both build scripts regenerate shaders. Keep the CUDA and GLSL sources
    # and exclude compiled output and old review captures from distribution.
    source = {name: digest for name, digest in files.items()
              if not name.lower().endswith(('.dll', '.pyd', '.ptx', '.qsb', '.exe', '.cubin', '.lib'))
              and not name.startswith('docs/plans/')}
    workflow = '.github/workflows/windows.yml'
    if (root / workflow).is_file():
        source[workflow] = hashlib.sha256((root / workflow).read_bytes()).hexdigest()
    if (root / '.git').exists():
        tracked = subprocess.check_output(['git', 'ls-files', '-z'], cwd=root).decode().split('\0')
        unexpected = set(source).difference(tracked)
        if unexpected:
            raise ValueError(f'Review and track new release files before packaging: {sorted(unexpected)}')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(destination, 'x', compression=zipfile.ZIP_DEFLATED) as archive:
        for name in source:
            path = root / name
            if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                raise ValueError(f'Unexpected source link: {name}')
            archive.write(path, name)
    with zipfile.ZipFile(destination) as archive:
        if archive.namelist() != list(source):
            raise ValueError('Source archive inventory differs from the build inputs')
        for name, digest in source.items():
            if hashlib.sha256(archive.read(name)).hexdigest() != digest:
                raise ValueError(f'Source changed during packaging: {name}')
    print(f'Verified {len(source)} source files')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    package_source(parser.parse_args().output)
