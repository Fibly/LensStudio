import numpy as np
import pytest
from studio.model import example,Surface,Project
from studio.motion import couple_rotators
from studio.geometry import frames,rotation


def pair():
    p=example();p.surfaces=[Surface(100,2,8,'Glass','cylinder',angle=45),Surface(0,3,8,'Air','plane'),Surface(-100,2,8,'Glass','cylinder',angle=45),Surface(0,0,8,'Air','plane')]
    return couple_rotators(p,[0],[2],maximum=45)


def test_equal_opposite_rotation_and_native_roundtrip():
    p=pair();base=frames(p)
    for factor in (0,.25,.5,.75,1):
        p.motion['controls']['anastigmatizer']['value']=factor
        q=Project.from_dict(p.to_dict());poses=frames(q)
        for i,sign in ((0,1),(1,1),(2,-1),(3,-1)):
            np.testing.assert_allclose(poses[i][0],rotation([0,0,sign*45*factor])@base[i][0],atol=1e-12)
            np.testing.assert_allclose(poses[i][1],base[i][1],atol=1e-12)


def test_rotated_power_tensor_matches_independent_thin_cylinder_limit():
    from studio.optics import trace
    p=pair();p.surfaces[0].thickness=1e-5;p.surfaces[1].thickness=1e-5;p.surfaces[2].thickness=1e-5
    h=1e-4;o=np.array([[h,0,-1],[-h,0,-1],[0,h,-1],[0,-h,-1]])
    for factor in (0,.3,.7,1):
        p.motion['controls']['anastigmatizer']['value']=factor
        rays=trace(p,o,np.tile([0,0,1.],(4,1)),image=False);assert np.all(rays[:,8]>0)
        derivative=np.column_stack([(rays[0,3:5]/rays[0,5]-rays[1,3:5]/rays[1,5])/(2*h),(rays[2,3:5]/rays[2,5]-rays[3,3:5]/rays[3,5])/(2*h)])
        tensor=np.zeros((2,2))
        for sign in (1,-1):
            angle=np.deg2rad(45+sign*45*factor);axis=np.array([np.cos(angle),np.sin(angle)])
            tensor+=sign*.5/100*np.outer(axis,axis)
        np.testing.assert_allclose(-derivative,tensor,atol=2e-8)


def test_rotary_law_cannot_split_glass():
    p=pair();p.motion['laws'][0]['affected_uids']=p.motion['laws'][0]['affected_uids'][:1]
    with pytest.raises(ValueError,match='split a glass'):p.validate()
