"""Proved absent stop contributions are zero; unknown paths still reject science."""
import numpy as np
import pytest

from studio.model import Project,Surface,example
from studio.optics import PreparedOptics


def clipped_planes():
    p=Project(surfaces=[Surface(kind='sphere',radius=.2,aperture=.1,thickness=5.,material='Air'),
                        Surface(kind='stop',radius=0.,aperture=2.,thickness=5.,material='Air'),
                        Surface(kind='plane',radius=0.,aperture=2.,thickness=0.,material='Air')],sensor_distance=5.)
    p.stop_uid=p.surfaces[1].uid;p.analysis['backend']='cpu'
    p.materials=example().materials
    return p


def test_only_proved_absent_targets_receive_zero_contribution():
    from studio.pupil_launch import scientific_launch
    p=clipped_planes();prepared=PreparedOptics(p,distance=20.,device=False)
    try:
        launch=scientific_launch(p,0.,20.,9,.5875618,prepared,xy=np.array([[0.,0.],[.4,0.]]))
        np.testing.assert_array_equal(launch.active,[True,False])
        assert len(launch.traced_origins)==1
        rays=launch.trace(prepared,.5875618)
        np.testing.assert_array_equal(rays[:,8],[1.,0.])
        np.testing.assert_allclose(rays[:,7],[1.,0.],atol=1e-14)
        assert launch.certificates[1]['coverage_complete']
    finally:prepared.close()


def test_changed_geometry_does_not_reuse_a_physical_exclusion():
    from studio.pupil_launch import scientific_launch
    p=clipped_planes()
    for radius,wanted in [(.1,False),(1.,True)]:
        p.surfaces[0].aperture=radius;p.surfaces[0].radius=.2 if radius<.5 else 10.
        prepared=PreparedOptics(p,distance=20.,device=False)
        try:
            launch=scientific_launch(p,0.,20.,9,.5875618,prepared,xy=np.array([[.4,0.]]))
            assert bool(launch.active[0]) is wanted
        finally:prepared.close()


def test_unsupported_exclusion_does_not_turn_an_unknown_path_into_darkness():
    from studio.pupil_launch import scientific_launch
    from studio.scientific_status import ScientificConditionError
    p=clipped_planes();p.surfaces[-1].tilt=[1.,0.,0.]
    prepared=PreparedOptics(p,distance=20.,device=False)
    try:
        with pytest.raises(ScientificConditionError):
            scientific_launch(p,0.,20.,9,.5875618,prepared,xy=np.array([[.4,0.]]))
    finally:prepared.close()


def test_excluded_samples_keep_zero_polarization_without_renormalizing_power():
    from studio.pupil_launch import scientific_launch
    p=clipped_planes();p.physics.update(polarization=True,stokes=[1.,.2,.1,0.])
    prepared=PreparedOptics(p,distance=20.,device=False)
    try:
        launch=scientific_launch(p,0.,20.,9,.5875618,prepared,xy=np.array([[0.,0.],[.4,0.]]))
        rays=launch.trace(prepared,.5875618)
        np.testing.assert_allclose(rays[:,7],[1.,0.],atol=1e-14)
        np.testing.assert_array_equal(prepared.last_jones[1],0.)
        np.testing.assert_array_equal(prepared.last_stokes[1],0.)
        assert np.linalg.norm(prepared.last_jones[0])>0
    finally:prepared.close()
