import pytest
import numpy as np
from studio.model import example,Project
from studio.barrel import blocked_segments


def narrow():
    p=example();p.wavelengths=[.5875618];p.barrel={'enabled':True,'visible':True,'sections':[{'z_min':-3.,'z_max':8.,'inner_radius':2.,'outer_radius':30.}]};return p


def test_annular_intersection_checks_the_whole_segment_and_outer_radius():
    p=narrow()
    paths=[[[0,0,-4],[0,0,9]],[[10,0,-4],[-10,0,9]],[[35,0,-4],[35,0,9]],[[3,0,-4],[3,0,9]]]
    np.testing.assert_array_equal(blocked_segments(p,paths),[False,True,False,True])


@pytest.mark.gpu
def test_barrel_preview_is_darkness_and_recovers_on_widening():
    from studio.render import cpu_preview,GPU
    from studio.fast_preview import FastPreview
    p=narrow();cache=FastPreview();image,report=cpu_preview(p,64,44,diagnostics=True)
    assert report['barrel_clipped']>0 and report['numerical']==0
    small,estimate=cache.render(p,64,44)
    gpu=GPU()
    try:
        other,diagnostic=gpu.render(p,64,44,diagnostics=True)
        assert diagnostic['barrel_clipped']==report['barrel_clipped']
        np.testing.assert_allclose(other,image,atol=2e-6)
        p.barrel['sections'][0]['inner_radius']=25.
        large,_=cache.render(p,64,44);wide,wide_report=cpu_preview(p,64,44,diagnostics=True)
        assert wide_report['barrel_clipped']==0 and large.sum()>small.sum() and wide.sum()>image.sum()
        assert cache.calibrations==2
        q=Project.from_dict(p.to_dict());assert q.barrel==p.barrel
    finally:gpu.close()
