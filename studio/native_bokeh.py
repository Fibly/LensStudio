"""Production bokeh-lights route on the native area-map engine.

The scene radiance is split exactly as in studio.bokeh_beam: the background
radiance wherever a ray reaches the light plane, plus (L_i - background) over
the part of each disc no later disc covers (the native last-match rule).

Lights. Each disc is divided into polar cells whose visible areas and
centroids are integrated exactly on the host (bokeh_beam.emitter_cells). Each
cell and band is one point-source area map on the native production engine:
launch points lie on a plane in front of the first surface, inside a disk that
encloses the projection of a proven ball around its clear aperture from the
cell's source, so every ray reaching the lens crosses it; a ray that then misses
the aperture is an ordinary resolved loss. The kernel multiplies the traced
power by the Lambertian density A_cell pi rho^2 |d . n_e| |d_z| / r^2, so a
launch fraction times the result is the cell's power through that part of the
disk. Refinement, boundary clipping, sagitta, witnesses, unknown exclusion and
the box raster are the flare engine's (native/flare_adaptive.h).

Emitter quadrature. A cell's transport is evaluated at its visible centroid,
which is exact for transport linear over the cell. The images of neighbouring
cells must be close compared with the point-spread footprint they are spread
by: the ring count is raised until the cell spacing on the sensor is at most
min(emitter_px, psf_px / psf_cells), where psf_px is the chief-to-marginal
image spread of the light's centre. Near focus that spread is small, the ring
count reaches its cap, and the light is reported unresolved (emitter_spacing)
instead of being presented as accurate.

Background: studio.bokeh_beam's reverse quadtree of direction integrals with the
endpoint source contract (device transport). A device failure re-renders the
whole frame with studio.bokeh_beam on the CPU, keeping the reason.
"""
import time
from contextlib import nullcontext

import numpy as np

PRESETS = {
    'fast': {'grid': 17, 'levels': 8, 'position_px': .25, 'power': .025, 'area_px2': .2, 'boundary_px': 2.,
             'crossing_fraction': 1e-3, 'sagitta_ratio': .01, 'boundary_position_px': .01, 'witnesses': 256,
             'emitter_rings': 2, 'emitter_px': .5, 'psf_cells': 8., 'max_emitter_rings': 16, 'target_rings': 16,
             'target_depth': 4},
    'regular': {'grid': 25, 'levels': 10, 'position_px': .05, 'power': .005, 'area_px2': .05, 'boundary_px': 1.,
                'crossing_fraction': 1e-4, 'sagitta_ratio': .003, 'boundary_position_px': .002, 'witnesses': 1024,
                'emitter_rings': 4, 'emitter_px': .5, 'psf_cells': 12., 'max_emitter_rings': 24,
                'target_rings': 16, 'target_depth': 6},
}
# role: 'auto' chooses per light from geometry only (the same choice for Fast and regular);
# 'aperture' or 'object' force a role (crossover admission tests).
OBJECT_ROLE_RATIO = 4.  # object role when the emitter image exceeds this many point spreads
COMMON = {'map_batch': 256, 'role': 'auto'}


def settings_for(quality, **overrides):
    if quality not in PRESETS:
        raise ValueError('Quality must be fast or regular')
    settings = {**PRESETS[quality], **COMMON, **overrides}
    unknown = set(settings) - set(PRESETS['regular']) - set(COMMON)
    if unknown:
        raise ValueError('Unknown native bokeh setting: ' + ', '.join(sorted(unknown)))
    return settings


def available(gpu):
    return gpu is not None and getattr(gpu, 'area_maps', False)


def native_bokeh(project, width, height, *, quality='fast', gpu=None, cancel=None, lights=None, background=True,
                 components=False, **overrides):
    """(image, report[, parts]) with studio.bokeh_beam's report semantics."""
    from .bokeh_beam import bokeh_beam
    from .render import DeviceError
    settings = settings_for(quality, **overrides)

    def cpu(reason, failed=False):
        result = bokeh_beam(project, width, height, quality=quality, lights=lights, background=background,
                            cancel=cancel, components=components)
        result[1].update(fallback_reason=reason, device_failed=failed)
        # The CPU route has the aperture role only. Lights the geometry assigns to the object
        # role (emitter image larger than its point spread) are not accurate there: say so.
        near = _object_role_lights(project, width, height, lights)
        if near:
            result[1].setdefault('unresolved', {})['near_focus_cpu'] = len(near)
            result[1]['numerical_qualified'] = False
            result[1]['near_focus_lights'] = near
        return result
    if not available(gpu):
        return cpu('No CUDA device' if gpu is None else 'The CUDA library has no area-map route')
    try:
        with getattr(gpu, 'lock', nullcontext()):
            return _render(project, width, height, quality, settings, gpu, cancel, lights, background, components)
    except (RuntimeError, MemoryError) as error:
        if isinstance(error, InterruptedError):
            raise
        return cpu(str(error), isinstance(error, DeviceError))


def _object_role_lights(project, width, height, lights):
    """Lights without a safe CPU aperture-role admission in every wavelength."""
    from . import optics
    from .bokeh_beam import scene_lights
    from .physical_models import render_project
    p, _ = render_project(project)
    centers, basis, radius_e, _, _, _ = scene_lights(p)
    selected = list(range(len(centers))) if lights is None else [int(i) for i in lights]
    unsafe = set()
    try:
        packs = [optics.packed(p, w) for w in p.wavelengths]
        for pack, wavelength in zip(packs, p.wavelengths):
            scales, psfs = _light_scales(p, pack, centers[selected], radius_e, basis, width, height, wavelength)
            unsafe.update(i for i, scale, psf in zip(selected, scales, psfs)
                          if scale is None or psf is None or 2*scale*radius_e > psf)
    except (ValueError, RuntimeError):
        return selected
    return [i for i in selected if i in unsafe]


def front_domain(row):
    """(plane z, ball centre, ball radius, bottom, top) in front of the first surface."""
    from .bokeh_beam import surface_ball
    bounded, centre, radius, bottom, top = surface_ball(row)
    if not bounded:
        raise ValueError('The first surface has no bounded clear aperture for forward bokeh lights')
    return bottom, centre, radius, bottom, top


def source_disks(sources, plane, centre, radius, top):
    """Disk on z = plane enclosing every source-to-surface ray (surface within the ball, z in [plane, top])."""
    height = plane - sources[:, 2]
    if np.any(height <= 0):
        raise ValueError('A light is not in front of the first surface')
    shrink = height / np.maximum(top - sources[:, 2], 1e-300)
    offset = centre[:2] - sources[:, :2]
    middle = (1 + shrink) / 2
    return sources[:, :2] + offset * middle[:, None], (np.hypot(*offset.T) * (1 - shrink) / 2 + radius) * 1.002, height


def _light_scales(p, pack, sources_centre, radius_e, basis, width, height, wavelength):
    """Per light: sensor pixels per mm on the emitter (chief rays) and the point-spread
    diameter in pixels of its centre (marginal rays), or None when not measurable."""
    from . import _core, optics
    from .errors import NumericalError
    from .pushforward import strict_outcomes
    first = pack[:1]
    aperture = float(first[0, 2])
    rotation, vertex = first[0, 13:22].reshape(3, 3), first[0, 22:25]
    launch_z = float(np.min(pack[:, 24]) - max(5., 2 * aperture))
    angles = np.arange(8) * np.pi / 4
    rim = .9 * aperture * np.column_stack([np.cos(angles), np.sin(angles)])
    targets_xy = np.r_[[[0., 0.]], rim]
    targets = np.c_[targets_xy, _core.surface_sags(first, targets_xy)] @ rotation.T + vertex
    scales, psfs = [], []
    for centre in sources_centre:
        offsets = np.r_[[[0., 0.]], radius_e * np.column_stack([np.cos(angles), np.sin(angles)])]
        emitters = centre + np.c_[offsets, np.zeros(len(offsets))] @ basis
        # chief rays: every emitter point toward the first vertex; marginal: centre toward the rim
        starts = np.r_[emitters, np.repeat(centre[None], len(rim), 0)]
        ends = np.r_[np.repeat(targets[:1], len(emitters), 0), targets[1:]]
        d = ends - starts
        d /= np.linalg.norm(d, axis=1)[:, None]
        o = ends + d * ((launch_z - ends[:, 2]) / d[:, 2])[:, None]
        rays = optics.system_trace(p, pack, o, d, p.image_plane(), wavelength=wavelength)[0]
        valid, _, unknown = strict_outcomes(rays)
        if np.any(unknown):
            raise NumericalError('Unknown numerical outcomes in bokeh role-selection probes')
        px = np.column_stack([rays[:, 0] / p.sensor_width * width, rays[:, 1] / p.sensor_height * height])
        chief, marginal = np.flatnonzero(valid[:len(emitters)]), len(emitters) + np.flatnonzero(valid[len(emitters):])
        scale = None
        if len(chief) >= 2:
            span = np.linalg.norm(px[chief][:, None] - px[chief][None], axis=2)
            dist = np.linalg.norm(offsets[chief][:, None] - offsets[chief][None], axis=2)
            scale = float((span / np.where(dist > 0, dist, np.inf)).max())
        psf = None
        if len(marginal) >= 3:
            spread = px[marginal]
            psf = float(np.linalg.norm(spread[:, None] - spread[None], axis=2).max() / .9)
        scales.append(scale)
        psfs.append(psf)
    return scales, psfs


def _map_batches(groups, radiance, weights, batch, colored):
    """Pack both map roles into bounded 32-column descriptors with RGB appended."""
    if not colored:
        for light, _, maps, _ in groups:
            for start in range(0, len(maps), batch):
                yield maps[start:start + batch], radiance[light] * weights
        return

    buffer = np.zeros((batch, 35))
    filled = 0
    for light, _, maps, _ in groups:
        start = 0
        while start < len(maps):
            size = min(batch - filled, len(maps) - start)
            part = buffer[filled:filled + size]
            part[:, :maps.shape[1]] = maps[start:start + size]
            part[:, 32:] = radiance[light] * weights
            filled += size
            start += size
            if filled == batch:
                yield buffer, np.ones(3)
                buffer = np.zeros((batch, 35))
                filled = 0
    if filled:
        yield buffer[:filled], np.ones(3)


def _render(project, width, height, quality, settings, gpu, cancel, lights, background, components):
    from . import optics
    from .bokeh_beam import _emitter_indicator, emitter_cells, scene_lights
    from .flare_preview import launch_mesh
    from .physical_models import render_project, source_power_bound
    from .render import render_dimensions, spectral_weights
    from scipy.stats import qmc
    start = time.perf_counter()
    render_dimensions(width, height)
    p, warnings = render_project(project)
    if not np.isfinite(p.preview['distance']):
        raise ValueError('Forward bokeh requires a finite subject distance')
    sw, sh = p.sensor_width, p.sensor_height
    bands = len(p.wavelengths)
    band_weights = spectral_weights(p.wavelengths) / bands
    packs = [optics.packed(p, w) for w in p.wavelengths]
    centers, basis, radius_e, local, disc, back = scene_lights(p)
    selected = list(range(len(centers))) if lights is None else [int(i) for i in lights]
    plane, ball_centre, ball_radius, _, top = front_domain(packs[0][:1])
    for i in selected:
        if centers[i, 2] + radius_e >= plane:
            raise ValueError(f'Light {i} is not in front of the first surface; increase the subject distance')
        if np.any(disc[i] - back < 0):
            raise ValueError('Light radiance below the background is not supported by the forward split')
    geometry = [_light_scales(p, pack, centers[selected], radius_e, basis, width, height, wavelength)
                for pack, wavelength in zip(packs, p.wavelengths)]
    # A sharp noncentral band still needs object-area integration. The aperture
    # role's emitter spacing must resolve the smallest measured band spread.
    scales = [None if any(g[0][i] is None for g in geometry) else max(g[0][i] for g in geometry)
              for i in range(len(selected))]
    psfs = [None if any(g[1][i] is None for g in geometry) else min(g[1][i] for g in geometry)
            for i in range(len(selected))]
    power_bound = source_power_bound(p, 2 * len(p.surfaces) + 4)
    # Launch mesh in unit-disk coordinates plus full-disk Sobol witnesses (shared by every map).
    grid = int(settings['grid'])
    rim = max(256, grid * 8)
    origins, triangles, areas = launch_mesh(grid, 1., 0., rim=rim)
    count = int(settings['witnesses'])
    uv = qmc.Sobol(2, scramble=True, seed=7919).random_base2(int(np.ceil(np.log2(max(1, count)))))[:count]
    witness = np.column_stack([np.sqrt(uv[:, 0]) * np.cos(2 * np.pi * uv[:, 1]),
                               np.sqrt(uv[:, 0]) * np.sin(2 * np.pi * uv[:, 1]), np.zeros(count)])
    origins = np.concatenate([origins, witness])
    # Marker 3: rigorous v2 criteria plus the compact-fold rule (native/flare_adaptive.h).
    native = np.array([3., settings['position_px'], settings['power'], settings['area_px2'], settings['boundary_px'],
                       settings['crossing_fraction'], np.pi, rim, 1., count, settings['sagitta_ratio'],
                       settings['boundary_position_px']])
    per_light, groups = [], []
    unresolved_spacing = 0
    if settings['role'] not in ('auto', 'aperture', 'object'):
        raise ValueError('Bokeh role must be auto, aperture or object')
    normal = basis[2]
    for index, i in enumerate(selected):
        scale, psf = scales[index], psfs[index]
        image_px = None if scale is None else 2 * scale * radius_e
        role = settings['role']
        if role == 'auto':
            # Object role when the emitter's own image is larger than the point spread: its
            # footprint is then the sharp emitter image and the aperture quadrature only
            # samples a nearly constant spread. Geometry only: Fast and regular agree.
            # The aperture role needs about 4 E / P rings at its spacing rule, so it stays cheap
            # until the emitter image is several spreads wide; the factor is a fixed geometric
            # constant, never a quality setting.
            role = 'object' if image_px is not None and psf is not None and image_px > OBJECT_ROLE_RATIO * psf                 else 'aperture'
        if role == 'object':
            probes = tuple(_target_probe(p, pack, wavelength, centers[i], basis, radius_e)
                           for pack, wavelength in zip(packs, p.wavelengths))
            def probe(targets, probes=probes):
                return np.concatenate([evaluate(targets) for evaluate in probes], axis=1)
            maps, density, row = _object_maps(i, centers, basis, radius_e, local, plane, ball_centre, ball_radius, top,
                                              int(settings['target_rings']), int(settings['target_depth']), probe)
            row.update(sensor_px_per_mm=scale, psf_px=psf, image_px=image_px,
                       target_quadrature_bands=list(p.wavelengths))
            per_light.append(row)
            if len(maps):
                groups.append((i, row, maps, density))
            continue
        limit = float(settings['emitter_px'])
        if psf is not None:
            limit = min(limit, psf / float(settings['psf_cells']))
        need = int(settings['max_emitter_rings']) + 1 if scale is None or psf is None or limit <= 0 else \
            int(np.ceil(scale * radius_e * 1.05 / limit))
        rings = int(np.clip(need, int(settings['emitter_rings']), int(settings['max_emitter_rings'])))
        unresolved_spacing += int(need > rings)
        centroid, area, _, indicator = emitter_cells(local, radius_e, i, rings)
        sources = centers[i] + np.c_[centroid, np.zeros(len(centroid))] @ basis
        row = {'light': i, 'role': 'aperture', 'rings': rings, 'cells': int(len(area)), 'sensor_px_per_mm': scale,
               'psf_px': psf, 'image_px': image_px,
               'visible_fraction': float(area.sum() / (np.pi * radius_e ** 2)), 'quadrature_indicator': indicator,
               'centroids': centroid, 'areas': area, 'first_map': 0}
        per_light.append(row)
        if len(area):
            centre, rho, rise = source_disks(sources, plane, ball_centre, ball_radius, top)
            maps = np.zeros((len(sources), 12))
            maps[:, 0:2], maps[:, 2], maps[:, 3] = centre, rho, plane
            maps[:, 4:7], maps[:, 7:10], maps[:, 10] = sources, normal, area * np.pi * rho ** 2
            # Lambertian density bound for unknown measure: r >= the source's height above the plane.
            groups.append((i, row, maps, area * np.pi * rho ** 2 / rise ** 2))
    image = np.zeros((height, width, 3))
    lights_extra = np.zeros(3)
    # Keep summaries in light / cell / band order even across batch boundaries
    # and workspace retries. Only the raster uses the per-map colour.
    total = sum(len(maps) for _, _, maps, _ in groups)
    summaries = np.empty((total, bands, 40))
    calls = retries = 0
    first_call = True
    batch = int(settings['map_batch'])
    if not 1 <= batch <= 2048:
        raise ValueError('Bokeh map batch must be between 1 and 2048')
    colored = getattr(gpu, 'area_maps_colored', False) and len(groups) > 1
    if colored:
        # Leave headroom for the live mesh and boundary rays within the
        # 256 MiB ray-state budget. Retry unusually dense batches below.
        batch = min(batch, 64 if quality == 'fast' else 24)
    for band, wavelength in enumerate(p.wavelengths):
        offset = 0
        for maps, color in _map_batches(groups, disc - back, band_weights[band], batch, colored):
            queue = [(0, len(maps))]
            while queue:
                if cancel is not None and cancel.is_set():
                    raise InterruptedError('Bokeh cancelled')
                b, e = queue.pop(0)
                out = gpu.area_map_batch(p, origins, triangles, areas, [()] * (e - b), maps[b:e], wavelength, width,
                                         height, color, int(settings['levels']), native, first_call, cancel)
                calls += 1
                if out is None:
                    if e - b == 1:
                        raise MemoryError('A single emitter map exceeds the native workspace')
                    retries += 1
                    queue[:0] = [(b, (b + e) // 2), ((b + e) // 2, e)]
                    continue
                summaries[offset + b:offset + e, band] = out
                first_call = False
            offset += len(maps)
    offset = 0
    for i, row, maps, density in groups:
        light_rows = summaries[offset:offset + len(maps)]
        row['first_map'] = offset * bands
        offset += len(maps)
        # A map with unknown launch measure may carry at most its Lambertian density bound
        # (r >= the source's height above the plane, cosines <= 1) times the passive bound.
        unknown = light_rows[:, :, 29]
        lights_extra += power_bound * ((unknown * density[:, None])[:, :, None] *
                                       ((disc[i] - back)[None, None] * band_weights[None])).sum((0, 1))
    if groups:
        image += np.asarray(gpu.frame_read(width, height), float)
    lights_image = image.copy()
    integral = summaries[:, :, 22].ravel()
    for row in per_light:
        _emitter_indicator(row, integral, bands, radius_e)
    rows = summaries.reshape(-1, 40)
    background_image = np.zeros_like(image)
    report_background = None
    if background:
        from .pushforward import Stages
        stages = Stages()
        background_image, report_background = _native_base(p, packs, band_weights, back, width, height, quality,
                                                           gpu, cancel, stages, power_bound)
        image = image + background_image
    pixel = sw * sh / (width * height)
    unknown_fraction = float(rows[:, 29].mean()) if len(rows) else 0.
    unresolved = {'emitter_spacing': unresolved_spacing, 'unknown_triangles': int(np.count_nonzero(rows[:, 29])),
                  'refinement_limit': int(rows[:, 32].sum()), 'witness': int(rows[:, 33].sum()),
                  'outside_mesh_witnesses': int(rows[:, 34].sum())}
    if report_background:
        for key, value in report_background['unresolved'].items():
            unresolved['background_' + key] = value
    lower = image.sum((0, 1)) * pixel
    extra = lights_extra + np.asarray((report_background or {}).get('energy_upper_extra', np.zeros(3)), float)
    unknown_total = unknown_fraction + (report_background or {}).get('unknown_launch_fraction', 0.)
    report = {
        'estimator': 'native_bokeh_area_maps', 'experimental': False, 'estimate': True, 'quality': quality,
        'settings': settings, 'lights': selected, 'pixel_response': 'box (pixel-area average)',
        'decomposition': 'background radiance wherever the plane is reached plus (disc - background) over the part '
                         'of each disc no later disc covers (native last-match rule)',
        'backend': 'cuda', 'fallback_reason': None, 'device_failed': False,
        'accumulation': 'FP64 footprints and resident frame; FP32 final readback',
        'energy': lower.tolist(), 'lights_energy': (lights_image.sum((0, 1)) * pixel).tolist(),
        'background_energy': (background_image.sum((0, 1)) * pixel).tolist(), 'background_radiance': back.tolist(),
        'energy_interval': {'lower': lower.tolist(), 'upper': (lower + extra).tolist(), 'closed': unknown_total == 0,
                            'upper_basis': 'unknown launch measure x source radiance x passive transport bound '
                                           f'({power_bound:.9g}) x proven geometric density bounds'},
        'lights_detail': {'maps': int(len(rows)), 'per_light': per_light, 'device_calls': calls,
                          'batch_retries': retries, 'traced_rays': int(rows[:, 26].sum()),
                          'bisection_rays': int(rows[:, 31].sum()), 'clipped_triangles': int(rows[:, 30].sum()),
                          'unknown_launch_fraction': unknown_fraction, 'grid': grid, 'rim': rim,
                          'witnesses_per_map': count},
        'background_detail': report_background, 'unresolved': unresolved,
        'negative_pixels': int(np.count_nonzero(image < 0)), 'model_warnings': warnings,
        'qualified': False, 'sampling_qualified': None, 'physical_validation': 'unverified',
        'numerical_qualified': unknown_total == 0 and not any(unresolved.values()),
        'limits': 'Emitter cells integrate the visible disc area exactly and the transport at cell centroids; '
                  'near focus the cell spacing is bounded by the point-spread size and an unmet bound is '
                  'reported unresolved. Boundary roots, sagitta and witnesses are the flare engine\'s finite '
                  'estimates; the background field is an adaptive quadtree interpolant.',
        'intensity_units': 'relative_irradiance', 'elapsed_ms': (time.perf_counter() - start) * 1e3,
    }
    if components:
        return image, report, {'lights': lights_image, 'background': background_image}
    return image, report


def _target_probe(p, pack, wavelength, centre, basis, radius):
    """validity(targets) (targets, 9) of rays from the emitter centre and eight rim points
    to world targets (CPU transport). Column 0 is the centre.

    For a finite emitter the transmitted fraction varies continuously across the band where
    the aperture edge moves with the emitter point (each map resolves that band in its own
    emitter domain): only the centre's edge is subdivided, while a cell is dropped only when
    no probe point reaches it from any probe emitter point."""
    from . import optics
    from .errors import NumericalError
    from .pushforward import strict_outcomes
    angles = np.arange(8) * np.pi / 4
    offsets = np.r_[[[0., 0.]], radius * np.column_stack([np.cos(angles), np.sin(angles)])]
    emitters = centre + np.c_[offsets, np.zeros(len(offsets))] @ basis

    def validity(targets):
        starts = np.repeat(emitters[None], len(targets), 0).reshape(-1, 3)
        ends = np.repeat(targets, len(emitters), 0)
        d = ends - starts
        d /= np.linalg.norm(d, axis=1)[:, None]
        rays = optics.system_trace(p, pack, starts, d, p.image_plane(), wavelength=wavelength)[0]
        valid, _, unknown = strict_outcomes(rays)
        if unknown.any():
            raise NumericalError('Unknown optical outcomes in the bokeh aperture target prepass: '
                                 f'{int(unknown.sum())} rays')
        return valid.reshape(len(targets), len(emitters))
    return validity


def _target_cells(common, rings, depth, plane, centre_xy, probe):
    """Polar target cells over the common disk, refined where the aperture edge crosses them.

    A cell whose corners and centre disagree in transmission from the emitter centre is
    split in radius and angle, up to depth levels; cells blocked at every probe
    point are dropped (a finite probe, like any witness, cannot prove a cell empty). Each
    kept cell is evaluated at its exact centroid with its exact area."""
    cells = []
    for k in range(rings):
        count = 3 * (2 * k + 1)
        edges = 2 * np.pi * np.arange(count + 1) / count
        for j in range(count):
            cells.append((common * k / rings, common * (k + 1) / rings, edges[j], edges[j + 1]))
    cells = np.array(cells)
    kept = []
    dropped = 0
    for level in range(depth + 1):
        r0, r1, t0, t1 = cells.T
        rm, tm = (r0 + r1) / 2, (t0 + t1) / 2
        points = np.stack([np.column_stack([r * np.cos(t), r * np.sin(t)]) for r, t in
                           ((r0, t0), (r1, t0), (r0, t1), (r1, t1), (rm, tm))], 1)
        world = np.c_[points.reshape(-1, 2) + centre_xy, np.full(points.shape[0] * 5, plane)]
        valid = probe(world).reshape(len(cells), 5, -1)
        # Each band contributes its own centre and eight rim probes. Refine
        # spatial edge crossings in any band, without treating a constant
        # difference between two bands as a spatial discontinuity.
        centre_valid = valid[:, :, ::9]
        none = ~valid.any((1, 2))
        mixed = (centre_valid.any(1) & ~centre_valid.all(1)).any(1)
        every = ~none & ~mixed
        dropped += int(none.sum())
        final = every | (mixed & (level == depth))
        kept.append(cells[final])
        split = cells[mixed & (level < depth)]
        if not len(split):
            break
        r0, r1, t0, t1 = split.T
        rm, tm = (r0 + r1) / 2, (t0 + t1) / 2
        cells = np.concatenate([np.column_stack(c) for c in ((r0, rm, t0, tm), (rm, r1, t0, tm), (r0, rm, tm, t1),
                                                              (rm, r1, tm, t1))])
    cells = np.concatenate(kept) if kept else np.empty((0, 4))
    r0, r1, t0, t1 = cells.T
    area = (r1 ** 2 - r0 ** 2) / 2 * (t1 - t0)
    radial = 2 * (r1 ** 3 - r0 ** 3) / (3 * (r1 ** 2 - r0 ** 2))
    angular = np.where(t1 - t0 > 0, np.sin((t1 - t0) / 2) / np.maximum((t1 - t0) / 2, 1e-300), 1.)
    tm = (t0 + t1) / 2
    centroid = np.column_stack([radial * angular * np.cos(tm), radial * angular * np.sin(tm)])
    return centroid, area, dropped


def _object_maps(i, centers, basis, radius, local, plane, ball_centre, ball_radius, top, rings, depth, probe):
    """Object-role maps of light i: the emitter disc (with later discs as non-emitting masks)
    to each target cell of one common aperture disk on the front plane.

    Every ray from an emitter point s (z <= ez_max < plane) that reaches the first surface
    (inside a ball of centre c and radius R_ball, z in [plane, top]) crosses the plane at
    t with 1 - t <= beta = (top - plane) / (top - ez_max), so its crossing lies within
    R_ball + beta |s_xy - c_xy| of c_xy: the common disk radius uses the largest |s_xy - c_xy|
    over the disc. Rays to targets the lens does not accept are ordinary resolved losses."""
    centre = centers[i]
    in_plane = np.abs(basis[0, 2]) + np.abs(basis[1, 2])
    ez_max = centre[2] + radius * np.hypot(basis[0, 2], basis[1, 2]) if in_plane else centre[2]
    if ez_max >= plane:
        raise ValueError(f'Light {i} reaches the front surface plane')
    beta = (top - plane) / (top - ez_max)
    lateral = np.hypot(*(centre[:2] - ball_centre[:2])) + radius
    common = (ball_radius + beta * lateral) * 1.002
    offsets, target_area, dropped = _target_cells(common, rings, depth, plane, ball_centre[:2], probe)
    later = local[i + 1:] - local[i]
    near = later[np.hypot(*later.T) < 2 * radius] if len(later) else np.empty((0, 2))
    if len(near) > 6:
        raise ValueError('More than six later discs overlap one light; the object role cannot mask them')
    maps = np.zeros((len(offsets), 32))
    maps[:, 0:3], maps[:, 3:6], maps[:, 6:9], maps[:, 9] = centre, basis[0], basis[1], radius
    maps[:, 10:12], maps[:, 12] = ball_centre[:2] + offsets, plane
    maps[:, 13:16], maps[:, 16] = basis[2], target_area * np.pi * radius ** 2
    maps[:, 17] = len(near)
    for k, (u, v) in enumerate(near):
        maps[:, 18 + 2 * k], maps[:, 19 + 2 * k] = u, v
    maps[:, 30], maps[:, 31] = radius, 1
    # Unknown bound: |d . n_e| |d_z| / r^2 <= 1 / h^2 with h = plane - ez_max.
    density = target_area * np.pi * radius ** 2 / (plane - ez_max) ** 2
    row = {'light': i, 'role': 'object', 'target_rings': rings, 'targets': int(len(offsets)),
           'target_radius_mm': float(common), 'target_depth': depth, 'targets_dropped_blocked': dropped,
           'masked_by': int(len(near)),
           'visible_fraction': None, 'quadrature_indicator': None,
           'centroids': np.empty((0, 2)), 'areas': np.empty(0), 'first_map': 0}
    return maps, density, row


def _native_base(p, packs, band_weights, back, width, height, quality, gpu, cancel, stages, power_bound):
    """Uniform base: the background radiance over every ray that reaches the light plane.

    With every fixed light at or above the background (the common base b equals the
    background), base plus the positive visible excess of each disc is the exact scene.
    Native integral-only camera nodes (plane-reach mask, endpoint contract) evaluate it;
    a scene whose sensor needs the full-hemisphere direction domain uses the reverse
    quadtree of bokeh_beam instead (the same measurement, recorded in the report)."""
    from . import native_camera
    from .bokeh import packed_grid
    from .bokeh_beam import _background, scene_lights
    settings = _background_settings(quality)
    if native_camera.available(gpu, 3):
        _, basis, _, _, _, _ = scene_lights(p)
        mask = {'kind': 3, 'point': packed_grid(p)[9:12], 'normal': basis[2], 'b0': basis[0], 'b1': basis[1],
                'a': 0., 'b': 0.}
        try:
            return native_camera.camera_field(p, packs, band_weights, back, width, height, settings, gpu, cancel,
                                              stages, mask, power_bound)
        except ValueError as error:
            if 'hemisphere' not in str(error):
                raise
            image, report = _background(p, packs, band_weights, back, width, height, settings, 0, gpu, cancel,
                                        stages, power_bound)
            report['native_base_unavailable'] = str(error)
            return image, report
    return _background(p, packs, band_weights, back, width, height, settings, 0, gpu, cancel, stages, power_bound)


def _background_settings(quality):
    from .beam import settings_for
    from .bokeh_beam import BOKEH_PRESETS
    return settings_for(quality, BOKEH_PRESETS[quality])
