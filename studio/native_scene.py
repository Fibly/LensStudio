"""Complete Focus chart, Depth study and Bokeh scenes on the native area-map engine.

Every route measures the pixel-box average of sensor irradiance (relative units). The
scene radiance is split into nonnegative parts that the engine integrates over each
pixel's launch preimage; no part is a signed correction.

Focus chart. The chart plane z = -distance carries the bilinear chart inside its
rectangle and the constant surround (studio.chart.sample_chart) outside it, so the common
base is zero. A disc on that plane covering the visible field is rendered forward as
object-role maps: the disc to each target cell of a common aperture disk in front of the
first surface. Each pixel receives the exact integral, over its launch preimage, of the
bilinear chart radiance L(UV) times the linear transport, with the rectangle complement
as four constant strips (native/footprint.h, triangle_box_launch_texture). The plane
outside the disc is evaluated with native camera nodes (surround radiance where a ray
reaches the plane outside the disc). The disc grows until no node sees that region; if
it never clears, the remainder is still added and reported unresolved (its image edge
crosses the sensor and the node field interpolates a step).

Depth study. The background radiance wherever a ray reaches the background plane
(camera nodes, plane-reach mask) plus, for each card, its excess over the background on
the part no nearer card hides: forward textured object-role maps whose object-space
segments are blocked by every nearer card (opaque occluder rectangles). Each pixel sees
the nearest card.

Aperture quadrature. Each map is evaluated at a target cell's centroid with its exact
area. Cells are spaced so the image moves at most target_shift_px pixels across one cell,
and never coarser than min_target_rings: a pixel's value as a function of the target is
piecewise linear with kinks where an image edge crosses a pixel edge, and the centroid
rule underestimates each convex kink by O((h / a)^2) even when the image barely moves
(measured on the black chart at a pinhole: worst border pixel -4.4e-3 at 8 rings, -6.1e-4
at 24, -1.5e-4 at 48). Cells where any probe point on the object sees the aperture edge
are subdivided. No cell is dropped: a blocked map only costs its base mesh.

Bokeh lights: studio.native_bokeh.

No CPU route evaluates the chart or Depth study with this measurement. Without the CUDA
engine, or after a device failure, they are refused with the reason (SceneRefused); the
point-centre preview renderer is never substituted.
"""
import time
from contextlib import nullcontext

import numpy as np

SURROUND = .025  # studio.chart.sample_chart outside the chart rectangle
DEPTH_BACKGROUND = np.array([.02, .03, .05])  # studio.render.scene_radiance, Depth study
DEPTH_CARDS = 5
DEPTH_HALF = (22., 100.)

SCENE_PRESETS = {
    'fast': {'target_shift_px': .5, 'min_target_rings': 24, 'max_target_rings': 64, 'target_depth': 4,
             'coverage_attempts': 3},
    'regular': {'target_shift_px': .25, 'min_target_rings': 48, 'max_target_rings': 96, 'target_depth': 6,
                'coverage_attempts': 3},
}


class SceneRefused(RuntimeError):
    """The scene cannot be measured with the agreed estimator on the available backend."""


def settings_for(quality, **overrides):
    from . import native_bokeh
    if quality not in SCENE_PRESETS:
        raise ValueError('Quality must be fast or regular')
    base = {k: v for k, v in native_bokeh.settings_for(quality).items()
            if k not in ('role', 'target_rings', 'target_depth', 'emitter_rings', 'emitter_px', 'psf_cells',
                         'max_emitter_rings')}
    settings = {**base, **SCENE_PRESETS[quality]}
    unknown = set(overrides) - set(settings)
    if unknown:
        raise ValueError('Unknown native scene setting: ' + ', '.join(sorted(unknown)))
    return {**settings, **overrides}


def available(gpu):
    from . import native_camera
    return (gpu is not None and getattr(gpu, 'area_maps_textured', False) and native_camera.available(gpu, 3))


def native_scene(project, width, height, *, quality='fast', gpu=None, cancel=None, **overrides):
    """(image, report) of a complete Focus chart, Depth study or Bokeh lights frame."""
    from .render import DeviceError
    scene = project.preview.get('scene')
    if scene == 'Bokeh lights':
        from .native_bokeh import native_bokeh
        return native_bokeh(project, width, height, quality=quality, gpu=gpu, cancel=cancel)
    if scene not in ('Focus chart', 'Depth study'):
        raise ValueError(f'native_scene does not serve {scene!r}')
    settings = settings_for(quality, **overrides)
    if not available(gpu):
        raise SceneRefused(f'{scene} needs the CUDA area-map engine with scene descriptor version 2 '
                           f'({"no CUDA device" if gpu is None else "the CUDA library is older"}); no CPU route '
                           'computes the same pixel-box measurement')
    try:
        with getattr(gpu, 'lock', nullcontext()):
            return _render(project, width, height, quality, settings, gpu, cancel, scene)
    except (DeviceError, MemoryError) as error:
        raise SceneRefused(f'{scene}: the CUDA device failed ({error}); no CPU route computes the same '
                           'pixel-box measurement') from error


def _refuse_object_absorption(p):
    if not p.physics.get('absorption'):
        return
    from .physical_models import absorption, media
    medium = media(p)[0][0]
    for wavelength in p.wavelengths:
        if absorption(p.materials[medium], wavelength) > 0:
            raise ValueError(f'Absorption in the object-space medium ({medium}) is not supported by native scenes')


def _render(project, width, height, quality, settings, gpu, cancel, scene):
    from . import native_camera, optics
    from .flare_preview import launch_mesh
    from .native_bokeh import _background_settings, front_domain
    from .physical_models import render_project, source_power_bound
    from .pushforward import Stages
    from .render import render_dimensions, spectral_weights
    from scipy.stats import qmc
    start = time.perf_counter()
    render_dimensions(width, height)
    p, warnings = render_project(project)
    distance = float(p.preview['distance'])
    if not np.isfinite(distance) or distance <= 0:
        raise ValueError(f'{scene} requires a finite subject distance')
    _refuse_object_absorption(p)
    bands = len(p.wavelengths)
    band_weights = spectral_weights(p.wavelengths) / bands
    packs = [optics.packed(p, w) for w in p.wavelengths]
    plane, ball_centre, ball_radius, _, top = front_domain(packs[0][:1])
    power_bound = source_power_bound(p, 2 * len(p.surfaces) + 4)
    grid = int(settings['grid'])
    rim = max(256, grid * 8)
    origins, triangles, areas = launch_mesh(grid, 1., 0., rim=rim)
    count = int(settings['witnesses'])
    uv = qmc.Sobol(2, scramble=True, seed=7919).random_base2(int(np.ceil(np.log2(max(1, count)))))[:count]
    origins = np.concatenate([origins, np.column_stack([np.sqrt(uv[:, 0]) * np.cos(2 * np.pi * uv[:, 1]),
                                                        np.sqrt(uv[:, 0]) * np.sin(2 * np.pi * uv[:, 1]),
                                                        np.zeros(count)])])
    native = np.array([3., settings['position_px'], settings['power'], settings['area_px2'], settings['boundary_px'],
                       settings['crossing_fraction'], np.pi, rim, 1., count, settings['sagitta_ratio'],
                       settings['boundary_position_px']])
    background_settings = _background_settings(quality)
    stages = Stages()
    phase_reader = getattr(gpu, 'phase_times', None)
    if phase_reader:
        phase_reader(reset=True)
    timings = {}
    unresolved = {}
    camera_reports = {}
    camera_image = np.zeros((height, width, 3))
    camera_extra = np.zeros(3)
    camera_unknown = 0.
    tick = time.perf_counter()
    if scene == 'Focus chart':
        objects, coverage = _chart_objects(p, packs, distance, width, height, settings, gpu, cancel, stages,
                                           band_weights, background_settings, power_bound)
        camera_image, report = coverage['image'], coverage['report']
        camera_reports['outside_disc'] = report
        camera_extra += report['energy_upper_extra']
        camera_unknown += report['unknown_launch_fraction']
        unresolved['chart_coverage'] = int(coverage['remainder'] > 0)
        timings['coverage_s'] = time.perf_counter() - tick
    else:
        objects = _depth_objects(distance)
        mask = {'kind': 3, 'point': np.array([0., 0., -distance]), 'normal': np.array([0., 0., 1.]),
                'b0': np.array([1., 0., 0.]), 'b1': np.array([0., 1., 0.]), 'a': 0., 'b': 0.}
        camera_image, report = native_camera.camera_field(p, packs, band_weights, DEPTH_BACKGROUND, width, height,
                                                          background_settings, gpu, cancel, stages, mask,
                                                          power_bound)
        camera_reports['background'] = report
        camera_extra += np.asarray(report['energy_upper_extra'], float)
        camera_unknown += report['unknown_launch_fraction']
        timings['background_s'] = time.perf_counter() - tick
    for name, report in camera_reports.items():
        for key, value in report['unresolved'].items():
            unresolved[f'{name}_{key}'] = int(value)
    tick = time.perf_counter()
    per_object, rows_all = [], []
    extra = np.zeros(3)
    calls = retries = 0
    first_call = True
    prepare = 0.
    for item in objects:
        lap = time.perf_counter()
        maps, density, row = _object_maps(p, packs, item, plane, ball_centre, ball_radius, top, width, height,
                                          settings)
        prepare += time.perf_counter() - lap
        per_object.append(row)
        unresolved['target_spacing'] = unresolved.get('target_spacing', 0) + int(row['target_spacing_unresolved'])
        object_rows = np.zeros((len(maps), bands, 40))
        for band, wavelength in enumerate(p.wavelengths):
            color = np.ascontiguousarray(band_weights[band], float)
            queue = [(b, min(len(maps), b + int(settings['map_batch'])))
                     for b in range(0, len(maps), int(settings['map_batch']))]
            while queue:
                if cancel is not None and cancel.is_set():
                    raise InterruptedError('Scene cancelled')
                b, e = queue.pop(0)
                out = gpu.area_map_batch(p, origins, triangles, areas, [()] * (e - b), maps[b:e], wavelength, width,
                                         height, color, int(settings['levels']), native, first_call, cancel,
                                         texture=(item['texture'], item['affine']))
                calls += 1
                if out is None:
                    if e - b == 1:
                        raise MemoryError('A single object map exceeds the native workspace')
                    retries += 1
                    queue[:0] = [(b, (b + e) // 2), ((b + e) // 2, e)]
                    continue
                object_rows[b:e, band] = out
                first_call = False
        # Unknown launch measure carries at most the Lambertian density bound times the
        # largest radiance of the object (texels and surround) and the passive bound.
        unknown = object_rows[:, :, 29]
        extra += power_bound * item['radiance_max'] * ((unknown * density[:, None])[:, :, None] *
                                                       band_weights[None]).sum((0, 1))
        rows_all.append(object_rows.reshape(-1, 40))
    forward = np.asarray(gpu.frame_read(width, height), float) if not first_call else np.zeros((height, width, 3))
    timings['objects_s'] = time.perf_counter() - tick
    timings['object_maps_prepare_s'] = prepare
    rows = np.concatenate(rows_all) if rows_all else np.zeros((0, 40))
    image = forward + camera_image
    unresolved.update({'unknown_triangles': int(np.count_nonzero(rows[:, 29])),
                       'refinement_limit': int(rows[:, 32].sum()), 'witness': int(rows[:, 33].sum()),
                       'outside_mesh_witnesses': int(rows[:, 34].sum())})
    pixel = p.sensor_width * p.sensor_height / (width * height)
    lower = image.sum((0, 1)) * pixel
    unknown_total = float(rows[:, 29].mean() if len(rows) else 0.) + camera_unknown
    upper_extra = extra + camera_extra
    camera_traced = sum(r['traced_rays'] for r in camera_reports.values())
    camera_bisection = sum(r['bisection_rays'] for r in camera_reports.values())
    for row in per_object:
        row.pop('texture', None)
    report = {
        'estimator': 'native_scene_area_maps', 'scene': scene, 'quality': quality, 'settings': settings,
        'backend': 'cuda', 'fallback_reason': None, 'device_failed': False,
        'pixel_response': 'box (pixel-area average)',
        'decomposition': ('chart and surround on a field-covering disc (forward, exact texture integrand) plus '
                          'the surround outside the disc (camera nodes)' if scene == 'Focus chart' else
                          'background wherever the background plane is reached (camera nodes) plus each card\'s '
                          'excess where no nearer card hides it (forward, occluder rectangles)'),
        'accumulation': 'FP64 footprints and resident frame; FP32 final readback',
        # Native traced counts include the boundary bisections; the two fields are disjoint.
        'traced_rays': int(rows[:, 26].sum() - rows[:, 31].sum()) + int(camera_traced - camera_bisection),
        'ephemeral_rays': int(rows[:, 31].sum()) + int(camera_bisection),
        'energy': lower.tolist(), 'forward_energy': (forward.sum((0, 1)) * pixel).tolist(),
        'camera_energy': (camera_image.sum((0, 1)) * pixel).tolist(),
        'energy_interval': {'lower': lower.tolist(), 'upper': (lower + upper_extra).tolist(),
                            'closed': unknown_total == 0,
                            'upper_basis': 'unknown launch measure x largest radiance x passive transport bound '
                                           f'({power_bound:.9g}) x proven geometric density bounds'},
        'objects': per_object, 'maps': int(len(rows)), 'device_calls': calls, 'batch_retries': retries,
        'camera': camera_reports, 'unresolved': unresolved,
        'negative_pixels': int(np.count_nonzero(image < 0)), 'model_warnings': warnings,
        'numerical_qualified': unknown_total == 0 and not any(unresolved.values()),
        'qualified': False, 'physical_validation': 'unverified', 'timings': timings,
        'native_phases': phase_reader() if phase_reader else None,
        'limits': 'Aperture targets are cell centroids spaced by the image-shift rule and subdivided where a '
                  'probe point sees the aperture edge; boundary roots, sagitta and witnesses are the flare '
                  'engine\'s finite estimates; camera-node fields are adaptive quadtree interpolants.',
        'intensity_units': 'relative_irradiance', 'elapsed_ms': (time.perf_counter() - start) * 1e3,
    }
    return image, report


def _chart_objects(p, packs, distance, width, height, settings, gpu, cancel, stages, band_weights,
                   background_settings, power_bound):
    """The chart disc (texture, affine) and the camera-node field of the plane outside it."""
    from . import chart, native_camera
    texture = np.ascontiguousarray(chart.pixels(), float)
    ch, cw = texture.shape[:2]
    chart_w = chart.width_mm(p)
    chart_h = chart_w * ch / cw
    field = _visible_radius(p, packs, -distance)
    radius = max(1.1 * field, 1.0001 * np.hypot(chart_w, chart_h) / 2)
    pilot = {'pilot_field_radius_mm': field}
    attempts = int(settings['coverage_attempts'])
    for attempt in range(attempts):
        mask = {'kind': 1, 'point': np.array([0., 0., -distance]), 'normal': np.array([0., 0., 1.]),
                'b0': np.array([1., 0., 0.]), 'b1': np.array([0., 1., 0.]), 'a': 1e12 * radius, 'b': radius}
        image, report = native_camera.camera_field(p, packs, band_weights, np.full(3, SURROUND), width, height,
                                                   background_settings, gpu, cancel, stages, mask, power_bound)
        remainder = float(image.max())
        if remainder == 0 or attempt == attempts - 1:
            break
        radius *= 2
    report.update(pilot)
    report['disc_radius_mm'] = radius
    report['coverage_attempts'] = attempt + 1
    # texel = A launch + b: launch (lx, ly) is the chart point (radius lx, radius ly).
    affine = np.array([radius * (cw - 1) / chart_w, 0., 0., -radius * (ch - 1) / chart_h,
                       .5 * (cw - 1), .5 * (ch - 1), SURROUND, SURROUND, SURROUND])
    item = {'name': 'chart', 'centre': np.array([0., 0., -distance]), 'radius': radius, 'texture': texture,
            'affine': affine, 'occluders': [], 'radiance_max': np.maximum(texture.max((0, 1)), SURROUND)}
    return [item], {'image': image, 'report': report, 'remainder': remainder}


def _depth_objects(distance):
    hx, hy = DEPTH_HALF
    radius = 1.0001 * np.hypot(hx, hy)
    cards = [(-distance * (.55 + .25 * j), (j - 2) * 65.) for j in range(DEPTH_CARDS)]
    objects = []
    for j, (z, x) in enumerate(cards):
        excess = np.array([.2 + .15 * j, .7 - .09 * j, .5]) - DEPTH_BACKGROUND
        if np.any(excess < 0):
            raise ValueError('A Depth study card below the background is not supported by the forward split')
        # Nearer cards (larger z, closer to the lens) hide this card.
        occluders = [(zi, xi - hx, xi + hx, -hy, hy) for zi, xi in cards[:j]]
        affine = np.array([radius / (2 * hx), 0., 0., radius / (2 * hy), .5, .5, 0., 0., 0.])
        objects.append({'name': f'card {j}', 'centre': np.array([x, 0., z]), 'radius': radius,
                        'texture': np.broadcast_to(excess, (2, 2, 3)).copy(), 'affine': affine,
                        'occluders': occluders, 'radiance_max': excess})
    return objects


def _visible_radius(p, packs, plane_z):
    """Largest radius on the object plane reached by reverse rays from the sensor edge
    (corners and edge midpoints through the rear-surface disk); an estimate the
    coverage nodes then verify."""
    from . import optics
    from .bokeh_beam import _RearDomain
    sw, sh = p.sensor_width, p.sensor_height
    nodes = np.array([(x * sw / 2, y * sh / 2, p.image_plane()) for x in (-1, 0, 1) for y in (-1, 0, 1)])
    a, r = np.meshgrid(np.linspace(0, 2 * np.pi, 16, endpoint=False), [0., .35, .7, .9, 1.])
    disk = np.column_stack([(r * np.cos(a)).ravel(), (r * np.sin(a)).ravel()])
    best = 0.
    for pack, wavelength in zip(packs, p.wavelengths):
        domain = _RearDomain(pack[-1:])
        planar, centre, rho = domain.disks(nodes)
        starts, dirs = [], []
        for node, c, radius in zip(nodes, centre, rho):
            targets = np.c_[c + radius * disk, np.full(len(disk), domain.top)]
            d = targets - node
            starts.append(np.repeat(node[None], len(d), 0))
            dirs.append(d / np.linalg.norm(d, axis=1)[:, None])
        rays = optics.system_trace(p, pack, np.concatenate(starts), np.concatenate(dirs), float('nan'), reverse=True,
                                   wavelength=wavelength, endpoint=True)[0]
        ok = (rays[:, 8] > 0) & np.isfinite(rays[:, :6]).all(1) & (np.abs(rays[:, 5]) > 1e-12)
        t = (plane_z - rays[ok, 2]) / rays[ok, 5]
        hit = rays[ok, :2] + rays[ok, 3:5] * t[:, None]
        hit = hit[t > 0]
        if len(hit):
            best = max(best, float(np.hypot(*hit.T).max()))
    # Zero pilot hits prove nothing (a small or decentred aperture can pass between them):
    # the caller starts from the chart rectangle and the coverage nodes decide.
    return best


def _object_maps(p, packs, item, plane, ball_centre, ball_radius, top, width, height, settings):
    """Textured object-role maps (32 doubles, or 64 with occluders) of one object disc to
    every target cell of the common aperture disk, with the unknown-measure density bound."""
    centre, radius = item['centre'], item['radius']
    if centre[2] >= plane:
        raise ValueError(f'{item["name"]} is not in front of the first surface')
    beta = (top - plane) / (top - centre[2])
    lateral = np.hypot(*(centre[:2] - ball_centre[:2])) + radius
    # The enclosure is proven (native_bokeh._object_maps); the factor only absorbs rounding. A
    # wider disk would leave cells straddling an edge that no ray crosses, each counted whole.
    common = (ball_radius + beta * lateral) * (1 + 1e-9)
    angles = np.arange(8) * np.pi / 4
    ring = np.column_stack([np.cos(angles), np.sin(angles)])
    offsets = np.r_[[[0., 0.]], *(f * radius * ring for f in (1 / 3, 2 / 3, 1.))]
    emitters = centre + np.c_[offsets, np.zeros(len(offsets))]
    for zi, x0, x1, y0, y1 in item['occluders']:
        if zi >= plane or zi <= centre[2]:
            raise ValueError('An occluder must lie between its object and the first surface')
    shift = _shift_px(p, packs, emitters, plane, ball_centre[:2], common, width, height)
    need = settings['max_target_rings'] + 1 if shift is None else \
        int(np.ceil(shift * common / float(settings['target_shift_px'])))
    rings = int(np.clip(need, settings['min_target_rings'], settings['max_target_rings']))
    probe = _field_probe(p, packs, emitters)
    targets, target_area = _field_target_cells(common, rings, int(settings['target_depth']), plane,
                                               ball_centre[:2], probe)
    stride = 64 if item['occluders'] else 32
    maps = np.zeros((len(targets), stride))
    maps[:, 0:3], maps[:, 3:6], maps[:, 6:9], maps[:, 9] = centre, (1., 0., 0.), (0., 1., 0.), radius
    maps[:, 10:12], maps[:, 12] = ball_centre[:2] + targets, plane
    maps[:, 13:16], maps[:, 16] = (0., 0., 1.), target_area * np.pi * radius ** 2
    maps[:, 31] = 1
    if stride == 64:
        if len(item['occluders']) > 6:
            raise ValueError('More than six occluders in front of one object')
        maps[:, 32] = len(item['occluders'])
        for k, box in enumerate(item['occluders']):
            maps[:, 33 + 5 * k:38 + 5 * k] = box
    # Unknown bound: |d . n_e| |d_z| / r^2 <= 1 / h^2 with h = plane - object z.
    density = target_area * np.pi * radius ** 2 / (plane - centre[2]) ** 2
    row = {'object': item['name'], 'radius_mm': float(radius), 'target_radius_mm': float(common),
           'target_rings': rings, 'targets': int(len(targets)), 'image_shift_px_per_mm': shift,
           'target_spacing_unresolved': bool(need > rings), 'occluders': len(item['occluders'])}
    return maps, density, row


def _shift_px(p, packs, emitters, plane, centre_xy, common, width, height):
    """Largest image motion in pixels per mm of target motion on the front plane, over the
    probe emitters whose rays land on the sensor (None when none does)."""
    from . import optics
    from .pushforward import strict_outcomes
    delta = 1e-3 * common
    steps = np.array([[delta, 0.], [-delta, 0.], [0., delta], [0., -delta]])
    targets = np.c_[centre_xy + np.r_[[[0., 0.]], steps], np.full(5, plane)]
    best = None
    for pack, wavelength in zip(packs, p.wavelengths):
        starts = np.repeat(emitters, len(targets), 0)
        ends = np.tile(targets, (len(emitters), 1))
        d = ends - starts
        d /= np.linalg.norm(d, axis=1)[:, None]
        rays = optics.system_trace(p, pack, starts, d, p.image_plane(), wavelength=wavelength)[0]
        valid, _, _ = strict_outcomes(rays)
        px = np.column_stack([rays[:, 0] / p.sensor_width * width, rays[:, 1] / p.sensor_height * height])
        valid, px = valid.reshape(len(emitters), 5), px.reshape(len(emitters), 5, 2)
        on = np.all(valid, 1) & (np.abs(px[:, 0, 0]) <= .75 * width) & (np.abs(px[:, 0, 1]) <= .75 * height)
        for k in np.flatnonzero(on):
            motion = max(np.linalg.norm(px[k, 1] - px[k, 2]), np.linalg.norm(px[k, 3] - px[k, 4])) / (2 * delta)
            best = motion if best is None else max(best, motion)
    return best


def _field_probe(p, packs, emitters):
    """validity(targets) (targets, emitters x bands): rays from each probe emitter point."""
    from . import optics
    from .errors import NumericalError
    from .pushforward import strict_outcomes

    def validity(targets):
        columns = []
        for pack, wavelength in zip(packs, p.wavelengths):
            starts = np.repeat(emitters[None], len(targets), 0).reshape(-1, 3)
            ends = np.repeat(targets, len(emitters), 0)
            d = ends - starts
            d /= np.linalg.norm(d, axis=1)[:, None]
            rays = optics.system_trace(p, pack, starts, d, p.image_plane(), wavelength=wavelength)[0]
            valid, _, unknown = strict_outcomes(rays)
            if unknown.any():
                raise NumericalError(f'Unknown optical outcomes in the scene target prepass: {int(unknown.sum())} rays')
            columns.append(valid.reshape(len(targets), len(emitters)))
        return np.concatenate(columns, 1)
    return validity


def _field_target_cells(common, rings, depth, plane, centre_xy, probe):
    """Polar target cells over the common disk; a cell whose corners and centre disagree in
    transmission from any probe emitter point (any band) is split in radius and angle up
    to depth levels. Every cell is kept and evaluated at its exact centroid and area."""
    cells = []
    for k in range(rings):
        n = 3 * (2 * k + 1)
        edges = 2 * np.pi * np.arange(n + 1) / n
        cells.extend((common * k / rings, common * (k + 1) / rings, edges[j], edges[j + 1]) for j in range(n))
    cells = np.array(cells)
    kept = []
    for level in range(depth + 1):
        r0, r1, t0, t1 = cells.T
        rm, tm = (r0 + r1) / 2, (t0 + t1) / 2
        # Corners inset by 1e-6 of the cell: an edge that close to a cell side moves at most
        # that fraction of the cell's area, and the enclosure's rounding margin never splits.
        e0, e1 = r0 + 1e-6 * (r1 - r0), r1 - 1e-6 * (r1 - r0)
        a0, a1 = t0 + 1e-6 * (t1 - t0), t1 - 1e-6 * (t1 - t0)
        points = np.stack([np.column_stack([r * np.cos(t), r * np.sin(t)]) for r, t in
                           ((e0, a0), (e1, a0), (e0, a1), (e1, a1), (rm, tm))], 1)
        world = np.c_[points.reshape(-1, 2) + centre_xy, np.full(points.shape[0] * 5, plane)]
        valid = probe(world).reshape(len(cells), 5, -1)
        mixed = (valid.any(1) & ~valid.all(1)).any(1)
        final = ~mixed | (level == depth)
        kept.append(cells[final])
        split = cells[mixed & (level < depth)]
        if not len(split):
            break
        r0, r1, t0, t1 = split.T
        rm, tm = (r0 + r1) / 2, (t0 + t1) / 2
        cells = np.concatenate([np.column_stack(c) for c in ((r0, rm, t0, tm), (rm, r1, t0, tm), (r0, rm, tm, t1),
                                                              (rm, r1, tm, t1))])
    cells = np.concatenate(kept)
    r0, r1, t0, t1 = cells.T
    area = (r1 ** 2 - r0 ** 2) / 2 * (t1 - t0)
    radial = 2 * (r1 ** 3 - r0 ** 3) / (3 * (r1 ** 2 - r0 ** 2))
    half = (t1 - t0) / 2
    angular = np.where(half > 0, np.sin(half) / np.maximum(half, 1e-300), 1.)
    tm = (t0 + t1) / 2
    return np.column_stack([radial * angular * np.cos(tm), radial * angular * np.sin(tm)]), area
