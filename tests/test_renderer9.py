import numpy as np
import pytest
from studio.model import example
from studio.render import GPU
from studio.flare_preview import PhysicalFlarePreview,path_batch_size


def test_path_batches_account_for_physical_memory_and_complexity():
    p=example('Double Gauss study')
    ordinary=path_batch_size(p,1000)
    p.physics['polarization']=True
    weighted=path_batch_size(p,1000)
    assert 2<weighted<ordinary
    p.preview['reflection_order']=8
    assert path_batch_size(p,1000)<weighted
    assert path_batch_size(p,100000)==1


@pytest.mark.gpu
def test_resident_accumulation_matches_separate_path_frames():
    g=GPU()
    try:
        p=example('Zoom study');p.physics['polarization']=True
        cache=PhysicalFlarePreview()
        expected,old_metrics,_=cache.render(p,160,90,g,grid=17,resident=False,path_batch_override=2)
        actual,metrics,report=cache.render(p,160,90,g,grid=17,resident=True)
        np.testing.assert_allclose(actual,expected,atol=2e-9,rtol=3e-6)
        assert report['resident_accumulation'] and report['path_batch_size']>2
        assert [m['path'] for m in metrics]==[m['path'] for m in old_metrics]
        np.testing.assert_allclose([m['energy'] for m in metrics],[m['energy'] for m in old_metrics],atol=1e-14)
        assert report['numerical']==0
    finally:g.close()


@pytest.mark.gpu
def test_resident_reference_samples_match_individual_frames_and_reset():
    p=example('Zoom study');p.preview['scene']='Bokeh lights';p.physics['polarization']=True
    g=GPU()
    try:
        frames=[g.render(p,48,32,sample,diagnostics=True) for sample in range(6)]
        actual,report=g.render_samples(p,48,32,0,6)
        np.testing.assert_allclose(actual,np.mean([item[0] for item in frames],axis=0),rtol=3e-6,atol=1e-9)
        assert report['sample_count']==6 and report['resident_accumulation']
        for key in ('rays','valid','numerical','clipped','barrel_clipped'):
            assert report[key]==sum(item[1][key] for item in frames)
        p.preview['distance']=1400
        expected=g.render(p,48,32,9)
        np.testing.assert_allclose(g.render_samples(p,48,32,9,1)[0],expected,rtol=3e-6,atol=1e-9)
    finally:g.close()


@pytest.mark.parametrize('sample,count', [(2, 1), (25, 5), (93, 6), (96, 5)])
@pytest.mark.gpu
def test_reference_batch_preparation_keeps_thermal_spectral_and_scene_state(sample, count):
    p = example('Zoom study')
    p.preview['scene'] = 'Bokeh lights'
    p.physics.update(thermal=True, temperature_C=45., mount_cte_per_K=1e-5, polarization=True)
    p.materials['Glass'].thermooptic = {'formula': 'linear_absolute',
                                      'dn_absolute_dT': 2e-6, 'cte_per_K': 7e-6}
    g = GPU()
    try:
        # Calibrate adaptive sampling before the individual reference frames,
        # so both paths use the same complete proposal distribution.
        if sample >= 24:
            g.render_samples(p, 48, 32, sample, 1)
        frames = [g.render(p, 48, 32, index, diagnostics=True)
                  for index in range(sample, sample + count)]
        image, report = g.render_samples(p, 48, 32, sample, count)
        np.testing.assert_allclose(image, np.mean([frame for frame, _ in frames], axis=0),
                                   rtol=3e-6, atol=1e-9)
        for key in ('rays', 'valid', 'numerical', 'clipped', 'barrel_clipped'):
            assert report[key] == sum(item[1][key] for item in frames)
        assert not report['model_warnings']
    finally:
        g.close()


@pytest.mark.gpu
def test_adaptive_proposals_keep_full_pdf_and_scene_cache_identity():
    from studio.pupil_sampling import refine_importance,device_proposal,_adaptive,_importance,_sparse
    from studio.optics import packed
    p=example('Zoom study');p.physics['polarization']=True;p.preview['scene']='Bokeh lights'
    g=GPU()
    try:
        s=packed(p,p.wavelengths[0]);_adaptive.clear();_importance.clear();_sparse.clear()
        g.render(p,16,12,0);report=refine_importance(p,s,p.wavelengths[0],gpu=g)
        data,radial,bound,info=device_proposal(p,s)
        assert report['adaptive_proposal'] and report['pilot_numerical']==0 and radial==16
        mass=data.reshape(117,2,-1)[:,1];np.testing.assert_allclose(mass.sum(1),1.,atol=1e-12)
        assert np.min(mass)>=.05/256 and info['uniform_fraction']==.05
        np.testing.assert_allclose(g.render(p,32,24,25),__import__('studio.render',fromlist=['cpu_preview']).cpu_preview(p,32,24,25),atol=1e-8,rtol=3e-6)
        p.preview['bokeh_scene']={'grid_translation_mm':[12,0,0]}
        assert not device_proposal(p,s)[3].get('adaptive_proposal',False)
    finally:g.close()


@pytest.mark.gpu
def test_weighted_pupil_calibration_gpu_cpu_parity():
    from studio.pupil_sampling import sparse_calibration,_sparse,_importance
    from studio.optics import packed
    p=example('Zoom study');p.physics['polarization']=True;p.physics['stokes']=[1,.2,.1,0]
    g=GPU()
    try:
        s=packed(p,p.wavelengths[0]);_sparse.clear();_importance.clear()
        cpu=sparse_calibration(p,s,p.wavelengths[0])
        _sparse.clear();_importance.clear()
        device=sparse_calibration(p,s,p.wavelengths[0],gpu=g)
        np.testing.assert_array_equal(device[2],cpu[2])
        np.testing.assert_allclose(device[3],cpu[3],atol=1e-10,rtol=1e-8)
        assert device[4]['backend']=='CUDA calibration'
    finally:g.close()


@pytest.mark.parametrize('scene',['Focus chart','Bokeh lights'])
@pytest.mark.gpu
def test_weighted_reference_image_uses_gpu_and_matches_cpu(scene):
    from studio.render import cpu_preview
    p=example('Zoom study');p.preview['scene']=scene;p.physics['polarization']=True;p.physics['stokes']=[1,.2,.1,0]
    p.preview['bokeh_scene']={'grid_rotation_deg':[10,20,0],'camera_translation_mm':[20,0,0]}
    g=GPU()
    try:
        expected=cpu_preview(p,48,32,3)
        image,report=g.render(p,48,32,3,diagnostics=True)
        assert report['backend']=='CUDA'
        np.testing.assert_allclose(image,expected,rtol=2e-6,atol=1e-10)
        # A prior physical frame must not leak weighting into a later plain lens.
        p.physics['polarization']=False
        np.testing.assert_allclose(g.render(p,48,32,4),cpu_preview(p,48,32,4),rtol=2e-6,atol=1e-10)
    finally:g.close()


@pytest.mark.gpu
def test_weighted_imported_reference_uses_cuda_with_independent_cpu_scene():
    from studio.scene import MeshScene,render_scene
    p=example('Zoom study');p.physics['polarization']=True
    vertices=np.array([[[-400,-400,0],[400,-400,0],[0,400,0]]],float)
    scene=MeshScene(vertices,np.array([[.7,.5,.3]]),np.zeros((1,3,2)),[None],cpu=True);g=GPU()
    try:
        expected=render_scene(p,scene,32,24,0,device=False)
        # Use CUDA for weighted lens tracing, with the same independent
        # CPU mesh intersection as the reference. This mesh has no OptiX handle.
        from studio.render import DeviceError
        with pytest.raises(DeviceError, match='CPU forced'):
            render_scene(p,scene,32,24,0,g,diagnostics=True)
        image,report=render_scene(p,scene,32,24,0,g,diagnostics=True,device=False)
        assert report['backend']=='CUDA / CPU'
        np.testing.assert_allclose(image,expected,rtol=3e-6,atol=1e-10)
    finally:g.close();scene.close()
