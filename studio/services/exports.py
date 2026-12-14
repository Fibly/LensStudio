"""Atomic, cancellable document and numerical export publication."""

from pathlib import Path
from threading import Event
import numpy as np
from ..contracts import ProjectSnapshot
from ..storage import export_destination, atomic_json


def design(snapshot: ProjectSnapshot, path: str, approximation: list, cancel: Event):
    from .. import exchange
    from ..provenance import calculation_provenance

    project = snapshot.project()
    suffix = Path(path).suffix.lower()
    writers = {
        ".zmx": exchange.write_zmx,
        ".txt": exchange.write_lenssim,
        ".svg": exchange.write_svg,
        ".pdf": exchange.write_pdf,
        ".csv": exchange.write_csv,
        ".dxf": exchange.write_dxf,
        ".step": exchange.write_step,
        ".agf": lambda p, f: exchange.write_agf(p.materials, f),
    }
    if suffix not in writers:
        raise ValueError("Unsupported export extension: " + suffix)
    with export_destination(path, cancel) as staged:
        if cancel.is_set():
            raise InterruptedError("Export cancelled")
        writers[suffix](project, staged)
        if approximation:
            atomic_json(str(staged) + ".approximation.json", approximation, cancel=cancel, indent=2)
        metadata = {
            "prescription": project.to_dict(),
            "provenance": calculation_provenance(
                project, project.analysis.get("backend", "auto"), {}, revision=snapshot.revision
            ),
            "conversion": exchange.conversion_report(project, "lenssim" if suffix == ".txt" else suffix[1:]),
            "qualification": "Interchange representation; no new calculation was performed",
        }
        atomic_json(str(staged) + ".metadata.json", metadata, cancel=cancel, indent=2)
    return path


def wave(path: str, result: dict, provenance: dict, cancel: Event):
    with export_destination(path, cancel) as staged:
        x: np.ndarray
        y: np.ndarray
        fx: np.ndarray
        fy: np.ndarray
        x, y = np.meshgrid(result["coordinates_mm"], result["coordinates_mm"])
        fx, fy = np.meshgrid(result["frequencies_cycles_mm"], result["frequencies_cycles_mm"])
        np.savetxt(
            staged,
            np.column_stack([x.ravel(), y.ravel(), result["psf"].ravel()]),
            delimiter=",",
            header="x_mm,y_mm,normalized_intensity",
            comments="",
        )
        if cancel.is_set():
            raise InterruptedError("Wave export cancelled")
        np.savetxt(
            staged.with_name(staged.stem + "-mtf.csv"),
            np.column_stack([fx.ravel(), fy.ravel(), result["mtf"].ravel()]),
            delimiter=",",
            header="fx_cycles_per_mm,fy_cycles_per_mm,MTF",
            comments="",
        )
        atomic_json(
            str(staged) + ".metadata.json",
            {
                "provenance": provenance,
                "sampling_sufficient": result.get("sampling_sufficient"),
                "convergence_l1": result.get("convergence_l1"),
                "run_path": result.get("run_path"),
            },
            cancel=cancel,
            indent=2,
        )
    return path
