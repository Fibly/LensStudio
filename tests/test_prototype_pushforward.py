"""CLI entry points for the experimental pushforward prototypes."""
import json

import pytest

from scripts import audit_render_accuracy as audit
from scripts import prototype_pushforward as prototype


def test_box_downsample_is_a_block_mean():
    import numpy as np
    image = np.arange(16.).reshape(4, 4, 1)
    np.testing.assert_array_equal(prototype.box_downsample(image, 2)[..., 0], [[2.5, 4.5], [10.5, 12.5]])


def test_flare_prototype_writes_a_bounded_resumable_report(tmp_path):
    args = ['flare', '--output', str(tmp_path), '--case', 'singlet_flare', '--long-edge', '24', '--grid', '9',
            '--samples', '64', '--replicates', '2']
    assert prototype.main(args) == 0
    report = json.loads((tmp_path / 'flare-singlet_flare.json').read_text())
    assert report['units_computed'] == 1 and report['report']['estimator'] == 'mesh_control_variate'
    assert prototype.main(args) == 0
    assert json.loads((tmp_path / 'flare-singlet_flare.json').read_text())['units_computed'] == 0


def test_bokeh_prototype_compares_against_a_box_filtered_reverse_render(tmp_path):
    args = ['bokeh', '--output', str(tmp_path), '--case', 'gauss_bokeh', '--long-edge', '24', '--grid', '9',
            '--launch-samples', '16', '--emitter-samples', '1', '--replicates', '2',
            '--background-samples', '1', '--compare-supersample', '2', '--regular-samples', '3']
    assert prototype.main(args) == 0
    report = json.loads((tmp_path / 'bokeh-gauss_bokeh.json').read_text())['report']
    comparison = report['comparison']
    assert comparison['supersample'] == 2 and comparison['reverse_samples_per_fine_pixel'] == 3
    assert len(comparison['energy_relative']) == 3 and report['physical_validation'] == 'unverified'


def test_prototype_rejects_mismatched_case_kinds(tmp_path):
    with pytest.raises(SystemExit):
        prototype.main(['flare', '--output', str(tmp_path), '--case', 'gauss_bokeh'])


def test_bokeh_comparison_rejects_a_chart_scene_before_rendering(tmp_path):
    with pytest.raises(SystemExit, match='Bokeh lights'):
        prototype.main(['bokeh', '--output', str(tmp_path), '--case', 'gauss_chart', '--backend', 'cpu'])
    assert not (tmp_path / 'manifest.json').exists()


def test_bokeh_comparison_refuses_unmatched_light_subsets(tmp_path, monkeypatch):
    def forbidden_store(*args, **kwargs):
        raise AssertionError('Unmatched inputs reached output allocation and rendering')
    monkeypatch.setattr(prototype, 'Store', forbidden_store)
    with pytest.raises(SystemExit, match='all 35 lights'):
        prototype.main(['bokeh', '--output', str(tmp_path), '--case', 'gauss_bokeh', '--backend', 'cpu',
                        '--lights', '17', '--compare-supersample', '2'])


def test_audit_smoke_includes_the_control_variate_mode(tmp_path):
    args = ['run', '--output', str(tmp_path), '--preset', 'smoke', '--cases', 'singlet_flare', '--backend', 'cpu']
    assert audit.main(args) == 0
    path = json.loads((tmp_path / 'summary.json').read_text())['cases']['singlet_flare']['paths'][0]
    mode = path['modes']['control_variate']
    assert mode['status']['estimator'] == 'mesh_control_variate' and len(mode['z']) == 3


def test_flare_prototype_exposes_batching_raster_and_surrogate_options(tmp_path):
    args = ['flare', '--output', str(tmp_path), '--case', 'gauss_clipped_flare', '--long-edge', '24', '--grid', '9',
            '--samples', '32', '--replicates', '2', '--paths', '0:3', '--surrogate', 'refined', '--levels', '1',
            '--raster', 'fused', '--max-ray-mib', '1']
    assert prototype.main(args) == 0
    report = json.loads((tmp_path / 'flare-gauss_clipped_flare.json').read_text())['report']
    assert report['surrogate'] == 'refined' and report['raster'] == 'fused' and report['strategy'] == 'batched'
    assert report['stages']['transport']['calls'] >= 3 and 'host_residual' in report['stages']


def test_audit_control_variate_mode_accepts_the_refined_surrogate(tmp_path):
    args = ['run', '--output', str(tmp_path), '--preset', 'smoke', '--cases', 'singlet_flare', '--backend', 'cpu',
            '--cv-surrogate', 'refined', '--cv-levels', '1']
    assert audit.main(args) == 0
    summary = json.loads((tmp_path / 'summary.json').read_text())
    mode = summary['cases']['singlet_flare']['paths'][0]['modes']['control_variate']
    assert summary['run']['settings']['cv_surrogate'] == 'refined' and len(mode['z']) == 3


def test_prototypes_expose_sparse_accumulation(tmp_path):
    flare = ['flare', '--output', str(tmp_path / 'f'), '--case', 'singlet_flare', '--long-edge', '24', '--grid', '9',
             '--samples', '32', '--replicates', '2', '--accumulate', 'sparse', '--max-sparse-points', '16']
    assert prototype.main(flare) == 0
    report = json.loads((tmp_path / 'f' / 'flare-singlet_flare.json').read_text())['report']
    assert report['accumulate'] == 'sparse' and report['memory']['sparse_flushes'] >= 2
    bokeh = ['bokeh', '--output', str(tmp_path / 'b'), '--case', 'gauss_bokeh', '--long-edge', '24', '--grid', '9',
             '--lights', '17', '--launch-samples', '16', '--emitter-samples', '1', '--replicates', '2',
             '--background-samples', '1', '--accumulate', 'sparse']
    assert prototype.main(bokeh) == 0
    report = json.loads((tmp_path / 'b' / 'bokeh-gauss_bokeh.json').read_text())['report']
    assert report['accumulate'] == 'sparse' and report['memory']['background_block_rows'] == 24 * 16


def test_beam_prototypes_render_and_report(tmp_path):
    flare = ['beam-flare', '--output', str(tmp_path / 'f'), '--case', 'gauss_clipped_flare', '--long-edge', '24',
             '--quality', 'fast', '--grid', '9', '--paths', '0:3', '--setting', 'witnesses=64']
    assert prototype.main(flare) == 0
    report = json.loads((tmp_path / 'f' / 'beam-flare-gauss_clipped_flare.json').read_text())['report']
    assert report['estimator'] == 'adaptive_area_beam' and report['settings']['witnesses'] == 64
    assert report['pixel_response'] == 'box (pixel-area average)' and report['qualified'] is False
    bokeh = ['beam-bokeh', '--output', str(tmp_path / 'b'), '--case', 'gauss_bokeh', '--long-edge', '16',
             '--quality', 'fast', '--lights', '17', '--setting', 'background_grid=8', '--setting', 'emitter_rings=1',
             '--setting', 'background_witnesses=0', '--setting', 'witnesses=0']
    assert prototype.main(bokeh) == 0
    report = json.loads((tmp_path / 'b' / 'beam-bokeh-gauss_bokeh.json').read_text())['report']
    assert report['estimator'] == 'bokeh_area_beam' and report['background_detail']['method'].startswith('area-beam')
    with pytest.raises(SystemExit):
        prototype.main(['beam-flare', '--output', str(tmp_path / 'x'), '--case', 'gauss_bokeh'])
    with pytest.raises(SystemExit):
        prototype.main(['beam-flare', '--output', str(tmp_path / 'y'), '--case', 'singlet_flare', '--setting', 'bad'])


def test_audit_accepts_beam_modes(tmp_path):
    args = ['run', '--output', str(tmp_path), '--preset', 'smoke', '--cases', 'singlet_flare', '--backend', 'cpu',
            '--beam-modes', 'fast,regular', '--cv-samples', '0']
    assert audit.main(args) == 0
    modes = json.loads((tmp_path / 'summary.json').read_text())['cases']['singlet_flare']['paths'][0]['modes']
    assert {'beam_fast', 'beam_regular'} <= set(modes)
    assert modes['beam_regular']['status']['estimator'] == 'adaptive_area_beam'
