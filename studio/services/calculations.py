"""Reference calculation dispatch with explicit completion and qualification."""

from threading import Event
import numpy as np
from ..contracts import Completion, TaskRequest, TaskResult


def calculate(request: TaskRequest, cancel: Event) -> TaskResult:
    from ..analysis_runs import execute, serial
    from ..provenance import calculation_provenance
    from ..validation import result_qualification

    project = request.snapshot.project()
    settings = request.settings
    settings.setdefault("backend", request.requested_backend)
    try:
        result = execute(project, request.kind, settings, cancel)
    except ValueError as error:
        return failed_condition(request, project, settings, error, cancel)
    if cancel.is_set():
        raise InterruptedError("Calculation cancelled")
    provenance = calculation_provenance(
        project, request.requested_backend, result, revision=request.snapshot.revision
    )
    return TaskResult(
        request,
        Completion.DONE,
        result,
        result_qualification(serial(result)),
        result.get("backend"),
        result.get("fallback_reason"),
        provenance,
    )


def paired_wave(request: TaskRequest, cancel: Event) -> TaskResult:
    from ..optics import wave_analysis
    from ..analysis_runs import save_run
    from ..provenance import calculation_provenance

    project = request.snapshot.project()
    settings = request.settings
    distance = np.inf if project.analysis.get("conjugate") == "infinity" else project.preview["distance"]
    arguments = {
        "field": settings["field"],
        "wavelength": settings["wavelength"],
        "pixels": settings["pixels"],
        "cancel": cancel,
        "distance": distance,
    }
    try:
        a = wave_analysis(project, n=settings["grid"], **arguments)
        b = wave_analysis(project, n=settings["grid"] + 16, **arguments)
    except ValueError as error:
        return failed_condition(request, project, settings, error, cancel)
    b["convergence_l1"] = float(np.sum(abs(a["psf"] - b["psf"])))
    if cancel.is_set():
        raise InterruptedError("Wave analysis cancelled")
    b["sampling_sufficient"] = bool(b["sampling_sufficient"] and b["convergence_l1"] <= 0.05)
    settings.update(comparison_grid=settings["grid"], grid=settings["grid"] + 16, distance_mm=distance)
    b["run_path"] = str(save_run(project, "monochromatic_wave", settings, b, cancel=cancel))
    return TaskResult(
        request,
        Completion.DONE,
        b,
        b["sampling_sufficient"],
        b.get("backend"),
        provenance=calculation_provenance(
            project, request.requested_backend, b, revision=request.snapshot.revision
        ),
    )


def failed_condition(
    request: TaskRequest, project, settings: dict, error: ValueError, cancel: Event
) -> TaskResult:
    from ..analysis_runs import save_run

    diagnostics = getattr(
        error,
        "diagnostics",
        {
            "requested_conditions": settings,
            "stop_surface_uid": project.stop_uid,
            "wavelengths_um": project.wavelengths,
            "fields_deg": project.fields,
        },
    )
    record = {"error": str(error), "diagnostics": diagnostics, "qualified": False}
    path = save_run(project, request.kind, settings, record, cancel=cancel, completion="failed")
    return TaskResult(
        request,
        Completion.FAILED,
        {"failed_run": str(path), "diagnostics": diagnostics},
        False,
        error=str(error),
    )
