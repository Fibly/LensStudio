import numpy as np
import pytest
from studio.model import example

@pytest.mark.parametrize('weighted',[False,True])
@pytest.mark.parametrize('mode',[0,1])
@pytest.mark.gpu
def test_incremental_flare_and_shared_dag_match_independent_event_transport(weighted,mode):
    from studio.render import GPU
    from studio.optics import packed,system_trace
    from studio.flare_preview import launch_mesh
    p=example('Double Gauss study');p.analysis['backend']='cpu'
    p.physics['polarization']=weighted;p.physics['absorption']=weighted
    if weighted:
        for m in p.materials.values():m.absorption=[[.4,.001],[.8,.003]]
        p.physics['source_stokes']=[1.,.2,.1,.05]
    wave=.5875618;origins,tri,areas=launch_mesh(17,p.surfaces[0].aperture,p.positions()[0]-max(20,p.surfaces[0].aperture))
    paths=[(3,0),(5,1),(3,0,3,0),(3,0,3,0,3,0),(3,0,3,0,3,0,3,0)]
    direction=np.array([.05,.02,1.]);direction/=np.linalg.norm(direction);p.preview.update(light_x=.05,light_y=.02)
    expected=np.asarray([system_trace(p,packed(p,wave),origins,np.tile(direction,(len(origins),1)),p.image_plane(),path=list(path),wavelength=wave)[0] for path in paths])
    try:gpu=GPU(transport_mode=mode)
    except (OSError,RuntimeError) as exc:pytest.skip(str(exc))
    try:
        image,actual=gpu.flare_footprints(p,origins,tri,areas,paths,wave,97,65,np.ones(3),backend='cuda')
        np.testing.assert_array_equal(actual[:,:,8:11],expected[:,:,8:11])
        valid=expected[:,:,8]>0
        assert valid.any()
        np.testing.assert_allclose(actual[valid,:9],expected[valid,:9],rtol=2e-8,atol=1e-9)
        if mode==1:
            stats=gpu.transport_stats();assert stats['shared_dag'] and stats['shared_interface_steps']<stats['independent_interface_steps']
            assert stats['event_bytes']==0
        # Source changes reuse a captured graph; optical edits upload new values.
        p.preview['light_x']=.051
        gpu.flare_footprints(p,origins,tri,areas,paths,wave,97,65,np.ones(3),backend='cuda')
        if mode==1:assert gpu.transport_stats()['cached_graphs']==1
    finally:gpu.close()
