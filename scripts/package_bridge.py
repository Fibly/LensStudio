"""Package companion source without development caches or machine-specific files."""
from pathlib import Path
import argparse
import sys
import zipfile
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
from studio.storage import atomic_destination
source=root/'blender_addon/lens_studio_bridge'
parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=root/'dist/lens_studio_bridge.zip');args=parser.parse_args();target=args.output
with atomic_destination(target) as temporary:
    with zipfile.ZipFile(temporary,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
        archive.write(root/'LICENSE', 'LICENSE')
        for path in sorted(source.rglob('*')):
            if path.is_file() and '__pycache__' not in path.parts and path.suffix not in ('.pyc','.pyo'):
                # Extension layout: blender_manifest.toml at the archive root.
                archive.write(path,path.relative_to(source).as_posix())
with zipfile.ZipFile(target) as archive:
    assert archive.testzip() is None and {'blender_manifest.toml','__init__.py'}<=set(archive.namelist())
print('Companion source package ready')
