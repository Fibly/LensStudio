"""Packaged runtime: native tracing, edit/save, solve, tolerance, export and chart."""
from pathlib import Path
import json,os,hashlib
import numpy as np

def run(directory):
    from .model import example,Project
    from .optics import focal_lengths,autofocus,analyze
    from .render import GPU,save_image,cpu_preview
    from .exchange import write_step,write_pdf,write_dxf,write_zmx,read_zmx
    from .scene import MeshScene
    from .optimize import solve
    from .tolerancing import monte_carlo
    from .runtime import VERSION,export_diagnostics
    import cadquery as cq,ezdxf
    from pypdf import PdfReader
    directory=Path(directory);directory.mkdir(parents=True,exist_ok=True);forced=os.environ.get('LENSSTUDIO_BACKEND')=='cpu';report={'version':VERSION,'forced_cpu':forced}
    from .fast_preview import FastPreview
    from .physical_models import coating_amplitudes
    from .transforms import transform_selection
    from .geometry import frames
    study=example('Counterrotating anamorphic study');fast=FastPreview()
    for scene_name in ('Focus chart','Depth study','Bokeh lights'):
        study.preview['scene']=scene_name;estimated,metadata=fast.render(study,80,53);assert np.isfinite(estimated).all() and metadata['estimate']
    study=transform_selection(study,range(len(study.surfaces)),'move',[2,1,0]);study.save(directory/'counterrotating-study.lens')
    assert np.linalg.norm(frames(study)[0][1][:2])>1;report['counterrotating_and_fast_scenes']=True
    film=coating_amplitudes(1,1.5,[(np.sqrt(1.5),0,.55/(4*np.sqrt(1.5)))],.55,1)
    assert film['R']<1e-24 and abs(film['T']-1)<1e-12;report['coherent_film_fixture']=True
    from .library import Library
    from .analysis_runs import execute,save_run
    library=Library(directory/'library');source=example('Counterrotating anamorphic study');shape=library.save_shape(source,range(len(source.surfaces)),'mechanism')
    inserted,ids=library.insert_shape(example(),shape['id'],0)
    assert len(inserted.motion['laws'])==len(source.motion['laws']) and len({s.uid for s in inserted.surfaces})==len(inserted.surfaces)
    preset=library.save_project(source);assert library.open(preset['id']).to_dict()==source.to_dict();report['managed_library_and_shape']=True
    science=example();science.analysis['backend']='cpu';system=execute(science,'system',{'grid':5});run_path=save_run(science,'system',{'grid':5},system,directory/'analysis-runs')
    assert Path(run_path).exists();report['reproducible_system_run']=True
    from .model import Surface
    from .radiometry import report as calibrated_report
    calibrated=example();calibrated.surfaces=[Surface(0,0,5,'Air','plane')];calibrated.sensor_distance=20.;calibrated.analysis['backend']='cpu'
    calibrated.physics.update(radiometry=True,radiometric_source={'type':'uniform_radiance','spectrum':[[.5,2.],[.6,2.]]})
    assert abs(calibrated_report(calibrated,n=17)['rows'][0]['irradiance_W_m2']/(.2*np.pi*25/425)-1)<.002;report['calibrated_radiometry_fixture']=True
    calibrated.surfaces[0].material='Glass'
    # Independent n=1.5 Fresnel/etendue fixture, 5 mm aperture, 20 mm sensor gap.
    assert abs(calibrated_report(calibrated,n=17)['rows'][0]['irradiance_W_m2']/.07982421526913455-1)<.002;report['immersed_radiometry_fixture']=True
    p=autofocus(example(),2000);p.surfaces[0].radius+=.01;p.save(directory/'selftest.lens');p=Project.load(directory/'selftest.lens');report['efl']=list(focal_lengths(p));report['save_reopen']=True
    gpu=None
    if not forced:
        try:gpu=GPU()
        except (OSError,RuntimeError,AttributeError) as exc:report['fallback_reason']=str(exc)
    im=gpu.render(p,128,80,0) if gpu else cpu_preview(p,128,80,0);save_image(directory/'selftest.exr',im);report['preview_nonblank']=bool(np.isfinite(im).all() and im.max()>.1)
    write_step(p,directory/'selftest.step');report['step_volume']=cq.importers.importStep(str(directory/'selftest.step')).val().Volume()
    write_pdf(p,directory/'selftest.pdf');report['pdf_pages']=len(PdfReader(directory/'selftest.pdf').pages)
    write_dxf(p,directory/'selftest.dxf');report['dxf_entities']=len(ezdxf.readfile(directory/'selftest.dxf').modelspace())
    write_zmx(p,directory/'selftest.zmx');report['zmx_surfaces']=len(read_zmx(directory/'selftest.zmx').surfaces)
    scene=MeshScene(np.array([[[-1,-1,-5],[1,-1,-5],[0,1,-5]]]),np.ones((1,3)),np.zeros((1,3,2)),[None]);report['scene_backend']=scene.backend;report['scene_hit']=scene.intersect([[0,0,0]],[[0,0,-1]]).tolist();scene.close()
    from .project_bundle import save_bundle,load_bundle
    save_bundle(p,directory/'selftest.lenspack');report['portable_roundtrip']=load_bundle(directory/'selftest.lenspack').to_dict()==p.to_dict()
    if gpu:
        p.wavelengths=[.5875618];gpu.render(p,128,80,0);before=gpu.stats();gpu.render(p,128,80,1);report['gpu_buffer_reuse']=gpu.stats()==before
        report['cpu_cuda_preview_error']=float(np.max(abs(cpu_preview(p,128,80,0)-gpu.render(p,128,80,0))));gpu.close()
        assert report['gpu_buffer_reuse'] and report['cpu_cuda_preview_error']<2e-6
    p.fields=[0.];p.wavelengths=[.5875618];p.configurations=p.configurations[:1];p.optimization.update(evaluation_budget=4,sample_grid=5,operands=[dict(type='sensor_distance',target=50.,weight=1.,tolerance=.1)])
    candidate,opt=solve(p,[dict(surface=-1,property='sensor_distance',lower=48.,upper=55.)],50.);report['optimization_evaluations']=opt['evaluations'];report['optimization_review_required']=opt['candidate_review_required']
    p.tolerancing.update(trials=3,sample_grid=5,variables=[dict(property='radius',surface_uid=p.surfaces[0].uid,lower=-.01,upper=.01)])
    tolerance=monte_carlo(p);report['tolerance_accounting']=len(tolerance['trials'])==3
    (directory/'tolerancing.json').write_text(json.dumps(tolerance,indent=2));(directory/'optimization.json').write_text(json.dumps(opt,indent=2))
    # Automatic sends traces this small to the CPU on purpose, so the GPU
    # check asks for CUDA explicitly.
    probe=p.clone()
    if not forced:probe.analysis['backend']='cuda'
    report['analysis_backend']=analyze(probe,n=9)['backend'];report['chart_sha256']=hashlib.sha256((Path(__file__).parent/'assets/focus-chart.webp').read_bytes()).hexdigest()
    export_diagnostics(directory/'diagnostics.zip',report['analysis_backend'])
    report['passed']=bool(report['preview_nonblank'] and report['step_volume']>0 and report['pdf_pages']>=4 and report['dxf_entities']>=5 and report['zmx_surfaces']==len(p.surfaces) and report['portable_roundtrip'] and report['tolerance_accounting'] and report['optimization_review_required'])
    assert np.allclose(report['scene_hit'],[[0,5,.25,.5]])
    if forced:assert report['analysis_backend']=='CPU' and report['scene_backend']=='CPU'
    (directory/'selftest.json').write_text(json.dumps(report,indent=2));assert report['passed'];return report
