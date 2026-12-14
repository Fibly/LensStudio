"""Reference pixel cones are cached per render; a later render must never reuse stale ones."""
import pytest
import numpy as np
from studio.model import example
from studio.render import GPU


def reference(lens,width=64,height=43,sensor=None):
    p=example(lens);p.preview['mode']='Physical reference'
    if sensor:p.sensor_width*=sensor
    return p,width,height


@pytest.mark.gpu
def test_cached_cones_follow_the_lens_size_and_sensor():
    # Each step changes one part of the key: lens (pupil bound and position),
    # sensor size, image size, then back to the first lens.
    cases=[reference('Double Gauss study'),reference('Studio singlet'),reference('Studio singlet',sensor=1.2),reference('Studio singlet',48,32,sensor=1.2),reference('Double Gauss study')]
    shared=GPU()
    try:
        reused=[shared.render_samples(p,w,h,3,2)[0] for p,w,h in cases]
    finally:shared.close()
    for (p,w,h),image in zip(cases,reused):
        fresh=GPU()
        try:np.testing.assert_array_equal(image,fresh.render_samples(p,w,h,3,2)[0])
        finally:fresh.close()


@pytest.mark.gpu
def test_cached_cones_yield_to_a_large_frame():
    # 1536x1152 fills most of the 128 MiB cone bound; a 4096x4096 frame bypasses
    # the cache and needs that memory for its own buffers.
    p,_,_=reference('Studio singlet')
    gpu=GPU()
    try:
        gpu.render_samples(p,1536,1152,0,1)
        image=gpu.render_samples(p,4096,4096,0,1)[0]
        assert image.shape[:2]==(4096,4096)
    finally:gpu.close()


@pytest.mark.gpu
def test_tiles_reusing_the_sample_proposal_match_full_uploads():
    p,_,_=reference('Double Gauss study')
    reused=GPU()
    try:
        assert reused.proposal_reuse
        a=reused.render_samples(p,640,427,24,6)[0]
    finally:reused.close()
    full=GPU()
    try:
        full.proposal_reuse=False
        b=full.render_samples(p,640,427,24,6)[0]
    finally:full.close()
    np.testing.assert_array_equal(a,b)


def simulated_slices(monkeypatch,count,per_pixel,memory,size=8192,max_size=10**9):
    # Each slice "takes" per_pixel seconds per pixel on a simulated clock.
    import time
    from studio.pupil_sampling import batch_slices
    clock=[0.];monkeypatch.setattr(time,'perf_counter',lambda:clock[0]);slices=[]
    for tile in batch_slices(count,None,size,max_size=max_size,memory=memory):
        slices.append(tile.stop-tile.start);clock[0]+=slices[-1]*per_pixel
    return slices


def test_tile_slices_resume_from_the_last_full_slice(monkeypatch):
    # 6.4 ms per 32,768 pixels. A 640x427 frame ends with a short slice, whose
    # rate must not be remembered as a larger size.
    rate=.0064/32768;memory={}
    first=simulated_slices(monkeypatch,640*427,rate,memory)
    assert first[0]==8192 and sum(first)==640*427
    second=simulated_slices(monkeypatch,640*427,rate,memory)
    assert second[0]*rate<=.0081 and second[0]>8192
    # A workload smaller than the remembered size runs as one short slice; if
    # it overruns the target, the remembered size comes down.
    memory={'size':32768};simulated_slices(monkeypatch,20400,1e-6,memory,max_size=32768)
    assert memory['size']*1e-6<=.0081
    # A remembered size never exceeds a smaller cap.
    assert all(n<=5000 for n in simulated_slices(monkeypatch,640*427,rate,memory,max_size=5000))


@pytest.mark.gpu
def test_reference_samples_remember_their_tile_size(monkeypatch):
    import studio.pupil_sampling as sampling
    p,_,_=reference('Studio singlet')
    gpu=GPU();first=[];original=sampling.batch_slices
    def recording(count,*args,**kwargs):
        for index,tile in enumerate(original(count,*args,**kwargs)):
            if index==0:first.append(tile.stop-tile.start)
            yield tile
    monkeypatch.setattr(sampling,'batch_slices',recording)
    try:
        gpu.render_samples(p,320,213,0,3)
        remembered=gpu.tile_memory[False]['size'];gpu.render_samples(p,320,213,3,1)
        assert first[0]==8192 and first[-1]==min(remembered,320*213)
    finally:gpu.close()
