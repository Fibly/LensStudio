"""Native camera-node integrals: smooth scene remainders on the production engine.

A camera node is a sensor point. Its value is the integral, over every direction that
reaches the rear surface, of the surround radiance times the sensor cosine, traced in
reverse with the endpoint source contract (flag 8) and the (n_image/n_object)^2
radiance ratio. Directions are parameterized by a disk on a plane in front of the rear
surface that every transmitted ray crosses (bokeh_beam._RearDomain); rays that miss the
lens are ordinary resolved losses. After transport the object-side ray must reach the
scene plane OUTSIDE every object region (the geometric mask of option B: discs of the
bokeh grid, or the chart rectangle); objects themselves are rendered forward with their
full nonnegative radiance, so no signed cancellation is ever formed. Node integrals use
integral-only native maps (no frame, no raster); the node field is integrated over each
pixel box exactly by bokeh_beam.refine_field (biquadratic cells).

A node that needs the full-hemisphere domain (the sensor inside the rear enclosure) is
not served natively: the caller re-renders the whole frame on the CPU with the reason.
"""
import numpy as np


# Scene descriptor version each camera-node mask kind needs (render.GPU.scene_descriptor_version).
MASK_VERSION = {0: 1, 1: 1, 2: 1, 3: 2}


def available(gpu, kind=0):
    return (gpu is not None and getattr(gpu, 'area_integrals', False)
            and getattr(gpu, 'scene_descriptor_version', 0) >= MASK_VERSION[kind])


def _native_settings(settings, witness_count, rim):
    # Integral-only maps refine in launch-plane pseudo units (one unit = the boundary
    # tolerance): position and area criteria are inert, boundary/crossing/sagitta apply.
    return np.array([3., 1e9, settings['power'], 1e30, 1., settings['crossing_fraction'], np.pi, rim, 1.,
                     witness_count, settings['sagitta_ratio'], settings.get('boundary_position_px', .01)])


def camera_field(p, packs, band_weights, radiance, width, height, settings, gpu, cancel, stages, mask, power_bound=1.):
    """(image, report) of radiance x mask over the sensor, with the agreed report fields.

    mask: {'kind': 0 | 1 | 2 | 3, 'point', 'normal', 'b0', 'b1', 'a', 'b'}: kind 1 is the bokeh
    disc grid (a = spacing, b = disc radius; 7 x 5 discs), kind 2 a rectangle (a, b = half
    sizes), kind 3 the plane alone (every ray that reaches it counts)."""
    from scipy.stats import qmc
    from .bokeh_beam import _RearDomain, refine_field
    from .flare_preview import launch_mesh
    from .render import DeviceError
    if not available(gpu, mask['kind']):
        raise DeviceError(f'The CUDA library does not accept camera-node mask kind {mask["kind"]}')
    bands = len(p.wavelengths)
    ratio = np.array([(s[-1, 11] / s[0, 10]) ** 2 for s in packs])
    domain = _RearDomain(packs[0][-1:])
    if not domain.bounded:
        raise ValueError('The rear surface has no bounded clear aperture for native camera nodes')
    grid = int(settings.get('camera_grid', 9))
    rim = 128
    origins, triangles, areas = launch_mesh(grid, 1., 0., rim=rim)
    count = int(settings['background_witnesses'])
    if count:
        uv = qmc.Sobol(2, scramble=True, seed=6197).random_base2(int(np.ceil(np.log2(count))))[:count]
        origins = np.concatenate([origins, np.column_stack([np.sqrt(uv[:, 0]) * np.cos(2 * np.pi * uv[:, 1]),
                                                            np.sqrt(uv[:, 0]) * np.sin(2 * np.pi * uv[:, 1]),
                                                            np.zeros(count)])])
    native = _native_settings(settings, count, rim)
    scale = 1 / float(settings['background_boundary'])
    totals = {'nodes': 0, 'maps': 0, 'traced_rays': 0, 'bisection_rays': 0, 'unknown': 0., 'unresolved': 0,
              'calls': 0, 'retries': 0, 'statuses': np.zeros(13, np.int64)}

    def evaluate(px):
        nodes = np.column_stack([(.5 - px[:, 0] / width) * p.sensor_width, (px[:, 1] / height - .5) * p.sensor_height,
                                 np.full(len(px), p.image_plane())])
        planar, centre, rho = domain.disks(nodes)
        if not planar.all():
            raise ValueError('A camera node needs the full-hemisphere domain (sensor inside the rear enclosure)')
        values = np.zeros((len(nodes), 6))
        for band in range(bands):
            maps = np.zeros((len(nodes), 32))
            maps[:, 0:3], maps[:, 3:5], maps[:, 5], maps[:, 6] = nodes, centre, rho, domain.top
            maps[:, 7] = np.pi * rho ** 2 * ratio[band]
            maps[:, 8] = mask['kind']
            if mask['kind']:
                maps[:, 10:13], maps[:, 13:16] = mask['point'], mask['normal']
                maps[:, 16:19], maps[:, 19:22], maps[:, 22], maps[:, 23] = mask['b0'], mask['b1'], mask['a'], mask['b']
            maps[:, 24], maps[:, 31] = scale, 2
            rows = np.zeros((len(nodes), 44))
            queue = [(b, min(len(nodes), b + int(settings.get('node_batch', 512))))
                     for b in range(0, len(nodes), int(settings.get('node_batch', 512)))]
            while queue:
                b, e = queue.pop(0)
                out = gpu.area_integral_batch(p, origins, triangles, areas, [()] * (e - b), maps[b:e], p.wavelengths[band],
                                              min(12, int(settings.get('levels', settings.get('max_levels', 8)))), native,
                                              cancel, endpoint=True)
                totals['calls'] += 1
                if out is None:
                    if e - b == 1:
                        raise MemoryError('A single camera node exceeds the native workspace')
                    totals['retries'] += 1
                    queue[:0] = [(b, (b + e) // 2), ((b + e) // 2, e)]
                    continue
                rows[b:e] = out
            colour = band_weights[band] * radiance
            values[:, :3] += rows[:, 22, None] * colour
            # Upper bound for unknown direction measure: |d_z|^2 / r^2 <= 1 / h^2 (h: node height above the plane).
            rise = np.maximum(nodes[:, 2] - domain.top, 1e-300)
            values[:, 3:] += (rows[:, 29] * np.pi * rho ** 2 * ratio[band] / rise ** 2 * power_bound)[:, None] * colour
            totals['traced_rays'] += int(rows[:, 26].sum())
            totals['bisection_rays'] += int(rows[:, 31].sum())
            totals['unknown'] += float(rows[:, 29].sum())
            totals['unresolved'] += int(rows[:, 32].sum() + rows[:, 33].sum() + rows[:, 34].sum())
            totals['statuses'] += rows[:, 1:14].sum(0).astype(np.int64)
            totals['maps'] += len(nodes)
        totals['nodes'] += len(nodes)
        return values

    step = settings['background_grid']
    step = int(step) if step else max(1, int(np.ceil(max(width, height) / float(settings['background_cells']))))
    levels = settings['background_levels']
    levels = int(levels) if levels is not None else max(0, int(np.ceil(np.log2(step / float(
        settings['background_min_cell_px'])))))
    field, cells, nodes, unresolved_level = refine_field(evaluate, width, height, step, levels,
                                                         float(settings['background_tolerance']),
                                                         float(settings['background_floor']), cancel, measure=3)
    image = field[..., :3]
    extra = field[..., 3:].sum((0, 1)) * p.sensor_width * p.sensor_height / (width * height)
    return image, {
        'method': 'native integral-only camera nodes (endpoint contract, masked object plane) on an adaptive '
                  'sensor quadtree; exact box integration of biquadratic cells',
        'backend': 'cuda', 'nodes': nodes, 'leaves': int(len(cells)), 'node_spacing_px': step, 'levels': levels,
        'traced_rays': totals['traced_rays'], 'bisection_rays': totals['bisection_rays'],
        'device_calls': totals['calls'], 'batch_retries': totals['retries'],
        'unresolved': {'level': unresolved_level, 'node_integration': totals['unresolved']},
        'unknown_launch_fraction': totals['unknown'] / max(1, totals['maps']),
        'statuses': totals['statuses'].tolist(), 'energy_upper_extra': extra.tolist(), 'mask_kind': mask['kind']}
