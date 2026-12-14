"""Independent dense accumulation and current-source preview qualification."""
import argparse,json,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from scipy.stats import qmc
from studio.model import example
from studio.render import GPU,reflection_paths,spectral_weights
from studio.flare_preview import PhysicalFlarePreview
from studio.fingerprints import scene_fingerprint


def dense(p,g,width,height,power=18,seed=804):
    coordinates=qmc.Sobol(2,scramble=True,seed=seed).random_base2(power)
    theta=coordinates[:,0]*2*np.pi;radius=np.sqrt(coordinates[:,1])*p.surfaces[0].aperture
    origins=np.ascontiguousarray(np.column_stack([radius*np.cos(theta),radius*np.sin(theta),np.full(len(radius),p.positions()[0]-max(20,p.surfaces[0].aperture))]))
    image=np.zeros((height,width,3));paths=reflection_paths(p,int(p.preview.get('reflection_order',2)),int(p.preview.get('path_budget',2048)))
    colors=spectral_weights(p.wavelengths)/len(p.wavelengths)
    for band,wavelength in enumerate(p.wavelengths):
        for first in range(0,len(origins),131072):
            tile=origins[first:first+131072]
            for start in range(0,len(paths),4):
                batch=paths[start:start+4]
                # Rasterization is bypassed with zero triangle flux. Dense bins are
                # independently accumulated without a pupil tessellation.
                _,rays=g.flare_footprints(p,tile,np.array([[0,1,2]],np.int32),np.zeros(1),batch,wavelength,1,1,np.zeros(3))
                for r in rays:
                    x=np.floor((.5-r[:,0]/p.sensor_width)*width);y=np.floor((.5+r[:,1]/p.sensor_height)*height)
                    valid=(r[:,8]>0)&(x>=0)&(x<width)&(y>=0)&(y<height)
                    indices=(y[valid]*width+x[valid]).astype(int)
                    values=np.bincount(indices,weights=r[valid,7]/len(origins),minlength=width*height).reshape(height,width)
                    image+=values[:,:,None]*colors[band]
    return image*width*height/(p.sensor_width*p.sensor_height)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--output',default='validation/preview8');parser.add_argument('--power',type=int,default=18);parser.add_argument('--width',type=int,default=320);parser.add_argument('--height',type=int,default=180);parser.add_argument('--refinement',type=int,default=0);parser.add_argument('--convergence',action='store_true');parser.add_argument('--grids',nargs='+',type=int,default=[17,33,65]);args=parser.parse_args()
    out=Path(args.output);out.mkdir(parents=True,exist_ok=True);g=GPU();rows=[]
    try:
        for name,light in [('Zoom study',.1),('Double Gauss study',.1),('Double Gauss study',.35)]:
            p=example(name);p.preview['light_x']=light;t=time.perf_counter();reference=dense(p,g,args.width,args.height,args.power)
            row={'lens':name,'light_slopes':[light,.05],'scene_fingerprint':scene_fingerprint(p),'resolution':[args.width,args.height],'dense_rays_per_path_band':2**args.power,'dense_seconds':time.perf_counter()-t,'grids':[]}
            if args.convergence:
                other=dense(p,g,args.width,args.height,args.power,seed=805)
                row['dense_seed_l1']=float(abs(reference-other).sum()/max(reference.sum(),1e-30));reference=(reference+other)*.5
            np.save(out/(name.replace(' ','-')+'-'+str(light)+'-reference.npy'),reference)
            for grid in args.grids:
                cache=PhysicalFlarePreview();image,_,report=cache.render(p,args.width,args.height,gpu=g,grid=grid,refinement=args.refinement)
                expected=reference.sum(axis=(0,1));energy=abs(image.sum(axis=(0,1))-expected)/np.maximum(expected,1e-30)
                l1=float(abs(image-reference).sum()/max(reference.sum(),1e-30))
                optix,_,_=cache.render(p,args.width,args.height,gpu=g,grid=grid,backend='optix',refinement=args.refinement)
                row['grids'].append({'grid':grid,'refinement':args.refinement,'elapsed_ms':report['elapsed_ms'],'energy_error_rgb':energy.tolist(),'normalized_l1':l1,'passed':bool(np.max(energy)<.02 and l1<.05),'optix_cuda_l1':float(abs(optix-image).sum()/max(image.sum(),1e-30)),'mixed_boundary_triangles':report['mixed_boundary_triangles']})
            rows.append(row);print(json.dumps(row),flush=True);(out/'dense-flare.json').write_text(json.dumps(rows,indent=2))
    finally:g.close()


if __name__=='__main__':main()
