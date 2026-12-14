"""Experimental forward rendering of the Bokeh-lights scene.

The scene's radiance (the native disc_grid_color lookup on the light plane)
is split exactly into
  background: the plane's background radiance wherever a ray reaches the plane,
              rendered in reverse from pixel centres, like the regular renderer;
  lights:     (disc radiance - background) on each luminous disc, rendered
              forward from the discs through the complete front-surface
              aperture with the full-domain control-variate integrator.

Forward light power uses the Lambertian geometric factor
  L A_e A_l cos(theta_e) |d . a| / r^2
for uniform samples on the emitter disc (area A_e, randomized per replicate)
and on the front-surface aperture disc (area A_l, local coordinates, a the
sag-surface area vector). Matching the reverse renderer additionally relies on
the reciprocity of the enabled transport and on a common pixel filter: forward
deposits are pixel-area averages, while the regular renderer evaluates
irradiance at pixel centres. This prototype reports both as unresolved
contract items; it is not a physical qualification and not the default path.
"""
import numpy as np

from .pushforward import (LaunchMesh, MeshTerm, SparseImage, Stages, residual_from_rays, residual_parts,
                          residual_term, disk_samples, sample_generator, strict_outcomes, status_counts, _check)


def scene_radiances(project):
    """(35, 3) disc radiances at each light centre and the (3,) plane background,
    evaluated by the native scene function on rays that reach the plane."""
    from . import _core
    from .bokeh import light_grid, packed_grid, scene_settings
    centers, _, basis, _ = light_grid(project)
    grid = packed_grid(project)
    spacing = scene_settings(project)['spacing_mm']
    far = grid[9:12] + np.array([10 * spacing, 10 * spacing, 0.]) @ basis
    points = np.vstack([centers, far])
    normal = basis[2]
    rays = np.zeros((len(points), 9))
    rays[:, :3] = points + normal
    rays[:, 3:6] = -normal
    rays[:, 7] = rays[:, 8] = 1.
    colors = _core.bokeh_colors(rays, grid)
    return colors[:-1], colors[-1]


def bokeh_lights_forward(project, width, height, *, grid=17, launch_samples=256, emitter_samples=4, replicates=4,
                         background_samples=16, seed=0, lights=None, background=True, gpu=None, cancel=None,
                         components=False, strategy='batched', raster='per_map', max_ray_bytes=128 << 20,
                         accumulate='dense', max_sparse_points=1 << 22):
    """Forward Bokeh-lights estimate. lights selects light indices (default all 35).

    strategy='batched' traces the meshes and residual samples of every
    replicate, light and emitter sample in one call per band (bounded by
    max_ray_bytes targets host ray chunks, with a minimum of one complete map)
    and repeats the serial host arithmetic in the serial order. With
    raster='per_map' CPU results match strategy='serial' bit for bit; device
    grouping can introduce transport roundoff. raster='fused' rasterizes each
    replicate, band and colour channel in one call (float32 accumulation
    across maps). accumulate='sparse' (batched only) buffers signed residual
    deposits across maps and reduces them once per replicate (FP64, summation
    order changed). The batched background reuses each pixel's cone geometry
    across samples, replicates and bands and traces it in bounded chunks; its
    directions, PDF and sample sequence equal the serial reference's.

    Returns (image, report) or, with components, (image, report, parts) with
    one background and one lights image per replicate. Each replicate is an
    independent complete estimate. A device failure restarts on the CPU."""
    from .render import DeviceError, render_dimensions
    render_dimensions(width, height)
    if replicates < 2:
        raise ValueError('At least two replicates are needed for an uncertainty')
    if strategy not in ('batched', 'serial') or raster not in ('per_map', 'fused'):
        raise ValueError('Strategy must be batched or serial and raster per_map or fused')
    if strategy == 'serial' and raster != 'per_map':
        raise ValueError('The serial reference implements only the per-map raster')
    if accumulate not in ('dense', 'sparse') or strategy == 'serial' and accumulate != 'dense':
        raise ValueError('Accumulation must be dense, or sparse with the batched strategy')
    arguments = (project, width, height, grid, launch_samples, emitter_samples, replicates, background_samples,
                 seed, lights, background, cancel, components, strategy, raster, max_ray_bytes, accumulate,
                 max_sparse_points)
    if gpu is not None:
        try:
            return _frame(*arguments, gpu=gpu)
        except RuntimeError as error:
            result = _frame(*arguments, gpu=None)
            result[1].update(fallback_reason=str(error), device_failed=isinstance(error, DeviceError))
            return result
    return _frame(*arguments, gpu=None)


def _frame(project, width, height, grid, launch_samples, emitter_samples, replicates, background_samples, seed,
           lights, background, cancel, components, strategy, raster_mode, max_ray_bytes, accumulate,
           max_sparse_points, *, gpu):
    from . import _core, optics
    from .bokeh import light_grid, scene_settings
    from .physical_models import render_project
    from .render import spectral_weights
    stages = Stages()
    setup_started = stages('setup')
    setup_started.__enter__()
    p, _ = render_project(project)
    if not np.isfinite(p.preview['distance']):
        raise ValueError('Forward bokeh requires a finite subject distance')
    settings = scene_settings(p)
    if settings['radius_mm'] > settings['spacing_mm'] * .5:
        raise ValueError('Forward bokeh does not support overlapping light discs; reduce the radius or increase spacing')
    if p.physics.get('polarization') and np.any(np.asarray(p.physics.get('source_stokes', [1., 0., 0., 0.]))[1:] != 0):
        raise ValueError('Forward bokeh is not validated for a polarized source')
    sw, sh = p.sensor_width, p.sensor_height
    bands = len(p.wavelengths)
    weights = spectral_weights(p.wavelengths) / bands
    packs = [optics.packed(p, w) for w in p.wavelengths]
    centers, _, basis, emitter_radius = light_grid(p)
    disc, back = scene_radiances(p)
    selected = list(range(len(centers))) if lights is None else [int(i) for i in lights]
    normal = basis[2]
    first = packs[0][:1]
    aperture = float(first[0, 2])
    rotation = first[0, 13:22].reshape(3, 3)
    vertex = first[0, 22:25]
    launch_z = float(np.min(packs[0][:, 24]) - max(5., 2 * aperture))
    emitter_area = np.pi * emitter_radius ** 2
    launch_area = np.pi * aperture ** 2
    mesh = LaunchMesh(grid, aperture)
    for i in selected:
        if centers[i, 2] + emitter_radius >= launch_z:
            raise ValueError(f'Light {i} is not ahead of the launch plane; increase the subject distance')

    def surface(xy):
        sag = _core.surface_sags(first, xy)
        h = max(aperture * 1e-5, 1e-6)
        dx = (_core.surface_sags(first, xy + [h, 0]) - _core.surface_sags(first, xy - [h, 0])) / (2 * h)
        dy = (_core.surface_sags(first, xy + [0, h]) - _core.surface_sags(first, xy - [0, h])) / (2 * h)
        return np.c_[xy, sag] @ rotation.T + vertex, np.c_[-dx, -dy, np.ones(len(xy))] @ rotation.T

    def raster(rays, triangles, areas, color):
        _check(cancel)
        with stages('raster', len(rays)):
            if gpu is not None:
                return gpu.raster_footprints(p, rays, triangles, areas, np.maximum(color, 0), width, height)
            return _core.raster_footprints(rays[None], triangles, areas, np.maximum(color, 0), width, height, sw, sh)

    def transport(band, origins, direction):
        with stages('transport', len(origins)):
            if gpu is not None:
                return gpu.trace_irradiance(p, packs[band], origins, direction, p.image_plane(),
                                            p.wavelengths[band], reverse=False, cancel=cancel)
            return optics.system_trace(p, packs[band], origins, direction, p.image_plane(),
                                       wavelength=p.wavelengths[band])[0]

    def launch(points, source):
        """Launch origins, directions and Lambertian weights from one emitter point,
        with the serial reference's arithmetic."""
        world, area = surface(points)
        delta = world - source
        direction = delta / np.linalg.norm(delta, axis=1)[:, None]
        origins = world + direction * ((launch_z - world[:, 2]) / direction[:, 2])[:, None]
        length = np.linalg.norm(delta, axis=1)
        unit = delta / length[:, None]
        geometric = np.abs(unit @ normal) * np.abs(np.einsum('ni,ni->n', unit, area))
        return origins, direction, launch_area * emitter_area * geometric / (length * length)

    lights_images = []
    statistics = {'unknown_fraction': [], 'unknown_vertices': 0, 'statuses': np.zeros(13, np.int64)}
    setup_started.__exit__(None, None, None)
    sparse = None
    if accumulate == 'sparse':
        sparse = [SparseImage(width, height, max_sparse_points, stages) for _ in range(replicates)]
    if strategy == 'batched':
        lights_images = _lights_batched(p, selected, centers, basis, disc, back, emitter_radius, aperture, mesh,
                                        weights, launch_samples, emitter_samples, replicates, seed, width, height,
                                        sw, sh, launch, transport, raster, raster_mode, max_ray_bytes, stages,
                                        statistics, cancel, sparse)
    for k in range(replicates if strategy == 'serial' else 0):
        image = np.zeros((height, width, 3))
        for i in selected:
            excess = disc[i] - back
            emitters = disk_samples(emitter_samples, emitter_radius, sample_generator('bokeh_emitter', seed, k, i))
            for e, offset in enumerate(emitters):
                source = centers[i] + np.array([offset[0], offset[1], 0.]) @ basis
                xy = disk_samples(launch_samples, aperture, sample_generator('bokeh_launch', seed, k, i, e))
                for band, wavelength in enumerate(p.wavelengths):
                    def trace(points, band=band, wavelength=wavelength, source=source):
                        _check(cancel)
                        world, _ = surface(points)
                        delta = world - source
                        direction = delta / np.linalg.norm(delta, axis=1)[:, None]
                        origins = world + direction * ((launch_z - world[:, 2]) / direction[:, 2])[:, None]
                        return transport(band, origins, direction)

                    def weight(points, source=source):
                        world, area = surface(points)
                        delta = world - source
                        length = np.linalg.norm(delta, axis=1)
                        direction = delta / length[:, None]
                        geometric = np.abs(direction @ normal) * np.abs(np.einsum('ni,ni->n', direction, area))
                        return launch_area * emitter_area * geometric / (length * length)
                    # Disc excess radiance is positive in this scene; colour carries its sign otherwise.
                    color = excess * weights[band] / emitter_samples
                    sign = np.where(color < 0, -1., 1.)
                    term = MeshTerm(trace, weight, mesh, np.abs(color), width, height, sw, sh, raster, cancel)
                    with stages('host_residual'):
                        residual, stats = residual_term(trace, weight, mesh, term, xy, np.abs(color), width, height,
                                                        sw, sh, cancel)
                    image += (term.image + residual) * sign
                    statistics['unknown_fraction'].append(stats['unknown_fraction'])
                    statistics['unknown_vertices'] += term.unknown_vertices
                    statistics['statuses'] += stats['statuses']
        lights_images.append(image)
    background_images = []
    for k in range(replicates):
        with stages('background'):
            if not background:
                background_images.append(np.zeros((height, width, 3)))
            elif strategy == 'serial':
                background_images.append(_background(p, packs, weights, back, width, height, background_samples,
                                                     seed, k, gpu, cancel, statistics, stages))
            else:
                background_images.append(_background_shared(p, packs, weights, width, height, background_samples,
                                                            seed, k, gpu, cancel, statistics, stages,
                                                            max_ray_bytes))
    lights_mean = np.mean(lights_images, 0)
    background_mean = np.mean(background_images, 0)
    image = background_mean + lights_mean
    pixel = sw * sh / (width * height)
    totals = np.array([(b + li).sum((0, 1)) * pixel for b, li in zip(background_images, lights_images)])
    unknown = float(np.mean(statistics['unknown_fraction'])) if statistics['unknown_fraction'] else 0.
    report = {
        'estimator': 'forward_bokeh_lights', 'experimental': True, 'estimate': True,
        'physical_validation': 'unverified',
        'decomposition': 'background radiance over the whole plane plus (disc radiance - background) on each disc',
        'lights': selected, 'replicates': replicates, 'emitter_samples': emitter_samples,
        'launch_samples': launch_samples, 'grid': mesh.grid, 'strategy': strategy, 'raster': raster_mode,
        'max_ray_bytes': int(max_ray_bytes), 'accumulate': accumulate,
        'memory': {'background_block_rows': min(width * height, int(max_ray_bytes) // 88)
                   if background and strategy == 'batched' else None,
                   'background_chunk_rows': min(width * height * max(1, min(background_samples,
                       int(max_ray_bytes) // (width * height * 88))), int(max_ray_bytes) // 88)
                   if background and strategy == 'batched' else None,
                   **({} if sparse is None else {
                       'max_sparse_points': int(max_sparse_points),
                       'sparse_points': sum(s.points for s in sparse),
                       'sparse_peak_points': max(s.peak for s in sparse),
                       'sparse_flushes': sum(s.flushes for s in sparse),
                       'sparse_peak_bytes': max(s.peak for s in sparse) * (8 + 3 * 8)})},
        'stages': stages.report(), 'background_samples': background_samples if background
        else 0, 'seed': seed, 'backend': 'cuda' if gpu is not None else 'cpu', 'fallback_reason': None,
        'device_failed': False,
        'energy': totals.mean(0).tolist(), 'energy_se': (totals.std(0, ddof=1) / np.sqrt(replicates)).tolist(),
        'lights_energy': (lights_mean.sum((0, 1)) * pixel).tolist(),
        'background_energy': (background_mean.sum((0, 1)) * pixel).tolist(),
        'background_radiance': back.tolist(),
        'unresolved_fraction': unknown, 'unknown_vertices': statistics['unknown_vertices'],
        'statuses': statistics['statuses'].tolist(),
        'negative_pixels': int(np.count_nonzero(image < 0)), 'negative_sum': float(image[image < 0].sum()),
        'qualified': False, 'sampling_qualified': None,
        'pixel_filter': {'lights': 'pixel-area average (forward deposits and exact footprint coverage)',
                         'background': 'irradiance at pixel centres, as the regular reverse renderer'},
        'unresolved_contract': [
            'The regular reverse renderer evaluates irradiance at pixel centres; forward light deposits are '
            'pixel-area averages. Compare where the disc images are resolved, or supersample and box-filter the '
            'reverse render.',
            'Forward transport relies on reciprocity of the enabled models (tested for ordinary, thin-film coated '
            'and unpolarized Jones transmission on bundled optics); a polarized source is not covered.',
            'Emission is the native direction-independent plane radiance (Lambertian, both faces).'],
        'intensity_units': 'relative_irradiance',
    }
    if components:
        return image, report, {'background': background_images, 'lights': lights_images}
    return image, report


def _background(p, packs, weights, radiance, width, height, samples, seed, replicate, gpu, cancel, statistics,
                stages):
    """Reverse estimate of the plane background from pixel centres over the full
    rear-aperture cone (uniform; the regular renderer's domain and weighting)."""
    from . import _core, optics
    from .bokeh import packed_grid
    from .pupil_sampling import domain, sensor_origins
    grid = packed_grid(p).copy()
    grid[12] = 0.  # zero disc radius: the native lookup returns the background wherever the plane is reached
    origins = sensor_origins(p, width, height)
    image = np.zeros((height, width, 3))
    for band, wavelength in enumerate(p.wavelengths):
        _check(cancel)
        s = packs[band]
        generator = sample_generator('bokeh_background', seed, replicate, band)
        o = np.ascontiguousarray(np.tile(origins, (samples, 1)))
        u, v = generator.random(len(o)), generator.random(len(o))
        directions, pdf = domain(s).sample(o, u, v)
        with stages('transport', len(o)):
            if gpu is not None:
                rays = gpu.trace_irradiance(p, s, o, directions, float('nan'), wavelength, reverse=True, endpoint=True, cancel=cancel)
            else:
                rays = optics.system_trace(p, s, o, directions, float('nan'), reverse=True, endpoint=True, wavelength=wavelength)[0]
        valid, _, unknown = strict_outcomes(rays)
        lookup = np.ascontiguousarray(rays[:, :9]).copy()
        lookup[:, 8] = valid
        color = _core.bokeh_colors(lookup, grid)
        factor = (s[-1, 11] / s[0, 10]) ** 2 * np.maximum(0, -directions[:, 2]) / pdf
        value = color * np.where(valid, rays[:, 7] * factor, 0.)[:, None]
        image += value.reshape(samples, height, width, 3).mean(0) * weights[band]
        statistics['unknown_fraction'].append(float(np.count_nonzero(unknown)) / len(o))
        statistics['statuses'] += status_counts(rays)
    return image


def _lights_batched(p, selected, centers, basis, disc, back, emitter_radius, aperture, mesh, weights, launch_samples,
                    emitter_samples, replicates, seed, width, height, sw, sh, launch, transport, raster, raster_mode,
                    max_ray_bytes, stages, statistics, cancel, sparse=None):
    """Every (replicate, light, emitter) map traced in shared calls per band and
    chunk; host arithmetic and accumulation in the serial reference's order
    (with sparse, residual deposits are reduced once per replicate instead)."""
    bands = len(p.wavelengths)
    fused = raster_mode == 'fused'
    groups = []
    for k in range(replicates):
        for i in selected:
            emitters = disk_samples(emitter_samples, emitter_radius, sample_generator('bokeh_emitter', seed, k, i))
            for e, offset in enumerate(emitters):
                source = centers[i] + np.array([offset[0], offset[1], 0.]) @ basis
                xy = disk_samples(launch_samples, aperture, sample_generator('bokeh_launch', seed, k, i, e))
                groups.append((k, i, source, xy))
    vertices = len(mesh.xy)
    rows = vertices + launch_samples
    chunk = max(1, int(max_ray_bytes) // (rows * 11 * 8 * bands))
    images = [np.zeros((height, width, 3)) for _ in range(replicates)]
    for start in range(0, len(groups), chunk):
        _check(cancel)
        stages.chunks += 1
        part = groups[start:start + chunk]
        origins, directions, launch_weights, located = [], [], [], []
        for _, _, source, xy in part:
            with stages('launch'):
                # Vertex and sample blocks keep the serial reference's array shapes.
                vertex = launch(mesh.xy, source)
                sample = launch(xy, source)
            origins += [vertex[0], sample[0]]
            directions += [vertex[1], sample[1]]
            launch_weights.append((vertex[2], sample[2]))
            with stages('locate'):
                located.append(mesh.locate(xy))
        origins = np.ascontiguousarray(np.concatenate(origins))
        directions = np.ascontiguousarray(np.concatenate(directions))
        traced = []
        for band in range(bands):
            _check(cancel)
            traced.append(np.asarray(transport(band, origins, directions), float).reshape(len(part), rows, 11))
        pending = {}
        for g, (k, i, _, _) in enumerate(part):
            excess = disc[i] - back
            for band in range(bands):
                _check(cancel)
                color = excess * weights[band] / emitter_samples
                sign = np.where(color < 0, -1., 1.)
                if fused and np.any(color < 0):
                    raise ValueError('Fused raster requires nonnegative light excess radiance')
                term = MeshTerm.from_rays(traced[band][g, :vertices], launch_weights[g][0], mesh.triangles,
                                          mesh.areas, np.abs(color), None if fused else raster)
                if sparse is not None:
                    with stages('host_residual'):
                        parts, stats = residual_parts(traced[band][g, vertices:], launch_weights[g][1], located[g],
                                                      term, width, height, sw, sh)
                    for flat, values in parts:
                        sparse[k].add(flat, values, np.abs(color) * sign, width * height / (sw * sh))
                    if fused:
                        pending.setdefault((k, band), []).append((term, np.abs(color)))
                    else:
                        images[k] += term.image * sign
                    statistics['unknown_fraction'].append(stats['unknown_fraction'])
                    statistics['unknown_vertices'] += term.unknown_vertices
                    statistics['statuses'] += stats['statuses']
                    continue
                with stages('host_residual'):
                    residual, stats = residual_from_rays(traced[band][g, vertices:], launch_weights[g][1],
                                                         located[g], term, np.abs(color), width, height, sw, sh)
                if fused:
                    images[k] += residual * sign
                    pending.setdefault((k, band), []).append((term, np.abs(color)))
                else:
                    images[k] += (term.image + residual) * sign
                statistics['unknown_fraction'].append(stats['unknown_fraction'])
                statistics['unknown_vertices'] += term.unknown_vertices
                statistics['statuses'] += stats['statuses']
        for (k, band), terms in pending.items():
            images[k] += _fused_channels(raster, terms)
    if sparse is not None:
        for k in range(replicates):
            images[k] += sparse[k].result()
    return images


def _fused_channels(raster, terms):
    """One raster call per colour channel over several maps, each map's channel
    weight folded into its vertex power (float32 accumulation spans the maps)."""
    image = None
    for c in range(3):
        rays, triangles, areas, offset = [], [], [], 0
        for term, color in terms:
            if not color[c]:
                continue
            scaled = term.raster_rays.copy()
            scaled[:, 7] *= color[c]
            rays.append(scaled)
            triangles.append(term.triangles + offset)
            areas.append(term.areas)
            offset += len(scaled)
        if not rays:
            continue
        unit = np.zeros(3)
        unit[c] = 1.
        channel = np.asarray(raster(np.concatenate(rays), np.ascontiguousarray(np.concatenate(triangles), np.int32),
                                    np.concatenate(areas), unit), np.float64)
        image = channel if image is None else image + channel
    return 0. if image is None else image


def _background_shared(p, packs, weights, width, height, samples, seed, replicate, gpu, cancel, statistics, stages,
                       max_ray_bytes):
    """The serial background estimator with each pixel's cone geometry computed
    once (cached per origin grid and domain) instead of for every tiled sample.

    Samples come from the same generator sequence, directions from the same pure
    cone map and the PDF is the same 1/omega; transport uses sample blocks and,
    when one origin grid exceeds the ray budget, pixel tiles. Per-pixel sums
    run over samples in order, as the reference's mean does."""
    from . import _core, optics
    from .bokeh import packed_grid
    from .pupil_sampling import cone_directions, domain, sensor_origins
    grid = packed_grid(p).copy()
    grid[12] = 0.  # zero disc radius: the native lookup returns the background wherever the plane is reached
    origins = sensor_origins(p, width, height)  # immutable: its cone geometry is cached
    pixels = len(origins)
    max_rows = int(max_ray_bytes) // 88
    if max_rows < 1:
        raise ValueError('Ray budget must hold at least one background ray')
    blocks = max(1, min(samples, int(max_ray_bytes) // (pixels * 11 * 8)))
    image = np.zeros((height, width, 3))
    for band, wavelength in enumerate(p.wavelengths):
        _check(cancel)
        s = packs[band]
        generator = sample_generator('bokeh_background', seed, replicate, band)
        u, v = generator.random(pixels * samples), generator.random(pixels * samples)
        with stages('geometry', pixels):
            axis, ex, ey, cmin, omega = domain(s).geometry(origins)
            pdf = np.ones(pixels) / omega
        total = np.zeros((pixels, 3))
        unknown = 0
        index = (s[-1, 11] / s[0, 10]) ** 2
        for start in range(0, samples, blocks):
            _check(cancel)
            count = min(blocks, samples - start)
            # If one whole pixel grid cannot fit, tile pixels as well as samples.
            # Global u/v offsets keep the original generator stream unchanged.
            for first in range(0, pixels, max_rows):
                _check(cancel)
                last = min(pixels, first + max_rows)
                part = slice(first, last)
                size = last - first
                directions = np.ascontiguousarray(np.concatenate([
                    cone_directions(axis[part], ex[part], ey[part], cmin[part],
                                    u[(start + b) * pixels + first:(start + b) * pixels + last],
                                    v[(start + b) * pixels + first:(start + b) * pixels + last])
                    for b in range(count)]))
                o = np.ascontiguousarray(np.tile(origins[part], (count, 1)))
                with stages('transport', len(o)):
                    if gpu is not None:
                        rays = gpu.trace_irradiance(p, s, o, directions, float('nan'), wavelength, reverse=True, endpoint=True,
                                                    cancel=cancel)
                    else:
                        rays = optics.system_trace(p, s, o, directions, float('nan'), reverse=True, endpoint=True,
                                                   wavelength=wavelength)[0]
                valid, _, unresolved = strict_outcomes(rays)
                lookup = np.ascontiguousarray(rays[:, :9]).copy()
                lookup[:, 8] = valid
                color = _core.bokeh_colors(lookup, grid)
                factor = index * np.maximum(0, -directions[:, 2]) / np.tile(pdf[part], count)
                value = color * np.where(valid, rays[:, 7] * factor, 0.)[:, None]
                for b in range(count):
                    total[part] += value[b * size:(b + 1) * size]
                unknown += int(np.count_nonzero(unresolved))
                statistics['statuses'] += status_counts(rays)
        image += (total / samples).reshape(height, width, 3) * weights[band]
        statistics['unknown_fraction'].append(float(unknown) / (pixels * samples))
    return image
