"""Two reverse-transport contracts for a polarized source, selected explicitly.

Raw propagation (the default): a reverse trace carries the launch-side source
coherency C through its own Jones matrix J_r, power = trace(J_r C J_r^H).

Camera endpoint source (endpoint=True, native flag 8): a camera ray traced from
a sensor point measures light from a source at the far end of the path. The
same path traced forward has J_f = Z J_r^T Z with Z = diag(1, -1) in the
forward bases, so the received power is trace(J_f C J_f^H). Each case traces
skew object rays forward through a coated Double Gauss with tilted and
decentred surfaces, then traces every transmitted ray back from its sensor
endpoint, and compares the two powers for linear, circular, partial and
unpolarized sources. The jones output is J_r in both modes.
"""
import numpy as np
import pytest

from studio import _core
from studio.model import example
from studio.optics import packed, system_trace
from studio.physical_models import (ENDPOINT_SOURCE, REVERSE_BASIS, apply_events_reference, coherency,
                                    physical_data, stokes)

WAVELENGTH = .5875618
STATES = {'linear_x': [1., 1., 0., 0.], 'linear_45': [1., 0., 1., 0.], 'circular': [1., 0., 0., 1.],
          'partial': [1., .3, -.4, .2], 'unpolarized': [1., 0., 0., 0.]}


def skew_system():
    p = example('Double Gauss study')
    p.physics.update(coatings=True, polarization=True)
    p.coatings = {'high': {'layers': [{'n': 2.1, 'k': .02, 'thickness_um': .11}, {'n': 1.38, 'thickness_um': .09}]},
                  'low': {'layers': [{'n': 1.38, 'thickness_um': .1}]}}
    for index, surface in enumerate(p.surfaces):
        if surface.kind != 'stop':
            surface.coating = 'high' if index % 2 else 'low'
    p.surfaces[1].tilt = [3., -2., 0.]
    p.surfaces[1].decenter = [.3, -.2, 0.]
    p.surfaces[8].tilt = [-1.5, 4., 0.]
    p.surfaces[10].decenter = [-.25, .15, 0.]
    return p


def forward_and_reverse(p, state, endpoint):
    p.physics['source_stokes'] = list(state)
    s = packed(p, WAVELENGTH)
    rng = np.random.default_rng(4)
    count = 96
    origins = np.column_stack([rng.uniform(-6, 6, (count, 2)), np.full(count, -40.)])
    directions = np.column_stack([rng.uniform(-.12, .12, (count, 2)), np.ones(count)])
    directions /= np.linalg.norm(directions, axis=1)[:, None]
    meta, layers, flags, source = physical_data(p, WAVELENGTH)
    rays, events, counts = _core.trace_events(s, origins, directions, p.image_plane(), [], False, np.empty((0, 4)),
                                              True)
    forward, _, _ = _core.physical_events(rays, events, counts, meta, layers, flags, source, WAVELENGTH, False)
    valid = forward[:, 8] > 0
    assert valid.sum() >= 48
    traced = _core.trace_events(s, np.ascontiguousarray(rays[valid, :3]), np.ascontiguousarray(-rays[valid, 3:6]),
                                float('nan'), [], True, np.empty((0, 4)), True)
    assert np.all(traced[0][:, 8] > 0)
    meta, layers, flags, source = physical_data(p, WAVELENGTH, endpoint)
    reverse, jones, reported = _core.physical_events(*traced, meta, layers, flags, source, WAVELENGTH, True)
    return forward[valid, 7], reverse[:, 7], np.asarray(jones, complex), reported, traced


def contract(F, state):
    C = np.einsum('nij,jk,nlk->nil', F, coherency(state), F.conj())
    return C.trace(axis1=1, axis2=2).real, np.array([stokes(c) for c in C])


@pytest.mark.parametrize('state', list(STATES))
def test_endpoint_reverse_power_equals_forward_power_for_every_source_state(state):
    forward, reverse, J, reported, _ = forward_and_reverse(skew_system(), STATES[state], True)
    np.testing.assert_allclose(reverse, forward, rtol=1e-10, atol=1e-14)
    F = REVERSE_BASIS @ np.transpose(J, (0, 2, 1)) @ REVERSE_BASIS
    power, expected = contract(F, STATES[state])
    np.testing.assert_allclose(reported, expected, rtol=1e-12, atol=1e-14)


@pytest.mark.parametrize('state', list(STATES))
def test_raw_reverse_propagates_the_launch_source_with_its_own_jones_matrix(state):
    _, reverse, J, reported, _ = forward_and_reverse(skew_system(), STATES[state], False)
    power, expected = contract(J, STATES[state])
    np.testing.assert_allclose(reverse, power, rtol=1e-12, atol=1e-14)
    np.testing.assert_allclose(reported, expected, rtol=1e-12, atol=1e-14)


def test_the_case_is_non_commuting_so_the_two_contracts_differ():
    """Guards sensitivity: the paths mix polarizations, so the raw contraction
    misses the forward power and the endpoint one does not."""
    forward, raw, J, _, _ = forward_and_reverse(skew_system(), STATES['partial'], False)
    _, endpoint, _, _, _ = forward_and_reverse(skew_system(), STATES['partial'], True)
    mixing = np.abs(J[:, 0, 1]) + np.abs(J[:, 1, 0])
    assert np.median(mixing / np.abs(J).max((1, 2))) > 1e-3
    assert np.max(np.abs(raw / forward - 1)) > 1e-4
    np.testing.assert_allclose(endpoint, forward, rtol=1e-10)


def test_unpolarized_power_is_the_same_in_both_contracts():
    _, raw, J, _, _ = forward_and_reverse(skew_system(), STATES['unpolarized'], False)
    _, endpoint, _, _, _ = forward_and_reverse(skew_system(), STATES['unpolarized'], True)
    np.testing.assert_allclose(raw, .5 * (np.abs(J) ** 2).sum((1, 2)), rtol=1e-12)
    np.testing.assert_allclose(endpoint, raw, rtol=1e-12)


@pytest.mark.parametrize('endpoint', [False, True])
def test_python_reference_and_system_trace_follow_the_selected_contract(endpoint):
    p = skew_system()
    _, reverse, _, _, traced = forward_and_reverse(p, STATES['circular'], endpoint)
    meta, layers, flags, source = physical_data(p, WAVELENGTH, endpoint)
    assert bool(flags & ENDPOINT_SOURCE) == endpoint
    native = _core.physical_events(*traced, meta, layers, flags, source, WAVELENGTH, True)
    reference = apply_events_reference(p, *traced, WAVELENGTH, True, endpoint)
    for a, b in zip(native, reference):
        np.testing.assert_allclose(a, b, rtol=5e-12, atol=5e-12)
    # The public trace applies the same contract.
    back_rays = traced[0]
    origins = np.ascontiguousarray(back_rays[:0, :3])
    assert origins.shape == (0, 3)
    s = packed(p, WAVELENGTH)
    rng = np.random.default_rng(9)
    o = np.column_stack([rng.uniform(-3, 3, (24, 2)), np.full(24, p.image_plane())])
    d = np.column_stack([rng.uniform(-.1, .1, (24, 2)), -np.ones(24)])
    d /= np.linalg.norm(d, axis=1)[:, None]
    public = system_trace(p, s, o, d, float('nan'), reverse=True, wavelength=WAVELENGTH, endpoint=endpoint)[0]
    rays, events, counts = _core.trace_events(s, o, d, float('nan'), [], True, np.empty((0, 4)), True)
    direct = _core.physical_events(rays, events, counts, meta, layers, flags, source, WAVELENGTH, True)[0]
    np.testing.assert_allclose(public, direct, rtol=1e-12, atol=1e-14)


def test_endpoint_flag_is_only_set_for_a_polarized_source():
    p = skew_system()
    p.physics['polarization'] = False
    assert not physical_data(p, WAVELENGTH, True)[2] & ENDPOINT_SOURCE


def test_native_abi_admits_the_endpoint_contract():
    from studio.optical_layout import ABI_VERSION
    assert ABI_VERSION >= 13 and _core.ABI_VERSION == ABI_VERSION


@pytest.mark.gpu
def test_streaming_gpu_route_follows_both_contracts_in_one_warm_context():
    """trace_irradiance runs the streaming (flare_stream) transport, not physical_transport:
    raw and endpoint contracts alternate in one warm context, forward stays forward."""
    from studio.render import GPU
    p = skew_system()
    s = packed(p, WAVELENGTH)
    rng = np.random.default_rng(13)
    o = np.column_stack([rng.uniform(-4, 4, (256, 2)), np.full(256, p.image_plane())])
    d = np.column_stack([rng.uniform(-.12, .12, (256, 2)), -np.ones(256)])
    d /= np.linalg.norm(d, axis=1)[:, None]
    forward_o = np.column_stack([rng.uniform(-5, 5, (256, 2)), np.full(256, -40.)])
    forward_d = -d
    device = GPU()
    try:
        for endpoint in (False, True, False, True):
            for state in STATES.values():
                p.physics['source_stokes'] = list(state)
                cpu = system_trace(p, s, o, d, float('nan'), reverse=True, wavelength=WAVELENGTH, endpoint=endpoint)[0]
                gpu = device.trace_irradiance(p, s, o, d, float('nan'), WAVELENGTH, reverse=True, endpoint=endpoint)
                assert np.array_equal(cpu[:, 8] > 0, gpu[:, 8] > 0) and (cpu[:, 8] > 0).sum() > 100
                np.testing.assert_allclose(gpu[:, 7], cpu[:, 7], rtol=1e-9, atol=1e-14)
                cpu = system_trace(p, s, forward_o, forward_d, p.image_plane(), wavelength=WAVELENGTH,
                                   endpoint=endpoint)[0]
                gpu = device.trace_irradiance(p, s, forward_o, forward_d, p.image_plane(), WAVELENGTH,
                                              endpoint=endpoint)
                np.testing.assert_allclose(gpu[:, 7], cpu[:, 7], rtol=1e-9, atol=1e-14)
    finally:
        device.close()
