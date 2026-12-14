# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_data_files
from PyInstaller.utils.hooks import collect_submodules
from PyInstaller.utils.hooks import copy_metadata
import os
from pathlib import Path

datas = [('studio/query.ptx', 'studio'), ('studio/assets', 'studio/assets'), ('examples', 'examples')]
# The in-app guide and the documents it links to; plans stay out of the bundle.
datas += [(str(item), str(item.parent)) for item in Path('docs').rglob('*') if item.is_file() and 'plans' not in item.parts]
hiddenimports = []
datas += collect_data_files('cadquery')
for distribution in ('PySide6', 'numpy', 'scipy', 'OpenEXR', 'pillow', 'trimesh', 'ezdxf', 'reportlab', 'cadquery'):
    datas += copy_metadata(distribution)
hiddenimports += collect_submodules('OCP')
hiddenimports += collect_submodules('studio.ui')
# Public chart names re-exported for scripts; no runtime module imports the shim since 0.15.0.
# Keep the comparison renderers available to scripts and frozen-source checks.
# The UI uses the native frame route and does not import them directly.
hiddenimports += ['studio.diagnostics', 'studio.bokeh_forward', 'studio.native_flare', 'studio.native_scene']


a = Analysis(
    ['launch.py'],
    pathex=[],
    binaries=[('studio/lens_gpu.dll', 'studio'), ('studio/lens_scene.dll', 'studio'), (str(Path(os.environ['SystemRoot'])/'System32'/'vcomp140.dll'), '.')],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'notebook', 'IPython', 'numba', 'llvmlite', 'ruff', 'mypy', 'pytest', 'sklearn', 'joblib', 'cloudpickle', 'threadpoolctl', 'torch'],
    noarchive=False,
    optimize=0,
)
# Qt's platform input-context hook collects this optional keyboard even
# though the editor uses standard Windows input. Remove plugin and dependency.
a.binaries = [entry for entry in a.binaries
              if Path(entry[0]).name.lower() not in {'qtvirtualkeyboardplugin.dll', 'qt6virtualkeyboard.dll'}]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='LensStudio',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['studio/assets/application.ico'],
)
coll = COLLECT(
    exe,
    EXE(pyz, a.scripts, [], exclude_binaries=True, name='LensStudio-cli',
        debug=False, strip=False, upx=True, console=True, optimize=0,
        icon=['studio/assets/application.ico']),
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='LensStudio',
)
