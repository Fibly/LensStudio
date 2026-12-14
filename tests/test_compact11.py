import numpy as np
import pytest
from studio.model import example
from studio.render import GPU
from studio import _core

@pytest.mark.parametrize('copies',[1100,10000])
@pytest.mark.gpu
def test_precise_footprints_preserve_all_energy_above_tile_capacity(copies):
    p=example();p.sensor_width=p.sensor_height=8.
    rays=np.zeros((copies*3,11));rays[:,8]=1;rays[:,7]=.7
    rays[:,:2]=np.tile([[-6,-3],[3,-3],[3,6]],(copies,1))
    triangles=np.arange(copies*3,dtype=np.int32).reshape(-1,3);areas=np.full(copies,.003);color=np.array([.7,.2,1.])
    expected=_core.raster_footprints(rays[None],triangles,areas,color,64,64,8,8)
    gpu=GPU(raster_mode=2)
    try:
        actual=gpu.raster_footprints(p,rays,triangles,areas,color,64,64)
        assert abs(actual-expected).sum()/expected.sum()<5e-5
        assert gpu.tile_stats()['tiles']==0
    finally:gpu.close()


@pytest.mark.parametrize('mode,copies,overflow', [(1, 1, False), (1, 1100, True),
                                                  (2, 1100, False), (2, 10000, True)])
@pytest.mark.gpu
def test_tiled_flare_capacity_fallback_preserves_scattered_energy(mode, copies, overflow):
    # A parallel plate at normal incidence leaves the reflected triangle at
    # the launch coordinates. Exercise the tiled transport and its overflow
    # list here. Standalone raster_footprints uses double precision scatter.
    p = example()
    p.sensor_width = p.sensor_height = 8.
    p.preview.update(light_x=0., light_y=0.)
    for surface in p.surfaces:
        surface.kind = 'plane'
        surface.radius = 0.
    origins = np.array([[-6., -3., -20.], [3., -3., -20.], [3., 6., -20.]])
    triangles = np.tile([0, 1, 2], (copies, 1)).astype(np.int32)
    args = (p, origins, triangles, np.full(copies, .003), [(1, 0)], .5875618, 64, 64, np.array([.7, .2, 1.]))
    scatter = GPU(raster_mode=0)
    tiled = GPU(raster_mode=mode)
    try:
        expected, _ = scatter.flare_footprints(*args)
        actual, rays = tiled.flare_footprints(*args)
        np.testing.assert_allclose(rays[0, :, :2], origins[:, :2])
        stats = tiled.tile_stats()
        assert stats['tiles'] > 0 and stats['valid_footprints'] == copies
        assert (stats['overflow_footprints'] > 0) == overflow
        if not overflow:
            assert stats['tile_entries'] > 0
        assert expected.sum() > 0
        assert np.abs(actual - expected).sum() / expected.sum() < 5e-5
    finally:
        tiled.close()
        scatter.close()
