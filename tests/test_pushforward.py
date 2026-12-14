"""Full-domain control-variate flare integration against analytic transports.

Every case replaces the native path trace with an analytic map of the launch
disk (radius R = 4 mm, single band, unit transmission where valid), so the
exact sensor integrals are known in closed form. The production footprint
mesh is biased in most of these cases; the control-variate estimate must be
consistent with the exact value within its replicate uncertainty.
"""
import math
import threading

import numpy as np
import pytest

from studio import pushforward as pf
from studio.model import example

R = 4.
WIDTH = HEIGHT = 48
SENSOR = 12.
PATH = (1, 0)


def project():
    p = example()
    p.surfaces[0].aperture = R
    p.sensor_width = p.sensor_height = SENSOR
    p.wavelengths = [.5875618]
    p.preview['scene'] = 'Flare bench'
    return p


@pytest.mark.parametrize('status', [np.inf, -np.inf, np.nan, 1.5, 1e300])
def test_invalid_status_is_unknown_without_integer_overflow(monkeypatch, status):
    def mapping(xy):
        return xy, np.zeros(len(xy), bool), np.full(len(xy), status), np.zeros(len(xy))
    install(monkeypatch, mapping)
    with np.errstate(all='raise'):
        _, report = pf.flare_control_variate(project(), 16, 16, grid=9, samples=64,
                                              replicates=2, selected=[PATH])
    assert report['unresolved_fraction'] == 1.
    assert report['statuses'][12] == 128
    assert not report['qualified']


def test_clean_numerical_outcomes_do_not_qualify_experimental_accuracy(monkeypatch):
    install(monkeypatch, lambda xy: (xy, np.ones(len(xy), bool), np.zeros(len(xy)), np.ones(len(xy))))
    _, report = pf.flare_control_variate(project(), 16, 16, grid=9, samples=2, replicates=2, selected=[PATH])
    assert report['numerical_qualified'] is True
    assert report['qualified'] is False and report['sampling_qualified'] is None


def install(monkeypatch, mapping):
    """mapping(xy) -> (positions (n,2), valid (n,), status (n,), power (n,))."""
    def trace(project, surfaces, origins, directions, plane, **kwargs):
        xy, valid, status, power = mapping(np.asarray(origins)[:, :2])
        rays = np.zeros((len(origins), 11))
        rays[:, :2] = xy
        rays[:, 7] = power
        rays[:, 8] = valid
        rays[:, 9] = status
        return rays, None, None
    monkeypatch.setattr('studio.optics.system_trace', trace)


def clear(xy):
    n = len(xy)
    return np.ones(n, bool), np.zeros(n, int), np.ones(n)


def run(samples=4096, replicates=8, grid=9, **kwargs):
    image, report, parts = pf.flare_control_variate(project(), WIDTH, HEIGHT, grid=grid, samples=samples,
                                                    replicates=replicates, selected=[PATH], components=True,
                                                    **kwargs)
    return image, report, parts


def energy(image):
    return image[..., 0].sum() * SENSOR * SENSOR / (WIDTH * HEIGHT)


def replicate_energies(parts):
    mesh = energy(parts['mesh'])
    return np.array([mesh + energy(r) for r in parts['residual']])


def within(estimates, exact, k=4.):
    mean = estimates.mean()
    se = estimates.std(ddof=1) / np.sqrt(len(estimates))
    assert abs(mean - exact) <= k * se + 1e-12, (mean, exact, se)
    return se


def segment_fraction(c):
    """Fraction of the radius-R disk with x > c (0 <= c <= R)."""
    return (R * R * math.acos(c / R) - c * math.sqrt(R * R - c * c)) / (math.pi * R * R)


def chord_integral(a, b):
    """Integral over x in [a, b] of the disk chord 2 sqrt(R^2 - x^2), divided by pi R^2."""
    def primitive(x):
        x = min(max(x, -R), R)
        return x * math.sqrt(R * R - x * x) + R * R * math.asin(x / R)
    return (primitive(b) - primitive(a)) / (math.pi * R * R)


def column_bounds(i):
    """Sensor x interval of image column i (x decreases with column)."""
    return (.5 - (i + 1) / WIDTH) * SENSOR, (.5 - i / WIDTH) * SENSOR


def column_energies(image):
    return image[..., 0].sum(0) * SENSOR * SENSOR / (WIDTH * HEIGHT)


def interior_triangle(grid=9):
    """A launch-mesh triangle near the centre and the largest disk inside it."""
    mesh = pf.LaunchMesh(grid, R)
    corners = mesh.xy[mesh.triangles]
    centroid = corners.mean(1)
    index = int(np.argmin(np.hypot(*centroid.T)))
    a, b, c = corners[index]
    edges = [(a, b), (b, c), (c, a)]
    distance = min(abs((q[0] - p[0]) * (p[1] - centroid[index, 1]) - (p[0] - centroid[index, 0]) * (q[1] - p[1]))
                   / np.hypot(*(q - p)) for p, q in edges)
    return centroid[index], .8 * distance, corners[index]


# --------------------------------------------------------------- analytic cases

def test_curved_stop_boundary_quarter_power(monkeypatch):
    def stop(xy):
        inside = np.sum(xy * xy, 1) < 4.
        return xy, inside, np.where(inside, 0, 1), np.ones(len(xy))
    install(monkeypatch, stop)
    _, report, parts = run()
    within(replicate_energies(parts), .25)
    # The refinement-0 mesh alone discards mixed triangles: it is low.
    assert energy(parts['mesh']) < .25 - .01
    assert report['estimator'] == 'mesh_control_variate' and report['experimental']


def test_hidden_opening_inside_blocked_triangle(monkeypatch):
    centre, rho, corners = interior_triangle()
    assert np.all(np.hypot(*(corners - centre).T) > rho)

    def hole(xy):
        inside = np.hypot(*(xy - centre).T) < rho
        return xy * .5, inside, np.where(inside, 0, 1), np.ones(len(xy))
    install(monkeypatch, hole)
    _, _, parts = run(samples=8192)
    assert energy(parts['mesh']) == 0.
    se = within(replicate_energies(parts), rho * rho / (R * R))
    assert se > 0


def test_hidden_obstruction_inside_valid_triangle(monkeypatch):
    centre, rho, corners = interior_triangle()

    def obstruction(xy):
        blocked = np.hypot(*(xy - centre).T) < rho
        return xy * .5, ~blocked, np.where(blocked, 1, 0), np.ones(len(xy))
    install(monkeypatch, obstruction)
    _, _, parts = run(samples=8192)
    exact = 1 - rho * rho / (R * R)
    estimates = replicate_energies(parts)
    within(estimates, exact)
    # Every vertex transmits, so the mesh is blind to the obstruction: it
    # returns the whole polygon's area as power.
    assert energy(parts['mesh']) == pytest.approx(pf.LaunchMesh(9, R).areas.sum(), rel=1e-6)


def test_nonlinear_map_column_distribution(monkeypatch):
    install(monkeypatch, lambda xy: (np.column_stack([.3 * xy[:, 0] * abs(xy[:, 0]), xy[:, 1]]), *clear(xy)))
    _, _, parts = run(samples=8192, replicates=8)
    exact = []
    for i in range(WIDTH):
        lo, hi = column_bounds(i)
        inverse = [math.copysign(math.sqrt(abs(v) / .3), v) for v in (lo, hi)]
        exact.append(chord_integral(*inverse))
    exact = np.array(exact)
    replicas = np.array([column_energies(parts['mesh'] + r) for r in parts['residual']])
    mean = replicas.mean(0)
    se = replicas.std(0, ddof=1) / np.sqrt(len(replicas))
    z = (mean - exact) / np.maximum(se, 1e-15)
    assert np.max(abs(z[se > 0])) < 5 and np.allclose(mean[se == 0], exact[se == 0], atol=1e-9)
    # The mesh's linearized map misplaces power between columns.
    assert np.max(abs(column_energies(parts['mesh']) - exact)) > 5 * se.max()


def test_sensor_clipping(monkeypatch):
    install(monkeypatch, lambda xy: (xy + [5., 0.], *clear(xy)))
    _, _, parts = run()
    # Mapped x = x + 5 stays on the 12 mm sensor only for x < 1.
    within(replicate_energies(parts), 1 - segment_fraction(1.))


def test_point_degenerate_map_uses_the_native_centroid_rule(monkeypatch):
    install(monkeypatch, lambda xy: (np.tile([1.234, -.4], (len(xy), 1)), *clear(xy)))
    image, _, parts = run(replicates=4)
    estimates = replicate_energies(parts)
    within(estimates, 1.)
    # All power lands in the pixel containing the point; inside the mesh
    # polygon, traced and surrogate deposits cancel sample by sample.
    lit = np.argwhere(image[..., 0] != 0)
    assert len(lit) == 1
    column = math.floor((.5 - 1.234 / SENSOR) * WIDTH)
    row = math.floor((.5 - .4 / SENSOR) * HEIGHT)
    assert lit[0].tolist() == [row, column]


def test_line_degenerate_map_column_distribution(monkeypatch):
    install(monkeypatch, lambda xy: (np.column_stack([xy[:, 0], np.zeros(len(xy))]), *clear(xy)))
    _, _, parts = run(samples=8192)
    exact = np.array([chord_integral(*column_bounds(i)) for i in range(WIDTH)])
    replicas = np.array([column_energies(parts['mesh'] + r) for r in parts['residual']])
    mean = replicas.mean(0)
    se = replicas.std(0, ddof=1) / np.sqrt(len(replicas))
    assert np.max(abs((mean - exact)[se > 0] / se[se > 0])) < 5
    # The line raster integrates each pixel's launch preimage. The inscribed
    # launch polygon can omit the disk rim, but cannot add power to any column.
    mesh_columns = column_energies(parts['mesh'])
    assert np.all(mesh_columns <= exact + 2e-8)
    assert np.sum(exact-mesh_columns) == pytest.approx(1-energy(parts['mesh']), abs=2e-8)


def test_unknown_outcomes_are_an_interval_not_black(monkeypatch):
    def failing(xy):
        failed = xy[:, 0] > 3.
        return xy * .5, ~failed, np.where(failed, 6, 0), np.where(failed, 0., 1.)
    install(monkeypatch, failing)
    _, report, parts = run()
    unresolved = segment_fraction(3.)
    within(replicate_energies(parts), 1 - unresolved)
    assert report['unresolved_fraction'] == pytest.approx(unresolved, abs=.01)
    bounds = report['energy_interval']
    assert np.allclose(np.subtract(bounds['upper'], bounds['lower']), report['unresolved_fraction'], rtol=1e-9)
    assert report['qualified'] is False


def test_contradictory_vertex_is_never_a_surrogate(monkeypatch):
    """A transmitted flag with a numerical status is unknown, not power."""
    def contradictory(xy):
        failed = xy[:, 0] > 3.
        return xy * .5, np.ones(len(xy), bool), np.where(failed, 3, 0), np.ones(len(xy))
    install(monkeypatch, contradictory)
    _, report, parts = run()
    within(replicate_energies(parts), 1 - segment_fraction(3.))
    assert report['unknown_vertices'] > 0 and report['qualified'] is False


# ------------------------------------------------------- surrogate primitives

def test_thin_and_line_surrogates_keep_the_affine_map():
    # On a 10 x 10 px, 10 x 10 mm sensor, mm and px determinants coincide.
    flat = np.array([[[0., 0.], [1., 0.], [0., 4e-11]]])   # |det| = 4e-11 px^2 < 1e-10
    solid = np.array([[[0., 0.], [1., 0.], [0., 4e-10]]])  # |det| = 4e-10 px^2
    bary = np.array([[1., 0., 0.]])
    column, row, inside = pf.surrogate_cells(flat, bary, 10., 10., 10, 10)
    # Barycentric (1,0,0) reaches vertex a, even below the old area threshold.
    assert inside[0] and column[0] == 5 and row[0] == 5
    column, row, inside = pf.surrogate_cells(solid, bary, 10., 10., 10, 10)
    # Barycentric (1,0,0) is vertex a at x = 0 -> u = 5 -> column 5.
    assert inside[0] and column[0] == 5 and row[0] == 5


def test_mesh_term_matches_its_exact_flux_up_to_float32_raster_roundoff(monkeypatch):
    install(monkeypatch, lambda xy: (xy * .5, *clear(xy)))
    _, report, parts = run(replicates=2)
    mesh = pf.LaunchMesh(9, R)
    # All vertices valid with unit power: the mesh flux is the polygon area.
    assert energy(parts['mesh']) == pytest.approx(mesh.areas.sum(), rel=1e-6)
    assert report['mesh_raster'] == 'float32'


def test_sample_namespace_is_replayable_and_distinct_from_other_samplers():
    from scipy.stats import qmc
    first = pf.disk_samples(256, R, pf.sample_generator('flare_residual', 0, 0))
    again = pf.disk_samples(256, R, pf.sample_generator('flare_residual', 0, 0))
    np.testing.assert_array_equal(first, again)
    other = pf.disk_samples(256, R, pf.sample_generator('flare_residual', 0, 1))
    assert not np.array_equal(first, other)
    unit = np.column_stack([np.mod(np.arctan2(first[:, 1], first[:, 0]) / (2 * np.pi), 1.),
                            np.sum(first * first, 1) / (R * R)])
    for k in range(16):
        regular = qmc.Sobol(2, scramble=True, seed=k).random_base2(8)
        assert not np.allclose(regular[0], unit[0])


# ---------------------------------------------------- cancellation and backend

class CancelAfter:
    def __init__(self, checks):
        self.remaining = checks

    def is_set(self):
        self.remaining -= 1
        return self.remaining < 0


def test_cancellation_raises_and_publishes_nothing(monkeypatch):
    install(monkeypatch, lambda xy: (xy * .5, *clear(xy)))
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        run(cancel=cancel)
    with pytest.raises(InterruptedError):
        run(cancel=CancelAfter(3))


def test_device_failure_restarts_the_frame_on_the_cpu_with_the_same_samples(monkeypatch):
    install(monkeypatch, lambda xy: (xy * .5, *clear(xy)))
    from studio.render import DeviceError

    class Failing:
        def flare_vertices(self, *args, **kwargs):
            raise DeviceError('device lost')

        def raster_footprints(self, *args, **kwargs):
            raise AssertionError('not reached')
    expected, _, _ = run(replicates=2)
    image, report, _ = run(replicates=2, gpu=Failing())
    np.testing.assert_array_equal(image, expected)
    assert report['fallback_reason'] == 'device lost' and report['device_failed'] and report['backend'] == 'cpu'


def test_real_transport_frame_is_finite_and_accounts_for_every_path():
    p = example('Double Gauss study')
    p.preview['scene'] = 'Flare bench'
    image, report = pf.flare_control_variate(p, 32, 21, grid=9, samples=64, replicates=2, selected=[(2, 1), (5, 4)])
    assert np.isfinite(image).all() and report['paths'] == 2 and len(report['per_path']) == 2
    assert report['unresolved_fraction'] == 0 and report['numerical_qualified'] and not report['qualified']
    total = np.add(report['mesh_energy'], report['residual_energy'])
    np.testing.assert_allclose(total, report['energy'], rtol=1e-9)
