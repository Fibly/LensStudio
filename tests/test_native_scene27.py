"""Complete Focus chart and Depth study frames on the native area-map engine.

References (tests/fixtures/native-scene27) are independent pixel-box integrals of the
pinhole radiometry; the black chart's border pixels are also computed here exactly
(rectangle complement per aperture point, converged polar rule). GPU tests need CUDA.
"""
import json
import types
from pathlib import Path

import numpy as np
import pytest

from studio import chart, native_camera, native_scene
from studio.model import Project, example

FIXTURES = Path(__file__).parent / 'fixtures' / 'native-scene27'


def fixture(key):
    d = json.load(open(FIXTURES / f'{key}.json'))
    return Project.from_dict(d['project']), np.load(FIXTURES / f'{key}.npz')


def test_chart_and_depth_are_refused_without_the_textured_engine():
    for scene in ('Focus chart', 'Depth study'):
        p = example()
        p.preview['scene'] = scene
        with pytest.raises(native_scene.SceneRefused, match='no CPU route'):
            native_scene.native_scene(p, 16, 12, gpu=None)
        older = types.SimpleNamespace(area_maps_textured=False, area_integrals=True, scene_descriptor_version=1)
        with pytest.raises(native_scene.SceneRefused, match='older'):
            native_scene.native_scene(p, 16, 12, gpu=older)


def test_descriptor_versions_gate_mask_kinds():
    old = types.SimpleNamespace(area_integrals=True, scene_descriptor_version=1)
    assert native_camera.available(old, 2) and not native_camera.available(old, 3)
    none = types.SimpleNamespace(area_integrals=True)
    assert not native_camera.available(none, 0)


def test_textured_maps_refuse_a_library_without_the_descriptor():
    from studio.render import GPU, DeviceError
    stub = GPU.__new__(GPU)
    stub.area_maps, stub.area_maps_v2, stub.area_maps_textured = True, True, False
    maps = np.zeros((1, 32))
    maps[0, 31] = 1
    with pytest.raises(DeviceError, match='scene descriptor version 2'):
        stub.area_map_batch(example(), np.zeros((3, 3)), np.zeros((1, 3), int), np.ones(1), [()], maps, .55, 4, 4,
                            np.ones(3), 1, np.ones(12), True, texture=(np.ones((2, 2, 3)), np.r_[1., 0, 0, 1, 0, 0, 0, 0, 0]))


def test_object_space_absorption_is_refused(monkeypatch):
    """Object space is Air in this model (never absorbing); a medium that absorbs there is
    refused rather than ignored by the forward object maps."""
    from studio import physical_models
    p = example()
    p.physics['absorption'] = True
    for material in p.materials.values():
        material.absorption = [[.3, .01], [.9, .01]]
    native_scene._refuse_object_absorption(p)  # Air
    before, after = physical_models.media(p)
    monkeypatch.setattr(physical_models, 'media', lambda project: (['Glass'] + before[1:], after))
    with pytest.raises(ValueError, match='object-space medium'):
        native_scene._refuse_object_absorption(p)


def test_settings_reject_unknown_keys_and_order_the_qualities():
    with pytest.raises(ValueError):
        native_scene.settings_for('fast', nonsense=1)
    fast, regular = native_scene.settings_for('fast'), native_scene.settings_for('regular')
    assert regular['min_target_rings'] > fast['min_target_rings']
    assert regular['target_shift_px'] < fast['target_shift_px']


def test_target_cells_partition_the_disk_and_keep_blocked_cells():
    for rings in (3, 8):
        cells, area = native_scene._field_target_cells(2., rings, 0, 0., np.zeros(2),
                                                       lambda world: np.ones((len(world), 1), bool))
        assert len(cells) == 3 * rings ** 2 and np.isclose(area.sum(), 4 * np.pi, rtol=1e-13)
    half = native_scene._field_target_cells(2., 4, 3, 0., np.zeros(2),
                                            lambda world: (world[:, 0] > .3)[:, None])
    assert np.isclose(half[1].sum(), 4 * np.pi, rtol=1e-13) and len(half[0]) > 3 * 16


def black_border_exact(col, row, n=400):
    """Exact border pixel of the black chart (16 x 12, 0.02 mm pinhole, 40x)."""
    W, H, sw, sh, D, a, cw, ch = 16, 12, .5, .375, 25., .02, 10., 70 / 9
    x0, x1 = sorted(((.5 - col / W) * sw, (.5 - (col + 1) / W) * sw))
    y0, y1 = (row / H - .5) * sh, ((row + 1) / H - .5) * sh
    g, w = np.polynomial.legendre.leggauss(n)
    r, w = a * (g + 1) / 2, w * a / 2
    t = 2 * np.pi * (np.arange(4 * n) + .5) / (4 * n)
    qx, qy = (r[:, None] * np.cos(t)).ravel(), (r[:, None] * np.sin(t)).ravel()
    wq = (w[:, None] * r[:, None] * np.full(4 * n, np.pi / (2 * n))).ravel()
    span = lambda lo, hi, a0, a1: np.clip(np.minimum(hi, a1) - np.maximum(lo, a0), 0, None)
    inside = span(x0, x1, (41 * qx - cw) / 40, (41 * qx + cw) / 40) * span(y0, y1, (41 * qy - ch) / 40, (41 * qy + ch) / 40)
    r2 = (qx - (x0 + x1) / 2) ** 2 + (qy - (y0 + y1) / 2) ** 2 + D * D
    return float((.025 * (1 - inside / ((x1 - x0) * (y1 - y0))) * D * D / r2 ** 2 * wq).sum())


@pytest.mark.gpu
class TestNativeScenes:
    @pytest.fixture(scope='class')
    @classmethod
    def device(cls):
        from studio.render import GPU
        gpu = GPU()
        if not native_scene.available(gpu):
            gpu.close()
            pytest.skip('The CUDA library has no textured object maps')
        yield gpu
        gpu.close()

    @pytest.fixture
    def texture(self, monkeypatch):
        def use(array):
            monkeypatch.setattr(chart, 'pixels', lambda: np.asarray(array, np.float32))
        return use

    def test_chart_matches_the_area_reference(self, device, texture):
        p, z = fixture('chart_area')
        texture(z['texture'])
        image, report = native_scene.native_scene(p, 16, 12, quality='fast', gpu=device)
        ref = z['image']
        assert np.abs(image - ref).sum() / ref.sum() < 1e-4
        assert np.abs(image - ref).max() < 5e-4 * ref.max()
        assert np.allclose(image.sum((0, 1)), ref.sum((0, 1)), rtol=1e-4)
        assert report['numerical_qualified'] and report['backend'] == 'cuda'
        assert report['energy_interval']['closed'] and report['unresolved']['chart_coverage'] == 0
        for key in ('estimator', 'traced_rays', 'ephemeral_rays', 'pixel_response', 'energy_interval', 'unresolved'):
            assert key in report

    def test_black_chart_border_matches_the_exact_rectangle_complement(self, device, texture):
        p, z = fixture('chart_black')
        texture(z['texture'])
        image, report = native_scene.native_scene(p, 16, 12, quality='fast', gpu=device)
        border = [(c, r) for r in range(12) for c in range(16) if r in (0, 11) or c in (0, 15)]
        ratio = np.array([image[r, c, 0] / black_border_exact(c, r) for c, r in border])
        # Fast's 24-ring floor bounds the convex-kink bias of the centroid rule (measured -6e-4 worst).
        assert np.abs(ratio - 1).max() < 1e-3
        assert np.all(image[1:-1, 1:-1] == 0)

    def test_depth_study_matches_the_nearest_card_reference(self, device):
        p, z = fixture('depth_area')
        image, report = native_scene.native_scene(p, 16, 12, quality='fast', gpu=device)
        ref = z['image']
        assert np.abs(image - ref).sum() / ref.sum() < 2e-3
        assert np.allclose(image.sum((0, 1)), ref.sum((0, 1)), rtol=5e-4)
        assert report['numerical_qualified']
        assert [o['occluders'] for o in report['objects']] == [0, 1, 2, 3, 4]
