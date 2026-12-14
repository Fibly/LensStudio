"""Complete-frame contract between the scientific renderers and the preview service.

prepare(project, width, height, quality) validates everything a render needs
(strict render_project: an enabled model with invalid data raises ModelDataError
here, before any cache lookup) and returns a Prepared value with a stable
computational cache key. One-use motion drafts omit the key and bypass
the cache. render_frame(prepared, device, cancel) renders one
deterministic complete frame and returns (image, report). Nothing partial is
ever returned: cancellation raises InterruptedError.

Completion and qualification are separate. report['complete'] is True for every
returned frame (the estimator finished its deterministic work); scientific
status is report['numerical_qualified'] (no unknown launch measure, nothing
left unresolved) and report['qualified'] (always False: physical qualification
needs independent evidence). GPU errors propagate to the caller. Imported camera subjects use
the OptiX mesh renderer.
"""
import hashlib
import json
import time
from dataclasses import dataclass

import numpy as np

QUALITIES = ('draft', 'fast', 'regular')
ROUTES = {'Flare bench': 'flare', 'Bokeh lights': 'bokeh', 'Focus chart': 'camera', 'Depth study': 'camera'}
CONTRACT = 4


class UnsupportedScene(ValueError):
    """The frame contract does not serve this scene yet."""


@dataclass(frozen=True)
class Prepared:
    project: object      # validated private copy (render_project); never the caller's object
    width: int
    height: int
    quality: str
    route: str
    key: str | None       # None for transient frames, which never enter the frame cache
    selected: tuple = None  # flare: the selected reflection paths (tuples), or None for every enumerated path
    motion: bool = False


PATH_FIELDS = ('path', 'energy', 'centroid_mm', 'bounds_mm', 'valid_rays', 'unknown_launch_fraction')


def supports(project):
    """Flare ignores a remembered imported subject; built-in camera scenes require
    no imported subject so imported geometry keeps its existing renderer."""
    scene = project.preview.get('scene')
    return scene == 'Flare bench' or (scene in ROUTES and not project.preview.get('scene_path'))


def prepare(project, width, height, quality='fast', selected=None, *, motion=False):
    """selected (flare only): reflection paths to render, validated here and keyed; None
    renders every enumerated path. An empty selection is refused. Only
    unselected flare drafts may use the approximate motion estimator."""
    from .analysis_runs import serial
    from .fingerprints import computational_document
    from .optical_layout import ABI_VERSION
    from .physical_models import render_project
    from .render import render_dimensions
    from .runtime import VERSION
    if quality not in QUALITIES:
        raise ValueError('Quality must be draft, fast or regular')
    render_dimensions(width, height)
    if not supports(project):
        raise UnsupportedScene(f"The {project.preview.get('scene')} scene is not served by the frame renderer yet")
    validated, _ = render_project(project)
    route = ROUTES[validated.preview['scene']]
    if motion:
        if quality != 'draft' or route != 'flare' or selected is not None:
            raise ValueError('Live flare motion requires an unselected draft')
        return Prepared(validated, int(width), int(height), quality, route, None, motion=True)
    if selected is not None:
        from .render import validate_path
        if route != 'flare':
            raise ValueError('A path selection applies to the flare scene only')
        selected = tuple(tuple(path) for path in selected)
        if not selected:
            raise ValueError('Select at least one reflection path')
        for path in selected:
            validate_path(validated, path)
        selected = tuple(tuple(int(i) for i in path) for path in selected)
        limit = int(validated.preview.get('path_budget', 2048))
        if len(selected) > limit:
            raise ValueError(f'{len(selected)} selected reflection paths exceed the {limit}-path budget')
    document = computational_document(validated, scene=True)
    for surface in document.get('surfaces', []):
        surface.pop('uid', None)  # identity labels, not computational inputs
    data = {'contract': CONTRACT, 'prescription': document, 'route': route,
            'width': int(width), 'height': int(height), 'quality': quality, 'version': VERSION, 'abi': ABI_VERSION,
            'selected': None if selected is None else [list(path) for path in selected]}
    key = hashlib.sha256(json.dumps(serial(data), sort_keys=True, allow_nan=False).encode()).hexdigest()
    return Prepared(validated, int(width), int(height), quality, route, key, selected)


def render_imported(project, scene, width, height, samples, device, cancel):
    from .physical_models import render_project
    from .render import DeviceError, render_dimensions
    render_dimensions(width, height)
    if scene is None:
        raise DeviceError('Load the imported subject before rendering.')
    validated, _ = render_project(project)
    prepared = Prepared(validated, width, height, 'regular', 'mesh', None)
    return render_frame(prepared, device, cancel, scene=scene, samples=samples)


def render_frame(prepared, device=None, cancel=None, *, scene=None, samples=None):
    """One complete frame: (image float64 HxWx3, report)."""
    from .render import DeviceError
    start = time.perf_counter()
    if cancel is not None and cancel.is_set():
        raise InterruptedError('Frame cancelled')
    if device is None:
        raise DeviceError('Rendering requires an NVIDIA GPU. Check the driver and restart Lens Studio without --cpu.')
    if scene is None:
        image, detail = device.complete_frame(prepared, cancel)
    else:
        image, detail = device.complete_frame(prepared, cancel, scene=scene, samples=samples)
    rays = detail['traced_rays']
    interval = detail['energy_interval']
    per_path = detail.get('per_path')
    report = {
        'contract': CONTRACT, 'key': prepared.key, 'complete': True, 'completion': 'complete',
        'route': prepared.route, 'estimator': detail['estimator'], 'quality': prepared.quality,
        'width': prepared.width, 'height': prepared.height,
        'elapsed_ms': (time.perf_counter() - start) * 1e3, 'rays': int(rays), 'backend': detail['backend'],
        'fallback_reason': detail.get('fallback_reason'), 'device_failed': bool(detail.get('device_failed')),
        'energy_interval': interval, 'unresolved': detail.get('unresolved', {}),
        'numerical_qualified': bool(detail.get('numerical_qualified')), 'qualified': False,
        'pixel_response': detail.get('pixel_response'), 'per_path': per_path,
        'model_warnings': detail.get('model_warnings', []), 'detail': detail,
    }
    if 'source' in detail:
        report['source'] = detail['source']
    if scene is not None:
        report['sample_count'] = detail['samples_per_pixel_per_band'] * len(prepared.project.wavelengths)
        report['numerical'] = detail['unresolved']['unknown_transport']
    return np.asarray(image, float), report
