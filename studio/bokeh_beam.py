"""Bokeh-lights scene with adaptive area beams and one box pixel response.

The scene radiance (the native last-matching-disc lookup on the light plane)
is split exactly into
  background: the plane's background radiance wherever a ray reaches the plane;
  lights:     for each disc i, (L_i - background) over the part of disc i that no
              later disc covers (the native lookup returns the last matching disc).

Lights are rendered forward. Each disc is divided into equal-area polar cells
(ring k has 3(2k+1) sectors); each cell's visible area and centroid (the part
no later disc covers) are integrated in closed form along the radius and by
Gauss quadrature in angle, with breakpoints at every sector edge, tangency and
circle intersection, so the visible measure is exact to quadrature roundoff.
The emitter point of a cell is its visible centroid: the emitter integral is
exact for transport that varies linearly over a cell. The ring count is raised
until neighbouring cells are at most emitter_px apart on the sensor (chief-ray
estimate). Each cell and band is one map from the front-surface aperture to the
sensor, integrated by studio.beam with the Lambertian geometric weight
L A_l (A_cell / E) cos(theta_e) |d . a| / r^2.

The background irradiance at a sensor point is the integral, over the
rear-aperture cone of directions, of transmitted power times the sensor
cosine for rays that reach the plane, integrated with the same area-beam
integrator over the cone's direction disk (uniform solid-angle measure). It is
evaluated on an adaptive quadtree over the sensor: a cell is split while its
centre or an edge midpoint differs from the (bi)linear prediction of its
corners by more than background_tolerance (relative to the local value,
floored at a fraction of the peak), weighted by the cell side in pixels below
one pixel so that the summed error over a pixel stays within the tolerance.
Leaves are integrated exactly over each pixel box as biquadratic interpolants
of their nine nodes. The direction integral runs over a disk on a plane in
front of the rear surface that every transmitted ray crosses, or over the
whole sensor-side hemisphere where no such plane exists (_RearDomain).

Every pixel value is a pixel-area (box) average. Lights are traced forward
from the source and the background in reverse from the sensor; a polarized
source is contracted with the forward Jones matrix on both routes (the native
reverse contraction uses Z J^T Z, ABI 12), so the two agree.
"""
import numpy as np

from .beam import BeamMesh, _raster, merge_counts, run_batches, settings_for
from .pushforward import Stages, _check, strict_outcomes

BOKEH_PRESETS = {
    'fast': {'emitter_rings': 2, 'emitter_px': .5, 'max_emitter_rings': 12, 'background_grid': None,
             'background_cells': 12, 'background_min_cell_px': .25,
             'background_tolerance': .06, 'background_floor': .1, 'background_levels': None,
             'background_boundary': .2, 'background_mesh': 9, 'background_witnesses': 32, 'witnesses': 256},
    'regular': {'emitter_rings': 4, 'emitter_px': .5, 'max_emitter_rings': 16, 'background_grid': None,
                'background_cells': 16, 'background_min_cell_px': .0625,
                'background_tolerance': .03, 'background_floor': .1, 'background_levels': None,
                'background_boundary': .1, 'background_mesh': 9, 'background_witnesses': 128,
                'witnesses': 1024},
}
ANGLE_NODES = 16  # Gauss nodes per angular interval of the emitter cell integrals


def scene_lights(project):
    """Disc centres (world), plane basis, radius, local centres, own radiances and background."""
    from . import _core
    from .bokeh import light_grid, packed_grid, scene_settings
    centers, colors, basis, radius = light_grid(project)
    settings = scene_settings(project)
    spacing = settings['spacing_mm']
    local = np.array([(j * spacing, k * spacing) for j in range(-3, 4) for k in range(-2, 3)], float)
    grid = packed_grid(project)
    far = grid[9:12] + np.array([10 * spacing, 10 * spacing, 0.]) @ basis
    ray = np.zeros((1, 9))
    ray[0, :3] = far + basis[2]
    ray[0, 3:6] = -basis[2]
    ray[0, 7:9] = 1.
    background = _core.bokeh_colors(ray, grid)[0]
    return centers, basis, radius, local, np.asarray(colors, float), background


def emission_mask(local, radius, light, offsets):
    """Whether each emitter offset on disc `light` is the last disc covering it
    (the native lookup's rule); points covered by a later disc emit nothing here."""
    points = local[light] + offsets
    keep = np.ones(len(offsets), bool)
    for later in range(light + 1, len(local)):
        delta = points - local[later]
        keep &= np.einsum('ni,ni->n', delta, delta) >= radius * radius
    return keep


def _angle_breaks(near, radius, edges, sectors):
    breaks = []
    for count in sectors:
        breaks.extend(2 * np.pi * np.arange(count) / count)
    for j, centre in enumerate(near):
        d = float(np.hypot(*centre))
        phase = float(np.arctan2(centre[1], centre[0]))
        if d > radius:
            half = float(np.arcsin(radius / d))
            breaks += [phase - half, phase + half]
        for rho in edges[1:]:
            c = (rho * rho + d * d - radius * radius) / (2 * rho * d)
            if abs(c) <= 1:
                half = float(np.arccos(c))
                breaks += [phase - half, phase + half]
        for other in near[j + 1:]:
            gap = other - centre
            length = float(np.hypot(*gap))
            if 0 < length < 2 * radius:
                middle = centre + gap / 2
                h = np.sqrt(radius * radius - length * length / 4)
                perpendicular = np.array([-gap[1], gap[0]]) / length
                for point in (middle + h * perpendicular, middle - h * perpendicular):
                    breaks.append(float(np.arctan2(point[1], point[0])))
    return np.unique(np.r_[np.mod(breaks, 2 * np.pi), 0., 2 * np.pi])


def _cell_moments(near, radius, rings, nodes):
    edges = radius * np.arange(rings + 1) / rings
    sectors = 3 * (2 * np.arange(rings) + 1)
    breaks = _angle_breaks(near, radius, edges, sectors)
    t, w = np.polynomial.legendre.leggauss(nodes)
    t, w = (t + 1) / 2, w / 2
    a, b = breaks[:-1, None], breaks[1:, None]
    # theta = a + (b - a)(1 - cos(pi t)) / 2 clusters nodes at both ends, which
    # makes the square-root endpoint behaviour at tangencies smooth in t.
    theta = (a + (b - a) * (1 - np.cos(np.pi * t)) / 2).ravel()
    weight = ((b - a) * np.pi / 2 * np.sin(np.pi * t) * w).ravel()
    middle = np.repeat((breaks[:-1] + breaks[1:]) / 2, nodes)
    u = np.column_stack([np.cos(theta), np.sin(theta)])
    if len(near):
        p = u @ near.T
        q2 = np.einsum('ni,ni->n', near, near)[None] - p * p
        h = np.sqrt(np.maximum(radius * radius - q2, 0.))
        hit = radius * radius - q2 > 0
        lo, hi = np.where(hit, p - h, 0.), np.where(hit, p + h, 0.)
        order = np.argsort(lo, axis=1)
        lo, hi = np.take_along_axis(lo, order, 1), np.take_along_axis(hi, order, 1)
    area = np.zeros(int(sectors.sum()))
    moment = np.zeros((len(area), 2))
    offset = np.r_[0, np.cumsum(sectors)]
    for k in range(rings):
        r0, r1 = edges[k], edges[k + 1]
        full_a = np.full(len(theta), (r1 * r1 - r0 * r0) / 2)
        full_m = np.full(len(theta), (r1 ** 3 - r0 ** 3) / 3)
        if len(near):
            # Subtract the union of the blocked intervals clipped to [r0, r1].
            clo, chi = np.clip(lo, r0, r1), np.clip(hi, r0, r1)
            start, end = clo[:, 0].copy(), chi[:, 0].copy()
            for m in range(1, clo.shape[1]):
                close = clo[:, m] > end
                full_a[close] -= (end[close] ** 2 - start[close] ** 2) / 2
                full_m[close] -= (end[close] ** 3 - start[close] ** 3) / 3
                start = np.where(close, clo[:, m], start)
                end = np.where(close, chi[:, m], np.maximum(end, chi[:, m]))
            full_a -= (end ** 2 - start ** 2) / 2
            full_m -= (end ** 3 - start ** 3) / 3
        cell = offset[k] + np.minimum((middle / (2 * np.pi / sectors[k])).astype(int), sectors[k] - 1)
        np.add.at(area, cell, weight * full_a)
        np.add.at(moment, cell, (weight * full_m)[:, None] * u)
    return area, moment


def emitter_cells(local, radius, light, rings, nodes=ANGLE_NODES):
    """Visible polar cells of disc `light`: centroids (offsets from its centre),
    visible areas in mm^2, cell indices and a quadrature indicator (the change in
    total visible area with 8 more angular nodes, relative to the disc area)."""
    later = local[light + 1:] - local[light]
    distance = np.hypot(*later.T) if len(later) else np.empty(0)
    if np.any(distance <= 1e-12 * radius):
        # A later disc at the same centre hides this one entirely.
        return np.empty((0, 2)), np.empty(0), np.empty(0, int), 0.
    near = later[distance < 2 * radius]
    area, moment = _cell_moments(near, radius, int(rings), nodes)
    check, _ = _cell_moments(near, radius, int(rings), nodes + 8)
    disc = np.pi * radius * radius
    keep = np.flatnonzero(area > 1e-12 * disc)
    return moment[keep] / area[keep, None], area[keep], keep, float(abs(check.sum() - area.sum()) / disc)


def bokeh_beam(project, width, height, *, quality='regular', grid=9, lights=None, background=True, seed=0,
               gpu=None, cancel=None, raster='fused', components=False, **overrides):
    """Bokeh-lights image (background + lights) with a box pixel response.

    Settings: beam tolerances (studio.beam.PRESETS and COMMON) plus emitter_rings
    (minimum ring count), emitter_px (largest sensor spacing between neighbouring
    emitter cells), max_emitter_rings, background_cells (initial cells across the long
    image edge: the field is a property of the optics and sensor, so its initial
    sampling does not grow with resolution) or background_grid (an explicit
    initial spacing in pixels), background_min_cell_px (smallest refined cell;
    background_levels overrides the level count), background_tolerance,
    background_floor, background_boundary and
    background_witnesses (cone integrals). A device failure restarts the frame
    on the CPU."""
    from .render import DeviceError, render_dimensions
    render_dimensions(width, height)
    if quality not in BOKEH_PRESETS:
        raise ValueError('Beam quality must be fast or regular')
    settings = settings_for(quality, BOKEH_PRESETS[quality], **overrides)
    if raster not in ('fused', 'per_map'):
        raise ValueError('Raster must be per_map or fused')
    arguments = (project, width, height, quality, grid, lights, background, seed, cancel, raster, components,
                 settings)
    if gpu is not None:
        try:
            return _frame(*arguments, gpu=gpu)
        except RuntimeError as error:
            result = _frame(*arguments, gpu=None)
            result[1].update(fallback_reason=str(error), device_failed=isinstance(error, DeviceError))
            return result
    return _frame(*arguments, gpu=None)


def _frame(project, width, height, quality, grid, lights, background, seed, cancel, raster_mode, components,
           settings, *, gpu):
    from . import _core, optics
    from .physical_models import render_project
    from .render import spectral_weights
    stages = Stages()
    with stages('setup'):
        p, _ = render_project(project)
        if not np.isfinite(p.preview['distance']):
            raise ValueError('Forward bokeh requires a finite subject distance')
        sw, sh = p.sensor_width, p.sensor_height
        bands = len(p.wavelengths)
        band_weights = spectral_weights(p.wavelengths) / bands
        packs = [optics.packed(p, w) for w in p.wavelengths]
        centers, basis, radius_e, local, disc, back = scene_lights(p)
        selected = list(range(len(centers))) if lights is None else [int(i) for i in lights]
        first = packs[0][:1]
        aperture = float(first[0, 2])
        rotation = first[0, 13:22].reshape(3, 3)
        vertex = first[0, 22:25]
        launch_z = float(np.min(packs[0][:, 24]) - max(5., 2 * aperture))
        normal = basis[2]
        for i in selected:
            if centers[i, 2] + radius_e >= launch_z:
                raise ValueError(f'Light {i} is not ahead of the launch plane; increase the subject distance')
            if np.any(disc[i] - back < 0):
                raise ValueError('Light radiance below the background is not supported by the forward split')

    def surface(xy):
        sag = _core.surface_sags(first, xy)
        h = max(aperture * 1e-5, 1e-6)
        dx = (_core.surface_sags(first, xy + [h, 0]) - _core.surface_sags(first, xy - [h, 0])) / (2 * h)
        dy = (_core.surface_sags(first, xy + [0, h]) - _core.surface_sags(first, xy - [0, h])) / (2 * h)
        return np.c_[xy, sag] @ rotation.T + vertex, np.c_[-dx, -dy, np.ones(len(xy))] @ rotation.T

    def transport(sources, world, band_of):
        delta = world - sources
        direction = delta / np.linalg.norm(delta, axis=1)[:, None]
        origins = world + direction * ((launch_z - world[:, 2]) / direction[:, 2])[:, None]
        result = np.empty((len(world), 11))
        for band in range(bands):
            rows = np.flatnonzero(band_of == band)
            if not len(rows):
                continue
            o, d = np.ascontiguousarray(origins[rows]), np.ascontiguousarray(direction[rows])
            if gpu is not None:
                result[rows] = gpu.trace_irradiance(p, packs[band], o, d, p.image_plane(), p.wavelengths[band],
                                                    reverse=False, cancel=cancel)
            else:
                result[rows] = optics.system_trace(p, packs[band], o, d, p.image_plane(),
                                                   wavelength=p.wavelengths[band])[0]
        return result

    def rings_for(i):
        """Rings needed for emitter_px from the chief-ray sensor scale of disc i (pixels per mm)."""
        angles = np.arange(8) * np.pi / 4
        offsets = np.r_[[[0., 0.]], radius_e * np.column_stack([np.cos(angles), np.sin(angles)])]
        sources = centers[i] + np.c_[offsets, np.zeros(len(offsets))] @ basis
        world, _ = surface(np.zeros((1, 2)))
        rays = transport(sources, np.repeat(world, len(sources), 0), np.full(len(sources), bands // 2))
        valid, _, _ = strict_outcomes(rays)
        pixels = np.column_stack([rays[:, 0] / sw * width, rays[:, 1] / sh * height])
        ok = np.flatnonzero(valid)
        if len(ok) < 2:
            return int(settings['max_emitter_rings']), None
        span = np.linalg.norm(pixels[ok][:, None] - pixels[ok][None], axis=2)
        distance = np.linalg.norm(offsets[ok][:, None] - offsets[ok][None], axis=2)
        scale = float((span / np.where(distance > 0, distance, np.inf)).max())
        # Ring cells are radius/rings wide and about as long (pi/3 radius/rings).
        return int(np.ceil(scale * radius_e * 1.05 / float(settings['emitter_px']))), scale

    maps, sources, colors, cell_area, cell_index = [], [], [], [], []
    per_light = []
    unresolved_spacing = 0
    with stages('emitters'):
        for i in selected:
            need, scale = rings_for(i)
            rings = int(np.clip(need, int(settings['emitter_rings']), int(settings['max_emitter_rings'])))
            unresolved_spacing += int(need > rings)
            centroid, area, _, indicator = emitter_cells(local, radius_e, i, rings)
            per_light.append({'light': i, 'rings': rings, 'cells': int(len(area)), 'sensor_px_per_mm': scale,
                              'visible_fraction': float(area.sum() / (np.pi * radius_e ** 2)),
                              'quadrature_indicator': indicator, 'centroids': centroid, 'areas': area,
                              'first_map': len(maps)})
            for c in range(len(area)):
                source = centers[i] + np.array([centroid[c, 0], centroid[c, 1], 0.]) @ basis
                for band in range(bands):
                    maps.append((i, c, band))
                    sources.append(source)
                    colors.append((disc[i] - back) * band_weights[band])
                    cell_area.append(area[c])
                    cell_index.append(c)
    sources = np.array(sources).reshape(-1, 3)
    colors = np.array(colors).reshape(-1, 3)
    cell_area = np.array(cell_area, float)
    map_band = np.array([band for _, _, band in maps], int)
    launch_area = np.pi * aperture ** 2

    def trace(xy, pmap):
        world, _ = surface(xy)
        return transport(sources[pmap], world, map_band[pmap])

    def weight(xy, pmap):
        world, area = surface(xy)
        delta = world - sources[pmap]
        length = np.linalg.norm(delta, axis=1)
        unit = delta / length[:, None]
        geometric = np.abs(unit @ normal) * np.abs(np.einsum('ni,ni->n', unit, area))
        return launch_area * cell_area[pmap] * geometric / (length * length)

    image = np.zeros((height, width, 3))
    lights_image = np.zeros_like(image)
    integral = np.zeros(len(maps))
    from .physical_models import source_power_bound
    power_bound = source_power_bound(p, 2 * len(p.surfaces) + 4)
    lights_extra = np.zeros(3)
    report_lights = {'maps': len(maps)}
    if maps:
        mesh = BeamMesh(grid, aperture, settings.get('rim'))

        def consume(ids, frame, triangles, areas, owners, unknown):
            part, _ = _raster(frame, triangles, areas, owners, colors[ids], width, height, sw, sh, gpu, raster_mode,
                              stages, cancel)
            lights_image[...] += part
            np.add.at(integral, ids[owners], areas * frame.power[triangles].mean(1))
        summary = run_batches(maps, mesh, colors, settings, (width, height, sw, sh), trace, weight, stages, cancel,
                              seed, consume)
        unknown_area = summary.pop('unknown_area')
        summary.pop('last')
        summary['unresolved']['emitter_spacing'] = unresolved_spacing
        # A map with unknown launch measure may carry at most L A_cell times the projected
        # solid angle of the front surface seen from its source, which is below the solid
        # angle of a ball enclosing it, times the passive transport bound.
        touched = unknown_area > 0
        if touched.any():
            bounded, centre, ball, _, _ = surface_ball(first)
            omega = ball_solid_angle(np.linalg.norm(sources[touched] - centre, axis=1), ball) if bounded \
                else np.full(int(touched.sum()), 2 * np.pi)
            lights_extra += (colors[touched] * (power_bound * cell_area[touched] * omega)[:, None]).sum(0)
        report_lights.update(summary, unknown_launch_fraction=float(unknown_area.sum() / len(maps)),
                             uncovered_launch_fraction=mesh.uncovered_fraction)
        image += lights_image
    for row in per_light:
        _emitter_indicator(row, integral, bands, radius_e)
    report_lights['per_light'] = per_light
    background_image = np.zeros_like(image)
    report_background = None
    if background:
        with stages('background'):
            background_image, report_background = _background(p, packs, band_weights, back, width, height, settings,
                                                              seed, gpu, cancel, stages, power_bound)
        image += background_image
    pixel = sw * sh / (width * height)
    unresolved = dict(report_lights.get('unresolved', {}))
    if report_background:
        for key, value in report_background['unresolved'].items():
            unresolved['background_' + key] = value
    unknown = report_lights.get('unknown_launch_fraction', 0.) + (report_background or {}).get(
        'unknown_launch_fraction', 0.)
    lower = image.sum((0, 1)) * pixel
    extra = lights_extra + np.asarray((report_background or {}).get('energy_upper_extra', np.zeros(3)), float)
    report = {
        'estimator': 'bokeh_area_beam', 'experimental': True, 'estimate': True, 'quality': quality,
        'settings': settings, 'grid': grid, 'lights': selected, 'pixel_response': 'box (pixel-area average)',
        'decomposition': 'background radiance wherever the plane is reached plus (disc - background) over the part '
                         'of each disc no later disc covers (native last-match rule)',
        'backend': 'cuda' if gpu is not None else 'cpu', 'fallback_reason': None, 'device_failed': False,
        'energy': (image.sum((0, 1)) * pixel).tolist(), 'lights_energy': (lights_image.sum((0, 1)) * pixel).tolist(),
        'energy_interval': {'lower': lower.tolist(), 'upper': (lower + extra).tolist(), 'closed': unknown == 0,
                            'upper_basis': 'unknown launch measure x source radiance x passive transport bound '
                                           f'({power_bound:.9g}) x proven geometric weight bounds'},
        'background_energy': (background_image.sum((0, 1)) * pixel).tolist(), 'background_radiance': back.tolist(),
        'lights_detail': report_lights, 'background_detail': report_background, 'unresolved': unresolved,
        'negative_pixels': int(np.count_nonzero(image < 0)),
        'qualified': False, 'sampling_qualified': None, 'physical_validation': 'unverified',
        'numerical_qualified': unknown == 0 and not any(unresolved.values()),
        'limits': 'Emitter cells integrate the visible disc area exactly and the transport at cell centroids '
                  '(exact for transport linear over a cell); the background field is an adaptive quadtree '
                  'interpolant with a local error indicator. Both are numerical approximations with stated '
                  'settings; forward transport assumes reciprocity of the enabled models.',
        'intensity_units': 'relative_irradiance', 'stages': stages.report(),
    }
    if components:
        return image, report, {'lights': lights_image, 'background': background_image}
    return image, report


def _emitter_indicator(row, integral, bands, radius):
    """The weighted RMS departure of a light's cell transport densities from their
    best linear fit over the disc (the centroid rule is exact for linear
    transport), and that departure divided by rings^2 as an error indicator."""
    area, centroid = row.pop('areas'), row.pop('centroids')
    first = row.pop('first_map')
    if not len(area):
        row.update(nonlinearity=0., error_indicator=0.)
        return
    density = integral[first:first + len(area) * bands].reshape(len(area), bands).sum(1) / area
    design = np.column_stack([np.ones(len(area)), centroid / radius])
    root = np.sqrt(area)
    coefficients = np.linalg.lstsq(design * root[:, None], density * root, rcond=None)[0]
    residual = density - design @ coefficients
    mean = np.sum(area * density) / area.sum()
    nonlinearity = float(np.sqrt(np.sum(area * residual ** 2) / area.sum()) / max(abs(mean), 1e-300))
    row.update(nonlinearity=nonlinearity, error_indicator=nonlinearity / row['rings'] ** 2)


def _box_cells(cells, values, width, height):
    """Exact pixel-box integrals of biquadratic cells.

    cells: (n, 4) x0, x1, y0, y1 in pixels; values: (n, 3, 3, c) at the cell's
    nodes [row j: y0, middle, y1][column i: x0, middle, x1]."""
    x0, x1, y0, y1 = cells.T
    i0, i1 = np.floor(x0).astype(np.int64), np.ceil(x1).astype(np.int64)
    j0, j1 = np.floor(y0).astype(np.int64), np.ceil(y1).astype(np.int64)
    nx, ny = i1 - i0, j1 - j0
    count = nx * ny
    leaf = np.repeat(np.arange(len(cells)), count)
    local = np.arange(count.sum()) - np.repeat(np.cumsum(count) - count, count)
    px, py = i0[leaf] + local % nx[leaf], j0[leaf] + local // nx[leaf]

    def moments(lo, hi, origin, size):
        # Integrals over [a, b] of the quadratic Lagrange basis on nodes 0, 1/2, 1.
        a = (np.maximum(origin, lo) - origin) / size
        b = np.maximum(a, (np.minimum(origin + size, hi) - origin) / size)

        def basis(t):
            t2, t3 = t * t, t * t * t
            return np.stack([2 * t3 / 3 - 1.5 * t2 + t, -4 * t3 / 3 + 2 * t2, 2 * t3 / 3 - .5 * t2], 1)
        return size[:, None] * (basis(b) - basis(a))
    mx = moments(px, px + 1., x0[leaf], (x1 - x0)[leaf])
    my = moments(py, py + 1., y0[leaf], (y1 - y0)[leaf])
    value = np.einsum('nj,ni,njic->nc', my, mx, values[leaf])
    image = np.zeros((height * width, values.shape[-1]))
    np.add.at(image, py * width + px, value)
    return image.reshape(height, width, -1)


def refine_field(evaluate, width, height, step, levels, tolerance, floor, cancel=None, measure=None):
    """Adaptive quadtree of a sensor field evaluate(points_px) -> (n, c).

    Each cell is evaluated at its corners, edge midpoints and centre. It is
    split while any edge midpoint departs from its edge's linear interpolant, or
    the centre from the bilinear interpolant, by more than tolerance times the
    local value (floored at floor times the peak), the departure weighted by
    the cell side in pixels below one pixel. Leaves are integrated as
    biquadratic interpolants of their nine nodes. Returns the pixel-box image,
    the leaves, the evaluated node count and the number of cells that still
    failed the criterion at the level limit."""
    unit = 1 << (levels + 1)  # node keys: midpoints of the finest cells are integers times 2^-(levels+1)
    columns = np.unique(np.r_[np.arange(0, width, step), width])
    rows = np.unique(np.r_[np.arange(0, height, step), height])
    gx0, gy0 = np.meshgrid(columns[:-1], rows[:-1])
    gx1, gy1 = np.meshgrid(columns[1:], rows[1:])
    pending = np.column_stack([gx0.ravel(), gx1.ravel(), gy0.ravel(), gy1.ravel()]).astype(float)
    level = np.zeros(len(pending), int)
    store = {'keys': np.empty(0, np.int64), 'values': None}
    leaves, leaf_values = [], []
    unresolved = 0

    def lookup(points):
        k = np.round(points[:, 0] * unit).astype(np.int64) * (1 << 32) + np.round(points[:, 1] * unit).astype(np.int64)
        keys = store['keys']
        unique = np.unique(k)
        known = np.zeros(len(unique), bool)
        if len(keys):
            where = np.minimum(np.searchsorted(keys, unique), len(keys) - 1)
            known = keys[where] == unique
        missing = unique[~known]
        if len(missing):
            fresh = np.asarray(evaluate(np.column_stack([(missing >> 32) / unit, (missing & ((1 << 32) - 1)) / unit])),
                               float)
            values = fresh if store['values'] is None else np.concatenate([store['values'], fresh])
            keys = np.concatenate([keys, missing])
            order = np.argsort(keys)
            store['keys'], store['values'] = keys[order], values[order]
        return store['values'][np.searchsorted(store['keys'], k)]

    while len(pending):
        _check(cancel)
        x0, x1, y0, y1 = pending.T
        xs = np.stack([x0, (x0 + x1) / 2, x1], 1)
        ys = np.stack([y0, (y0 + y1) / 2, y1], 1)
        points = np.stack(np.broadcast_arrays(xs[:, None, :], ys[:, :, None]), -1)  # (n, j, i, 2)
        full = lookup(points.reshape(-1, 2)).reshape(len(pending), 3, 3, -1)
        v = full[..., :measure]  # the refinement criterion uses the measured channels only
        peak = float(np.abs(store['values'][:, :measure]).max())
        checks = np.stack([v[:, 1, 1] - (v[:, 0, 0] + v[:, 0, 2] + v[:, 2, 0] + v[:, 2, 2]) / 4,
                           v[:, 0, 1] - (v[:, 0, 0] + v[:, 0, 2]) / 2, v[:, 2, 1] - (v[:, 2, 0] + v[:, 2, 2]) / 2,
                           v[:, 1, 0] - (v[:, 0, 0] + v[:, 2, 0]) / 2, v[:, 1, 2] - (v[:, 0, 2] + v[:, 2, 2]) / 2], 1)
        deviation = np.abs(checks).max((1, 2))
        local = np.abs(v[:, [1, 0, 2, 1, 1], [1, 1, 1, 0, 2]]).max((1, 2))
        side = np.maximum(x1 - x0, y1 - y0)
        split = deviation * np.minimum(1., side) > tolerance * np.maximum(local, floor * peak)
        cap = level >= levels
        unresolved += int(np.count_nonzero(split & cap))
        done = ~split | cap
        leaves.append(pending[done])
        leaf_values.append(full[done])
        grow = split & ~cap
        px0, px1, py0, py1 = pending[grow].T
        mx, my = (px0 + px1) / 2, (py0 + py1) / 2
        pending = np.concatenate([np.column_stack([px0, mx, py0, my]), np.column_stack([mx, px1, py0, my]),
                                  np.column_stack([px0, mx, my, py1]), np.column_stack([mx, px1, my, py1])])
        level = np.tile(level[grow] + 1, 4)
    cells = np.concatenate(leaves)
    image = _box_cells(cells, np.concatenate(leaf_values), width, height)
    return image, cells, int(len(store['keys'])), unresolved


def surface_ball(row):
    """(bounded, centre, radius, bottom, top) enclosing the clear aperture of the
    surface in row (one packed row), from outward-rounded native sag bounds and the
    surface pose; bounded is False when the aperture or sag interval is unbounded."""
    from . import _core
    lo, hi = _core.sag_bounds(row)
    aperture = float(row[0, 2])
    rotation = row[0, 13:22].reshape(3, 3)
    vertex = row[0, 22:25]
    if not (np.isfinite(lo) and np.isfinite(hi) and np.isfinite(aperture)):
        return False, None, np.inf, -np.inf, np.inf
    # World point = local @ rotation.T + vertex, local = (x, y, sag), x^2 + y^2 <= aperture^2.
    lateral = aperture * np.hypot(rotation[2, 0], rotation[2, 1])
    heights = (rotation[2, 2] * lo, rotation[2, 2] * hi)
    pad = 1e-9 * (abs(vertex[2]) + aperture + abs(lo) + abs(hi))
    centre = vertex + rotation[:, 2] * (lo + hi) / 2
    radius = float(np.hypot(aperture, (hi - lo) / 2) * np.linalg.norm(rotation, 2) * (1 + 1e-9) + pad)
    return True, centre, radius, float(vertex[2] - lateral + min(heights) - pad), \
        float(vertex[2] + lateral + max(heights) + pad)


def ball_solid_angle(distance, radius):
    """Solid angle of a ball seen from a point at that distance from its centre (2 pi inside)."""
    distance = np.asarray(distance, float)
    ratio = np.clip(radius / np.maximum(distance, 1e-300), 0., 1.)
    return np.where(distance > radius, 2 * np.pi * (1 - np.sqrt(1 - ratio * ratio)), 2 * np.pi)


class _RearDomain:
    """Direction domains of the background integral at sensor nodes.

    The rear surface's points lie, by outward-rounded interval bounds (native
    sag_bounds over its clear aperture, then its pose), within world heights
    [bottom, top] and a ball (centre, radius). For a node strictly above top
    (sensor side), every ray that reaches the surface crosses the horizontal
    plane z = top first, exactly once, inside the disk enclosing the ball's
    projections from the node at every height in [bottom, top]. That disk is
    integrated in area form (d omega = |d_z| dA / r^2); rays inside it that miss
    the aperture are ordinary resolved losses of the trace. A node at or below
    top, or an unbounded surface, uses the whole sensor-side hemisphere instead
    (uniform solid angle), which is complete because the sensor cosine
    vanishes beyond it. Tilted and decentred surfaces, either side of their own
    plane, are covered by the same bounds."""

    def __init__(self, row):
        self.bounded, self.centre, self.radius, self.bottom, self.top = surface_ball(row)

    def disks(self, nodes):
        """Per node: whether the plane construction applies, and its disk on z = top."""
        count = len(nodes)
        planar = np.zeros(count, bool)
        centre = np.zeros((count, 2))
        radius = np.zeros(count)
        if not self.bounded:
            return planar, centre, radius
        height = nodes[:, 2] - self.top
        planar = height > 1e-9 * (abs(self.top) + 1)
        shrink = np.where(planar, height / np.maximum(nodes[:, 2] - self.bottom, 1e-300), 1.)
        middle = (1 + shrink) / 2
        offset = self.centre[:2] - nodes[:, :2]
        centre = nodes[:, :2] + offset * middle[:, None]
        radius = (np.hypot(*offset.T) * (1 - shrink) / 2 + self.radius) * 1.002
        return planar, centre, radius

    def directions(self, nodes, planar, centre, radius, xy, node):
        """Unit directions and solid-angle weights (times the sensor cosine) for unit-disk points."""
        result = np.empty((len(xy), 3))
        weight = np.empty(len(xy))
        flat = planar[node]
        if flat.any():
            n = node[flat]
            target = np.column_stack([centre[n] + radius[n, None] * xy[flat], np.full(len(n), self.top)])
            delta = target - nodes[n]
            length = np.linalg.norm(delta, axis=1)
            d = delta / length[:, None]
            result[flat] = d
            weight[flat] = np.maximum(0., -d[:, 2]) * np.abs(d[:, 2]) * np.pi * radius[n] ** 2 / (length * length)
        dome = ~flat
        if dome.any():
            u = np.minimum(np.einsum('ni,ni->n', xy[dome], xy[dome]), 1.)
            cosine = 1 - u
            sine = np.sqrt(np.maximum(0., 1 - cosine * cosine))
            angle = np.arctan2(xy[dome, 1], xy[dome, 0])
            d = np.column_stack([sine * np.cos(angle), sine * np.sin(angle), -cosine])
            result[dome] = d
            weight[dome] = cosine * 2 * np.pi
        return result, weight


def _background(p, packs, weights, radiance, width, height, settings, seed, gpu, cancel, stages, power_bound=1.):
    """Background irradiance on an adaptive sensor quadtree of rear-plane direction integrals."""
    from . import _core, optics
    from .bokeh import packed_grid
    bands = len(p.wavelengths)
    grid = packed_grid(p).copy()
    grid[12] = 0.  # zero disc radius: the native lookup returns the background wherever the plane is reached
    ratio = np.array([(s[-1, 11] / s[0, 10]) ** 2 for s in packs])
    scale = 1 / float(settings['background_boundary'])
    beam_settings = {**settings, 'boundary_px': 1., 'crossing_px': .1, 'position_px': np.inf,
                     'witnesses': int(settings['background_witnesses']),
                     'witness_passes': min(1, int(settings['witness_passes']))}
    mesh = BeamMesh(int(settings['background_mesh']), 1., 128)
    totals = {'unresolved': {}, 'integration': {}, 'traced_rays': 0, 'ephemeral_rays': 0, 'peak_points': 0,
              'statuses': np.zeros(13, np.int64), 'unknown_area': 0., 'maps': 0, 'batches': 0,
              'rear_plane_nodes': 0, 'hemisphere_nodes': 0}
    domain = _RearDomain(packs[0][-1:])

    def evaluate(px):
        nodes = np.column_stack([(.5 - px[:, 0] / width) * p.sensor_width, (px[:, 1] / height - .5) * p.sensor_height,
                                 np.full(len(px), p.image_plane())])
        count = len(nodes)
        planar, centre, radius = domain.disks(nodes)
        totals['rear_plane_nodes'] += int(planar.sum())
        totals['hemisphere_nodes'] += int((~planar).sum())

        def directions(xy, pmap):
            node = pmap % count
            d, w = domain.directions(nodes, planar, centre, radius, xy, node)
            return d, w, node

        def trace(xy, pmap):
            band = pmap // count
            d, _, node = directions(xy, pmap)
            result = np.empty((len(xy), 11))
            for b in range(bands):
                rows_b = np.flatnonzero(band == b)
                if not len(rows_b):
                    continue
                o = np.ascontiguousarray(nodes[node[rows_b]])
                dd = np.ascontiguousarray(d[rows_b])
                if gpu is not None:
                    result[rows_b] = gpu.trace_irradiance(p, packs[b], o, dd, float('nan'), p.wavelengths[b],
                                                          reverse=True, endpoint=True, cancel=cancel)
                else:
                    result[rows_b] = optics.system_trace(p, packs[b], o, dd, float('nan'), reverse=True, endpoint=True,
                                                         wavelength=p.wavelengths[b])[0]
            valid, _, _ = strict_outcomes(result)
            lookup = np.ascontiguousarray(result[:, :9]).copy()
            lookup[:, 8] = valid
            hit = _core.bokeh_colors(lookup, grid).any(1)
            miss = valid & ~hit
            result[miss, 8] = 0.
            result[miss, 9] = 2.  # transmitted but never reaches the plane: a resolved zero
            # Integration-only map: positions are the launch coordinates, scaled so one
            # unit is the boundary tolerance (no image is formed from them).
            result[:, :2] = xy * scale
            return result

        def weight(xy, pmap):
            _, w, _ = directions(xy, pmap)
            return w * ratio[pmap // count]

        maps = [(b, n) for b in range(bands) for n in range(count)]
        integral = np.zeros(len(maps))
        unknown_map = np.zeros(len(maps))

        def consume(ids, frame, triangles, areas, owners, unknown):
            np.add.at(integral, ids[owners], areas * frame.power[triangles].mean(1))
            unknown_map[ids] = unknown
        with stages('background_nodes', count):
            summary = run_batches(maps, mesh, np.ones((len(maps), 3)), beam_settings, (1, 1, 1., 1.), trace, weight,
                                  stages, cancel, seed, consume, namespace=('beam_witness', 1 << 20))
        merge_counts(totals['unresolved'], summary['unresolved'])
        merge_counts(totals['integration'], summary['integration'])
        for key in ('traced_rays', 'ephemeral_rays', 'batches'):
            totals[key] += summary[key]
        totals['peak_points'] = max(totals['peak_points'], summary['peak_points'])
        totals['statuses'] += np.asarray(summary['statuses'])
        totals['unknown_area'] += float(summary['unknown_area'].sum())
        totals['maps'] += len(maps)
        colour = weights[:, None, :] * radiance[None, None, :]
        value = (integral.reshape(bands, count)[:, :, None] * colour).sum(0)
        # Pointwise weight bounds: pi rho^2 / h^2 on the plane disk (r >= h), 2 pi on the hemisphere.
        rise = np.maximum(nodes[:, 2] - domain.top, 1e-300) if domain.bounded else np.ones(count)
        largest = np.where(planar, np.pi * radius ** 2 / rise ** 2, 2 * np.pi)
        bound = unknown_map.reshape(bands, count) * largest[None] * ratio[:, None] * power_bound
        return np.concatenate([value, (bound[:, :, None] * colour).sum(0)], 1)

    step = settings['background_grid']
    step = int(step) if step else max(1, int(np.ceil(max(width, height) / float(settings['background_cells']))))
    levels = settings['background_levels']
    levels = int(levels) if levels is not None else max(0, int(np.ceil(np.log2(step / float(
        settings['background_min_cell_px'])))))
    tolerance, floor = float(settings['background_tolerance']), float(settings['background_floor'])
    field, cells, nodes, unresolved_level = refine_field(evaluate, width, height, step, levels, tolerance, floor,
                                                         cancel, measure=3)
    image = field[..., :3]
    # Whole-cell biquadratic weights are positive, so the bound field's energy is an upper addition.
    extra = field[..., 3:].sum((0, 1)) * p.sensor_width * p.sensor_height / (width * height)
    sizes = np.maximum(cells[:, 1] - cells[:, 0], cells[:, 3] - cells[:, 2])
    unresolved = dict(totals['unresolved'])
    unresolved['level'] = unresolved_level
    return image, {
        'method': 'area-beam direction integrals on an adaptive sensor quadtree; exact box integration of '
                  'biquadratic cells',
        'nodes': nodes, 'leaves': int(len(cells)), 'smallest_cell_px': float(sizes.min()),
        'node_spacing_px': step, 'levels': levels, 'tolerance': tolerance, 'floor': floor,
        'boundary': float(settings['background_boundary']), 'traced_rays': int(totals['traced_rays']),
        'ephemeral_rays': int(totals['ephemeral_rays']), 'peak_points': int(totals['peak_points']),
        'batches': int(totals['batches']), 'unresolved': unresolved, 'integration': totals['integration'],
        'unknown_launch_fraction': totals['unknown_area'] / max(1, totals['maps']),
        'uncovered_launch_fraction': mesh.uncovered_fraction, 'statuses': totals['statuses'].tolist(),
        'direction_domains': {'rear_plane': totals['rear_plane_nodes'], 'hemisphere': totals['hemisphere_nodes']},
        'energy_upper_extra': extra.tolist()}
