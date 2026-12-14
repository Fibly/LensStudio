"""Immutable imaging and manufacturing requests shared by desktop workflows."""

from threading import Event
from collections.abc import Callable
import uuid
from ..contracts import Completion, TaskRequest, TaskResult


def calculate(
    request: TaskRequest, cancel: Event, progress: Callable[[int, float], None] | None = None
) -> TaskResult:
    from .. import imaging, tolerancing
    from ..analysis_runs import save_run, serial
    from ..validation import result_qualification
    from ..provenance import calculation_provenance
    from ..scientific_status import ScientificConditionError
    from ..runtime import user_directory

    project = request.snapshot.project()
    kind = request.kind
    settings = request.settings
    if cancel.is_set():
        raise InterruptedError("Analysis cancelled")
    try:
        if kind in ("system_report", "constraints"):
            from ..engineering import system_report, constraint_report

            result = (system_report if kind == "system_report" else constraint_report)(project, cancel=cancel)
        elif kind == "polychromatic_spots":
            from ..optics import analyze

            result = analyze(project, n=int(project.analysis.get("pupil_grid", 25)), cancel=cancel)
        elif kind == "through_focus":
            result = imaging.through_focus(project, imaging.focus_offsets(project, cancel=cancel), cancel=cancel)
        elif kind == "focal_surface":
            from ..focal_surface import calculate as focal_surface
            result=focal_surface(project,grid=settings.get('grid',9),pupil_grid=settings.get('pupil_grid',25),
                                 limits=settings.get('limits'),cancel=cancel,progress=progress,convergence=settings.get('convergence',False))
        elif kind == "radiometry":
            from ..radiometry import report

            result = report(project, cancel=cancel)
        elif kind == "monte_carlo":
            checkpoint = user_directory() / "tolerance-checkpoints" / (uuid.uuid4().hex + ".json")
            settings["checkpoint"] = str(checkpoint)
            result = tolerancing.monte_carlo(project, cancel, progress, settings.get("resume"), checkpoint)
        elif kind == "sensitivity":
            result = tolerancing.sensitivity(project, cancel, progress)
        elif kind == "ray_fans":
            result = imaging.ray_fans(project, cancel=cancel, all_conditions=True)
        elif kind == "relative_illumination":
            # The pupil grid set in Properties > Analysis applies here as in other analyses.
            result = imaging.relative_illumination(project, n=int(project.analysis.get("pupil_grid", 25)), cancel=cancel)
        elif kind == "polychromatic_wave":
            result = imaging.polychromatic_wave(
                project,
                n=project.analysis.get("pupil_grid", 25),
                pixels=project.analysis.get("wave_pixels", 65),
                cancel=cancel,
            )
        else:
            raise ValueError("Unsupported imaging request: " + kind)
    except ScientificConditionError as error:
        record = {"error": str(error), "diagnostics": error.diagnostics, "qualified": False}
        path = save_run(project, kind, settings, record, cancel=cancel, completion="failed")
        return TaskResult(
            request,
            Completion.FAILED,
            {"failed_run": str(path), "diagnostics": error.diagnostics},
            False,
            error=str(error),
        )
    if cancel.is_set():
        raise InterruptedError("Analysis cancelled")
    provenance = calculation_provenance(
        project, request.requested_backend, result, revision=request.snapshot.revision
    )
    path = save_run(project, kind, settings, result, cancel=cancel)
    return TaskResult(
        request,
        Completion.DONE,
        (kind, result, path),
        result_qualification(serial(result)),
        provenance=provenance,
    )
