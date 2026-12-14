"""Complete-frame presets cannot turn a legacy sample budget into fake work."""
import pytest

from studio.model import example
from studio.render_settings import export_preset


def test_export_and_preview_share_the_frame_contracts_scene_admission(monkeypatch):
    from studio import frame
    from studio.render_settings import complete_frame_scene
    p = example()
    p.preview['scene'] = 'Focus chart'
    # Adding an implemented built-in route must select complete-frame preview
    # and export together, rather than leaving an independent legacy switch.
    monkeypatch.setitem(frame.ROUTES, 'Focus chart', 'camera')
    assert frame.supports(p) and complete_frame_scene(p)
    assert export_preset(p)['work'] == 'complete_frame'


@pytest.mark.parametrize('scene', ['Flare bench', 'Bokeh lights', 'Focus chart', 'Depth study'])
def test_complete_frame_export_ignores_legacy_pass_and_sample_counts(scene):
    p = example()
    p.preview.update(scene=scene, flare_passes=123, flare_rays=999, render_samples=333)
    preset = export_preset(p)
    assert preset['work'] == 'complete_frame'
    assert preset['frames'] == 1
    assert preset['require_resolved']
    assert 'samples' not in preset and 'minimum_samples' not in preset


def test_sampled_subject_retains_the_actual_wavelength_balanced_budget():
    p = example()
    p.preview.update(scene='Focus chart', scene_path='owned-fixture.glb', render_samples=123)
    preset = export_preset(p)
    assert preset['samples'] == 123
    assert preset['minimum_samples'] == 123
    assert preset['balance_wavelengths']


def test_imported_scene_does_not_inherit_builtin_complete_frame_settings():
    p = example()
    p.preview.update(scene='Bokeh lights', scene_path='owned-fixture.obj', render_samples=123)
    preset = export_preset(p)
    assert preset['samples'] == 123
    assert 'frames' not in preset
