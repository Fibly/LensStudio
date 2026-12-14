"""Immutable preview inputs; native engines never access presentation widgets."""

from collections import OrderedDict
import copy
import threading
import time

import numpy as np
from ..contracts import ProjectSnapshot

# Scale the live pixel grid only. Keep every path and wavelength.
DRAFT_BUDGET_MS = 31.
FLARE_DRAFT_GRIDS = (17, 13, 9)


def flare_metrics(report):
    """Compact measured path values for the inspector; absent measurements stay absent."""
    rows = report.get('detail', report).get('per_path', [])
    metrics = []
    for row in rows:
        rgb = row.get('energy')
        metrics.append({'path': tuple(row['path']),
                        'energy': None if rgb is None else float(sum(rgb)),
                        'energy_rgb': True, 'valid_rays': row.get('valid_rays'),
                        'bounds_mm': row.get('bounds_mm'), 'centroid_mm': row.get('centroid_mm')})
    return metrics


class FlareDraftGrids:
    """Per lens structure, the finest flare draft grid the measured drafts allow."""
    def __init__(self):
        self.states = {}

    def _state(self, key):
        state = self.states.get(key)
        if state is None:
            if len(self.states) >= 32: self.states.pop(next(iter(self.states)))
            state = self.states[key] = {'index': 0, 'seen': 0, 'slow': 0, 'fast': 0, 'missed': set()}
        return state

    def grid(self, key):
        return FLARE_DRAFT_GRIDS[self._state(key)['index']]

    def record(self, key, report):
        state = self._state(key); state['seen'] += 1
        # The first drafts at a grid include one-time path plans and graph capture.
        if state['seen'] <= 2: return
        elapsed = float(report['elapsed_ms']); index = state['index']
        if elapsed > DRAFT_BUDGET_MS:
            state['slow'] += 1; state['fast'] = 0
            if state['slow'] >= 3 and index < len(FLARE_DRAFT_GRIDS) - 1:
                # A grid that missed the budget is not tried again for this lens.
                state['missed'].add(index); self._move(state, index + 1)
            return
        state['slow'] = 0
        if not index or index - 1 in state['missed']: return
        # The trace and raster grow with the grid's area; preparation stays.
        # Without a measured trace (CPU frames), the whole draft is scaled.
        stages = report.get('stage_timings', {})
        trace = float(stages.get('trace_ms') or elapsed) + float(stages.get('raster_ms') or 0)
        ratio = (FLARE_DRAFT_GRIDS[index - 1] / FLARE_DRAFT_GRIDS[index]) ** 2
        if elapsed - trace + trace * ratio <= DRAFT_BUDGET_MS * .8:
            state['fast'] += 1
            if state['fast'] >= 12: self._move(state, index - 1)
        else:
            state['fast'] = 0

    @staticmethod
    def _move(state, index):
        state.update(index=index, seen=0, slow=0, fast=0)


class PreviewService:
    def __init__(self):
        from ..bokeh import PointBundleCache
        self.flare_grids = FlareDraftGrids()
        self.bokeh = PointBundleCache()
        self.frame_entries = OrderedDict()
        self.frame_bytes = 0
        self.frame_limit = 64 << 20
        self.frame_lock = threading.RLock()

    def close(self):
        # Subscribers have left when the window jobs drain. Join the shared
        # transport workers before destroying their native/GPU owners.
        self.bokeh.close()
        with self.frame_lock:
            self.frame_entries.clear()
            self.frame_bytes = 0

    def _complete_frame(self, project, width, height, quality, gpu, cancel, selected=None, *, motion=False):
        """Validate before cache reuse, and publish only a complete current frame."""
        from .. import frame
        start = time.perf_counter()
        if cancel.is_set():
            raise InterruptedError('Preview cancelled')
        paths = None if selected is None else tuple(tuple(path) for path in selected)
        if paths is not None:
            from ..render import validate_path
            for path in paths:
                validate_path(project, path)
        prepared = frame.prepare(project, width, height, quality, selected=paths, motion=motion)
        device = gpu
        key = (prepared.key, id(device) if device is not None else None)
        with self.frame_lock:
            stored = None if motion else self.frame_entries.pop(key, None)
            if stored is not None:
                self.frame_entries[key] = stored
                if cancel.is_set():
                    raise InterruptedError('Preview cancelled')
                image, report = stored
                report = copy.deepcopy(report)
                report.update(frame_cache_hit=True, cache_hit=True,
                              elapsed_ms=(time.perf_counter()-start)*1000)
                return (image, report), None, report.get('fallback_reason')
        image, report = frame.render_frame(prepared, device=device, cancel=cancel)
        if cancel.is_set():
            raise InterruptedError('Preview cancelled')
        if report.get('complete') is not True:
            raise RuntimeError('The renderer did not complete the requested frame')
        image = np.asarray(image)
        if image.shape != (height, width, 3) or not np.isfinite(image).all():
            raise RuntimeError('The renderer returned an invalid complete frame')
        if not image.flags.owndata:
            image = image.copy()  # do not pin or expose a larger/reusable native allocation
        image.setflags(write=False)
        report = dict(report) if motion else copy.deepcopy(report)
        report.update(frame_cache_hit=False, cache_hit=False, work='complete_frame', frames=1,
                      estimate=report.get('estimate', True),
                      render_elapsed_ms=report.get('elapsed_ms', (time.perf_counter()-start)*1000),
                      elapsed_ms=(time.perf_counter()-start)*1000)
        report.pop('sample_count', None)
        if report.get('device_failed') or report.get('fallback_reason'):
            from ..render import DeviceError
            raise DeviceError(report.get('fallback_reason') or 'GPU render failed')
        if not motion and image.nbytes <= self.frame_limit:
            with self.frame_lock:
                previous = self.frame_entries.pop(key, None)
                if previous is not None:
                    self.frame_bytes -= previous[0].nbytes
                while self.frame_entries and self.frame_bytes + image.nbytes > self.frame_limit:
                    _, old = self.frame_entries.popitem(last=False)
                    self.frame_bytes -= old[0].nbytes
                self.frame_entries[key] = image, copy.deepcopy(report)
                self.frame_bytes += image.nbytes
        return (image, report), None, None

    def render(
        self,
        snapshot: ProjectSnapshot,
        width: int,
        height: int,
        sample: int,
        cancel,
        *,
        fast=False,
        gpu=None,
        scene=None,
        sample_budget=None,
        selected=None,
    ):
        from ..frame import render_imported
        from ..render import balanced_sample_budget

        project = snapshot.project(calculation=True)

        from ..render_settings import complete_frame_scene
        if complete_frame_scene(project) and (scene is None or project.preview.get('scene') == 'Flare bench'):
            result, failed, reason = self._complete_frame(project, width, height, 'fast' if fast else 'regular',
                                                          gpu, cancel, selected)
            self._describe(result, project, snapshot, sample)
            return result, failed, reason

        if cancel.is_set():
            raise InterruptedError('Preview cancelled')
        budget = balanced_sample_budget(project) if sample_budget is None else sample_budget
        result = render_imported(project, scene, width, height, budget, gpu, cancel)
        self._describe(result, project, snapshot, sample)
        return result, None, None

    @staticmethod
    def _describe(result, project, snapshot, sample):
        report = result[1]
        report['requested_backend'] = 'cuda'
        report['generation'] = {'session_id': snapshot.session_id, 'revision': snapshot.revision,
                                'scene_fingerprint': snapshot.scene_fingerprint, 'sample': sample}
        report['physical_coordinates'] = {'units': 'mm', 'sensor_size': [project.sensor_width, project.sensor_height],
                                          'plane_z': project.image_plane(), 'x': 'right to left in image',
                                          'y': 'top to bottom in image'}
        report['sampling'] = {'method': report.get('estimator', report.get('method', report.get('sampler'))),
                              'rays': report.get('rays', report.get('calibration_rays')),
                              'qualified': report.get('sampling_qualified')}

    def draft(
        self, snapshot: ProjectSnapshot, width: int, height: int, cancel, *, fast=False, gpu=None, scene=None,diagnostics=False,prepare=False
    ):
        from ..frame import render_imported
        from ..display import prepare_preview
        project = snapshot.project(calculation=True) if isinstance(snapshot, ProjectSnapshot) else snapshot

        # The editor already owns a private copy of the current gesture.
        # Validate it as usual, but don't fingerprint a one-use input or
        # deep-copy thousands of diagnostics into and out of the cache.
        motion = project.preview.get('scene') == 'Flare bench' and len(project.surfaces) >= 21
        if not motion and not isinstance(snapshot, ProjectSnapshot):
            from ..fingerprints import calculation_project
            project = calculation_project(snapshot)

        from ..render_settings import complete_frame_scene
        if complete_frame_scene(project) and (scene is None or project.preview.get('scene') == 'Flare bench'):
            flare = project.preview['scene'] == 'Flare bench'
            if flare and not motion:
                key = (tuple(s.kind for s in project.surfaces), len(project.wavelengths),
                       project.preview.get('reflection_order', 2), width, height)
                scale = self.flare_grids.grid(key) / FLARE_DRAFT_GRIDS[0]
                width, height = max(1, round(width * scale)), max(1, round(height * scale))
            result, failed, reason = self._complete_frame(project, width, height, 'draft', gpu, cancel, motion=motion)
            if flare and not motion and not result[1]['frame_cache_hit']:
                self.flare_grids.record(key, result[1])
            if diagnostics and project.preview.get('scene') == 'Flare bench':
                result = result[0], flare_metrics(result[1]), result[1]
            else:
                result = result[0]
            if prepare:
                result = prepare_preview(result)
            return result, failed, reason

        result, _ = render_imported(project, scene, width, height, len(project.wavelengths), gpu, cancel)
        if prepare:
            result = prepare_preview(result)
        return result, None, None
