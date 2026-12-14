"""Equal-sampling comparisons against the frozen 0.6.3 source and binaries."""
import argparse,hashlib,importlib,json,os,sys,time,types,zipfile
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))


def baseline():
    folder=ROOT/'.build-tmp/scientific-acceleration-baseline/unpacked'
    if not (folder/'studio/render.py').exists():
        folder.mkdir(parents=True,exist_ok=True)
        with zipfile.ZipFile(folder.parent/'source.zip') as archive:
            for member in archive.infolist():
                target=(folder/member.filename).resolve()
                if not target.is_relative_to(folder.resolve()):raise ValueError('Baseline archive path escapes staging')
            archive.extractall(folder)
    manifest=json.loads((folder.parent/'manifest.json').read_text())
    for name,digest in manifest.items():
        assert hashlib.sha256((folder/name).read_bytes()).hexdigest()==digest, name
    module=types.ModuleType('lens_baseline');module.__path__=[str(folder/'studio')];sys.modules['lens_baseline']=module
    old=importlib.import_module('lens_baseline.render')
    assert old._core.ABI_VERSION==6
    return old


def paired(before,after,n=25):
    print('Paired measurement started',flush=True)
    before();after();a=[];b=[]
    for i in range(n):
        for fn,values in ((before,a),(after,b)) if i%2==0 else ((after,b),(before,a)):
            start=time.perf_counter();fn();values.append((time.perf_counter()-start)*1000)
    old=float(np.median(a));new=float(np.median(b));p95old=float(np.percentile(a,95));p95new=float(np.percentile(b,95))
    return {'samples':n,'baseline_median_ms':old,'new_median_ms':new,'speedup':old/new,
            'baseline_p95_ms':p95old,'new_p95_ms':p95new,
            'default_acceleration_gate':new<=old*.8 and p95new<=p95old*1.05}


def profile():
    from studio.model import example
    from studio.render import GPU,cpu_preview
    from studio.scene import MeshScene,render_scene,cpu_intersect
    from studio.optics import _core,packed
    from qualify_release063 import source_hash
    source_before=source_hash()
    old=baseline();old_gpu=old.GPU();gpu=GPU();rows={}
    try:
        for name in ('Studio singlet','Double Gauss study','Zoom study'):
            p=example(name)
            for mode,a,b in [('CPU',lambda:old.cpu_preview(p,320,213),lambda:cpu_preview(p,320,213)),('CUDA',lambda:old_gpu.render(p,320,213),lambda:gpu.render(p,320,213))]:
                expected=a();actual=b();np.testing.assert_allclose(actual,expected,rtol=2e-4,atol=2e-5)
                rows[name+' / '+mode]={**paired(a,b),'max_absolute_image_difference':float(np.max(abs(actual-expected))),'identical_sampling':True}
        vertices=np.array([[[-200,-200,0],[200,-200,0],[-200,200,0]],[[200,200,0],[-200,200,0],[200,-200,0]]],float)
        colors=np.tile([.7,.5,.3],(2,1));uv=np.array([[[0,0],[1,0],[0,1]],[[1,1],[0,1],[1,0]]],float);texture=np.linspace(0,1,432).reshape(12,12,3)
        scene=MeshScene(vertices,colors,uv,[texture,texture]);old_scene=importlib.import_module('lens_baseline.scene').MeshScene(vertices,colors,uv,[texture,texture])
        try:
            assert scene.handle and old_scene.handle
            p=example();p.preview.update(subject_rotation_y=21.,subject_scale=1.7)
            a=lambda:importlib.import_module('lens_baseline.scene').render_scene(p,old_scene,320,213,0,old_gpu)
            b=lambda:render_scene(p,scene,320,213,0,gpu)
            expected=a();actual=b();np.testing.assert_allclose(actual,expected,atol=2e-5,rtol=4e-4)
            rows['Textured scene / CUDA OptiX']={**paired(a,b),'max_absolute_image_difference':float(np.max(abs(actual-expected))),'identical_sampling':True}
        finally:scene.close();old_scene.close()
        rng=np.random.default_rng(731);vertices=rng.normal(size=(2500,3,3))*10;o=rng.normal(size=(512,3))*30;d=rng.normal(size=(512,3));bvh=_core.SceneBVH(vertices)
        expected=cpu_intersect(vertices,o,d);actual=bvh.intersect(o,d);np.testing.assert_array_equal(actual[:,0],expected[:,0]);good=expected[:,0]>=0;np.testing.assert_allclose(actual[good,1:],expected[good,1:],rtol=1e-10,atol=1e-10)
        rows['Scene visibility / CPU BVH']=paired(lambda:cpu_intersect(vertices,o,d),lambda:bvh.intersect(o,d),9)
        p=example();p.physics.update(coatings=True,polarization=True,absorption=True,source_stokes=[1.,.2,.3,-.1]);p.materials['Glass'].absorption=[[.38,.03],[.78,.09]]
        p.coatings={'stack':{'layers':[{'n':1.7,'k':.01,'thickness_um':.13},{'n':1.3,'thickness_um':.07}]}};p.surfaces[0].coating='stack'
        x=np.linspace(-7,7,1024);o=np.column_stack([x,x*.13,np.full(len(x),-10.)]);d=np.tile([.01,.005,1.],(len(x),1));s=packed(p)
        from studio.optics import system_trace
        old_system=importlib.import_module('lens_baseline.optics').system_trace
        a=lambda:old_system(p,s,o,d,float('nan'))[0]
        b=lambda:system_trace(p,s,o,d,float('nan'))[0]
        expected=a();np.testing.assert_allclose(b(),expected,atol=5e-12,rtol=5e-12)
        rows['Physical trace / compiled CPU']=paired(a,b,9)
        c=lambda:gpu.trace_weighted(p,s,o,d,float('nan'),.5875618)[0]
        np.testing.assert_allclose(c(),expected,atol=5e-12,rtol=5e-12)
        rows['Physical trace / CUDA versus Python']=paired(a,c,9)
        rows['Physical trace / CUDA versus compiled CPU']=paired(b,c,25)
        from studio.fast_preview import FastPreview
        from studio import pupil_sampling as sampler
        for name in ('Studio singlet','Double Gauss study','Zoom study'):
            for backend,device in [('CPU',None),('CUDA',gpu)]:
                sampler._sparse.clear();sampler._importance.clear()
                p=example(name);fast=FastPreview();start=time.perf_counter();fast.render(p,320,213,gpu=device);cold=(time.perf_counter()-start)*1000
                values=[]
                for _ in range(25):
                    fast.images.clear();start=time.perf_counter();fast.render(p,320,213,gpu=device);values.append((time.perf_counter()-start)*1000)
                rows[name+' / Fast '+backend]={'cold_calibration_ms':cold,'cached_median_ms':float(np.median(values)),'cached_p95_ms':float(np.percentile(values,95)),'passed_33ms':np.percentile(values,95)<33}
        from studio.optics import analyze,wave_analysis
        old_optics=importlib.import_module('lens_baseline.optics')
        p=example();p.analysis['backend']='cuda';p.fields=[0.];p.wavelengths=[.5875618]
        for title,a,b in [('Scientific spots / CUDA',lambda:old_optics.analyze(p,n=17),lambda:analyze(p,n=17)),('Complete wave / CUDA',lambda:old_optics.wave_analysis(p,n=17,pixels=33),lambda:wave_analysis(p,n=17,pixels=33))]:
            expected=a();actual=b()
            if 'psf' in actual:np.testing.assert_allclose(actual['psf'],expected['psf'],atol=1e-9,rtol=1e-8)
            else:
                assert len(actual['rows'])==len(expected['rows'])
                for row,previous in zip(actual['rows'],expected['rows']):
                    assert row.keys()==previous.keys()
                    np.testing.assert_allclose(list(row.values()),list(previous.values()),atol=1e-9,rtol=1e-8,equal_nan=True)
            rows[title]=paired(a,b,9)
        assert source_before==source_hash()
        return {'passed':True,'source_sha256_before':source_before,'source_sha256_after':source_hash(),'rows':rows,'gpu_resources':gpu.telemetry(),'method':'Alternating paired complete jobs against immutable 0.6.3; identical samples, precision, units and physics. Timing excludes neither shading nor device transfers. Cold Fast calibration clears sparse and importance caches for each backend.'}
    finally:gpu.close();old_gpu.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--output',type=Path,required=True);args=parser.parse_args();args.output.parent.mkdir(parents=True,exist_ok=True)
    os.environ['LOCALAPPDATA']=str(args.output.parent/'qualification-user');report={}
    try:report=profile()
    except BaseException:
        import traceback
        report={'passed':False,'error':traceback.format_exc()};raise
    finally:
        encoded=json.dumps(report,indent=2,default=lambda value:value.item())
        args.output.write_text(encoded,encoding='utf8');print(encoded,flush=True)
