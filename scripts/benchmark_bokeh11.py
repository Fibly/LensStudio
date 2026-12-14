"""Unprofiled, identical grid49 cold/plane reconstruction on private presets."""
import argparse,json,sys,time,hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from studio.importing import import_project
from studio.library import lenssim_folders
from studio.startup import build_identity
from studio.bokeh import PointBundleCache,bundle_image
from studio.render import GPU

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,default=Path('validation/performance11/bokeh'));args=parser.parse_args();out=args.output;out.mkdir(parents=True,exist_ok=True)
    folder=next(p for p in lenssim_folders() if '5.2' in str(p));gpu=GPU();results=[]
    names=['18-200mm f3.5 Samsung ED OIS.txt','70-210mm f2.8 Sigma APO Zoom.txt',
           '24mm f2.8 1.332x Super wide-angle large aperture anamorphic lens.txt','24mm f1.8 Sigma EX DG Aspherical Macro.txt']
    try:
        for name in names:
            p=import_project(folder/name).project;cache=PointBundleCache();start=time.perf_counter()
            bands,_=cache.trace(p,n=49,gpu=gpu);image,report=bundle_image(p,bands,gpu=gpu)
            cold=(time.perf_counter()-start)*1000;times=[]
            cpu,_=bundle_image(p,bands,pixels=160,bounds=report['bounds_mm'])
            error=float(abs(cpu-image).sum()/max(cpu.sum(),1e-20))
            for i in range(30):
                start=time.perf_counter();image,_=bundle_image(p,bands,z=p.image_plane()+.5*i/30,gpu=gpu)
                times.append((time.perf_counter()-start)*1000)
            row=dict(preset=name,sha256=hashlib.sha256((folder/name).read_bytes()).hexdigest(),cold_ms=cold,reproject_p95_ms=float(np.percentile(times,95)),cpu_gpu_l1=error,report=report)
            results.append(row);print(name,round(cold,2),round(row['reproject_p95_ms'],2),flush=True)
            cache.close()
    finally:
        gpu.close();(out/'timing.json').write_text(json.dumps({'build':build_identity(),'cases':results,'protocol':'Private unchanged installed presets; grid49; image160; 30 unprofiled plane reconstructions; no inverse aiming'},indent=2))
if __name__=='__main__':main()
