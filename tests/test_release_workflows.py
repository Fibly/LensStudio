import pytest
from studio.model import example

def test_focus_suggestions_never_split_cemented_doublet():
    from studio.design import suggest_focus_groups
    p=example('Achromatic doublet');groups=suggest_focus_groups(p)
    assert groups[0]['surfaces']==[0,1,2]
    p=example('Double Gauss study');groups=suggest_focus_groups(p)
    assert len(groups)<=5
    for i,s in enumerate(p.surfaces[:-1]):
        if s.material!='Air':assert any(i in g['surfaces'] and i+1 in g['surfaces'] for g in groups)

def test_local_optimizer_rejects_enabled_invalid_clearance_before_solving():
    from studio.optimize import solve
    p=example();p.surfaces[0].thickness=.01;p.constraints={'enabled':True,'min_edge_thickness_mm':0.}
    with pytest.raises(ValueError,match='thickness|clearance'):
        solve(p,[{'surface':0,'property':'radius','lower':40,'upper':60}],50)

def test_configuration_bundle_preserves_selected_image_planes(tmp_path):
    from studio.exchange import write_zmx_configurations,read_zmx
    p=example('Zoom study');report=write_zmx_configurations(p,tmp_path/'zoom.zmx')
    assert len(report['files'])==2
    for item in report['files']:
        q=read_zmx(tmp_path/item['file']);assert q.image_plane()==pytest.approx(p.image_plane())
    assert (tmp_path/'zoom-configurations.csv').exists()

def test_conversion_report_exposes_motion_and_unsupported_surface():
    from studio.exchange import conversion_report
    p=example('Anamorphic study');r=conversion_report(p,'zmx')
    assert not r['can_export'] and r['errors']
    p=example('Zoom study');r=conversion_report(p,'zmx')
    assert r['warnings']

def test_pupil_and_f_number_preserve_clear_apertures():
    from studio.model import Surface
    from studio.optics import pupil_info,set_f_number
    p=example();p.surfaces.insert(0,Surface(0,5,5,'Air','stop'))
    assert pupil_info(p)['entrance'][0]['radius_mm']==pytest.approx(5)
    q=set_f_number(p,8)
    assert pupil_info(q)['f_number_xy'][0]==pytest.approx(8)
    assert q.surfaces[1].aperture==p.surfaces[1].aperture

def test_schema_one_migrates_and_portable_model_roundtrip(tmp_path):
    from studio.model import Project
    from studio.project_bundle import save_bundle,load_bundle
    p=example();d=p.to_dict();d['schema']=1;assert Project.from_dict(d).to_dict()['schema']==4
    asset=tmp_path/'model.json';asset.write_text('{"private":"local"}');p.jitter['reference_model']=str(asset)
    path=tmp_path/'portable.lenspack';save_bundle(p,path);asset.unlink();q=load_bundle(path)
    from pathlib import Path
    assert Path(q.jitter['reference_model']).read_text()=='{"private":"local"}'

def test_focus_offsets_interpolate_across_zoom_and_distance():
    p=example();p.focusing={'enabled':True,'groups':[{'name':'Cell','surfaces':[0,1],'travel':[-5,5]}], 'samples':[
        {'zoom':z,'distance_mm':d,'offsets':{'Cell':v}} for z,d,v in [(0,500,0),(0,1000,2),(1,500,2),(1,1000,4)]]}
    assert p.positions(.5,1/0.0015)[0]==pytest.approx(2)

def test_portable_snapshot_keeps_external_gltf_dependencies(tmp_path):
    import json
    from pathlib import Path
    from studio.project_bundle import save_bundle,load_bundle
    p=example();scene=tmp_path/'scene.gltf';buffer=tmp_path/'mesh.bin'
    buffer.write_bytes(b'geometry');scene.write_text(json.dumps({'asset':{'version':'2.0'},'buffers':[{'uri':'mesh.bin','byteLength':8}]}))
    snapshot=p.to_dict();snapshot['preview']['scene_path']=str(scene);p.snapshots['Earlier scene']=snapshot
    save_bundle(p,tmp_path/'portable.lenspack');scene.unlink();buffer.unlink()
    q=load_bundle(tmp_path/'portable.lenspack');restored=Path(q.snapshots['Earlier scene']['preview']['scene_path'])
    uri=json.loads(restored.read_text())['buffers'][0]['uri']
    assert (restored.parent/uri).read_bytes()==b'geometry'

def test_portable_bundle_rejects_asset_traversal(tmp_path):
    import json,zipfile,hashlib
    from studio.project_bundle import load_bundle
    path=tmp_path/'unsafe.lenspack';data=b'bad';member='assets/../../escaped'
    with zipfile.ZipFile(path,'w') as z:
        z.writestr('project.json',json.dumps(example().to_dict()))
        z.writestr('assets.json',json.dumps({member:hashlib.sha256(data).hexdigest()}));z.writestr(member,data)
    with pytest.raises(ValueError,match='Unsafe'):load_bundle(path)

def test_cpu_scene_reference_hits_and_misses():
    import numpy as np
    from studio.scene import cpu_intersect
    hit=cpu_intersect(np.array([[[-1,-1,-5],[1,-1,-5],[0,1,-5]]]),[[0,0,0],[4,4,0]],[[0,0,-1],[0,0,-1]])
    assert hit[0]==pytest.approx([0,5,.25,.5]);assert hit[1,0]==-1

def test_joint_focus_zoom_solve_keeps_sensor_and_improves_near_focus():
    from studio.design import focus_optimize,finite_spots
    p=example();p.fields=[0];p.wavelengths=[.5875618]
    for s in p.surfaces:s.group='Cell';s.aperture=4
    p.configurations[1]['groups']={'Cell':.2}
    p.focusing={'enabled':False,'groups':[{'name':'Cell','surfaces':[0,1],'travel':[-8,2]}],'samples':[]}
    before=finite_spots(p,500,5)[0]['rms_mm'];q,report=focus_optimize(p,[500,2000],5)
    assert q.image_plane()==p.image_plane()
    assert len(report['samples'])==4
    assert finite_spots(q,500,5)[0]['rms_mm']<before
    for zoom in (0,.5,1):
        q.zoom=zoom;q.preview['distance']=800;q.validate()

def test_internal_stop_lenssim_roundtrip(tmp_path):
    from studio.model import Surface
    from studio.exchange import write_lenssim,read_lenssim
    from studio.optics import trace
    p=example('Zoom study');p.surfaces[1].thickness=7;p.surfaces.insert(2,Surface(0,8,3,'Air','stop'))
    path=tmp_path/'stop.txt';write_lenssim(p,path);q=read_lenssim(path)
    assert q.positions()==pytest.approx(p.positions())
    assert q.image_plane()==pytest.approx(p.image_plane())
    assert trace(q,[[1,0,-10]],[[0,0,1]])[:,:6]==pytest.approx(trace(p,[[1,0,-10]],[[0,0,1]])[:,:6],abs=1e-6)
