import numpy as np
import pytest
from studio.model import example

def test_smallest_spot_circle_is_not_centroid_radius():
    from studio.design import enclosing_circle
    center,radius=enclosing_circle(np.array([[-1.,0],[1.,0],[0.,.2]]))
    assert center==pytest.approx([0,0],abs=1e-10)
    assert radius==pytest.approx(1)

def test_focus_group_moves_optics_but_not_sensor():
    p=example();p.focusing={'enabled':True,'groups':[{'name':'Cell','surfaces':[0,1],'travel':[-5,5]}],'samples':[{'distance_mm':500,'offsets':{'Cell':-3}},{'distance_mm':1000000,'offsets':{'Cell':0}}]}
    p.preview['distance']=500
    assert p.positions()==pytest.approx([-3,2])
    assert p.image_plane()==pytest.approx(54.15254237)

def test_focus_groups_cannot_overlap():
    p=example();p.focusing={'enabled':True,'groups':[{'name':'A','surfaces':[0],'travel':[-2,2]},{'name':'B','surfaces':[0,1],'travel':[-2,2]}],'samples':[]}
    with pytest.raises(ValueError,match='overlap'):p.validate()

def test_seeded_jitter_is_reproducible_and_keeps_best_design():
    from studio.design import jitter_optimize
    p=example();p.surfaces[0].aperture=5;p.surfaces[1].aperture=5
    settings={'iterations':12,'seed':123,'radius_fraction':.08,'spacing_fraction':.05,'max_new_aspheres':0,'sample_grid':7}
    a,ra=jitter_optimize(p,settings);b,rb=jitter_optimize(p,settings)
    assert a.to_dict()==b.to_dict()
    assert ra['best_score']<=ra['initial_score']
    assert a.surfaces[0].aperture==5

def test_automated_focus_preserves_sensor_and_improves_near_spot():
    from studio.design import focus_optimize,finite_spots
    p=example();p.fields=[0];p.wavelengths=[.5875618]
    for s in p.surfaces:s.aperture=3
    p.focusing={'enabled':True,'groups':[{'name':'Cell','surfaces':[0,1],'travel':[-15,2]}],'samples':[]}
    before=finite_spots(p,500,n=7)[0]['rms_mm'];sensor=p.image_plane()
    q,report=focus_optimize(p,[500,1000000],n=7)
    q.preview['distance']=500
    assert q.image_plane()==sensor
    assert finite_spots(q,500,n=7)[0]['rms_mm']<before*.5
