"""Read-only installed Lens Sim stress inventory and bounded phase profiling."""
import argparse,cProfile,hashlib,json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from studio.importing import import_project
from studio.library import lenssim_folders
from studio.startup import build_identity


def inventory(out):
    folders=lenssim_folders();folder=next((p for p in folders if '5.2' in str(p)),folders[0] if folders else None)
    if folder is None:raise RuntimeError('No installed Lens Sim preset folder')
    rows=[]
    for path in sorted(folder.glob('*.txt')):
        start=time.perf_counter();raw=path.read_bytes();row={'name':path.name,'sha256':hashlib.sha256(raw).hexdigest()}
        try:
            p=import_project(path).project
            row.update(import_ms=(time.perf_counter()-start)*1000,surfaces=len(p.surfaces),
                       aspheres=sum(s.kind=='asphere' for s in p.surfaces),cylinders=sum(s.kind=='cylinder' for s in p.surfaces),motion_laws=len(p.motion['laws']))
        except Exception as exc:row['error']=str(exc)
        assert path.read_bytes()==raw
        rows.append(row)
    (out/'inventory.json').write_text(json.dumps({'folder':str(folder),'build':build_identity(),'presets':rows,'source_preserved':True},indent=2))
    print(json.dumps(sorted(rows,key=lambda r:(r.get('surfaces',0),r.get('aspheres',0)),reverse=True)[:22],indent=2),flush=True)
    return folder,rows


class Deadline:
    def __init__(self,seconds):self.end=time.monotonic()+seconds
    def is_set(self):return time.monotonic()>self.end


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--inventory',action='store_true');parser.add_argument('--preset',action='append');parser.add_argument('--output',type=Path,default=Path('validation/navigation10/lenssim'));args=parser.parse_args()
    out=args.output;out.mkdir(parents=True,exist_ok=True)
    folder,rows=inventory(out)
    if args.inventory:return
    from studio.bokeh import PointBundleCache,bundle_image
    from studio.flare_preview import PhysicalFlarePreview
    from studio.fast_preview import FastPreview
    from studio.render import GPU
    from studio.jitter_contract import JitterRequest
    from studio.jitter_search import run
    names=args.preset or ['18-200mm f3.5 Samsung ED OIS.txt','70-210mm f2.8 Sigma APO Zoom.txt',
                         '24mm f2.8 1.332x Super wide-angle large aperture anamorphic lens.txt','24mm f1.8 Sigma EX DG Aspherical Macro.txt']
    results=[];gpu=GPU();profiler=cProfile.Profile()
    try:
        for name in names:
            path=folder/name;p=import_project(path).project;p.analysis['backend']='auto'
            result={'preset':name,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'surfaces':len(p.surfaces),'phases':[]}
            lights=p.clone();lights.preview['scene']='Bokeh lights';fast=FastPreview();flare=PhysicalFlarePreview();points=PointBundleCache()
            def bokeh(z=None):
                bands,hit=points.trace(p,n=49,cancel=Deadline(40),gpu=gpu)
                image,report=bundle_image(p,bands,z=z);report['ray_cache_hit']=hit
                return image,report
            tasks=[('fast_cold',lambda:fast.render(p,640,400,cancel=Deadline(40),gpu=gpu)),
                   ('sensor_bokeh_cold',bokeh),
                   ('sensor_bokeh_reproject',lambda:bokeh(p.image_plane()+.5)),
                   ('bokeh_lights_fast',lambda:fast.render(lights,640,400,cancel=Deadline(40),gpu=gpu)),
                   ('bokeh_lights_reference',lambda:gpu.render_samples(lights,640,400,count=6,cancel=Deadline(40))),
                   ('flare_cold',lambda:flare.render(p,1280,720,gpu,Deadline(40),grid=33)),
                   ('jitter_quick',lambda:run(JitterRequest.create(p,{'preset':'Quick','local_learning':False,'conditions':{'fields':[[0,0],[2,1]],'wavelengths':[.5875618]},
                        'goals':[{'type':'rms_spot','target':0.,'tolerance':.1},{'type':'distortion','target':0.,'tolerance':1.}]})))]
            for phase,task in tasks:
                row={'phase':phase};begin=time.perf_counter();profiler.enable()
                try:
                    value=task()
                    if hasattr(value,'report'):
                        r=value.report;row.update(status=r['status'],evaluations=r['evaluations'],verified=r['apply_allowed'],acquisition_seconds=r['acquisition_seconds'],model=r['model_provenance'],rejections=r['rejections'])
                    else:
                        row.update(report=value[-1],nonblank=bool(np.max(value[0])>0),finite=bool(np.isfinite(value[0]).all()))
                except Exception as exc:row.update(error=type(exc).__name__+': '+str(exc))
                finally:profiler.disable();row['elapsed_ms']=(time.perf_counter()-begin)*1000
                result['phases'].append(row);print(name,phase,round(row['elapsed_ms'],1),row.get('error',row.get('status','done')),flush=True)
                (out/'performance.json').write_text(json.dumps({'build':build_identity(),'cases':results+[result],'protocol':'Installed presets unchanged; 640x400 Fast / bokeh-light Reference six samples, 49-grid incident sensor bokeh, 1280x720 complete order-2 flare grid33; Quick Jitter two fields/reference band; bounded cooperative 40s rendering deadline; timings include cold preparation and profiler overhead.'},indent=2))
            results.append(result)
    finally:gpu.close();profiler.dump_stats(str(out/'profile.pstats'))


if __name__=='__main__':main()
