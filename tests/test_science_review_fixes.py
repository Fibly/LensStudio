"""Regressions from the 2026-10-14 scientific tool review."""
import numpy as np
import pytest
from studio.model import Project, example
from studio.tolerancing import monte_carlo, definitions
from studio.radiometry import electron_count


def tolerance_fixture():
    p = example();p.fields = [0.];p.wavelengths = [.5875618];p.configurations = p.configurations[:1]
    p.analysis['backend'] = 'cpu';p.optimization['sample_grid'] = 5
    p.optimization['operands'] = [dict(type='sensor_distance', target=p.sensor_distance, weight=1., tolerance=.1)]
    p.tolerancing.update(trials=4, seed=19, sample_grid=5, variables=[dict(property='sensor_distance', surface=-1, lower=-.2, upper=.2)])
    return p


def test_compensation_starts_inside_its_range_after_a_perturbation():
    p = tolerance_fixture();nominal = p.sensor_distance
    p.tolerancing['compensators'] = [dict(property='sensor_distance', surface=-1, lower=nominal-.001, upper=nominal+.001)]
    r = monte_carlo(p)
    assert r['invalid_count'] == 0
    assert r['summary']['compensated']['pass_fraction'] == 1.
    assert all(abs(t['compensators'][0]['value']-nominal) <= .001 for t in r['trials'])
    assert r['nominal_compensated']['score'] <= r['nominal']['score']


def test_compensator_range_must_contain_the_nominal_design():
    p = tolerance_fixture();p.tolerancing['compensators'] = [dict(property='sensor_distance', surface=-1, lower=p.sensor_distance+1, upper=p.sensor_distance+2)]
    with pytest.raises(ValueError, match='outside bounds'):
        monte_carlo(p)


def test_failed_compensation_keeps_the_uncompensated_measurement(monkeypatch):
    import studio.tolerancing as tolerancing
    p = tolerance_fixture();p.tolerancing['compensators'] = [dict(property='sensor_distance', surface=-1, lower=p.sensor_distance-1, upper=p.sensor_distance+1)]
    real = tolerancing.compensate;calls = []

    def failing(q, cancel=None):
        calls.append(1)
        if len(calls) > 1:
            raise ValueError('compensation failed')
        return real(q, cancel)
    monkeypatch.setattr(tolerancing, 'compensate', failing)
    r = monte_carlo(p)
    assert r['invalid_count'] == 4
    stage = r['summary']['uncompensated']
    assert stage['measured_count'] == 4 and stage['percentiles']
    assert stage['pass_fraction'] == stage['running_yield'][-1]
    assert r['summary']['compensated']['measured_count'] == 0


def test_assembly_tolerances_accept_pose_properties_only():
    p = tolerance_fixture();p.tolerancing['variables'] = [dict(property='radius', assembly='Cell', lower=-.1, upper=.1)]
    with pytest.raises(ValueError, match='decenter and tilt'):
        definitions(p)


def test_electron_count_keeps_qe_features_between_source_samples():
    sensor = dict(pixel_width_um=5., pixel_height_um=5., exposure_s=.01, quantum_efficiency=[[.5, 0.], [.55, 1.], [.6, 0.]])
    sparse = electron_count([.5, .6], [1, 1], sensor);dense = electron_count([.5, .55, .6], [1, 1, 1], sensor)
    assert sparse == pytest.approx(dense, rel=1e-12) and sparse == pytest.approx(34609.5514, rel=1e-6)


def test_sensor_corner_fields_reach_the_corners():
    from studio.focal_surface import sensor_fields
    from studio.optics import PreparedOptics
    p = Project.load('examples/Anamorphic study.lens');p.analysis['backend'] = 'cpu';q = PreparedOptics(p)
    try:
        fields = sensor_fields(p, q, 3);wave = p.analysis['reference_wavelength']
        for i, j in ((0, 0), (2, 2), (1, 1)):
            a = q.aim(np.zeros((1, 2)), fields[i, j], p.preview['distance'], wave);r = q.trace(a[:, :3], a[:, 3:6], wave)
            target = [(j-1)*p.sensor_width/2, (i-1)*p.sensor_height/2]
            assert np.allclose(r[0, :2], target, atol=1e-5)
    finally:
        q.close()


def test_focal_surface_uses_the_analysis_conjugate_focus_state():
    from studio.focal_surface import calculate
    p = Project.load('examples/Studio singlet.lens');p.analysis['backend'] = 'cpu'
    p.analysis['conjugate'] = 'infinity';p.preview['distance'] = 100.
    p.focusing = {'enabled': True, 'groups': [{'name': 'cell', 'surfaces': [0, 1], 'travel': [-1, 6]}],
                  'samples': [{'distance_mm': 100., 'offsets': {'cell': 5.}}, {'distance_mm': 1e9, 'offsets': {'cell': 0.}}]}
    shifted = calculate(p, grid=3, pupil_grid=13, limits=[1, 1])['rows'][4]['rms_shift_mm']
    p.focusing = {}
    plain = calculate(p, grid=3, pupil_grid=13, limits=[1, 1])['rows'][4]['rms_shift_mm']
    assert shifted == pytest.approx(plain, abs=1e-6)
