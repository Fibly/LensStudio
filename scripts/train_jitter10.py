"""Resumable, physically measured 5k/25k/100k broad-design curriculum.

All perturbations of a generated prescription stay in one split. Bundled studies
and their relatives are acceptance-only. Training libraries never ship in the app.
"""
import argparse,json,os,sys,time
os.environ.setdefault('OPENBLAS_NUM_THREADS','1');os.environ.setdefault('OMP_NUM_THREADS','1')
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from concurrent.futures import ProcessPoolExecutor
from studio.model import Project,Surface,Material
from studio.jitter_descriptor import descriptor,HEADS
from studio.optics import autofocus,PreparedOptics,launch_bundle,focal_lengths,image_mapping

FAMILIES=192

def split_family(group):
    # Independent replicas of EVERY count/type occur in each split.
    # A count-based modulo would reserve all 16-element examples for test only.
    return 'train' if group//48<2 else 'validation' if group//48==2 else 'test'


def base_family(index):
    rng=np.random.default_rng(719231+index);count=1+(index//3)%16;kind=index%3
    radius=rng.uniform(5,15);focal=rng.uniform(70,180)+count*8
    p=Project(name=f'Broad generated family {index}',materials={'Air':Material('Air',coefficients=[1.])})
    p.analysis['backend']='cpu';p.wavelengths=[.5875618];p.fields=[0.]
    fractions=rng.uniform(.4,1.,count);fractions/=fractions.sum()
    if count>=3:fractions[count//2]*=-.25;fractions/=fractions.sum()
    for j in range(count):
        n=rng.uniform(1.47,1.82);name=f'Synthetic glass {j}';p.materials[name]=Material.from_abbe(name,n,rng.uniform(25,78))
        power=fractions[j]/focal/(n-1);bend=rng.uniform(.35,.65);shape='cylinder' if kind==2 and j%3==0 else 'asphere' if kind==1 and j%3==0 else 'sphere'
        angle=float(rng.uniform(-80,80)) if shape=='cylinder' else 0.
        a=Surface(1/(power*bend),float(rng.uniform(2.5,6.)),radius,name,shape,angle=angle,group=f'E{j}')
        b=Surface(-1/(power*(1-bend)),float(rng.uniform(3,9)),radius,'Air',shape,angle=angle,group=f'E{j}')
        if shape=='asphere':
            for s in (a,b):
                s.conic=float(rng.uniform(-1.5,.5));s.coefficients=[float(rng.uniform(-.001,.001)/radius**(3+2*k)) for k in range(12)]
        p.surfaces.extend([a,b])
    p.surfaces[-1].thickness=0;p.sensor_distance=400
    p=autofocus(p,3000.)
    # Configuration effects are resolved physically in each descriptor/label.
    if index%8==0 and count>1:p.configurations[1]['groups']={f'E{count-1}':2.}
    return p


_bases={}
def prescription(index):
    group=index%FAMILIES;rng=np.random.default_rng(943200+index)
    if group not in _bases:_bases[group]=base_family(group)
    p=_bases[group].clone();scale=max(s.aperture for s in p.surfaces)
    wide=index%7==0
    for s in p.surfaces:
        s.radius*=rng.uniform(.7,1.3) if wide else rng.uniform(.90,1.10)
        s.thickness*=rng.uniform(.8,1.2);s.aperture*=rng.uniform(.65,1.) if wide else rng.uniform(.9,1.)
        if s.kind=='cylinder':s.angle+=float(rng.uniform(-8,8))
        if s.kind=='asphere':
            s.conic+=float(rng.normal(0,.15));s.coefficients=[a+float(rng.normal(0,.0002)/scale**(3+2*k)) for k,a in enumerate(s.coefficients)]
    if index%11==0:
        # Complete elements move together, never a glass interface in isolation.
        for j in range(0,len(p.surfaces),2):
            shift=[float(rng.normal(0,.02)),float(rng.normal(0,.02)),0.];tilt=[float(rng.normal(0,.1)),float(rng.normal(0,.1)),0.]
            for s in p.surfaces[j:j+2]:s.decenter=shift.copy();s.tilt=tilt.copy()
    p.sensor_distance*=rng.uniform(.93,1.07);distance=float(rng.uniform(700,10000)) if index%13 else float('inf')
    condition={'field':rng.uniform(-12,12,2).tolist(),'wavelength':float(rng.choice([.4861327,.5875618,.6562725])),
               'distance':distance,'zoom':float(rng.uniform(0,1)),'source_direction':[.1,.05],'controls':{}}
    p.zoom=condition['zoom']
    if np.isfinite(distance):p.preview['distance']=distance
    return p,condition,group


def measure(p,c,n):
    with_optics=PreparedOptics(p,distance=c['distance'])
    try:
        f=np.array(focal_lengths(p,with_optics));_,o,d,_=launch_bundle(p,c['field'],c['distance'],n,c['wavelength'],with_optics)
        rays=with_optics.trace(o,d,c['wavelength']);valid=rays[:,8]>0;good=rays[valid]
        if len(good)<3 or not np.isfinite(good).all() or np.any(f<=0) or not np.isfinite(f).all():raise ValueError('Blocked field or no positive finite focal length')
        if not valid.all():
            from studio.optics import system_trace
            detail=system_trace(with_optics.p,with_optics.surfaces(c['wavelength']),o[~valid],d[~valid],p.image_plane(),wavelength=c['wavelength'])[0]
            if np.isin(detail[:,9],[3,4,5,6,8,9,10,12]).any():raise ValueError('Unresolved numerical transport')
        center=good[:,:2].mean(0);a=good[:,:2]-center;v=good[:,3:5]/good[:,5,None];b=v-v.mean(0)
        rms=float(np.sqrt(np.mean(np.sum(a*a,axis=1))));den=(b*b).sum(0)
        if np.any(den<1e-20):raise ValueError('No finite directional focus')
        directional=-(a*b).sum(0)/den;focus=-(a*b).sum()/den.sum();mapping=image_mapping(with_optics,c['distance'],c['wavelength'])
        if mapping is None:raise ValueError('Blocked chief mapping')
        ideal=mapping['center_mm']+mapping['angular_mapping_mm_per_tan_angle']@np.tan(np.deg2rad(c['field']))
        distortion=np.linalg.norm(center-ideal)/max(np.linalg.norm(ideal-mapping['center_mm']),1e-9)*100
        throughput=valid.mean()
        if throughput<.05:raise ValueError('Pupil throughput below .05')
        from studio.focal_surface import enclosing_circle
        circle=enclosing_circle(good[:,:2])[1]
        coma=np.linalg.norm(np.mean(a*np.sum(a*a,axis=1)[:,None],axis=0))/max(rms**3,1e-15)
        return np.array([rms,*f,float(good[:,7].sum()/len(rays)),1-throughput,distortion,*center,*directional,focus,circle,coma,1.])
    finally:with_optics.close()


def record(index):
    from studio.design import manufacturing_check
    p,c,group=prescription(index);x=descriptor(p,c);values=np.zeros(len(HEADS));mask=np.zeros(len(HEADS),bool);mask[-1]=True
    reason='';converged=False
    try:
        p.validate();manufacturing_check(p,{'min_edge_thickness_mm':.2,'min_air_gap_mm':.05,'max_surface_slope':1.2,'max_asphere_departure_mm':.1})
        coarse=measure(p,c,15);values=measure(p,c,31)
        floors=np.array([.002,1,1,.05,.05,.2,.01,.01,.5,.5,.5,.004,.2,1])
        converged=bool(np.all(abs(values[:-1]-coarse[:-1])<=.15*np.maximum(abs(values[:-1]),floors[:-1])))
        mask[:-1]=converged
    except ValueError as error:reason=str(error)
    return {'record':index,'family':group,'split':split_family(group),
            'descriptor':x.tolist(),'metrics':values.tolist(),'mask':mask.tolist(),'converged':converged,'reason':reason,
            'grids':[15,31],'condition':c,'prescription':p.to_dict()}


def generate(path,count,workers):
    done=sum(1 for _ in path.open()) if path.exists() else 0;begin=time.perf_counter()
    if done:
        # Repair the initial pilot's count-based split tags without changing any
        # measured label. The canonical family split is recorded in every row.
        from studio.storage import atomic_destination
        needs=any(json.loads(line)['split']!=split_family(json.loads(line)['family']) for line in path.open())
        if needs:
            with atomic_destination(path) as temporary,temporary.open('w',encoding='utf8') as output:
                for line in path.open():
                    row=json.loads(line);row['split']=split_family(row['family']);output.write(json.dumps(row,separators=(',',':'))+'\n')
    with ProcessPoolExecutor(max_workers=workers) as pool,path.open('a',encoding='utf8') as stream:
        for i,row in enumerate(pool.map(record,range(done,count),chunksize=16),done+1):
            stream.write(json.dumps(row,separators=(',',':'))+'\n')
            if i%500==0:
                stream.flush();print(f'Measured {i}/{count}; {(i-done)/(time.perf_counter()-begin):.1f} records/s',flush=True)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--records',type=int,default=5000);parser.add_argument('--workers',type=int,default=4)
    parser.add_argument('--generate-only',action='store_true');parser.add_argument('--epochs',type=int,default=35);parser.add_argument('--model-output',type=Path,default=Path('training/jitter10/model-v2'));args=parser.parse_args()
    from scripts.model_staging import output_directory
    output=output_directory(args.model_output) if not args.generate_only else None
    directory=Path('training/jitter10');directory.mkdir(parents=True,exist_ok=True);path=directory/'broad-v2.jsonl'
    generate(path,args.records,args.workers)
    if not args.generate_only:
        from train_jitter10_models import train
        train(path,output,args.epochs)

if __name__=='__main__':main()
