"""Warm-preview benchmark; cold construction is reported separately."""
import sys,json,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from studio.model import example
from studio.render import FlareCache
results=[]
for name in ['Zoom study','Double Gauss study']:
    p=example(name);cache=FlareCache();start=time.perf_counter();cache.render(p,1280,720);cold=time.perf_counter()-start;start=time.perf_counter()
    for frame in range(30):p.preview['light_x']=.1+frame*.001;cache.render(p,1280,720)
    result={'lens':name,'surfaces':len(p.surfaces),'cache_build_seconds':cold,'warm_fps':30/(time.perf_counter()-start),'frames':30,'resolution':[1280,720],'backend':'Native CPU construction; cached Gaussian CPU raster on RTX 3090 host'};results.append(result);print(result,flush=True)
Path('validation/fast-flare-benchmark.json').write_text(json.dumps(results,indent=2),encoding='utf8')
