import json
import numpy as np
from studio.model import example


def test_run_snapshot_exports_and_comparison(tmp_path):
    from studio.analysis_runs import save_run,compare,export_csv
    p=example();a=save_run(p,'system',{'grid':17},{'backend':'CPU','power':np.array([1.,2.]),'unbounded':float('inf')},tmp_path)
    p.surfaces[0].radius=55;b=save_run(p,'system',{'grid':17},{'backend':'CPU','power':[2.,4.]},tmp_path)
    record=json.loads(a.read_text());assert record['prescription']['surfaces'][0]['radius']==50
    assert record['result']['unbounded']=='infinity' and record['engine']['reported_backend']=='CPU'
    assert compare(a,b)['metrics'][0]['delta']==1
    export_csv(a,tmp_path/'run.csv');assert 'result.power[0]' in (tmp_path/'run.csv').read_text()
    assert a.with_name('prescription.lenspack').exists()


def test_rotary_batch_sweep_saves_conditions(tmp_path):
    from studio.analysis_runs import batch
    p=example('Counterrotating anamorphic study');p.fields=[0.];p.wavelengths=[.5875618];p.save(tmp_path/'study.lens')
    rows=batch({'jobs':[{'project':str(tmp_path/'study.lens'),'kind':'spots','settings':{'grid':9,'backend':'cpu'},'conditions':{'distances':[1500.,'inf'],'controls':{'front_corrector':[0.,1.]}}}]},tmp_path/'runs')
    assert len(rows)==4 and all(row['success'] for row in rows)
    for row in rows:
        run=json.loads(__import__('pathlib').Path(row['run']).read_text());assert 'controls' in run['settings']['condition']


def test_shape_keeps_internal_links_and_rotation_units(tmp_path):
    from studio.library import Library
    from studio.transforms import transform_selection
    p=example('Counterrotating anamorphic study');p.motion['controls']['front_corrector']['value']=.4
    p.links=[{'target':{'surface_uid':p.surfaces[2].uid,'property':'radius'},'expression':'-r','inputs':{'r':{'surface_uid':p.surfaces[0].uid,'property':'radius'}}}]
    p.parameter_rules=[{'surface_uid':p.surfaces[0].uid,'property':'aperture','lower':5.,'upper':20.}]
    library=Library(tmp_path/'library');entry=library.save_shape(p,[0,1,2,3],'Counterrotators')
    q,ids=library.insert_shape(example(),entry['id'],2);assert q.links[0]['target']['surface_uid']==q.surfaces[4].uid
    assert q.surfaces[2].thickness==2 and q.parameter_rules[0]['surface_uid']==q.surfaces[2].uid
    scaled=transform_selection(p,[0,1,2,3],'scale',1.5)
    assert [law['max'] for law in scaled.motion['laws'][:2]]==[45.,-45.]
