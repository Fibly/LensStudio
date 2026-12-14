import numpy as np
import pytest
from studio.model import example
from studio.geometry import frames


def test_free_move_preserves_complete_element_and_fixed_sensor():
    from studio.transforms import transform_selection,complete_selection
    p=example();ids=complete_selection(p,[0]);assert ids==[0,1]
    q=transform_selection(p,ids,'move',[3,2,20])
    for before,after in zip(frames(p),frames(q)):np.testing.assert_allclose(after[1]-before[1],[3,2,20])
    assert q.image_plane()==p.image_plane()


def test_uniform_scale_changes_sag_and_spacing_dimensionally():
    from studio.transforms import transform_selection
    from studio.exchange import surface_sag
    p=example();p.surfaces[0].kind='asphere';p.surfaces[0].coefficients[0]=1e-6
    q=transform_selection(p,[0,1],'scale',2,pivot=[0,0,0])
    assert q.surfaces[0].radius==100 and q.surfaces[0].thickness==10
    assert q.surfaces[0].coefficients[0]==pytest.approx(1.25e-7)
    np.testing.assert_allclose(surface_sag(q.surfaces[0],np.array([2.]),np.array([0.])),2*surface_sag(p.surfaces[0],np.array([1.]),np.array([0.])))
    assert q.image_plane()==p.image_plane()


def test_rotation_uses_world_pivot_and_preserves_pose_parity():
    from studio.transforms import transform_selection
    p=example();q=transform_selection(p,[0,1],'rotate',[0,90,0],pivot=[0,0,0])
    np.testing.assert_allclose(frames(q)[1][1],[5,0,0],atol=1e-10)


def test_keymap_conflicts_are_rejected_and_fine_motion_does_not_jump():
    from studio.keymap import Keymap,MotionAccumulator
    keymap=Keymap(load=False)
    with pytest.raises(ValueError,match='conflict'):keymap.update({'move':'R'})
    motion=MotionAccumulator();assert motion.update(10,False)==10
    assert motion.update(20,True)==11
    assert motion.update(30,False)==21
