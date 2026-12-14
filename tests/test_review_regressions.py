import numpy as np
import pytest
from studio.model import example,Surface,Material


def test_moved_and_rotated_counterrotator_sweep_is_covariant():
    from studio.motion import couple_rotators
    from studio.geometry import frames,rotation
    from studio.transforms import transform_selection
    p=example();p.surfaces=[Surface(100,2,8,'Glass','cylinder'),Surface(0,3,8,'Air','plane'),Surface(-100,2,8,'Glass','cylinder'),Surface(0,0,8,'Air','plane')]
    p=couple_rotators(p,[0],[2]);p.motion['controls']['anastigmatizer']['value']=.5
    moved=transform_selection(p,range(4),'move',[10,2,4])
    rotated=transform_selection(moved,range(4),'rotate',[20,15,10],pivot=[0,0,0]);R=rotation([20,15,10])
    for factor in (0,.3,1):
        p.motion['controls']['anastigmatizer']['value']=factor;rotated.motion['controls']['anastigmatizer']['value']=factor
        for (a,x),(b,y) in zip(frames(p),frames(rotated)):
            np.testing.assert_allclose(y,R@(x+[10,2,4]),atol=1e-10)
            np.testing.assert_allclose(b,R@a,atol=1e-10)


def test_axial_law_cannot_split_rigid_glass():
    p=example();p.assemblies=[{'name':'Cell','surfaces':[s.uid for s in p.surfaces]}]
    p.motion.update(enabled=True,laws=[{'control':'focus','min':0,'max':1,'after_uid':p.surfaces[0].uid,'affected_uids':[p.surfaces[1].uid]}])
    with pytest.raises(ValueError,match='split'):p.validate()


def test_shape_retains_assembly_pickups_and_auxiliary_material(tmp_path):
    from studio.library import Library
    p=example();p.materials['Aux']=Material('Aux',coefficients=[1.6],index_offset=.2)
    p.assemblies=[{'name':'Cell','surfaces':[s.uid for s in p.surfaces]}]
    p.links=[{'target':{'assembly':'Cell','property':'decenter','axis':0},'inputs':{'r':{'surface_uid':p.surfaces[0].uid,'property':'radius'}},'expression':'.1*r'},
             {'target':{'surface_uid':p.surfaces[0].uid,'property':'conic'},'inputs':{'n':{'material':'Aux','property':'index'}},'expression':'n'}]
    p.validate();lib=Library(tmp_path);entry=lib.save_shape(p,[0,1],'cell');q,ids=lib.insert_shape(example(),entry['id'],0)
    q.surfaces[ids[0]].radius=60;q.materials['Aux'].index_offset=.3;q.validate()
    assert q.assemblies[0]['decenter'][0]==pytest.approx(6)
    assert q.surfaces[ids[0]].conic==pytest.approx(.3)


def test_enabled_data_validates_even_for_blocked_scientific_rays():
    from studio.optics import trace
    from studio.physical_models import ModelDataError
    p=example();p.physics['absorption']=True
    with pytest.raises(ModelDataError):trace(p,np.array([[100.,0.,-1.]]),np.array([[0.,0.,1.]]))


def test_opaque_coating_outside_the_stack_model_stops_renders_but_not_layout():
    # Layout drawing still downgrades only the failing model; image renders refuse
    # rather than silently dropping the coating.
    from studio.render import cpu_preview
    from studio.physical_models import preview_project,ModelDataError
    p=example();p.physics.update(coatings=True,absorption=True)
    p.materials['Glass'].absorption=[[.38,.1],[.78,.1]];p.coatings={'opaque':{'layers':[{'n':2,'k':2,'thickness_um':10}]}};p.surfaces[0].coating='opaque'
    q,warnings=preview_project(p);assert not q.physics['coatings'] and q.physics['absorption'] and warnings
    with pytest.raises(ModelDataError,match='turn off Coatings'):cpu_preview(p,8,6,diagnostics=True)


def test_stop_preserves_glass_absorption_medium():
    from studio.optics import trace
    p=example();p.surfaces=[Surface(0,2,5,'Glass','plane'),Surface(0,3,5,'Air','stop'),Surface(0,0,5,'Air','plane')]
    o=np.array([[0.,0.,-1.]]);d=np.array([[0.,0.,1.]])
    base=trace(p,o,d)[0,7];p.physics['absorption']=True;p.materials['Glass'].absorption=[[.38,.2],[.78,.2]]
    assert trace(p,o,d)[0,7]==pytest.approx(base*np.exp(-1))


def test_wave_rejects_numerical_subpupil_failures():
    from studio.optics import wave_analysis
    p=example();p.analysis['backend']='cpu';p.surfaces[-1].kind='asphere';p.surfaces[-1].radius=-5
    with pytest.raises(ValueError,match='numerical'):wave_analysis(p,n=21,pixels=33)


def test_system_report_rejects_numerical_subpupil_failures():
    from studio.engineering import system_report
    p=example();p.analysis['backend']='cpu';p.surfaces[-1].kind='asphere';p.surfaces[-1].radius=-5
    with pytest.raises(ValueError,match='numerical'):system_report(p,n=21)


def test_radiometry_uses_calibrated_intensity():
    from studio.radiometry import report
    p=example();p.surfaces=[Surface(0,0,5,'Air','plane')];p.sensor_distance=20.;p.analysis['backend']='cpu'
    p.physics.update(radiometry=True,radiometric_source={'type':'uniform_radiance','spectrum':[[.5,2],[.6,2]]})
    a=report(p,n=9)['rows'][0]['irradiance_W_m2'];p.physics.update(polarization=True,source_stokes=[2,0,0,0])
    assert report(p,n=9)['rows'][0]['irradiance_W_m2']==pytest.approx(a)


def test_infinity_system_report_uses_infinity_focus():
    from studio.engineering import system_report
    from studio.optics import analyze
    p=example();p.analysis.update(backend='cpu',conjugate='infinity');p.preview['distance']=100
    p.focusing={'enabled':True,'groups':[{'name':'cell','surfaces':[0,1],'travel':[-1,6]}],'samples':[{'distance_mm':100,'offsets':{'cell':5}},{'distance_mm':1e9,'offsets':{'cell':0}}]}
    a=system_report(p,n=7)['paraxial']['angular_mapping_mm_per_rad'];b=analyze(p,n=7,distance=np.inf)['image_mapping_per_wavelength'][p.analysis['reference_wavelength']]['angular_mapping_mm_per_tan_angle']
    np.testing.assert_allclose(a,b,rtol=1e-5)


def test_thermal_segments_end_at_expanded_sensor():
    from studio.optics import trace_segments
    from studio.physical_models import thermal_project
    p=example();p.physics.update(thermal=True,temperature_C=40,reference_temperature_C=20,mount_cte_per_K=.01)
    p.materials['Glass'].thermooptic={'formula':'linear_absolute','dn_absolute_dT':0.,'cte_per_K':.01}
    result=trace_segments(p,np.array([[0.,0.,-1.]]),np.array([[0.,0.,1.]]))
    np.testing.assert_allclose(result,trace_segments(thermal_project(p),np.array([[0.,0.,-1.]]),np.array([[0.,0.,1.]])),atol=1e-10)


def test_lenssim_rejects_unknown_type_and_reports_extra_asphere(tmp_path):
    from studio.exchange import read_lenssim
    path=tmp_path/'source.txt';base='ior1 = 1.5\nV1 = 0\nr1 = 50\nr2 = -50\nd1 = 5\nd2 = 0\ndia1 = 20\ndia2 = 20\n'
    path.write_text(base+'t1 = 99\n')
    with pytest.raises(ValueError,match='type'):read_lenssim(path)
    path.write_text(base+'asphere surface idx 01 = 1\nC13 01 = 1\n')
    p=read_lenssim(path);assert any('C13' in x for x in p.provenance['warnings'])


def test_legacy_lenssim_geometry_units_and_sensor_metadata(tmp_path):
    from studio.exchange import read_lenssim
    source=tmp_path/'legacy.txt';source.write_text('ior1 = 1.5\nr1 = .05\nr2 = -.05\nd1 = .005\ndia1 = .02\ndia2 = .02\ndefault sensor size = 36\n')
    p=read_lenssim(source)
    assert p.surfaces[0].radius==50 and p.surfaces[0].thickness==5 and p.sensor_width==36


def test_zmx_library_preserves_glass_identity_sidecar(tmp_path):
    from studio.library import Library
    from studio.exchange import write_zmx
    p=example();p.materials['Glass'].catalog='Original catalog';path=tmp_path/'source.zmx';write_zmx(p,path)
    lib=Library(tmp_path/'library');entry=lib.import_file(path);q=lib.open(entry['id'])
    assert q.materials['Glass'].catalog=='Original catalog'
    assert (lib.root/entry['id']/'source'/'source.agf.identity.json').exists()


def test_combined_linear_rotary_sweep_after_rotation():
    from studio.geometry import frames,rotation
    from studio.motion import couple_rotators
    from studio.transforms import transform_selection
    p=example();p.surfaces=[Surface(100,2,8,'Glass','cylinder'),Surface(0,3,8,'Air','plane'),Surface(-100,2,8,'Glass','cylinder'),Surface(0,0,8,'Air','plane')]
    p=couple_rotators(p,[0],[2]);p.motion['laws'].append({'control':'focus','min':0.,'max':2.,'after_uid':p.surfaces[1].uid,'affected_uids':[s.uid for s in p.surfaces[2:]]})
    p.motion['focus_factor']=.5;q=transform_selection(p,range(4),'rotate',[15,20,10],pivot=[0,0,0]);R=rotation([15,20,10])
    for factor in (0,.5,1):
        p.motion['focus_factor']=q.motion['focus_factor']=factor;p.motion['controls']['anastigmatizer']['value']=q.motion['controls']['anastigmatizer']['value']=factor
        for (a,x),(b,y) in zip(frames(p),frames(q)):
            np.testing.assert_allclose(y,R@x,atol=1e-10);np.testing.assert_allclose(b,R@a,atol=1e-10)


def test_thermal_opl_uses_absolute_air_and_glass_indices():
    from studio.optics import packed,trace
    from studio.physical_models import air_index
    p=example();p.surfaces=[Surface(0,5,5,'Glass','plane'),Surface(0,0,5,'Air','plane')];p.sensor_distance=10
    p.physics.update(thermal=True,temperature_C=20,mount_cte_per_K=0)
    p.materials['Glass'].thermooptic={'formula':'linear_absolute','dn_absolute_dT':0,'cte_per_K':0}
    air=air_index(.5875618);s=packed(p)
    assert s[0,10]==pytest.approx(air,rel=1e-12)
    assert s[0,11]==pytest.approx(1.5*air,rel=1e-12)
    ray=trace(p,np.array([[0.,0.,-2.]]),np.array([[0.,0.,1.]]))[0]
    assert ray[6]==pytest.approx(air*(2+1.5*5+10),rel=1e-12)


def test_five_group_focus_does_not_require_manufacturing_profile(monkeypatch):
    from studio.design import focus_optimize
    import studio.design as design
    p=example();p.surfaces=[]
    for i in range(5):p.surfaces.extend([Surface(100,2,5,'Glass','sphere'),Surface(-100,5,5,'Air','sphere')])
    p.focusing['groups']=[{'name':f'group{i}','surfaces':[2*i,2*i+1],'travel':[-.1,.1]} for i in range(5)]
    p.jitter['min_edge_thickness']=100
    monkeypatch.setattr(design,'finite_spots',lambda *args:[{'rms_mm':0.,'distortion_percent':0.,'valid_fraction':1.} for f in p.fields for w in p.wavelengths])
    monkeypatch.setattr(design,'manufacturing_check',lambda *args:(_ for _ in ()).throw(AssertionError('Optional manufacturing model is disabled')))
    q,report=focus_optimize(p,[1000.],n=5)
    assert len(q.focusing['groups'])==5 and len(q.focusing['samples'][0]['offsets'])==5
    assert report['samples'][0]['success']


def test_shape_retains_native_focus_samples(tmp_path):
    from studio.library import Library
    p=example();p.focusing={'enabled':True,'groups':[{'name':'focus','surfaces':[0,1],'travel':[-2,2]}],'samples':[{'distance_mm':100,'offsets':{'focus':1.}},{'distance_mm':1000,'offsets':{'focus':0.}}]}
    lib=Library(tmp_path);entry=lib.save_shape(p,[0,1],'focusing cell');q,ids=lib.insert_shape(example(),entry['id'],0)
    assert q.focusing['enabled'] and q.focusing['groups'][0]['surfaces']==ids
    assert q.positions(distance=100)[0]-q.positions(distance=1000)[0]==pytest.approx(1.)


def test_shape_configuration_references_are_remapped(tmp_path):
    from studio.library import Library
    from studio.parameters import get
    p=example();p.surfaces[0].group=p.surfaces[1].group='zoom'
    p.configurations=[{'position':0.,'groups':{'zoom':0.}},{'position':.5,'groups':{'zoom':1.}},{'position':1.,'groups':{'zoom':2.}}]
    p.links=[{'target':{'group':'zoom','configuration':2,'property':'group_position'},'inputs':{'r':{'surface_uid':p.surfaces[0].uid,'property':'thickness'}},'expression':'.4*r'}]
    p.validate();lib=Library(tmp_path);entry=lib.save_shape(p,[0,1],'zoom cell');q,ids=lib.insert_shape(example(),entry['id'],0)
    q.surfaces[ids[0]].thickness=4.;q.validate()
    target=q.links[0]['target'];assert q.configurations[target['configuration']]['position']==1.
    assert get(q,target)==pytest.approx(1.6)


def test_merged_zoom_knots_keep_host_and_source_pickups_dynamic(tmp_path):
    from studio.library import Library
    host=example();host.surfaces[0].group=host.surfaces[1].group='H';host.configurations=[{'position':0.,'groups':{'H':0.}},{'position':1.,'groups':{'H':2.}}]
    host.links=[{'target':{'group':'H','configuration':1,'property':'group_position'},'inputs':{'t':{'surface_uid':host.surfaces[0].uid,'property':'thickness'}},'expression':'.4*t'}]
    source=example();source.surfaces[0].group=source.surfaces[1].group='S';source.configurations=[{'position':0.,'groups':{'S':0.}},{'position':.5,'groups':{'S':1.}},{'position':1.,'groups':{'S':2.}}]
    source.links=[{'target':{'group':'S','configuration':1,'property':'group_position'},'inputs':{'t':{'surface_uid':source.surfaces[0].uid,'property':'thickness'}},'expression':'.2*t'}]
    source.validate();host.validate();lib=Library(tmp_path);entry=lib.save_shape(source,[0,1],'linked zoom')
    q,ids=lib.insert_shape(host,entry['id'],0);q.surfaces[ids[-1]+1].thickness=10.;q.validate()
    middle=next(c for c in q.configurations if c['position']==.5);assert middle['groups']['H']==pytest.approx(2.)
    assert all(c.get('name') for c in q.configurations)
    # Host knots can also add an intermediate knot to an imported linked group.
    host.configurations=[{'position':0.,'groups':{'H':0.}},{'position':.25,'groups':{'H':.5}},{'position':1.,'groups':{'H':2.}}];host.links[0]['target']['configuration']=2;host.validate()
    q,ids=lib.insert_shape(host,entry['id'],0);q.surfaces[ids[0]].thickness=10.;q.validate()
    quarter=next(c for c in q.configurations if c['position']==.25);assert quarter['groups']['S']==pytest.approx(1.)


def test_shape_retains_designated_stop_or_rejects_conflict(tmp_path):
    from studio.library import Library
    from studio.optics import stop_index
    p=example();p.stop_uid=p.surfaces[1].uid;lib=Library(tmp_path);entry=lib.save_shape(p,[0,1],'rear stop')
    q,ids=lib.insert_shape(example(),entry['id'],0);assert stop_index(q)==ids[1]
    host=example();host.stop_uid=host.surfaces[0].uid
    with pytest.raises(ValueError,match='stop'):lib.insert_shape(host,entry['id'],0)


def test_profile_from_mechanism_can_be_saved_independently(tmp_path):
    from studio.library import Library
    p=example('Counterrotating anamorphic study');lib=Library(tmp_path);entry=lib.save_shape(p,[0],'cylinder profile','profile')
    q,ids=lib.insert_shape(example(),entry['id'],0,apply_profile=True)
    assert q.surfaces[0].kind=='cylinder' and not q.motion['laws']


def test_merit_constraints_check_each_control_condition(monkeypatch):
    from studio.optimize import merit
    import studio.engineering as engineering
    p=example('Counterrotating anamorphic study');p.analysis['backend']='cpu';p.constraints={'enabled':True}
    seen=[]
    def constraints(q,*args):
        value=q.motion['controls']['front_corrector']['value'];seen.append(value)
        return {'met':value<.9,'qualified':True}
    monkeypatch.setattr(engineering,'constraint_report',constraints)
    op={'type':'rms_spot','target':0.,'weight':1.,'tolerance':1.,'selector':{'controls':{'front_corrector':[0.,1.]}}}
    with pytest.raises(ValueError,match='constraints'):merit(p,[op],n=5)
    assert 1. in seen


def test_shape_preserves_motion_relative_to_external_anchor(tmp_path):
    from studio.library import Library
    p=example();p.surfaces.extend([Surface(50,2,5,'Glass','sphere'),Surface(-50,0,5,'Air','sphere')])
    p.motion.update(enabled=True,anchor_uid=p.surfaces[-1].uid,laws=[{'control':'focus','min':0.,'max':2.,'after_uid':p.surfaces[1].uid,'affected_uids':[s.uid for s in p.surfaces[2:]]}])
    lib=Library(tmp_path);entry=lib.save_shape(p,[0,1],'front cell');q,ids=lib.insert_shape(example(),entry['id'],0)
    for factor in (0.,.3,1.):
        p.motion['focus_factor']=q.motion['focus_factor']=factor
        np.testing.assert_allclose(np.array(q.positions())[ids],np.array(p.positions())[:2])


def test_invalid_thermal_preview_keeps_valid_coating():
    from studio.physical_models import preview_project
    p=example();p.physics.update(thermal=True,coatings=True);p.coatings={'bare':{'layers':[]}};p.surfaces[0].coating='bare'
    q,warnings=preview_project(p);assert not q.physics['thermal'] and q.physics['coatings'] and len(warnings)==1


def test_all_air_thermal_preflight_checks_ambient_validity():
    from studio.physical_models import preview_project
    p=example();p.surfaces=[Surface(0,0,5,'Air','plane')];p.physics.update(thermal=True,temperature_C=150,mount_cte_per_K=0,coatings=True);p.coatings={'bare':{'layers':[]}};p.surfaces[0].coating='bare'
    q,warnings=preview_project(p);assert not q.physics['thermal'] and q.physics['coatings'] and len(warnings)==1


def test_named_relationship_configuration_address_roundtrip():
    from studio.ui.engineering_tools import reference,address
    p=example();p.surfaces[0].group='Zoom.cell'
    p.configurations=[{'position':0.,'groups':{'Zoom.cell':0.}},{'position':1.,'groups':{'Zoom.cell':1.}}]
    ref={'group':'Zoom.cell','configuration':1,'property':'group_position','axis':0}
    assert reference(p,address(p,ref),ref['property'])==ref


def test_relationship_editor_keeps_target_axis_and_dotted_names(monkeypatch):
    import studio.ui.engineering_tools as editor
    p=example();p.assemblies=[{'name':'Cell.one','surfaces':[s.uid for s in p.surfaces],'tilt':[0.,3.,0.]}]
    p.links=[{'target':{'assembly':'Cell.one','property':'tilt','axis':2},'inputs':{'a':{'assembly':'Cell.one','property':'tilt','axis':1}},'expression':'a'}]
    p.validate()
    monkeypatch.setattr(editor,'table_dialog',lambda parent,title,columns,rows,parse,note:parse(rows))
    q=editor.relationships(None,p);assert q.links==p.links


def test_axial_world_axis_covariance_with_tilted_parent():
    from studio.geometry import frames,rotation
    from studio.motion import couple_rotators
    from studio.transforms import transform_selection
    p=example();p.surfaces=[Surface(100,2,8,'Glass','cylinder'),Surface(0,3,8,'Air','plane'),Surface(-100,2,8,'Glass','cylinder'),Surface(0,0,8,'Air','plane')]
    p=couple_rotators(p,[0],[2]);p.assemblies=[{'name':'rear','surfaces':[s.uid for s in p.surfaces[2:]],'tilt':[10,15,20]}]
    p.motion['laws'].append({'control':'focus','min':0.,'max':2.,'after_uid':p.surfaces[1].uid,'affected_uids':[s.uid for s in p.surfaces[2:]],'axis':[.2,.3,1.]})
    p.motion['focus_factor']=.5;q=transform_selection(p,range(4),'rotate',[15,20,10],pivot=[0,0,0]);R=rotation([15,20,10])
    for factor in (0,.5,1):
        p.motion['focus_factor']=q.motion['focus_factor']=factor
        for (a,x),(b,y) in zip(frames(p),frames(q)):
            np.testing.assert_allclose(y,R@x,atol=1e-10);np.testing.assert_allclose(b,R@a,atol=1e-10)
