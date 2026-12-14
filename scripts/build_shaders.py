"""Compile portable Vulkan/D3D shader bundles using the pinned Qt runtime."""
from pathlib import Path
import subprocess
import PySide6

root=Path(__file__).resolve().parents[1]
qsb=Path(PySide6.__file__).parent/'qsb.exe'
for source in sorted((root/'studio/assets/shaders').glob('*')):
    if source.suffix not in ('.vert','.frag'):continue
    subprocess.run([str(qsb),'--glsl','100 es,120,150','--hlsl','50','--msl','12','-o',str(source)+'.qsb',str(source)],check=True)
