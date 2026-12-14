"""Seeded physical/pose cases compared with independent Python transport."""
import json,os,sys
import numpy as np
from qualify_release063 import ROOT,source_hash
sys.path.insert(0,str(ROOT))
from studio.model import example
from studio.optics import packed,_core
from studio.physical_models import apply_events_reference,physical_data
from studio.render import GPU
root=ROOT/'validation/release-0.6.4';os.environ['LOCALAPPDATA']=str(root/'physical-stress-user')
before=source_hash();rng=np.random.default_rng(104729);gpu=GPU(interactive=False);rows=[]
try:
    for index in range(64):
        p=example(('Studio singlet','Double Gauss study','Zoom study','Counterrotating anamorphic study')[index%4])
        p.zoom=float(rng.random());p.physics.update(coatings=True,polarization=True,absorption=True)
        vector=rng.normal(size=3);vector*=rng.random()/np.linalg.norm(vector);p.physics['source_stokes']=[1.,*vector]
        wavelength=float(rng.uniform(.4,.75));layers=[{'n':float(rng.uniform(1.05,2.5)),'k':float(rng.uniform(0,.02)),'thickness_um':float(rng.uniform(.005,.25))} for _ in range(1+index%8)]
        p.coatings={'stress-stack':{'layers':layers}}
        for j,surface in enumerate(p.surfaces):
            if surface.kind!='stop' and j%2==0:surface.coating='stress-stack'
        p.surfaces[0].tilt=list(rng.uniform(-.5,.5,3));p.surfaces[0].decenter=[*rng.uniform(-.25,.25,2),0.]
        for material in p.materials.values():material.absorption=[[.38,float(rng.uniform(0,.04))],[.78,float(rng.uniform(.04,.08))]]
        s=packed(p,wavelength);o=np.column_stack([rng.uniform(-8,8,(128,2)),np.full(128,-100.)]);d=np.column_stack([rng.uniform(-.025,.025,(128,2)),np.ones(128)])
        reverse=index%3==1;path=[1,0] if index%3==2 else []
        if reverse:o[:,2]=p.image_plane()+50;d[:,2]=-1
        rays,events,counts=_core.trace_events(s,o,d,float('nan'),path,reverse,np.empty((0,4)),True)
        expected=apply_events_reference(p,rays,events,counts,wavelength,reverse)
        meta,layers_data,flags,source=physical_data(p,wavelength)
        cpu=_core.physical_events(rays,events,counts,meta,layers_data,flags,source,wavelength,reverse)
        cuda=gpu.trace_weighted(p,s,o,d,float('nan'),wavelength,reverse,path)
        errors={}
        for backend,result in (('compiled_cpu',cpu),('cuda',cuda)):
            for label,a,b in zip(('rays','jones','stokes'),result,expected):
                np.testing.assert_allclose(a,b,atol=5e-11,rtol=5e-11)
                errors[backend+'_'+label]=float(np.max(abs(a-b)))
        rows.append({'case':index,'fixture':p.name,'wavelength_um':wavelength,'layers':len(layers),'reverse':reverse,'reflection_path':path,'ray_count':128,'surviving_rays':int(rays[:,8].sum()),'maximum_errors':errors})
    assert source_hash()==before
    report={'passed':True,'seed':104729,'source_sha256_before':before,'source_sha256_after':source_hash(),'rows':rows,'method':'64 seeded cases, 8192 rays; 1-8 absorbing coating layers, source polarization, absorption, wavelength, zoom, small decenter/tilt, reverse and reflection paths; shared geometric event witnesses plus independent existing Python complex-amplitude transport.'}
finally:gpu.close()
(root/'physical-stress.json').write_text(json.dumps(report,indent=2),encoding='utf8');print('64 physical stress cases passed',flush=True)
