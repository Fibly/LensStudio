import numpy as np
import pytest
from studio.model import example,Material
from studio.jitter_contract import JitterRequest
from studio.jitter_metrics import Evaluator


def measured(p,types,grid=17,extra=None,conditions=None):
    settings={'sample_grid':grid,'validation_grid':max(grid,25),'goals':[{'type':kind,'target':0,'tolerance':1,**(extra or {}).get(kind,{})} for kind in types],
              'conditions':conditions or {'fields':[[0,0],[2,1]],'wavelengths':[.4861327,.6562725]}}
    request=JitterRequest.create(p,settings)
    return Evaluator(request.settings)(request.project(),grid)


def test_quality_focus_light_bokeh_package_goals_preserve_xy_chromatic_conditions():
    types=['rms_spot','spot_circle','polychromatic_rms','coma_proxy','focal_length','focal_length_y','squeeze','distortion','chromatic_displacement','field_curvature',
           'directional_focus_x','directional_focus_y','transmission','illumination','clipping','bokeh_axis_ratio','bokeh_encircled_energy','total_length','package_diameter','element_count']
    p=example('Anamorphic study');p.analysis['backend']='cpu'
    for name,m in list(p.materials.items()):
        if name!='Air':p.materials[name]=Material.from_abbe(name,m.index(.5875618),50.)
    for surface in p.surfaces:
        if surface.kind=='cylinder':surface.angle=27
    result=measured(p,types)
    assert result['condition_count']==4 and {o['type'] for o in result['objectives']}==set(types)
    assert all(len(o['conditions'])==4 and np.isfinite(o['value']) for o in result['objectives'])
    displacement=next(o for o in result['objectives'] if o['type']=='chromatic_displacement')
    assert displacement['value']>0


def test_flare_conditions_keep_each_wavelength_and_source_separate():
    p=example('Zoom study');p.analysis['backend']='cpu'
    for name,m in list(p.materials.items()):
        if name!='Air':p.materials[name]=Material.from_abbe(name,m.index(.5875618),50.)
    result=measured(p,['flare_energy','flare_x','flare_y','flare_width','flare_height'],conditions={'fields':[[0,0]],'wavelengths':[.4861327,.6562725],'source_directions':[[.1,.05],[.2,.03]]})
    energy=result['objectives'][0]['conditions'];assert len(energy)==4
    assert energy[0]['value']!=energy[2]['value'] and energy[0]['value']!=energy[1]['value']


def test_image_matching_has_distinct_resolution_caches_and_immutable_raw_reference(tmp_path):
    from studio.render import cpu_preview
    from studio.jitter_metrics import image_error
    p=example('Zoom study');p.analysis['backend']='cpu';p.wavelengths=[.5875618]
    refs=[];goals=[]
    for width,height in [(12,8),(16,10)]:
        path=tmp_path/f'{width}.npy';np.save(path,np.mean([cpu_preview(p,width,height,i) for i in range(3)],axis=0));refs.append(path)
        goals.append({'type':'image_mse','target':0,'width':width,'height':height,'samples':3,'reference_image':str(path)})
    request=JitterRequest.create(p,{'sample_grid':17,'goals':goals,'conditions':{'fields':[[0,0]],'wavelengths':p.wavelengths}})
    evaluator=Evaluator(request.settings);result=evaluator(p,17)
    assert all(o['value']<1e-18 for o in result['objectives'])
    assert evaluator(p,17) is result
    np.save(refs[0],np.zeros((8,12,3)))
    with pytest.raises(ValueError,match='changed'):image_error(np.zeros((8,12,3)),request.settings['goals'][0])


def test_wave_goals_reject_insufficient_sampling_and_distinguish_true_coma():
    from studio.jitter_metrics import wave_coma
    from studio.optics import wave_analysis
    p=example();p.analysis['backend']='cpu'
    result=wave_analysis(p,n=17,pixels=65)
    assert np.isfinite(wave_coma(result,.5875618))
    for kind in ('wavefront','wavefront_coma','mtf'):
        try:data=measured(p,[kind],extra={kind:{'pixels':65}},conditions={'fields':[[0,0]],'wavelengths':[.5875618]})
        except ValueError as error:assert 'sampling' in str(error).lower()
        else:assert result['sampling_sufficient'] and np.isfinite(data['objectives'][0]['value'])


def test_motion_conditions_and_tolerance_goals_are_measured():
    p=example();p.analysis['backend']='cpu';uid=p.surfaces[0].uid
    p.motion={'enabled':True,'controls':{'travel':{'value':0.}},'laws':[{'control':'travel','after_uid':uid,'affected_uids':[s.uid for s in p.surfaces],'min':0.,'max':1.}]}
    p.validate();targets=p.positions();extra={'motion_span':{'control':'travel'},'motion_error':{'positions_mm':targets},'tolerance_robustness':{'trials':4,'variables':[{'reference':{'surface_uid':uid,'property':'radius'},'lower':-.1,'upper':.1}]}}
    result=measured(p,['motion_span','motion_error','tolerance_robustness'],extra=extra,conditions={'fields':[[0,0]],'wavelengths':[.5875618],'controls':{'travel':[0,.5,1.]}})
    assert result['condition_count']==3 and result['objectives'][0]['value']==1.
    assert result['objectives'][1]['value']>0 and result['objectives'][2]['value']>0


def test_raw_npy_export_and_optimizer_reference_bundle_round_trip(tmp_path):
    from studio.services.persistence import save_render
    from studio.project_bundle import save_bundle,load_bundle
    p=example();image=np.linspace(0,11,8*12*3,dtype=np.float32).reshape(8,12,3);reference=tmp_path/'reference.npy'
    save_render(reference,image,{'desqueeze_applied':1},exposure=9)
    np.testing.assert_array_equal(np.load(reference),image)
    p.jitter['workbench']={'goals':[{'type':'image_mse','reference_image':str(reference)}]}
    archive=tmp_path/'lens.lsz';save_bundle(p,archive);restored=load_bundle(archive)
    np.testing.assert_array_equal(np.load(restored.jitter['workbench']['goals'][0]['reference_image']),image)


def test_polychromatic_imported_scene_matching_freezes_external_assets(tmp_path):
    import trimesh
    from studio.scene import load_scene,render_scene
    p=example('Zoom study');p.analysis['backend']='cpu';p.wavelengths=[.4861327,.6562725];p.physics['polarization']=True
    source=tmp_path/'subject.glb';trimesh.creation.icosphere(subdivisions=1).export(source);p.preview['scene_path']=str(source)
    scene=load_scene(source,cpu=True)
    try:reference=np.mean([render_scene(p,scene,16,10,i,device=False) for i in range(4)],axis=0)
    finally:scene.close()
    assert reference.max()>0
    raw=tmp_path/'reference.npy';np.save(raw,reference)
    request=JitterRequest.create(p,{'sample_grid':17,'goals':[{'type':'image_mse','width':16,'height':10,'samples':4,'reference_image':str(raw)}],
                                 'conditions':{'fields':[[0,0]],'wavelengths':p.wavelengths}})
    evaluator=Evaluator(request.settings);result=evaluator(p,11,independent=True)
    assert result['objectives'][0]['value']<1e-18 and len(result['objectives'][0]['conditions'])==2
    source.write_bytes(source.read_bytes()+b'changed')
    with pytest.raises(ValueError,match='scene changed'):evaluator(p,11,independent=True)


def test_disabled_goals_do_not_require_data_and_chromatic_selector_is_validated():
    p=example('Zoom study');settings={'sample_grid':7,'goals':[{'type':'rms_spot'},{'type':'image_mse','weight':0}],
                                  'conditions':{'fields':[[0,0]],'wavelengths':[.4861327,.6562725]}}
    result=Evaluator(JitterRequest.create(p,settings).settings)(p,7)
    assert len(result['objectives'])==1
    with pytest.raises(ValueError,match='selected wavelengths'):
        JitterRequest.create(p,{**settings,'goals':[{'type':'chromatic_displacement','selector':{'wavelengths':[.4861327]}}]})


@pytest.mark.parametrize('independent',[False,True])
def test_bokeh_and_flare_image_goals_match_polychromatic_physical_references(tmp_path,independent):
    from studio.bokeh import point_bundle,bundle_image
    from studio.flare_preview import PhysicalFlarePreview
    p=example('Zoom study');p.analysis['backend']='cpu';p.wavelengths=[.4861327,.6562725]
    bounds=[-.5,.5,-.5,.5];bands=point_bundle(p,[0,0],distance=p.preview['distance'],n=17)
    bokeh,_=bundle_image(p,bands,pixels=20,bounds=bounds)
    # Search uses the coarse mesh; independent CPU validation refines once.
    refinement=1 if independent else 0
    flare,_,report=PhysicalFlarePreview().render(p,24,16,grid=17,refinement=refinement)
    assert report['refinement_levels']==refinement
    refs={}
    for kind,image in [('bokeh',bokeh),('flare',flare)]:
        path=tmp_path/(kind+'.npy');np.save(path,image);refs[kind]=str(path)
    request=JitterRequest.create(p,{'sample_grid':17,'conditions':{'fields':[[0,0]],'wavelengths':p.wavelengths},
         'goals':[{'type':'bokeh_image_mse','pixels':20,'bounds_mm':bounds,'reference_image':refs['bokeh']},
                  {'type':'flare_image_mse','width':24,'height':16,'reference_image':refs['flare']}]})
    data=Evaluator(request.settings)(p,17,independent=independent)
    for objective in data['objectives']:
        assert objective['value']<1e-18,objective
