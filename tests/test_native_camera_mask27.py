"""A concave source-mask boundary must find a real transmitting bracket."""
import json
from pathlib import Path

import numpy as np
import pytest
from scipy.stats import qmc

pytestmark = pytest.mark.gpu


def test_camera_boundary_with_a_narrow_valid_anchor_resolves_its_fan():
    from studio.flare_preview import launch_mesh
    from studio.model import Project
    from studio.native_bokeh import _background_settings
    from studio.native_camera import _native_settings
    from studio.render import GPU
    data = json.loads((Path(__file__).parent/'fixtures/native-camera-mask27/node.json').read_text())
    p = Project.from_dict(data['project'])
    origins, triangles, areas = launch_mesh(9, 1., 0., rim=128)
    uv = qmc.Sobol(2, scramble=True, seed=6197).random_base2(5)
    origins = np.r_[origins, np.c_[np.sqrt(uv[:, 0])*np.cos(2*np.pi*uv[:, 1]),
                                   np.sqrt(uv[:, 0])*np.sin(2*np.pi*uv[:, 1]), np.zeros(32)]]
    settings = _background_settings('fast')
    gpu = GPU()
    try:
        assert gpu.area_integrals, 'This regression requires the new integral-only CUDA engine'
        rows = gpu.area_integral_batch(p, origins, triangles, areas, [()], np.array([data['map']]),
                                       p.wavelengths[0], settings['max_levels'],
                                       _native_settings(settings, 32, 128), endpoint=True)
    finally:
        gpu.close()
    assert rows is not None and rows[0, 29] == 0
    assert not np.any(rows[0, 32:35]), rows[0, 32:40]
    assert abs(rows[0, 22]/data['power_reference']-1) <= .001
