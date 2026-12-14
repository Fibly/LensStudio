"""Bounded runs of the experimental pushforward prototypes. Measurement only.

flare  Full-domain control-variate flare (studio.pushforward) for an audit
       flare case: image, mesh and residual components, replicate energies.
bokeh  Forward Bokeh-lights estimate (studio.bokeh_forward) for an audit lens
       case, optionally against the regular reverse render supersampled k x k
       and box-filtered to align the light pixel filter. The prototype background
       still uses pixel centres, as disclosed in its unresolved contract.

Outputs share the audit's identity-checked, resumable, budgeted store. No
tolerance is applied; reports carry raw differences and replicate spreads.
"""
import argparse
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.audit_render_accuracy import (Store, build_case, channel_energy, device_description, identity,  # noqa: E402
                                           input_digest, l1_difference, region_sums, relative, _gpu, CASES)


def box_downsample(image, factor):
    """Mean of each factor x factor block: a pixel-area average of the finer image."""
    height, width = image.shape[0] // factor, image.shape[1] // factor
    return image[:height * factor, :width * factor].reshape(height, factor, width, factor, -1).mean((1, 3))


def flare_unit(project, args, gpu):
    from studio.pushforward import flare_control_variate
    from studio.render_settings import sensor_dimensions
    width, height = sensor_dimensions(project, args.long_edge)
    selected = None
    if args.paths:
        from studio.render import reflection_paths
        parts = [int(x) if x else None for x in args.paths.split(':')]
        paths = reflection_paths(project, int(project.preview.get('reflection_order', 2)),
                                 int(project.preview.get('path_budget', 2048)))
        selected = paths[slice(*parts)] if len(parts) > 1 else paths[parts[0]:parts[0] + 1]
    image, report, parts = flare_control_variate(project, width, height, grid=args.grid, samples=args.samples,
                                                 replicates=args.replicates, seed=args.seed, selected=selected,
                                                 gpu=gpu, components=True, strategy=args.strategy,
                                                 raster=args.raster, surrogate=args.surrogate, levels=args.levels,
                                                 max_ray_bytes=args.max_ray_mib << 20, accumulate=args.accumulate,
                                                 max_sparse_points=args.max_sparse_points)
    return ({'image': image, 'mesh': parts['mesh'], 'residual_mean': np.mean(parts['residual'], 0),
             'replicate_energy': np.array([channel_energy(parts['mesh'] + r, project.sensor_width,
                                                          project.sensor_height) for r in parts['residual']])},
            report)


def bokeh_unit(project, args, gpu):
    from studio.bokeh_forward import bokeh_lights_forward
    from studio.render_settings import sensor_dimensions
    width, height = sensor_dimensions(project, args.long_edge)
    lights = None if not args.lights else [int(i) for i in args.lights.split(',')]
    image, report, parts = bokeh_lights_forward(project, width, height, grid=args.grid,
                                                launch_samples=args.launch_samples,
                                                emitter_samples=args.emitter_samples, replicates=args.replicates,
                                                background_samples=args.background_samples, seed=args.seed,
                                                lights=lights, gpu=gpu, components=True,
                                                strategy=args.strategy, raster=args.raster,
                                                max_ray_bytes=args.max_ray_mib << 20, accumulate=args.accumulate,
                                                max_sparse_points=args.max_sparse_points)
    arrays = {'image': image, 'background': np.mean(parts['background'], 0), 'lights': np.mean(parts['lights'], 0),
              'replicate_energy': np.array([channel_energy(b + li, project.sensor_width, project.sensor_height)
                                            for b, li in zip(parts['background'], parts['lights'])])}
    if args.compare_supersample:
        from scripts.audit_render_accuracy import lens_regular_batch
        from studio.render import balanced_sample_budget
        k = args.compare_supersample
        samples = args.regular_samples or balanced_sample_budget(project)
        bands = len(project.wavelengths)
        samples = -(-samples // bands) * bands
        regular, meta = lens_regular_batch(project, width * k, height * k, 0, samples, gpu)
        reverse = box_downsample(regular['image'], k)
        sw, sh = project.sensor_width, project.sensor_height
        forward_energy = channel_energy(image, sw, sh)
        reverse_energy = channel_energy(reverse, sw, sh)
        arrays['reverse_box_filtered'] = reverse
        report['comparison'] = {
            'reverse_samples_per_fine_pixel': samples, 'supersample': k, 'reverse_status': meta,
            'forward_energy': forward_energy, 'reverse_energy': reverse_energy,
            'energy_relative': relative(forward_energy, reverse_energy),
            'region_relative': relative(region_sums(image), region_sums(reverse)),
            'l1_relative': l1_difference(image, reverse) / float(np.abs(reverse).sum()),
            'note': 'Reverse is a finite-sample regular render with its own noise; no tolerance is applied.'}
    return arrays, report


def _overrides(pairs):
    """--setting key=value pairs as beam overrides (numbers where they parse)."""
    result = {}
    for pair in pairs or []:
        key, _, value = pair.partition('=')
        if not key or not value:
            raise SystemExit(f'Settings are key=value pairs, not {pair!r}')
        try:
            result[key] = int(value)
        except ValueError:
            try:
                result[key] = float(value)
            except ValueError:
                result[key] = value
    return result


def _selected_paths(project, text):
    if not text:
        return None
    from studio.render import reflection_paths
    parts = [int(x) if x else None for x in text.split(':')]
    paths = reflection_paths(project, int(project.preview.get('reflection_order', 2)),
                             int(project.preview.get('path_budget', 2048)))
    return paths[slice(*parts)] if len(parts) > 1 else paths[parts[0]:parts[0] + 1]


def beam_flare_unit(project, args, gpu):
    from studio.beam import flare_beam
    from studio.render_settings import sensor_dimensions
    width, height = sensor_dimensions(project, args.long_edge)
    image, report = flare_beam(project, width, height, quality=args.quality, grid=args.grid,
                               selected=_selected_paths(project, args.paths), seed=args.seed, gpu=gpu,
                               raster=args.raster, **_overrides(args.setting))
    return {'image': image}, report


def beam_bokeh_unit(project, args, gpu):
    from studio.bokeh_beam import bokeh_beam
    from studio.render_settings import sensor_dimensions
    width, height = sensor_dimensions(project, args.long_edge)
    lights = None if not args.lights else [int(i) for i in args.lights.split(',')]
    image, report, parts = bokeh_beam(project, width, height, quality=args.quality, grid=args.grid, lights=lights,
                                      seed=args.seed, gpu=gpu, raster=args.raster, components=True,
                                      **_overrides(args.setting))
    arrays = {'image': image, 'lights': parts['lights'], 'background': parts['background']}
    if args.compare_supersample:
        from scripts.audit_render_accuracy import lens_regular_batch
        from studio.render import balanced_sample_budget
        k = args.compare_supersample
        bands = len(project.wavelengths)
        samples = -(-(args.regular_samples or balanced_sample_budget(project)) // bands) * bands
        regular, meta = lens_regular_batch(project, width * k, height * k, 0, samples, gpu)
        reverse = box_downsample(regular['image'], k)
        arrays['reverse_box_filtered'] = reverse
        report['comparison'] = {
            'reverse_samples_per_fine_pixel': samples, 'supersample': k, 'reverse_status': meta,
            'energy_relative': relative(channel_energy(image, project.sensor_width, project.sensor_height),
                                        channel_energy(reverse, project.sensor_width, project.sensor_height)),
            'l1_relative': l1_difference(image, reverse) / float(np.abs(reverse).sum()),
            'note': 'The reverse render averages k x k pixel-centre samples per pixel: a finite approximation of '
                    'the box response, with its own sampling noise. No tolerance is applied.'}
    return arrays, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    commands = parser.add_subparsers(dest='command', required=True)
    for name in ('flare', 'bokeh'):
        sub = commands.add_parser(name)
        sub.add_argument('--output', required=True, type=Path)
        sub.add_argument('--case', required=True, choices=CASES)
        sub.add_argument('--backend', choices=('cpu', 'cuda'), default='cpu')
        sub.add_argument('--long-edge', type=int, default=160)
        sub.add_argument('--grid', type=int)
        sub.add_argument('--replicates', type=int, default=4)
        sub.add_argument('--seed', type=int, default=0)
        sub.add_argument('--max-output-mib', type=int, default=128)
        sub.add_argument('--strategy', choices=('batched', 'serial'), default='batched',
                         help='Shared transport calls, or the serial reference')
        sub.add_argument('--raster', choices=('per_map', 'fused'), default='per_map',
                         help='One raster call per map (bit-identical to serial), or fused calls')
        sub.add_argument('--max-ray-mib', type=int, default=128, help='Host ray buffer bound per batched chunk')
        sub.add_argument('--accumulate', choices=('dense', 'sparse'), default='dense',
                         help='Dense image per map (reference order), or sparse deposits reduced per replicate')
        sub.add_argument('--max-sparse-points', type=int, default=1 << 22,
                         help='Sparse deposits buffered before an FP64 reduction')
    commands.choices['flare'].add_argument('--samples', type=int, default=4096)
    commands.choices['flare'].add_argument('--paths', help='Python slice of enumerated paths (default: all)')
    commands.choices['flare'].add_argument('--surrogate', choices=('uniform', 'refined'), default='uniform')
    commands.choices['flare'].add_argument('--levels', type=int, default=2, help='Refinement levels (refined surrogate)')
    bokeh = commands.choices['bokeh']
    bokeh.add_argument('--launch-samples', type=int, default=256)
    bokeh.add_argument('--emitter-samples', type=int, default=4)
    bokeh.add_argument('--background-samples', type=int, default=16)
    bokeh.add_argument('--lights', help='Comma-separated light indices (default: all 35)')
    bokeh.add_argument('--compare-supersample', type=int, default=0,
                       help='Also render the regular reverse image at k x k and box-filter it (0: off)')
    bokeh.add_argument('--regular-samples', type=int, help='Reverse samples per fine pixel (default: project budget)')
    for name in ('beam-flare', 'beam-bokeh'):
        sub = commands.add_parser(name, help='Adaptive area-beam renderer (studio.beam / studio.bokeh_beam)')
        sub.add_argument('--output', required=True, type=Path)
        sub.add_argument('--case', required=True, choices=CASES)
        sub.add_argument('--backend', choices=('cpu', 'cuda'), default='cpu')
        sub.add_argument('--long-edge', type=int, default=160)
        sub.add_argument('--quality', choices=('fast', 'regular'), default='regular')
        sub.add_argument('--grid', type=int)
        sub.add_argument('--seed', type=int, default=0, help='Witness sequence seed')
        sub.add_argument('--raster', choices=('per_map', 'fused'), default='fused')
        sub.add_argument('--setting', action='append', help='Tolerance override key=value (repeatable)')
        sub.add_argument('--max-output-mib', type=int, default=128)
    commands.choices['beam-flare'].add_argument('--paths', help='Python slice of enumerated paths (default: all)')
    beam_bokeh = commands.choices['beam-bokeh']
    beam_bokeh.add_argument('--lights', help='Comma-separated light indices (default: all 35)')
    beam_bokeh.add_argument('--compare-supersample', type=int, default=0,
                            help='Also render the regular reverse image at k x k and box-filter it (0: off)')
    beam_bokeh.add_argument('--regular-samples', type=int, help='Reverse samples per fine pixel')
    args = parser.parse_args(argv)
    args.grid = args.grid or (33 if args.command == 'flare' else 9 if args.command == 'beam-bokeh' else 17)
    kind, project = build_case(args.case)
    if (args.command in ('flare', 'beam-flare')) != (kind == 'flare'):
        raise SystemExit(f'{args.case} is a {kind} case')
    if args.command in ('bokeh', 'beam-bokeh') and project.preview['scene'] != 'Bokeh lights':
        raise SystemExit('The bokeh prototype requires a Bokeh lights case, such as gauss_bokeh')
    if args.command in ('bokeh', 'beam-bokeh') and args.lights and args.compare_supersample:
        raise SystemExit('The reverse comparison requires all 35 lights; omit --lights or disable comparison')
    store = Store(args.output, identity(), args.max_output_mib << 20)
    gpu = _gpu(args.backend)
    try:
        params = {**{k: v for k, v in vars(args).items() if k not in ('output', 'max_output_mib', 'backend')},
                  'input': input_digest(project), 'device': device_description(gpu)}
        compute = {'flare': flare_unit, 'bokeh': bokeh_unit, 'beam-flare': beam_flare_unit,
                   'beam-bokeh': beam_bokeh_unit}[args.command]
        arrays, report = store.unit(args.case, {'kind': 'prototype_' + args.command, **params},
                                    lambda: compute(project, args, gpu))
        store.write_json(f'{args.command}-{args.case}.json', {'identity': store.identity, 'settings': params,
                                                               'report': report,
                                                               'units_computed': store.computed})
    finally:
        if gpu is not None:
            gpu.close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
