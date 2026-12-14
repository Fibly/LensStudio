"""Renders never disable an enabled physical model whose data is invalid.

The bundled example glass has no absorption coefficients, so enabling
absorption must stop every render path with a named, actionable error rather
than returning plausible imagery from the ordinary model.
"""
import threading

import numpy as np
import pytest

from studio.model import example
from studio.physical_models import ModelDataError, render_project, preview_project


def absorbing():
    p = example()
    p.physics['absorption'] = True
    return p


def assert_named(error):
    text = str(error.value)
    assert 'Absorption' in text and 'Glass' in text
    assert 'turn off Absorption' in text
    assert error.value.model == 'absorption'


def test_render_project_names_the_model_and_the_remedy():
    with pytest.raises(ModelDataError) as error:
        render_project(absorbing())
    assert_named(error)


def test_layout_preview_remains_lenient_and_reports_the_downgrade():
    # Layout drawing (schematic) may still show ordinary geometry with a warning.
    q, warnings = preview_project(absorbing())
    assert not q.physics['absorption'] and warnings


def test_valid_enabled_models_render_unchanged():
    from studio.render import cpu_preview
    p = example()
    p.physics['polarization'] = True
    q, warnings = render_project(p)
    assert q.physics['polarization'] and warnings == []
    image, report = cpu_preview(p, 16, 12, diagnostics=True)
    assert np.isfinite(image).all() and image.max() > 0 and report['model_warnings'] == []


def test_regular_lens_render_refuses_invalid_data():
    from studio.render import cpu_preview
    with pytest.raises(ModelDataError) as error:
        cpu_preview(absorbing(), 16, 12, diagnostics=True)
    assert_named(error)


def test_fast_lens_render_refuses_invalid_data():
    from studio.fast_preview import FastPreview
    with pytest.raises(ModelDataError) as error:
        FastPreview().render(absorbing(), 16, 12)
    assert_named(error)


def test_flare_renders_refuse_invalid_data():
    from studio.flare_preview import PhysicalFlarePreview
    from studio.render import physical_flare
    p = absorbing()
    p.preview['scene'] = 'Flare bench'
    with pytest.raises(ModelDataError):
        PhysicalFlarePreview().render(p, 16, 12, backend='cpu', grid=9, refinement=0)
    with pytest.raises(ModelDataError):
        physical_flare(p, 16, 12, samples=16)
    with pytest.raises(ModelDataError):
        physical_flare(p, 16, 12, samples=16, reconstruct=True)


def test_bokeh_bundles_refuse_invalid_data():
    from studio.bokeh import PointBundleCache, preview_point_bundle
    with pytest.raises(ModelDataError):
        preview_point_bundle(absorbing(), n=9)
    cache = PointBundleCache()
    try:
        with pytest.raises(ModelDataError):
            cache.trace(absorbing(), n=9)
    finally:
        cache.close()


def test_flare_path_inspection_refuses_invalid_data():
    from studio.session import DocumentSession
    from studio.services.flare_inspection import inspect
    p = absorbing()
    p.preview['scene'] = 'Flare bench'
    with pytest.raises(ModelDataError):
        inspect(DocumentSession(p).snapshot(), (1, 0), .5875618, threading.Event())


def test_export_refuses_invalid_data_and_keeps_the_previous_file(tmp_path, stub_export_gpu):
    from studio.session import DocumentSession
    from studio.services.export_queue import render_export
    target = tmp_path / 'image.exr'
    target.write_bytes(b'previous')
    with pytest.raises(ModelDataError):
        render_export(DocumentSession(absorbing()).snapshot(), target,
                      {'backend': 'cpu', 'samples': 1, 'width': 16, 'height': 16}, threading.Event())
    assert target.read_bytes() == b'previous'


def test_preview_service_does_not_retry_invalid_data_on_another_backend(monkeypatch):
    """A device render validates first (as GPU.render_samples does) and its
    ModelDataError is not a device failure: no CPU retry, no session retirement."""
    from studio.session import DocumentSession
    from studio.services.preview import PreviewService
    from studio.physical_models import render_project
    cpu_calls = []
    monkeypatch.setattr('studio.render.cpu_preview', lambda *a, **k: cpu_calls.append(1))

    class Device:
        def render_samples(self, project, *args, **kwargs):
            render_project(project)
            raise AssertionError('unreachable')
    service = PreviewService()
    try:
        with pytest.raises(ModelDataError):
            service.render(DocumentSession(absorbing()).snapshot(), 16, 12, 0, threading.Event(), gpu=Device())
    finally:
        service.close()
    assert cpu_calls == []


# ------------------------------------------------- Fast quadrature reporting

def test_fast_reports_unevaluated_mapping_curvature_instead_of_zero():
    from studio.fast_preview import FastPreview
    # Every Double Gauss calibration includes vignetted rays, so the mapping
    # curvature indicator cannot be evaluated; it must not read as flat.
    _, report = FastPreview().render(example('Double Gauss study'), 16, 12)
    quadrature = report['adaptive_quadrature']
    assert quadrature['mapping_curvature'] is None
    assert quadrature['mapping_curvature_bands_evaluated'] == 0
    _, report = FastPreview().render(example(), 16, 12)
    quadrature = report['adaptive_quadrature']
    assert isinstance(quadrature['mapping_curvature'], float)
    assert quadrature['mapping_curvature_bands_evaluated'] == len(example().wavelengths)
