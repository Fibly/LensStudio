"""energy_interval encloses the true energy when transport outcomes are unknown.

Fault injection marks every traced ray UNKNOWN (status 6) after the real native
transport ran. The upper bound must still enclose the energy the same
prescription delivers without injection, for a polarized source with I = 100
(the scalar unpolarized contract is I = 1) and for routes whose geometric
weights exceed 1. No normalization, clamping or disabled model is involved.
"""
import numpy as np
import pytest

from studio import beam, bokeh_beam as bb
from studio.model import Surface, example
from studio.physical_models import source_power_bound


def inject_unknown(monkeypatch, reverse=None):
    from studio import optics
    original = optics.system_trace

    def trace(*args, **kwargs):
        rays, events, counts = original(*args, **kwargs)
        if reverse is None or bool(kwargs.get('reverse')) == reverse:
            rays = rays.copy()
            rays[:, 8], rays[:, 9] = 0., 6.
        return rays, events, counts
    monkeypatch.setattr(optics, 'system_trace', trace)


def air_ghost(intensity):
    """Two Air planes with 0.5 reflectance: the (1, 0) ghost carries I x 0.25 x 0.25 x ..."""
    p = example()
    p.preview['scene'] = 'Flare bench'
    p.surfaces = [Surface(0., 5., 10., 'Air', 'plane'), Surface(0., 20., 10., 'Air', 'plane')]
    for surface in p.surfaces:
        surface.reflectance = [[.38, .5], [.78, .5]]
    p.physics.update(polarization=True, source_stokes=[intensity, 0., 0., 0.])
    return p


def test_source_power_bound_states_the_passive_scalar_and_polarized_contracts():
    p = example()
    assert source_power_bound(p, 0) == 1.
    p.physics.update(polarization=True, source_stokes=[100., 10., 0., 0.])
    assert source_power_bound(p, 0) == 100. and source_power_bound(p, 10) > 100.


def test_flare_interval_encloses_a_polarized_source_of_intensity_100(monkeypatch):
    p = air_ghost(100.)
    image, truth = beam.flare_beam(p, 24, 24, quality='regular', selected=[(1, 0)], witnesses=0)
    true_energy = np.asarray(truth['energy'])
    assert np.all(true_energy > 1.)  # more than the old unit-power bound could hold
    inject_unknown(monkeypatch)
    _, report = beam.flare_beam(air_ghost(100.), 24, 24, quality='regular', selected=[(1, 0)], witnesses=0)
    interval = report['energy_interval']
    assert interval['closed'] is False and report['numerical_qualified'] is False
    assert np.all(np.asarray(interval['lower']) <= true_energy)
    assert np.all(np.asarray(interval['upper']) >= true_energy), (interval['upper'], true_energy)


def bokeh_scene(intensity=100.):
    from test_bokeh_forward import scene
    p = scene()
    p.physics.update(polarization=True, source_stokes=[intensity, 0., 0., 0.])
    return p


def test_bokeh_light_interval_encloses_weights_above_one(monkeypatch):
    from test_bokeh_forward import LIGHT
    _, truth, parts = bb.bokeh_beam(bokeh_scene(), 15, 9, quality='fast', lights=[LIGHT], background=False,
                                    components=True, witnesses=0)
    true_energy = np.asarray(truth['lights_energy'])
    inject_unknown(monkeypatch, reverse=False)
    _, report = bb.bokeh_beam(bokeh_scene(), 15, 9, quality='fast', lights=[LIGHT], background=False, witnesses=0)
    interval = report['energy_interval']
    assert interval['closed'] is False and report['numerical_qualified'] is False
    assert np.all(np.asarray(interval['upper']) >= true_energy) and np.all(np.asarray(interval['lower']) == 0)


def test_background_interval_encloses_the_reverse_energy(monkeypatch):
    _, truth = bb.bokeh_beam(bokeh_scene(), 8, 6, quality='fast', lights=[], background_witnesses=0)
    true_energy = np.asarray(truth['background_energy'])
    assert np.all(true_energy > 0)
    inject_unknown(monkeypatch, reverse=True)
    _, report = bb.bokeh_beam(bokeh_scene(), 8, 6, quality='fast', lights=[], background_witnesses=0)
    interval = report['energy_interval']
    assert interval['closed'] is False
    assert np.all(np.asarray(interval['upper']) >= true_energy), (interval['upper'], true_energy)


@pytest.mark.parametrize('route', ['flare', 'bokeh'])
def test_known_frames_report_a_closed_interval(route):
    if route == 'flare':
        _, report = beam.flare_beam(air_ghost(100.), 16, 16, quality='fast', selected=[(1, 0)], witnesses=0)
    else:
        _, report = bb.bokeh_beam(bokeh_scene(), 8, 6, quality='fast', lights=[17], background=False, witnesses=0)
    interval = report['energy_interval']
    assert interval['closed'] is True and interval['upper'] == interval['lower']
