"""Adaptive area-beam flare integration against analytic transports.

Every case maps the radius-4 launch disk analytically (single band) and is
compared with an independent reference: a fine midpoint lattice over the disk
(about 13 million cells) whose cell powers are binned into pixels. The beam
integrator and the lattice share nothing but the analytic map, so pixel-level
agreement checks the integration. The predeclared engineering budgets are:
regular energy error <= 0.1% and 99th-percentile absolute pixel error <= 1% of
the peak; Fast <= 0.5% and <= 2%.
"""
import math
import threading

import numpy as np
import pytest

from studio import beam
from test_pushforward import PATH, R, SENSOR, install, project, segment_fraction

BUDGET = {'regular': (.001, .01), 'fast': (.005, .02)}


def reference(mapping, width, height, cells=4096):
    """Pixel-area integrals by a midpoint lattice over the launch disk."""
    step = 2 * R / cells
    image = np.zeros(height * width)
    total = 0.
    for start in range(0, cells, 256):
        ys = -R + (np.arange(start, min(cells, start + 256)) + .5) * step
        xs = -R + (np.arange(cells) + .5) * step
        yy, xx = np.meshgrid(ys, xs, indexing='ij')
        inside = xx * xx + yy * yy < R * R
        xy = np.column_stack([xx[inside], yy[inside]])
        position, valid, status, power = mapping(xy)
        good = np.asarray(valid, bool) & (np.asarray(status) == 0)
        weight = np.where(good, power, 0.) * step * step / (math.pi * R * R)
        total += weight.sum()
        u = (.5 - position[:, 0] / SENSOR) * width
        v = (.5 + position[:, 1] / SENSOR) * height
        on = good & (u >= 0) & (u < width) & (v >= 0) & (v < height)
        flat = np.floor(v[on]).astype(int) * width + np.floor(u[on]).astype(int)
        image += np.bincount(flat, weight[on], minlength=height * width)
    return image.reshape(height, width) * width * height / (SENSOR * SENSOR), total


def energy(image):
    height, width = image.shape[:2]
    return image[..., 0].sum() * SENSOR * SENSOR / (width * height)


def render(quality, width=48, height=48, **options):
    return beam.flare_beam(project(), width, height, quality=quality, selected=[PATH], **options)


def check(mapping, quality, exact, width=48, height=48, **options):
    image, report = render(quality, width, height, grid=options.pop('grid', 9), **options)
    expected, _ = reference(mapping, width, height)
    energy_budget, pixel_budget = BUDGET[quality]
    assert abs(energy(image) - exact) <= energy_budget * exact, (energy(image), exact)
    error = np.abs(image[..., 0] - expected)
    assert np.percentile(error, 99) <= pixel_budget * expected.max(), (np.percentile(error, 99), expected.max())
    assert np.isfinite(image).all() and report['estimator'] == 'adaptive_area_beam'
    assert report['qualified'] is False
    return image, report


def clear(xy):
    return np.ones(len(xy), bool), np.zeros(len(xy), int), np.ones(len(xy))


def stop(radius, transform=lambda xy: xy, power=lambda xy: np.ones(len(xy))):
    def mapping(xy):
        inside = np.sum(xy * xy, 1) < radius * radius
        return transform(xy), inside, np.where(inside, 0, 1), power(xy)
    return mapping


@pytest.fixture(params=['regular', 'fast'])
def quality(request):
    return request.param


# ----------------------------------------------------------------- geometry

def test_circular_stop(monkeypatch, quality):
    mapping = stop(2.)
    install(monkeypatch, mapping)
    check(mapping, quality, .25)


def test_affine_map(monkeypatch, quality):
    mapping = stop(3., lambda xy: xy @ np.array([[.6, -.1], [.2, .5]]) + [.5, 0.])
    install(monkeypatch, mapping)
    check(mapping, quality, 9 / 16)


def test_nonlinear_map(monkeypatch, quality):
    def mapping(xy):
        return np.column_stack([.3 * xy[:, 0] * abs(xy[:, 0]), xy[:, 1]]), *clear(xy)
    install(monkeypatch, mapping)
    check(mapping, quality, 1.)


def test_folded_map(monkeypatch, quality):
    def mapping(xy):
        return np.column_stack([.25 * xy[:, 0] ** 2 - 2., .5 * xy[:, 1]]), *clear(xy)
    install(monkeypatch, mapping)
    _, report = check(mapping, quality, 1.)


def test_sensor_edge_clipping(monkeypatch, quality):
    def mapping(xy):
        return xy + [5., 0.], *clear(xy)
    install(monkeypatch, mapping)
    check(mapping, quality, 1 - segment_fraction(1.))


@pytest.mark.parametrize('kind', ['linear', 'quadratic'])
def test_nonconstant_power(monkeypatch, quality, kind):
    if kind == 'linear':
        mapping, exact = stop(2., power=lambda xy: .5 + .5 * xy[:, 0] / R), .125
    else:
        mapping, exact = stop(2., power=lambda xy: np.sum(xy * xy, 1) / 16), 1 / 32
    install(monkeypatch, mapping)
    check(mapping, quality, exact)


# ------------------------------------------------------ hidden features

def hidden_disk():
    """A disk strictly inside one base triangle (grid 9) near the centre, touching no vertex."""
    mesh = beam.BeamMesh(9, R)
    corners = mesh.xy[mesh.triangles]
    centroid = corners.mean(1)
    index = int(np.argmin(np.hypot(*centroid.T)))
    a, b, c = corners[index]
    centre = centroid[index]
    inradius = min(abs((q[0] - p[0]) * (p[1] - centre[1]) - (p[0] - centre[0]) * (q[1] - p[1])) / np.hypot(*(q - p))
                   for p, q in ((a, b), (b, c), (c, a)))
    return centre, .8 * inradius


def test_hidden_opening_is_found_by_witnesses(monkeypatch, quality):
    centre, rho = hidden_disk()

    def mapping(xy):
        inside = np.hypot(*(xy - centre).T) < rho
        return 2. * (xy - centre), inside, np.where(inside, 0, 1), np.ones(len(xy))
    install(monkeypatch, mapping)
    _, report = check(mapping, quality, rho * rho / (R * R), width=96, height=96)
    found = report['witness_passes'][0]['rounds'][0]
    assert found['opening'] > 0  # every base vertex and midpoint is blocked; only witnesses see it


def test_hidden_obstruction_is_found_by_witnesses(monkeypatch, quality):
    centre, rho = hidden_disk()

    def mapping(xy):
        blocked = np.hypot(*(xy - centre).T) < rho
        return .5 * xy, ~blocked, np.where(blocked, 1, 0), np.ones(len(xy))
    install(monkeypatch, mapping)
    _, report = check(mapping, quality, 1 - rho * rho / (R * R))


def test_without_witnesses_a_hidden_opening_is_missed_and_said_so(monkeypatch):
    """Child centroid probes run only in leaves that hold a boundary; an opening inside a
    uniformly blocked region is the witnesses' job, and their absence is reported."""
    centre, rho = hidden_disk()

    def mapping(xy):
        inside = np.hypot(*(xy - centre).T) < rho
        return 2. * (xy - centre), inside, np.where(inside, 0, 1), np.ones(len(xy))
    install(monkeypatch, mapping)
    image, report = render('regular', 96, 96, grid=9, witnesses=0)
    assert energy(image) == 0. and report['witness_passes'] == []


# ------------------------------------------------- unknowns and contracts

def test_unknown_outcomes_are_excluded_and_bounded(monkeypatch):
    def mapping(xy):
        failed = xy[:, 0] > 3.
        return xy * .5, ~failed, np.where(failed, 6, 0), np.where(failed, 0., 1.)
    install(monkeypatch, mapping)
    image, report = render('regular', grid=9)
    known = 1 - segment_fraction(3.)
    assert abs(energy(image) - known) <= .001 * known
    interval = report['energy_interval']
    assert interval['closed'] is False and interval['upper'][0] > interval['lower'][0]
    assert interval['upper'][0] >= 1 - 1e-3  # the unknown measure can hold the missing power
    assert report['numerical_qualified'] is False


def test_rejects_unknown_settings_and_qualities():
    with pytest.raises(ValueError):
        render('regular', tolerance=1)
    with pytest.raises(ValueError):
        render('draft')


def test_cancellation_publishes_nothing(monkeypatch):
    install(monkeypatch, stop(2.))
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InterruptedError):
        render('fast', cancel=cancel)


def test_device_dataflow_and_fallback(monkeypatch):
    from test_pushforward_batched import RecordingDevice
    from studio.render import DeviceError
    install(monkeypatch, stop(2.))
    cpu, _ = render('fast', grid=9)
    device = RecordingDevice()
    image, report = render('fast', grid=9, gpu=device)
    np.testing.assert_array_equal(image, cpu)
    assert device.calls['flare_vertices'] and report['backend'] == 'cuda'

    class Failing(RecordingDevice):
        def raster_footprints(self, *args, **kwargs):
            raise DeviceError('raster lost')
    image, report = render('fast', grid=9, gpu=Failing())
    np.testing.assert_array_equal(image, cpu)
    assert report['fallback_reason'] == 'raster lost' and report['backend'] == 'cpu'


def test_fused_raster_matches_per_map_at_float32_roundoff(monkeypatch):
    install(monkeypatch, stop(2.))
    per_map, report = render('fast', grid=9)
    fused, fused_report = render('fast', grid=9, raster='fused')
    np.testing.assert_allclose(fused, per_map, rtol=0, atol=1e-6 * per_map.max())
    assert fused_report['per_path'][0]['energy'] is None and report['per_path'][0]['energy'] is not None


def small_opening(centre=(.3, .17), rho=.45):
    centre = np.asarray(centre)

    def mapping(xy):
        inside = np.hypot(*(xy - centre).T) < rho
        return .5 * xy, inside, np.where(inside, 0, 1), np.ones(len(xy))
    return mapping, (rho / R) ** 2


def test_small_curved_opening_meets_both_budgets_and_fast_tracks_regular(monkeypatch):
    """A 1.2-pixel-radius opening: the boundary polyline's chord sagitta is bounded
    relative to the chord, so a strongly curved, small boundary is not under-resolved."""
    mapping, exact = small_opening()
    install(monkeypatch, mapping)
    images = {}
    for quality in ('fast', 'regular'):
        image, report = check(mapping, quality, exact, width=64, height=64, grid=17)
        assert report['integration']['sagitta_points'] > 0 and not any(report['unresolved'].values())
        images[quality] = image
    assert np.abs(images['fast'] - images['regular']).sum() <= .01 * images['regular'].sum()


# ---------------------------------------------------------------- budgets

def test_point_budget_is_a_hard_limit_and_shortfall_is_reported(monkeypatch):
    mapping, exact = small_opening()
    install(monkeypatch, mapping)
    full, full_report = render('regular', 64, 64, grid=17)
    mesh = beam.BeamMesh(17, R)
    edges = np.unique(np.sort(mesh.triangles[:, [0, 1, 1, 2, 2, 0]].reshape(-1, 2), 1), axis=0)
    limit = (len(mesh.xy) + len(edges) + full_report['peak_points']) // 2  # base and first midpoints always fit
    image, report = render('regular', 64, 64, grid=17, max_points=limit, crossing_reserve=0.)
    assert report['peak_points'] <= limit < full_report['peak_points']
    assert report['unresolved']['budget'] > 0 and report['numerical_qualified'] is False
    assert report['ephemeral_rays'] > 0  # bisection, sagitta and probe rays are traced, not stored
    with pytest.raises(beam.BeamBudgetError):
        render('regular', grid=17, max_points=100)


def test_map_batches_bound_memory_without_changing_the_image(monkeypatch):
    install(monkeypatch, stop(2.))
    paths = [PATH, PATH]  # the two-surface bench has one ghost path; two maps are enough for batching
    whole, report = beam.flare_beam(project(), 32, 32, quality='fast', selected=paths, grid=9)
    split, split_report = beam.flare_beam(project(), 32, 32, quality='fast', selected=paths, grid=9, max_maps=1)
    np.testing.assert_allclose(split, whole, rtol=0, atol=1e-12 * whole.max())
    assert split_report['batches'] == 2 and report['batches'] == 1
    assert split_report['peak_points'] < report['peak_points']


# ------------------------------------------------------ degenerate topology

@pytest.mark.parametrize('closed', [False, True])
def test_quarter_opening_on_lattice_lines_needs_no_topology_refinement(monkeypatch, quality, closed):
    """Boundaries x = 0 and y = 0 run through lattice vertices. Slivers below the
    crossing uncertainty are not probed (no false second boundary); a child whose
    vertices all sit on the open boundary is found by its centroid probe."""
    def mapping(xy):
        inside = ((xy[:, 0] >= 0) & (xy[:, 1] >= 0)) if closed else ((xy[:, 0] > 0) & (xy[:, 1] > 0))
        return .5 * xy, inside, np.where(inside, 0, 1), np.ones(len(xy))
    install(monkeypatch, mapping)
    image, report = check(mapping, quality, .25, grid=17, max_points=1 << 20)
    assert report['unresolved']['budget'] == 0 and report['peak_points'] < 20000
    # Open boundaries leave at most the corner child at the level limit, with a quantified measure.
    assert report['unresolved']['topology'] <= (0 if closed else 1)
    if report['unresolved']['topology']:
        assert report['integration']['topology_measure'] < 1e-6


def test_fast_resolves_a_subpixel_obstruction_like_regular(monkeypatch):
    centre, rho = hidden_disk()

    def mapping(xy):
        blocked = np.hypot(*(xy - centre).T) < rho
        return .5 * xy, ~blocked, np.where(blocked, 1, 0), np.ones(len(xy))
    install(monkeypatch, mapping)
    fast = render('fast', 64, 64, grid=9)[0][..., 0]
    regular = render('regular', 64, 64, grid=9)[0][..., 0]
    lit = regular > 0
    local = np.abs(fast - regular) <= .02 * regular + .002 * regular.max()
    assert local[lit].mean() >= .995 and np.abs(fast - regular).max() <= .05 * regular.max()
