"""Owned desktop concurrency and actual queued linear-export readback."""
import hashlib
import json
import time

import numpy as np


def run(window, app, out):
    from .jobs import Jobs
    from .jitter_contract import JitterRequest
    from .jitter_search import run as jitter
    from .model import example
    from .render import GPU, cpu_preview
    from .session import DocumentSession
    from .ui.productivity import ExportQueue
    import OpenEXR

    def until(predicate, seconds=120):
        end=time.monotonic()+seconds
        while not predicate():
            app.processEvents();time.sleep(.001)
            if time.monotonic()>end:raise RuntimeError('Concurrent acceptance timed out')
    window.jobs.cancel();until(window.jobs.drained)
    p=example('Studio singlet');p.preview.update(render_samples=6,adaptive_sampling=False,exposure=5.)
    snapshot=DocumentSession(p).snapshot();document_hash=hashlib.sha256(snapshot.document).hexdigest()
    reference={}
    gpu=GPU() if window.gpu is not None else None
    try:
        reference['cpu']=[cpu_preview(p,48,32,sample) for sample in range(9)]
        if gpu:reference['cuda']=[gpu.render(p,48,32,sample) for sample in range(9)]
    finally:
        if gpu:gpu.close()
    queue=ExportQueue(window);queue.show()
    for backend,samples in [('cpu',4),*([('cuda',4),('cuda',9)] if 'cuda' in reference else [])]:
        queue.entries.append({'snapshot':snapshot,'name':p.name,'path':str(out/f'queued-{backend}-{samples}.exr'),
            'preset':{'mode':'reference','backend':backend,'samples':samples,'width':48,'height':32,
                      'minimum_samples':samples,'require_qualified':True},'state':'queued'})
    queue.refresh()
    reports,errors=[],[]
    jobs=Jobs(lambda revision,kind,result:reports.append(result.report),lambda revision,kind,error:errors.append(str(error)))
    request=JitterRequest.create(p,{'preset':'Quick','evaluations':16,'seconds':15,'guidance':False,
                                  'local_models':False,'local_learning':False,'goals':[{'type':'rms_spot'}]})
    try:
        window.replace_document(p);queue.start()
        jobs.submit(0,'acceptance-jitter',lambda cancel:jitter(request,cancel))
        delivered=0
        for index in range(12):
            candidate=window.p.clone();candidate.sensor_distance+=.002*(index+1)
            window.update_draft(candidate);app.processEvents();time.sleep(.01)
            delivered+=int(window.draft_shown_generation>=window.interaction_start)
        until(lambda:window.draft_shown_generation>=window.interaction_start)
        delivered=max(1,delivered)
        window.commit_interaction(window.interaction_candidate or window.p)
        until(lambda:queue.running is None and all(e['state']!='queued' for e in queue.entries) and jobs.drained() and bool(reports or errors))
        assert not errors,errors
        rows=[]
        for entry in queue.entries:
            assert entry['state']=='done',entry['state']
            path=out / (f"queued-{entry['preset']['backend']}-{entry['preset']['samples']}.exr")
            with OpenEXR.File(str(path)) as file:actual=file.channels()['RGB'].pixels.copy()
            backend=entry['preset']['backend'];samples=entry['preset']['samples']
            expected=np.mean(reference[backend][:samples],axis=0)
            np.testing.assert_allclose(actual,expected,rtol=3e-6,atol=1e-9)
            metadata=json.loads(path.with_suffix(path.suffix+'.json').read_text())
            assert metadata['diagnostics']['samples']==samples
            assert metadata['diagnostics']['backend']==backend.upper()
            assert metadata['linear_EXR_exposure_applied'] is False
            assert metadata['prescription']['preview']['render_samples']==6
            rows.append({'backend':backend,'samples':samples,'shape':list(actual.shape),
                         'maximum_absolute_error':float(abs(actual-expected).max()),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()})
        assert hashlib.sha256(snapshot.document).hexdigest()==document_hash
        result={'passed':True,'exports':rows,'concurrent_jitter':{'status':reports[0]['status'],
            'apply_allowed':reports[0]['apply_allowed'],'evaluations':reports[0]['evaluations']},
            'draft_observations':delivered,'snapshot_sha256':document_hash,'queue_timings':list(queue.jobs.timings),
            'scope':'Actual native CPU/CUDA queued exports, independent OpenEXR readback, concurrent desktop drafts and CPU Jitter. Exposure remains display-only. CPU-only runs exercise the real CPU export path; no GPU-free hardware claim.'}
        (out/'concurrency-export.json').write_text(json.dumps(result,indent=2))
        return result
    finally:
        jobs.close();queue.cancel();queue.jobs.close();queue.close();window.end_interaction()
