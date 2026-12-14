"""Tile ownership must conserve footprints, including overflow and caustics."""
import numpy as np
import pytest
from studio import _core
from studio.model import example
from studio.render import GPU
from studio.flare_preview import PhysicalFlarePreview


@pytest.mark.parametrize('copies',[1,1100])
@pytest.mark.gpu
def test_precise_clipped_footprints_conserve_energy_without_tile_lists(copies):
    p=example();p.sensor_width=8.;p.sensor_height=8.
    rays=np.zeros((copies*3,11));rays[:,8]=1;rays[:,7]=.7
    rays[:,:2]=np.tile([[-6,-3],[3,-3],[3,6]],(copies,1))
    triangles=np.arange(copies*3,dtype=np.int32).reshape(-1,3);areas=np.full(copies,.003)
    color=np.array([.7,.2,1.])
    expected=_core.raster_footprints(rays[None],triangles,areas,color,64,64,8.,8.)
    gpu=GPU(raster_mode=1)
    try:
        actual=gpu.raster_footprints(p,rays,triangles,areas,color,64,64)
        np.testing.assert_allclose(actual,expected,rtol=3e-5,atol=2e-8)
        # Tile overflow is exercised on flare_footprints in test_compact11.
        assert gpu.tile_stats()['tiles']==0
    finally:gpu.close()


@pytest.mark.gpu
def test_degenerate_and_single_pixel_footprints_keep_real_bright_features():
    p=example();p.sensor_width=p.sensor_height=8.
    rays=np.zeros((9,11));rays[:,8]=1;rays[:,7]=10.
    rays[:,:2]=[[0,0],[0,0],[0,0],[1.01,1.01],[1.015,1.01],[1.01,1.015],[20,20],[21,20],[20,21]]
    triangles=np.arange(9,dtype=np.int32).reshape(-1,3);areas=np.array([.1,.2,.3]);color=np.ones(3)
    expected=_core.raster_footprints(rays[None],triangles,areas,color,64,64,8.,8.)
    gpu=GPU()
    try:np.testing.assert_allclose(gpu.raster_footprints(p,rays,triangles,areas,color,64,64),expected,rtol=3e-6,atol=1e-8)
    finally:gpu.close()


@pytest.mark.parametrize('name,physical,light',[('Zoom study',False,.1),('Double Gauss study',True,.1),('Double Gauss study',True,.35)])
@pytest.mark.gpu
def test_tiled_multiband_transport_matches_complete_scatter(name,physical,light):
    p=example(name);p.physics['polarization']=physical;p.preview['light_x']=light
    old=GPU(raster_mode=0);new=GPU()
    try:
        a,ma,_=PhysicalFlarePreview().render(p,320,180,old,grid=33)
        b,mb,_=PhysicalFlarePreview().render(p,320,180,new,grid=33)
        np.testing.assert_allclose(b,a,rtol=3e-5,atol=2e-8)
        assert [m['path'] for m in ma]==[m['path'] for m in mb]
        np.testing.assert_allclose([m['energy'] for m in ma],[m['energy'] for m in mb],rtol=1e-12)
    finally:old.close();new.close()



@pytest.mark.parametrize('size,pixels',[(.4,64),(2.5,64),(2.5,1024)])
@pytest.mark.gpu
def test_pixels_crossed_by_several_edges_match_the_fp64_clip(size,pixels):
    # Random triangles around pixel corners: most covered pixels hold a vertex
    # or two crossing edges. Check both tiny and multi-pixel triangles,
    # including slivers at 1024 px.
    p=example();p.sensor_width=p.sensor_height=8.
    rng=np.random.default_rng(7);count=4000
    corners=rng.integers(4,60,(count,2))*(8/64)-4
    rays=np.zeros((count*3,11));rays[:,8]=1;rays[:,7]=rng.uniform(.2,2,count*3)
    rays[:,:2]=np.repeat(corners,3,axis=0)+rng.uniform(-size,size,(count*3,2))*(8/64)
    triangles=np.arange(count*3,dtype=np.int32).reshape(-1,3);areas=rng.uniform(1e-4,1e-3,count);color=np.array([.7,.2,1.])
    expected=_core.raster_footprints(rays[None],triangles,areas,color,pixels,pixels,8.,8.)
    gpu=GPU(raster_mode=1)
    try:
        actual=gpu.raster_footprints(p,rays,triangles,areas,color,pixels,pixels)
        assert gpu.tile_stats()['tiles']==0
        # Compare the image peak, the L1 error and the total energy.
        assert np.abs(actual-expected).max()<=4e-3*expected.max()
        assert np.abs(actual-expected).sum()<=1e-5*expected.sum()
        np.testing.assert_allclose(actual.sum(),expected.sum(),rtol=1e-5)
    finally:gpu.close()


def sliver_rays(pixels,width,height,sw,sh):
    rays=np.zeros((len(pixels),11));rays[:,8]=1;rays[:,7]=1.
    rays[:,0]=(.5-pixels[:,0]/width)*sw;rays[:,1]=(pixels[:,1]/height-.5)*sh
    return rays


@pytest.mark.parametrize('mode',[0,1,2])
@pytest.mark.gpu
def test_near_degenerate_sliver_conserves_flux(mode):
    # A near-horizontal sliver two float32 ulps tall once deposited twice its flux.
    p=example();p.sensor_width=p.sensor_height=8.
    e=2.**-24;pixels=np.array([[.25,.75],[1.25,.75+e],[1.,.75+2*e]])
    rays=sliver_rays(pixels,2,2,8.,8.);triangles=np.arange(3,dtype=np.int32).reshape(1,3);areas=np.array([1.]);color=np.ones(3)
    expected=_core.raster_footprints(rays[None],triangles,areas,color,2,2,8.,8.)
    gpu=GPU(raster_mode=mode)
    try:
        actual=gpu.raster_footprints(p,rays,triangles,areas,color,2,2)
        np.testing.assert_allclose(actual.sum(),expected.sum(),rtol=1e-4)
    finally:gpu.close()


@pytest.mark.gpu
def test_random_slivers_conserve_flux_like_the_fp64_raster():
    p=example();p.sensor_width=p.sensor_height=8.;width=height=256
    rng=np.random.default_rng(11);count=3000
    start=rng.uniform(20,230,(count,2));length=rng.uniform(.3,4,count);angle=rng.uniform(0,2*np.pi,count)
    thickness=10**rng.uniform(-6,-1,count)*length;along=rng.uniform(0,1,count)
    direction=np.column_stack([np.cos(angle),np.sin(angle)])*length[:,None];normal=np.column_stack([-np.sin(angle),np.cos(angle)])*thickness[:,None]
    pixels=np.stack([start,start+direction,start+along[:,None]*direction+normal],1).reshape(-1,2)
    rays=sliver_rays(pixels,width,height,8.,8.);areas=rng.uniform(.5,1.5,count);color=np.ones(3)
    gpu=GPU(raster_mode=1)
    try:
        for index in range(0,count,500):
            chosen=slice(3*index,3*(index+500))
            expected=_core.raster_footprints(rays[chosen][None],np.arange(1500,dtype=np.int32).reshape(-1,3),areas[index:index+500],color,width,height,8.,8.)
            actual=gpu.raster_footprints(p,rays[chosen],np.arange(1500,dtype=np.int32).reshape(-1,3),areas[index:index+500],color,width,height)
            np.testing.assert_allclose(actual.sum(),expected.sum(),rtol=1e-5)
    finally:gpu.close()


@pytest.mark.parametrize('failing',['flare_rows_read','frame_read'])
@pytest.mark.gpu
def test_deferred_flare_failure_at_the_final_read_recovers_the_whole_frame(failing,monkeypatch):
    # Queued bands report device failures at the final reads; the frame must
    # restart on the CPU, as a failure in a synchronized band call does.
    from studio.render import DeviceError
    p=example('Zoom study');p.preview.update(scene='Flare bench',flare_refinement=0)
    gpu=GPU()
    try:
        if not gpu.deferred_flare:pytest.skip('library without deferred flare summaries')
        expected,expected_metrics,_=PhysicalFlarePreview().render(p,96,64,None)
        def fail(*args,**kwargs):raise DeviceError('simulated completion failure')
        monkeypatch.setattr(gpu,failing,fail)
        image,metrics,report=PhysicalFlarePreview().render(p,96,64,gpu)
        assert report['backend']=='cpu' and 'simulated completion failure' in report['fallback_reason']
        np.testing.assert_allclose(image,expected,rtol=1e-6,atol=1e-9)
        assert [m['energy'] for m in metrics]==pytest.approx([m['energy'] for m in expected_metrics],rel=1e-9)
    finally:gpu.close()


@pytest.mark.parametrize('physical',[False,True])
@pytest.mark.gpu
def test_all_bands_in_one_trace_match_the_per_band_frame(physical):
    # Tracing every band in the same DAG launches must give the same frame and
    # path metrics, with or without physical models (each band's own models).
    # Deferred all-band tracing is the unrefined transport route.
    p=example('Double Gauss study');p.preview.update(scene='Flare bench',flare_refinement=0)
    if physical:
        # Absorption that varies with wavelength gives every band its own models.
        p.physics.update(coatings=True,polarization=True,absorption=True)
        for material in p.materials.values():
            if material.name!='Air':material.absorption=[[.4,.003],[.7,.001]]
    gpu=GPU()
    try:
        if not getattr(gpu,'multiband_flare',False):pytest.skip('library without multi-band flare')
        calls=[]
        original=gpu.flare_bands
        def recording(*args,**kwargs):
            result=original(*args,**kwargs);calls.append(result);return result
        gpu.flare_bands=recording
        merged,merged_metrics,_=PhysicalFlarePreview().render(p,160,96,gpu)
        assert calls==[not physical or gpu.multiband_physics]
        gpu.multiband_flare=False
        separate,separate_metrics,_=PhysicalFlarePreview().render(p,160,96,gpu)
        # Small footprints are scattered with float atomics, whose order varies
        # between runs; path metrics come from a fixed-order reduction.
        np.testing.assert_allclose(merged,separate,rtol=1e-6,atol=1e-7*separate.max())
        for a,b in zip(merged_metrics,separate_metrics):
            assert a['energy']==b['energy'] and a['valid_rays']==b['valid_rays'] and a['centroid_mm']==b['centroid_mm'] and a['bounds_mm']==b['bounds_mm']
    finally:gpu.close()


@pytest.mark.gpu
def test_banded_trace_graph_is_not_reused_across_path_counts():
    # The 66 paths plus a duplicate, then the 66: identical DAG level widths but
    # a different result stride, so the cached graph must not be reused.
    from studio.render import reflection_paths
    p=example('Double Gauss study');p.preview.update(scene='Flare bench',flare_refinement=0)
    gpu=GPU()
    try:
        if not getattr(gpu,'multiband_flare',False):pytest.skip('library without multi-band flare')
        paths=[tuple(path) for path in reflection_paths(p,2)];extended=paths+[paths[0]]
        # The larger frame first, so the smaller one reuses every buffer.
        PhysicalFlarePreview().render(p,96,64,gpu,selected=extended)
        _,banded,_=PhysicalFlarePreview().render(p,96,64,gpu,selected=paths)
        gpu.multiband_flare=False
        _,separate,_=PhysicalFlarePreview().render(p,96,64,gpu,selected=paths)
        assert len(banded)==len(paths)
        for a,b in zip(banded,separate):
            assert a['energy']==b['energy'] and a['valid_rays']==b['valid_rays'] and a['centroid_mm']==b['centroid_mm']
    finally:gpu.close()


@pytest.mark.parametrize('bands,grid',[(65,9),(64,33)])
@pytest.mark.gpu
def test_spectra_beyond_the_banded_trace_keep_the_per_band_gpu_path(bands,grid):
    # 65 bands exceed the banded launch; 64 bands at grid 33 exceed the session's
    # memory for all bands at once. Both must render per band on the GPU, not
    # fall back to the CPU.
    p=example('Double Gauss study');p.preview.update(scene='Flare bench',flare_refinement=0);p.wavelengths=list(np.linspace(.45,.65,bands))
    gpu=GPU()
    try:
        if not getattr(gpu,'multiband_flare',False):pytest.skip('library without multi-band flare')
        calls=[]
        original=gpu.flare_bands
        def recording(*args,**kwargs):
            result=original(*args,**kwargs);calls.append(result);return result
        gpu.flare_bands=recording
        _,metrics,report=PhysicalFlarePreview().render(p,96,64,gpu,grid=grid)
        assert calls==[False] and report.get('fallback_reason') is None and report.get('backend')=='cuda'
        gpu.multiband_flare=False
        _,separate,_=PhysicalFlarePreview().render(p,96,64,gpu,grid=grid)
        for a,b in zip(metrics,separate):
            assert a['energy']==b['energy'] and a['valid_rays']==b['valid_rays']
    finally:gpu.close()
