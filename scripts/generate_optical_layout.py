"""Generate native constants from the single packed-layout definition."""
from pathlib import Path
import runpy
root=Path(__file__).resolve().parents[1];layout=runpy.run_path(str(root/'studio/optical_layout.py'))
text='#pragma once\n// Generated from studio/optical_layout.py; run before both native builds.\n'
for native,key in [('OPTICAL_ABI_VERSION','ABI_VERSION'),('SURFACE_STRIDE','SURFACE_STRIDE'),('ASPHERE_TERMS','ASPHERE_TERMS')]:text+=f'constexpr int {native}={layout[key]};\n'
text+='#ifdef __CUDACC__\n__host__ __device__\n#endif\ninline int coefficient_slot(int k){return '
text+=''.join(f'k=={i}?{slot}:' for i,slot in enumerate(layout['COEFFICIENT_SLOTS'][:-1]))+str(layout['COEFFICIENT_SLOTS'][-1])+';}\n'
target=root/'native/optical_layout.generated.h'
if not target.exists() or target.read_text()!=text:target.write_text(text)
