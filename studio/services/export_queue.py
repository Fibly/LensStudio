"""Complete-job render/export with explicit quality and provenance requirements."""

from ..provenance import calculation_provenance
from .persistence import save_render


def _save_output(snapshot, project, path, preset, image, diagnostics, factor, cancel):
    if cancel.is_set():
        raise InterruptedError('Queued export cancelled')
    sensor_size = [int(image.shape[1]), int(image.shape[0])]
    if factor != 1:
        from ..display import desqueeze_image
        image = desqueeze_image(image, factor)
    metadata = {
        'prescription': project.to_dict(), 'preset': preset, 'diagnostics': diagnostics,
        'provenance': calculation_provenance(project, project.analysis['backend'], diagnostics,
                                             revision=snapshot.revision),
        'linear_EXR_exposure_applied': False, 'scientific_result': False,
        'display_exposure_EV': project.preview.get('exposure', 0),
        'sensor_render_size_px': sensor_size,
        'export_size_px': [int(image.shape[1]), int(image.shape[0])], 'desqueeze_applied': factor,
    }
    save_render(path, image, metadata, project.preview.get('exposure', 0), cancel)
    return {'path': str(path), 'metadata': metadata}


def render_export(snapshot, path, preset, cancel, progress=None):
    if cancel.is_set():
        raise InterruptedError("Queued export cancelled")
    mode = preset.get("mode", "reference")
    from ..render_settings import whole_number, MAX_DIMENSION, MAX_REFERENCE_SAMPLES, complete_frame_scene
    project = snapshot.project()
    frame_mode = complete_frame_scene(project)
    if preset.get('work') == 'complete_frame' and not frame_mode:
        raise ValueError('This subject requires a sampled export preset')
    if frame_mode:
        whole_number(preset.get('frames', 1), 'Export frames', 1, 1)
    samples = None if frame_mode else whole_number(preset.get('samples', 16), 'Export samples', 1, MAX_REFERENCE_SAMPLES)
    width = whole_number(preset.get('width', 640), 'Image width', 16, MAX_DIMENSION)
    height = whole_number(preset.get('height', 400), 'Image height', 16, MAX_DIMENSION)
    if (
        mode not in ("reference", "fast")
        or min(width, height) < 16
        or width * height > 32000000
    ):
        raise ValueError("Invalid render/export preset dimensions or sample budget")
    if mode == "fast" and preset.get("require_qualified", False):
        raise ValueError("Fast cannot satisfy a reference quality requirement")
    import math
    factor = preset.get('desqueeze', 1.)
    if isinstance(factor, bool) or not isinstance(factor, (int, float)) or not math.isfinite(factor) or not 1 <= factor <= 4:
        raise ValueError('Export desqueeze must be between 1 and 4')
    from ..render_settings import validate_dimensions
    validate_dimensions(max(1, round(width * factor)), height)
    project.analysis["backend"] = preset.get("backend", project.analysis.get("backend", "auto"))
    gpu = None
    scene = None
    import os
    forced_cpu = os.environ.get('LENSSTUDIO_BACKEND') == 'cpu'
    if forced_cpu:
        raise RuntimeError('GPU rendering is disabled. Restart Lens Studio without --cpu to export.')
    if project.analysis["backend"] not in ("cpu", "cuda", "auto"):
        raise ValueError("Invalid export backend")
    project.analysis["backend"] = "cuda"
    from ..session import DocumentSession

    render_snapshot = DocumentSession(project).snapshot(calculation_only=True)
    from ..render import GPU
    from ..scene import load_scene
    from .preview import PreviewService

    service = PreviewService()
    try:
        gpu = GPU()
        if project.preview.get("scene_path") and project.preview.get('scene') != 'Flare bench':
            scene = load_scene(
                project.preview["scene_path"], project.preview.get("scene_normalization"), cancel
            )
        if mode == "fast" and scene is not None:
            raise ValueError("Fast queue preset requires a built-in subject")
        if samples is None:
            rendered, failed, fallback = service.render(render_snapshot, width, height, 0, cancel,
                                                         fast=mode == 'fast', gpu=gpu)
            image, report = rendered
            if report.get('complete') is not True:
                raise RuntimeError('Queued renderer did not complete the requested frame')
            warnings = report.get('model_warnings') or []
            interval = report.get('energy_interval') or {}
            resolved = (report.get('numerical_qualified') is True and not warnings
                        and not any(report.get('unresolved', {}).values()) and interval.get('closed') is not False)
            if preset.get('require_resolved') and not resolved:
                raise ValueError('Export quality requirement failed: transport or integration is unresolved')
            if preset.get('require_qualified') and report.get('qualified') is not True:
                raise ValueError('Export quality requirement failed: independent physical qualification is unavailable')
            diagnostics = {**report, 'fallback_reason': fallback or report.get('fallback_reason'),
                           'work': 'complete_frame', 'frames': 1,
                           'estimate': report.get('estimate', True), 'numerical_qualified': resolved}
            diagnostics.pop('samples', None)
            diagnostics.pop('sample_count', None)
            diagnostics.pop('requested_samples', None)
            if 'samples' in preset or 'minimum_samples' in preset:
                diagnostics['ignored_legacy_settings'] = [key for key in ('samples', 'minimum_samples') if key in preset]
            if progress:
                progress(1, 1)
            return _save_output(snapshot, project, path, preset, image, diagnostics, factor, cancel)
        bands = len(project.wavelengths)
        budget = ((samples + bands - 1) // bands) * bands
        (image, report), _, _ = service.render(render_snapshot, width, height, 0, cancel,
                                                gpu=gpu, scene=scene, sample_budget=budget)
        sample = report.get('sample_count')
        if not report.get('complete') or sample != budget:
            raise RuntimeError('OptiX did not complete the requested sample budget')
        if progress:
            progress(sample, budget)
        numerical = int(report.get('numerical', 0))
        warnings = report.get('model_warnings', [])
        qualified = mode == "reference" and numerical == 0 and not warnings
        # Sampling/convergence remains separately unqualified unless explicitly checked.
        if preset.get("require_qualified") and (
            not qualified or not preset.get("minimum_samples") or sample < int(preset["minimum_samples"])
        ):
            raise ValueError(
                "Export quality requirement failed: numerical/model warnings or insufficient completed sample budget"
            )
        diagnostics = {
            **report,
            "fallback_reason": None,
            "estimate": False,
            "qualified": qualified,
            "sampling_qualified": False,
            "numerical": numerical,
            "model_warnings": warnings,
            "samples": sample,
            "requested_samples": samples,
        }
        return _save_output(snapshot, project, path, preset, image, diagnostics, factor, cancel)
    finally:
        service.close()
        if scene:
            scene.close()
        if gpu:
            gpu.close()
