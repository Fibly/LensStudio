"""Offline flare audit on the original native resident footprint machinery.

Every enumerated (or selected) reflection path and band is a map from the
launch disk to the sensor. The launch mesh (a pupil lattice and a dense rim)
and optical states stay on the device; the host maintains mesh indices. The
versioned native extension (flare_production_v2_context_gpu):
  - subdivides a triangle while its edge midpoints depart from the affine
    prediction by more than position_px, or its power from linear by more than
    the relative power tolerance (all vertices transmitted), or while a boundary
    triangle's launch diameter times its observed sensor stretch exceeds
    boundary_px. Folds and independent witness disagreements also refine.
    Every terminal leaf is checked at the level limit; unresolved work is reported;
  - incorporates split edge points in adjacent faces and retains tested
    midpoints in the final mixed-validity geometry;
  - clips each boundary triangle (transmitted and resolved-loss vertices) along
    crossings bisected on the device to crossing_fraction of their edge: the
    crossing's launch point is the bracket midpoint and its ray is the
    transmitting end's; independent normal probes refine boundary curvature;
  - excludes triangles touching an unknown outcome and reports their launch
    measure, which bounds energy_interval with the passive transport bound;
  - adds the exact circular segments between the rim polygon and the disk;
  - rasterizes every triangle with the pixel-area (box) response.
The physics is the native path trace with every enabled model (render_project).
A device failure re-renders the whole frame on the CPU with studio.beam (the
same physics, a different numerical estimator), keeping the original reason.

Crossings and curved-boundary vertices are finite root estimates. A finite
witness cohort cannot prove the absence of unseen support or topology. This
route's numerical status is separate from independent physical qualification.
"""
import time
from contextlib import nullcontext

import numpy as np

# Integration budgets. Final accuracy and matched-quality performance are checked
# independently; witness silence alone never qualifies an optical model.
PRESETS = {
    'fast': {'grid': 33, 'levels': 10, 'position_px': .25, 'power': .025, 'area_px2': .2, 'boundary_px': 2.,
             'crossing_fraction': 1e-3, 'sagitta_ratio': .01, 'boundary_position_px': .01,
             'witnesses': 1024, 'witness_passes': 1},
    'regular': {'grid': 49, 'levels': 12, 'position_px': .05, 'power': .005, 'area_px2': .05, 'boundary_px': 1.,
                'crossing_fraction': 1e-4, 'sagitta_ratio': .003, 'boundary_position_px': .002,
                'witnesses': 2048, 'witness_passes': 2},
}
COMMON = {'path_batch': 16}


def settings_for(quality, **overrides):
    if quality not in PRESETS:
        raise ValueError('Quality must be fast or regular')
    settings = {**PRESETS[quality], **COMMON, **overrides}
    unknown = set(settings) - set(PRESETS['regular']) - set(COMMON)
    if unknown:
        raise ValueError('Unknown native flare setting: ' + ', '.join(sorted(unknown)))
    return settings


def available(gpu):
    return gpu is not None and getattr(gpu, 'production_flare', False)


def native_flare(project, width, height, *, quality='fast', gpu=None, cancel=None, selected=None, **overrides):
    """(image, report) for every enumerated or selected path; see the module notes."""
    from .beam import flare_beam
    from .render import DeviceError
    settings = settings_for(quality, **overrides)
    if not available(gpu):
        image, report = flare_beam(project, width, height, quality=quality, selected=selected, cancel=cancel)
        report['fallback_reason'] = report.get('fallback_reason') or ('No CUDA device' if gpu is None else
                                                                      'The CUDA library has no production flare route')
        return image, report
    try:
        # The resident frame spans native calls; another user of this context
        # must not clear or append to it between a batch and final readback.
        with getattr(gpu, 'lock', nullcontext()):
            image, report = _render(project, width, height, quality, settings, gpu, cancel, selected)
            # Stretched edges can hit the depth cap and clipped corners
            # can lack a bracket. Halve the initial spacing once, keeping
            # every tolerance and the independent witnesses unchanged.
            # Explicit audit settings must always run exactly as requested.
            limits = report['limit_detail']
            if overrides or not (limits['levels'] or limits['boundary_bracket']):
                return image, report
            finer = dict(settings, grid=2 * (settings['grid'] - 1) + 1)
            paths = [row['path'] for row in report['per_path']]
            try:
                refined, result = _render(project, width, height, quality, finer, gpu, cancel, paths)
            except MemoryError as error:
                report['refinement_error'] = str(error)
                return image, report
            result['initial_pass'] = {key: report[key] for key in (
                'grid', 'limit_detail', 'unresolved', 'elapsed_ms', 'traced_rays', 'device_calls')}
            for key in ('elapsed_ms', 'traced_rays', 'bisection_rays', 'device_calls', 'batch_retries'):
                result[key] += report[key]
            return refined, result
    except (RuntimeError, MemoryError) as error:
        if isinstance(error, InterruptedError):
            raise
        image, report = flare_beam(project, width, height, quality=quality, selected=selected, cancel=cancel)
        report.update(fallback_reason=str(error), device_failed=isinstance(error, DeviceError))
        return image, report


def _render(project, width, height, quality, settings, gpu, cancel, selected):
    from .flare_preview import launch_mesh
    from .physical_models import render_project, source_power_bound
    from .render import reflection_paths, render_dimensions, spectral_weights, validate_path
    start = time.perf_counter()
    render_dimensions(width, height)
    p, warnings = render_project(project)
    order = int(p.preview.get('reflection_order', 2))
    limit = int(p.preview.get('path_budget', 2048))
    paths = reflection_paths(p, order, limit) if selected is None else [tuple(path) for path in selected]
    for path in paths:
        validate_path(p, path)
    radius = p.surfaces[0].aperture
    z = p.positions()[0] - max(20., radius)
    grid = int(settings['grid'])
    rim = max(256, grid * 8, int(np.ceil(8 * np.sqrt(max(width, height)))))
    origins, triangles, areas = launch_mesh(grid, radius, z, rim=rim)
    from scipy.stats import qmc
    witnesses = []
    for index in range(int(settings['witness_passes'])):
        count = int(settings['witnesses'])
        uv = qmc.Sobol(2, scramble=True, seed=7613 + 3571 * index).random_base2(int(np.ceil(np.log2(max(1, count)))))[:count]
        r = radius * np.sqrt(uv[:, 0])
        angle = 2 * np.pi * uv[:, 1]
        witnesses.append(np.column_stack([r * np.cos(angle), r * np.sin(angle), np.full(count, z)]))
    witness_points = np.concatenate(witnesses) if witnesses else np.empty((0, 3))
    origins = np.concatenate([origins, witness_points])
    native = np.array([2., settings['position_px'], settings['power'], settings['area_px2'], settings['boundary_px'],
                       settings['crossing_fraction'], np.pi * radius * radius, rim, radius, len(witness_points),
                       settings['sagitta_ratio'], settings['boundary_position_px']])
    bands = len(p.wavelengths)
    colors = spectral_weights(p.wavelengths) / bands
    rows = np.zeros((len(paths), bands, 40))
    calls = retries = 0
    first = True
    for band, wavelength in enumerate(p.wavelengths):
        queue = [(begin, min(len(paths), begin + int(settings['path_batch'])))
                 for begin in range(0, len(paths), int(settings['path_batch']))]
        while queue:
            if cancel is not None and cancel.is_set():
                raise InterruptedError('Flare cancelled')
            begin, end = queue.pop(0)
            out = gpu.flare_production(p, origins, triangles, areas, paths[begin:end], wavelength, width, height,
                                       colors[band], int(settings['levels']), native, first, cancel)
            calls += 1
            if out is None:
                # Bounded device workspace: nothing was rasterized; split the batch.
                if end - begin == 1:
                    raise MemoryError('A single flare path exceeds the native workspace')
                retries += 1
                middle = (begin + end) // 2
                queue[:0] = [(begin, middle), (middle, end)]
                continue
            rows[begin:end, band] = out
            first = False
    image = np.asarray(gpu.frame_read(width, height), float) if paths else np.zeros((height, width, 3))
    pixel = p.sensor_width * p.sensor_height / (width * height)
    energy = image.sum((0, 1)) * pixel
    bound = source_power_bound(p, (order + 2) * len(p.surfaces) + 4)
    unknown = rows[:, :, 29]
    upper = energy + bound * (unknown[:, :, None] * colors[None]).sum((0, 1))
    statuses = rows[:, :, 1:14].sum((0, 1)).astype(np.int64)
    per_path = []
    for index, path in enumerate(paths):
        r = rows[index]
        weight = r[:, 22]
        lit = weight > 0
        centroid = (r[lit, 15] * weight[lit]).sum() / weight[lit].sum() if lit.any() else None
        centroid_y = (r[lit, 16] * weight[lit]).sum() / weight[lit].sum() if lit.any() else None
        per_path.append({
            'path': list(path), 'energy': (r[:, 14:15] * colors).sum(0).tolist(),
            'centroid_mm': None if centroid is None else [float(centroid), float(centroid_y)],
            'bounds_mm': [float(r[lit, 17].min()), float(r[lit, 18].max()), float(r[lit, 19].min()),
                          float(r[lit, 20].max())] if lit.any() else None,
            'valid_rays': int(r[:, 21].sum()), 'unknown_launch_fraction': float(r[:, 29].mean())})
    closed = bool(np.all(unknown == 0))
    unresolved = {'unknown_triangles': int(np.count_nonzero(unknown)),
                  'refinement_limit': int(rows[:, :, 32].sum()),
                  'witness': int(rows[:, :, 33].sum()), 'outside_mesh_witnesses': int(rows[:, :, 34].sum())}
    report = {
        'estimator': 'native_area_flare', 'experimental': False, 'estimate': True, 'quality': quality,
        'settings': settings, 'paths': len(paths), 'bands': bands, 'grid': grid, 'rim': rim,
        'integration_criteria': {'mapped_area_variation': 4 * settings['power'],
                                 'curvature_depth_limit': min(14, max(12, settings['levels']+2)),
                                 'compact_footprint_px': settings['boundary_position_px'],
                                 'retained_geometry': 'four tested subtriangles per accepted leaf'},
        'pixel_response': 'box (pixel-area average)', 'backend': 'cuda', 'fallback_reason': None,
        'accumulation': 'FP64 footprints and resident frame; FP32 final readback',
        'device_failed': False, 'energy': energy.tolist(),
        'energy_interval': {'lower': energy.tolist(), 'upper': upper.tolist(), 'closed': closed,
                            'upper_basis': 'unknown launch measure x source radiance x passive transport bound '
                                           f'({bound:.9g} per unit launch measure)'},
        'unknown_launch_fraction': float(unknown.sum() / max(unknown.size, 1)),
        'unresolved': unresolved,
        'limit_detail': {'levels': int(rows[:, :, 36].sum()), 'boundary_bracket': int(rows[:, :, 37].sum()),
                         'curvature_depth': int(rows[:, :, 38].sum()),
                         'reason_bits': int(np.bitwise_or.reduce(rows[:, :, 39].astype(np.int64).ravel(), initial=0))},
        'root_resolution': {'launch_measure_sum': float(rows[:, :, 24].sum()),
                            'energy_upper_error': (bound * (rows[:, :, 24, None] * colors[None]).sum((0, 1))).tolist(),
                            'scope': 'Local endpoint root-placement uncertainty; excludes unseen topology, '
                                     'interpolation and optical-model error.'},
        'numerical_qualified': closed and not any(unresolved.values()), 'qualified': False, 'sampling_qualified': None,
        'traced_rays': int(rows[:, :, 26].sum()), 'bisection_rays': int(rows[:, :, 31].sum()),
        'clipped_triangles': int(rows[:, :, 30].sum()), 'split_triangles': int(rows[:, :, 27].sum()),
        'triangles': int(rows[:, :, 25].sum()), 'statuses': statuses.tolist(), 'device_calls': calls,
        'batch_retries': retries, 'negative_pixels': int(np.count_nonzero(image < 0)),
        'witness_passes': [{'points_per_map': int(settings['witnesses']), 'seed': 7613 + 3571 * index}
                           for index in range(int(settings['witness_passes']))],
        'model_warnings': warnings, 'per_path': per_path, 'elapsed_ms': (time.perf_counter() - start) * 1e3,
        'limits': 'Boundary roots and sagitta are finite bisection estimates. Every terminal refinement and '
                  'curvature limit is checked. Finite independent launch witnesses cannot prove that no '
                  'unseen feature exists; optical-model validation needs independent reference evidence.',
        'target': 'Geometric transport of the native path trace and enabled physical models; numerical '
                  'integration error, not optical-model validation.',
        'intensity_units': 'relative_irradiance',
    }
    return image, report
