"""Uncached device frame timings and raw-image comparisons for the built-in scenes."""
import argparse
import hashlib
import json
from pathlib import Path
from statistics import median
import time

import numpy as np

from studio import frame
from studio.model import Surface, example
from studio.render import GPU


def prepared(p, width, quality):
    # Rebuilding a template generates random surface IDs. Give the aperture
    # stop a stable ID as it also appears outside the surface list in the key.
    stop = next(surface for surface in p.surfaces if surface.uid == p.stop_uid)
    stop.uid = p.stop_uid = 'benchmark-stop'
    return frame.prepare(p, width, round(width * 2 / 3), quality)


def stress_lens(elements):
    """Synthetic long train of weak menisci around the six-element study."""
    p = example('Double Gauss study')
    n = (elements - 6) // 2
    front, rear = [], []
    for i in range(n):
        radius = 260. + 25 * i
        front.extend([Surface(radius, 1.6, 11., 'Crown'), Surface(radius + 5, .6, 11., 'Air')])
        rear.extend([Surface(-radius - 5, 1.6, 11., 'Crown'), Surface(-radius, .6, 11., 'Air')])
    p.surfaces[-1].thickness = .6
    rear[-1].thickness = 0.
    p.surfaces = front + p.surfaces + rear
    p.sensor_distance -= 1.2 * n
    if elements == 12:
        for index, sign in [(2, 1.), (-3, -1.)]:
            s = p.surfaces[index]
            s.kind = 'asphere'
            s.coefficients[:2] = [sign * 2e-7, -sign * 1e-10]
            s.tilt[1] = sign * .15
    p.name = f'{elements}-element benchmark'
    return p


def cases():
    for scene in ('Bokeh lights', 'Flare bench', 'Focus chart', 'Depth study'):
        p = example('Double Gauss study')
        p.preview['scene'] = scene
        if scene == 'Bokeh lights':
            p.sensor_distance += 2
        draft = 192 if scene in ('Bokeh lights', 'Flare bench') else 320
        for quality, widths in [('draft', [draft]), ('fast', [160, 320, 640]),
                                ('regular', [160, 640, 1280] if scene == 'Flare bench' else [160])]:
            for width in widths:
                key = f'{scene.split()[0]}-{quality}-{width}'
                yield key, prepared(p, width, quality)
    for count in (12, 20):
        for scene in ('Flare bench', 'Bokeh lights', 'Focus chart'):
            p = stress_lens(count)
            p.preview['scene'] = scene
            if scene == 'Bokeh lights':
                p.sensor_distance += 2
            draft = 320 if scene == 'Focus chart' else 192
            for quality, width in [('draft', draft), ('fast', 160), ('regular', 160)]:
                key = f'{count}e-{scene.split()[0]}-{quality}-{width}'
                yield key, prepared(p, width, quality)


def run(folder, reference, only):
    folder.mkdir(exist_ok=True, parents=True)
    dll = Path(__file__).resolve().parents[1] / 'studio/lens_gpu.dll'
    digest = hashlib.sha256(dll.read_bytes()).hexdigest()
    gpu = GPU()
    try:
        for key, spec in cases():
            if only and key not in only:
                continue
            # Warm the visibility scene and optics kernels separately.
            expensive = spec.quality == 'regular' and key[:2].isdigit()
            n = 1 if expensive else 21 if spec.quality == 'draft' else 3
            warm = frame.prepare(spec.project, spec.width, spec.height, 'draft') if expensive else spec
            walls = []
            for trial in range(n + 1):
                start = time.perf_counter()
                image, report = frame.render_frame(spec if trial else warm, gpu)
                seconds = time.perf_counter() - start
                if not report['numerical_qualified'] or report['fallback_reason'] or not np.isfinite(image).all():
                    raise RuntimeError(f'{key} failed: {report["unresolved"]}')
                if trial:
                    walls.append(seconds)
                else:
                    warmup = seconds
            row = dict(key=key, frame=spec.key, dll=digest, width=spec.width, height=spec.height,
                       backend=report['backend'], rays=report['rays'], warmup=warmup, walls=walls,
                       seconds=median(walls), camera_lights=report['detail'].get('camera_light_bands'))
            if reference:
                prior = json.loads((reference / (key + '.json')).read_text())
                if prior['frame'] != spec.key:
                    raise RuntimeError('Changed input for ' + key)
                raw = np.load(reference / (key + '.npy'))
                row.update(speedup=prior['seconds'] / row['seconds'],
                           relative_l1=float(np.abs(image - raw).sum() / np.abs(raw).sum()),
                           peak_diff=float(np.abs(image - raw).max() / np.abs(raw).max()))
            np.save(folder / (key + '.npy'), image)
            (folder / (key + '.json')).write_text(json.dumps(row, indent=2))
            print(key, round(row['seconds'], 5), row.get('speedup'), row.get('relative_l1'), flush=True)
    finally:
        gpu.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('folder', type=Path)
    parser.add_argument('--reference', type=Path)
    parser.add_argument('--only', nargs='+')
    args = parser.parse_args()
    run(args.folder, args.reference, args.only)
