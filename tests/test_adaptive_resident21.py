"""Resident refinement preserves complete paths, images and cancellation."""
import threading

import numpy as np
import pytest

from studio.flare_preview import PhysicalFlarePreview
from studio.model import example
from studio.render import GPU


@pytest.mark.parametrize('levels', [1, 2, 3])
@pytest.mark.gpu
def test_resident_refinement_matches_host_mesh_and_metrics(levels):
    p = example('Double Gauss study')
    p.preview.update(light_x=.35, light_y=.05)
    gpu = GPU()
    try:
        expected, metrics, old = PhysicalFlarePreview().render(
            p, 96, 64, gpu, grid=9, refinement=levels, resident=False)
        actual, measured, report = PhysicalFlarePreview().render(
            p, 96, 64, gpu, grid=9, refinement=levels, resident=True)
        assert report['resident_accumulation']
        assert report['adaptive_device_states']
        assert expected.max()>0
        np.testing.assert_allclose(actual, expected, rtol=3e-5, atol=1e-9)
        assert report['adaptive_split_triangles'] == old['adaptive_split_triangles']
        assert report['adaptive_traced_rays'] == old['adaptive_traced_rays']
        assert report['triangles'] == old['triangles']
        for a, b in zip(measured, metrics):
            assert a['valid_rays'] == b['valid_rays']
            np.testing.assert_allclose(a['energy'], b['energy'], rtol=2e-12, atol=1e-16)
            if a['centroid_mm'] is not None:
                np.testing.assert_allclose(a['centroid_mm'], b['centroid_mm'], rtol=2e-12, atol=1e-12)
                np.testing.assert_allclose(a['bounds_mm'], b['bounds_mm'], rtol=2e-12, atol=1e-12)
    finally:
        gpu.close()


@pytest.mark.gpu
def test_shared_prefix_refinement_retains_polarized_complete_paths():
    p=example('Double Gauss study');p.physics['polarization']=True
    gpu=GPU()
    try:
        expected,_,old=PhysicalFlarePreview().render(p,96,64,gpu,grid=9,refinement=2,resident=False)
        image,_,report=PhysicalFlarePreview().render(p,96,64,gpu,grid=9,refinement=2)
        assert expected.max()>0 and report['adaptive_device_states']
        np.testing.assert_allclose(image,expected,rtol=3e-5,atol=1e-9)
        assert report['adaptive_split_triangles']==old['adaptive_split_triangles']
    finally:gpu.close()


@pytest.mark.gpu
def test_native_mid_refinement_cancellation_restarts_cleanly():
    class CancelDuringMesh:
        def __init__(self):self.checks=0
        def is_set(self):
            self.checks+=1
            return self.checks>=8
    p=example('Zoom study');cancel=CancelDuringMesh();gpu=GPU()
    try:
        with pytest.raises(InterruptedError):
            PhysicalFlarePreview().render(p,64,48,gpu,grid=9,refinement=2,cancel=cancel)
        assert cancel.checks>=8
        image,_,report=PhysicalFlarePreview().render(p,64,48,gpu,grid=9,refinement=2)
        expected,_,_=PhysicalFlarePreview().render(p,64,48,gpu,grid=9,refinement=2,resident=False)
        assert report['adaptive_device_states']
        np.testing.assert_allclose(image,expected,rtol=3e-5,atol=1e-9)
    finally:gpu.close()


@pytest.mark.gpu
def test_cancelled_refinement_does_not_poison_next_frame():
    p = example('Zoom study')
    cancel = threading.Event()
    cancel.set()
    gpu = GPU()
    try:
        with pytest.raises(InterruptedError):
            PhysicalFlarePreview().render(p, 64, 48, gpu, grid=9, refinement=2, cancel=cancel)
        cancel.clear()
        image, _, report = PhysicalFlarePreview().render(p, 64, 48, gpu, grid=9, refinement=2)
        expected, _, _ = PhysicalFlarePreview().render(p, 64, 48, gpu, grid=9, refinement=2, resident=False)
        assert report['resident_accumulation']
        np.testing.assert_allclose(image, expected, rtol=3e-5, atol=1e-9)
    finally:
        gpu.close()


@pytest.mark.gpu
def test_workspace_fallback_restarts_the_whole_frame_after_a_completed_batch(monkeypatch):
    p=example('Double Gauss study');gpu=GPU();calls=[]
    refine=gpu.refine_flare
    def limited(*args,**kwargs):
        calls.append(1)
        return None if len(calls)==2 else refine(*args,**kwargs)
    monkeypatch.setattr(gpu,'refine_flare',limited)
    try:
        actual,_,report=PhysicalFlarePreview().render(p,96,64,gpu,grid=9,refinement=1,path_batch_override=12)
        expected,_,_=PhysicalFlarePreview().render(p,96,64,gpu,grid=9,refinement=1,resident=False,path_batch_override=12)
        assert len(calls)==2 and report['resident_refinement_fallback']
        assert expected.max()>0
        np.testing.assert_allclose(actual,expected,rtol=3e-5,atol=1e-9)
    finally:gpu.close()
