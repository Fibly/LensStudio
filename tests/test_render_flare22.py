"""Completed resident flare transfers must recover the entire physical frame."""
import numpy as np
import pytest

from studio.flare_preview import PhysicalFlarePreview
from studio.model import example
from studio.render import DeviceError, GPU


@pytest.mark.gpu
@pytest.mark.parametrize('physical', [False, True])
def test_adaptive_resident_readback_failure_restarts_the_entire_cpu_frame(monkeypatch, physical):
    project = example('Zoom study')
    project.preview['scene'] = 'Flare bench'
    project.physics['polarization'] = physical
    gpu = GPU()
    completed = []
    try:
        if not gpu.resident_refinement:
            pytest.skip('library without resident adaptive flare refinement')
        options = dict(grid=9, refinement=1, path_batch_override=2)
        expected, expected_metrics, _ = PhysicalFlarePreview().render(
            project, 64, 48, None, **options)
        refine = gpu.refine_flare
        read = gpu.frame_read

        def record_completed_batch(*args, **kwargs):
            result = refine(*args, **kwargs)
            if result is not None:
                completed.append(len(result))
            return result

        def fail_completed_transfer(*args, **kwargs):
            read(*args, **kwargs)
            raise DeviceError('simulated adaptive frame transfer failure')

        monkeypatch.setattr(gpu, 'refine_flare', record_completed_batch)
        monkeypatch.setattr(gpu, 'frame_read', fail_completed_transfer)
        image, metrics, report = PhysicalFlarePreview().render(
            project, 64, 48, gpu, **options)
        assert completed, 'The failure must occur after real resident adaptive work'
        assert report['backend'] == 'cpu'
        assert report['refinement_levels'] == 1 and report['grid'] == 9
        assert report['path_batch_size'] == 2
        assert 'simulated adaptive frame transfer failure' in report['fallback_reason']
        assert expected.max() > 0 and report['numerical'] == 0
        np.testing.assert_allclose(image, expected, rtol=1e-6, atol=1e-9)
        assert [item['path'] for item in metrics] == [item['path'] for item in expected_metrics]
        for actual, wanted in zip(metrics, expected_metrics):
            assert actual['valid_rays'] == wanted['valid_rays']
            np.testing.assert_allclose(actual['energy'], wanted['energy'], rtol=1e-9, atol=1e-16)
            assert actual['centroid_mm'] == wanted['centroid_mm']
            assert actual['bounds_mm'] == wanted['bounds_mm']
    finally:
        gpu.close()
