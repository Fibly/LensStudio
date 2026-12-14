"""Output resolution and sample budgets follow the saved project settings."""
import pytest
import json
import threading
import numpy as np

from studio.chart import preview_dimensions
from studio.model import Project, example
from studio.render import balanced_sample_budget


def test_preview_uses_the_saved_output_size_and_scale():
    project = example()
    project.preview.update(output_long_edge=1920, preview_scale=50)
    assert preview_dimensions(project) == (960, 640)
    project.preview['preview_scale'] = 25
    assert preview_dimensions(project) == (480, 320)
    project.sensor_width, project.sensor_height = 24, 36
    assert preview_dimensions(project) == (320, 480)


def test_factory_reference_budget_finishes_complete_wavelength_cycles():
    project = example()
    assert balanced_sample_budget(project) == 1026
    project.preview['render_samples'] = 128
    assert balanced_sample_budget(project) == 129
    assert balanced_sample_budget(Project.from_dict(project.to_dict())) == 129


@pytest.mark.parametrize('key,value', [
    ('output_long_edge', True), ('output_long_edge', 0),
    ('output_long_edge', 8193), ('output_long_edge', 1280.5),
    ('preview_scale', 0), ('preview_scale', 101),
    ('render_samples', -1), ('render_samples', float('inf')),
])
def test_invalid_render_settings_cannot_enter_a_document(key, value):
    project = example()
    project.preview[key] = value
    with pytest.raises(ValueError):
        project.validate()


def test_output_pixel_limit_is_checked_before_allocating_a_frame():
    project = example()
    project.sensor_width = project.sensor_height = 24
    project.preview['output_long_edge'] = 8192
    with pytest.raises(ValueError):
        project.validate()


@pytest.mark.gpu
def test_finished_export_uses_gpu_frame_and_preserves_linear_pixels(tmp_path):
    import OpenEXR
    from studio.services.export_queue import render_export
    from studio.session import DocumentSession
    from studio import frame
    from studio.render import GPU
    project = example()
    project.preview.update(exposure=6., adaptive_sampling=False)
    target = tmp_path / 'reference.exr'
    preset = {'mode': 'reference', 'backend': 'cpu', 'samples': 4,
              'width': 48, 'height': 32, 'balance_wavelengths': True}
    result = render_export(DocumentSession(project).snapshot(), target, preset, threading.Event())
    gpu = GPU()
    try:
        expected, report = frame.render_frame(frame.prepare(project, 48, 32, 'regular'), gpu)
    finally:
        gpu.close()
    with OpenEXR.File(str(target)) as saved:
        actual = saved.channels()['RGB'].pixels
    assert actual.shape == (32, 48, 3)
    np.testing.assert_allclose(actual, expected, rtol=2e-6, atol=1e-8)
    metadata = json.loads(target.with_suffix('.exr.json').read_text())
    assert metadata['diagnostics']['frames'] == 1 and 'samples' not in metadata['diagnostics']
    assert metadata['diagnostics']['backend'] == report['backend'] == 'CUDA / OptiX'
    assert metadata['diagnostics']['ignored_legacy_settings'] == ['samples']
    assert metadata['export_size_px'] == [48, 32]
    assert result['metadata']['linear_EXR_exposure_applied'] is False


@pytest.mark.gpu
def test_desqueezed_export_reports_final_dimensions(tmp_path):
    from PIL import Image
    from studio.services.export_queue import render_export
    from studio.session import DocumentSession
    target = tmp_path / 'desqueezed.png'
    render_export(DocumentSession(example()).snapshot(), target,
                  {'mode': 'reference', 'backend': 'cpu', 'samples': 3,
                   'width': 48, 'height': 32, 'desqueeze': 2.}, threading.Event())
    with Image.open(target) as image:
        assert image.size == (96, 32)
    metadata = json.loads(target.with_suffix('.png.json').read_text())
    assert metadata['sensor_render_size_px'] == [48, 32]
    assert metadata['export_size_px'] == [96, 32]


@pytest.mark.gpu
def test_cancelled_reference_export_preserves_the_previous_file(tmp_path):
    from studio.services.export_queue import render_export
    from studio.session import DocumentSession
    target = tmp_path / 'reference.exr'
    target.write_bytes(b'previous image')
    cancel = threading.Event()
    with pytest.raises(InterruptedError):
        render_export(DocumentSession(example()).snapshot(), target,
                      {'mode': 'reference', 'backend': 'cpu', 'samples': 6, 'width': 24, 'height': 16},
                      cancel, lambda count, budget: cancel.set())
    assert target.read_bytes() == b'previous image'
    assert not target.with_suffix('.exr.json').exists()


def test_forced_cpu_export_never_initializes_cuda(tmp_path, monkeypatch):
    from studio.services.export_queue import render_export
    from studio.session import DocumentSession
    monkeypatch.setenv('LENSSTUDIO_BACKEND', 'cpu')
    def forbidden_gpu():
        raise AssertionError('A forced CPU export must not initialize CUDA')
    monkeypatch.setattr('studio.render.GPU', forbidden_gpu)
    with pytest.raises(RuntimeError, match='disabled'):
        render_export(DocumentSession(example()).snapshot(), tmp_path / 'forced-cpu.exr',
                      {'mode': 'reference', 'backend': 'auto', 'samples': 3,
                       'width': 24, 'height': 16}, threading.Event())
    assert not (tmp_path / 'forced-cpu.exr').exists()
