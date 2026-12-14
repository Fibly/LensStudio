"""Generate an offline physical-solver pilot and train small NumPy ensembles.

Families and all their perturbations stay together. No tester-side training
dependencies, internet data, proprietary prescriptions or predicted labels.
Use --records 100000 for the next corpus stage; JSONL is resumable.
"""
import argparse,hashlib,json,os,sys
os.environ.setdefault('OPENBLAS_NUM_THREADS','1');os.environ.setdefault('OMP_NUM_THREADS','1')
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
from studio.model import Project,Surface,Material
from studio.optics import autofocus,analyze
from studio.design import manufacturing_check
from studio.jitter_model import descriptor,HEADS


def family(index):
    rng=np.random.default_rng(91231+index);count=1+index%4;scale=rng.uniform(7,15);focal=rng.uniform(40,120)
    p=Project(name=f'Generated pilot family {index}',materials={'Air':Material('Air',coefficients=[1.])});p.analysis['backend']='cpu';p.wavelengths=[.5875618];p.fields=[0.]
    fractions=rng.uniform(.3,1,count);fractions/=fractions.sum()
    if count>=3:
        fractions[1]*=-.4;fractions/=fractions.sum()
    for element in range(count):
        n=rng.uniform(1.47,1.78);abbe=rng.uniform(30,75);name=f'Generated glass {element}';p.materials[name]=Material.from_abbe(name,n,abbe)
        bend=rng.uniform(.2,.8);power=fractions[element]/focal;curvature=power/(n-1)
        p.surfaces.extend([Surface(1/(curvature*bend),rng.uniform(2,5),scale,name,group=f'E{element}'),Surface(-1/(curvature*(1-bend)),rng.uniform(2,8),scale,'Air',group=f'E{element}')])
    p.surfaces[-1].thickness=0.;p.sensor_distance=300.
    try:p=autofocus(p,2000.)
    except ValueError:p.sensor_distance=100.
    return p


def generate(path,count):
    done=sum(1 for _ in path.open()) if path.exists() else 0
    bases=[family(i) for i in range(48)]
    with path.open('a',encoding='utf8') as stream:
        for index in range(done,count):
            group=index%48;rng=np.random.default_rng(42000+index);p=bases[group].clone()
            for s in p.surfaces:
                s.radius*=rng.uniform(.90,1.10);s.thickness*=rng.uniform(.90,1.10);s.aperture*=rng.uniform(.92,1.)
            distance=float(rng.uniform(1200,6000));field=rng.uniform(-6,6,2).tolist();wave=float(rng.choice([.4861327,.5875618,.6562725]))
            p.sensor_distance*=rng.uniform(.96,1.04);p.wavelengths=[wave];p.analysis.update(reference_wavelength=wave,fields=[{'x':field[0],'y':field[1]}]);p.preview['distance']=distance
            condition={'zoom':0.,'distance':distance,'field':field,'wavelength':wave,'source_direction':[.1,.05],'controls':{}}
            vector=descriptor(p,condition);feasible=False;values=[0.,0.,0.,0.,0.];reason=None
            try:
                p.validate();manufacturing_check(p,{'min_edge_thickness_mm':.2,'min_air_gap_mm':.05,'max_surface_slope':1.})
                data=analyze(p,7,distance=distance);row=data['rows'][0]
                feasible=bool(np.isfinite([row['rms_mm'],data['efl_x_mm'],data['efl_y_mm']]).all() and min(data['efl_x_mm'],data['efl_y_mm'])>0 and row['throughput_fraction']>=.05)
                if feasible:
                    from studio.bokeh import point_bundle
                    band=point_bundle(p,field,distance=distance,n=7)[0];transmission=float(band['rays'][:,7].sum()/band['total_rays'])
                    values=[row['rms_mm'],data['efl_x_mm'],data['efl_y_mm'],transmission,1.]
            except ValueError as error:reason=str(error)
            record={'record':index,'family':group,'descriptor':vector.tolist(),'metrics':values,'feasible':feasible,'reason':reason,'pupil_grid':7,'condition':condition,'prescription':p.to_dict()}
            stream.write(json.dumps(record)+'\n')
            if (index+1)%500==0:stream.flush();print(f'Physical records {index+1}/{count}',flush=True)


def train(path,output,epochs):
    from scripts.model_staging import output_directory,reference_wavelength
    output=output_directory(output)
    rows=[json.loads(line) for line in path.open()];analysis_reference=None
    for row in rows:analysis_reference=reference_wavelength(row,analysis_reference)
    x=np.asarray([r['descriptor'] for r in rows],np.float32);raw=np.asarray([r['metrics'] for r in rows],np.float32);families=np.asarray([r['family'] for r in rows]);held=np.array([3,4,9,14,19,20,25,30,35,36,41,46]);test=np.isin(families,held);valid=raw[:,-1]>0
    # Three complete families per element count are held out. Audit every
    # perturbation across the split with audit_jitter9_corpus.py before promotion.
    y=raw.copy();y[:,:3]=np.log1p(y[:,:3]/np.array([.01,50.,50.],np.float32))
    mean=x[~test].mean(0);scale=np.maximum(x[~test].std(0),1e-3);center=y[~test&valid].mean(0);spread=np.maximum(y[~test&valid].std(0),.1);center[4]=.5;spread[4]=.5
    xn=(x-mean)/scale;yn=(y-center)/spread;weights={'x_mean':mean,'x_scale':scale,'y_mean':center,'y_scale':spread,'coverage_low':x[~test].min(0),'coverage_high':x[~test].max(0)};ensemble=3;losses=[]
    mask=np.tile(valid[:,None],(1,5)).astype(np.float32);mask[:,4]=1.
    train_indices=np.flatnonzero(~test)
    from threadpoolctl import threadpool_limits
    with threadpool_limits(limits=1):
        for member in range(ensemble):
            rng=np.random.default_rng(882+member);w1=rng.normal(0,1/np.sqrt(x.shape[1]),(x.shape[1],64)).astype(np.float32);b1=np.zeros(64,np.float32);w2=rng.normal(0,.05,(64,5)).astype(np.float32);b2=np.zeros(5,np.float32);params=[w1,b1,w2,b2];first=[np.zeros_like(v) for v in params];second=[np.zeros_like(v) for v in params];step=0
            for epoch in range(epochs):
                order=rng.permutation(train_indices)
                for start in range(0,len(order),128):
                    ids=order[start:start+128];z=xn[ids];h=np.tanh(z@w1+b1);pred=h@w2+b2;error=(pred-yn[ids])*mask[ids];out=2*error/len(ids);hidden=(out@w2.T)*(1-h*h);grad=[z.T@hidden,hidden.sum(0),h.T@out,out.sum(0)];step+=1
                    for i,(param,g) in enumerate(zip(params,grad)):
                        g=np.clip(g,-10,10);first[i]=.9*first[i]+.1*g;second[i]=.999*second[i]+.001*g*g;param-=.0015*(first[i]/(1-.9**step))/(np.sqrt(second[i]/(1-.999**step))+1e-8)
            for key,value in zip(('w1','b1','w2','b2'),params):weights[f'{key}_{member}']=value
            pred=np.tanh(xn@w1+b1)@w2+b2
            losses.append(float(np.mean(((pred[test]-yn[test])*mask[test])**2)))
            print(f'Ensemble member {member+1}: held-out normalized MSE {losses[-1]:.5f}',flush=True)
    output.mkdir(parents=True,exist_ok=True);np.savez_compressed(output/'weights.npz',**weights)
    metadata={'model_id':'lens-studio-jitter-pilot-v1','descriptor_version':1,'analysis_reference_wavelength_um':analysis_reference,'heads':list(HEADS),'ensemble_members':ensemble,'hidden_units':64,
              'training_records':int((~test).sum()),'pilot_records':len(rows),'feasible_records':int(valid.sum()),'training_family_count':36,'held_out_families':held.tolist(),
              'weights_sha256':hashlib.sha256((output/'weights.npz').read_bytes()).hexdigest(),'corpus_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
              'generator_source_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'solver':'Independent FP64 CPU physical optical transport; actual 7-grid labels; no surrogate-generated targets',
              'training':'NumPy tanh ensemble, masked objective regression and feasibility head, Adam; seed 882-884','split':'Complete generated prescription families, with all perturbations and condition variants grouped',
              'coverage':{'surfaces':[2,8],'field_limit_deg':6.,'wavelength_um':[.4861327,.6562725],'distance_mm':[1200.,6000.]},
              'performance_admitted':False,'qualification':{'held_out_normalized_mse':losses,'performance':'Pending exact held-out search qualification; experimental until both speed and merit targets pass'},
              'limits':'Pilot excludes alignment, aspheres/cylinders, structural changes, motion, barrel, coatings/polarization/absorption and wave/image/flare goals. No universal pretrained advantage is claimed.'}
    (output/'metadata.json').write_text(json.dumps(metadata,indent=2));print(json.dumps({'records':len(rows),'feasible':int(valid.sum()),'heldout_mse':losses},indent=2),flush=True)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--records',type=int,default=5000);parser.add_argument('--epochs',type=int,default=180);parser.add_argument('--model-output',type=Path,default=Path('training/jitter9/model-v1'));args=parser.parse_args()
    from scripts.model_staging import output_directory
    output=output_directory(args.model_output)
    directory=Path('training/jitter9');directory.mkdir(parents=True,exist_ok=True);path=directory/'pilot.jsonl';generate(path,args.records);train(path,output,args.epochs)


if __name__=='__main__':main()
