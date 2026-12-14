"""Source-preserving import assessments, independent of widget presentation."""

import copy
import hashlib
from ..importing import ImportResult


def import_review(result: ImportResult) -> dict:
    projects = result.projects or [result.project]
    return {
        "source": result.report.get("source", result.source_name),
        "format": result.report.get("format", ""),
        "source_sha256": hashlib.sha256(result.raw).hexdigest(),
        "source_bytes": len(result.raw),
        "units": {"length": "mm", "angle": "degrees", "wavelength": "um"},
        "warnings": copy.deepcopy(result.report.get("warnings", [])),
        "errors": copy.deepcopy(result.report.get("errors", [])),
        "report": copy.deepcopy(result.report),
        "configurations": [
            {
                "name": p.name,
                "surfaces": len(p.surfaces),
                "stop_surface": next(
                    (i + 1 for i, s in enumerate(p.surfaces) if s.uid == p.stop_uid or s.kind == "stop"), None
                ),
                "material_notes": p.provenance.get("material_note", ""),
                "motion_validation": copy.deepcopy(p.provenance.get("motion_validation", {})),
            }
            for p in projects
        ],
    }


def reviewed_project(result: ImportResult, configuration: int):
    projects = result.projects or [result.project]
    if not 0 <= configuration < len(projects):
        raise ValueError("Choose an existing import configuration")
    q = projects[configuration].clone()
    # Every source configuration remains available after choosing a starting one.
    if len(projects) > 1:
        for i, p in enumerate(projects):
            document = p.to_dict()
            document["snapshots"] = {}
            q.snapshots[f"Imported {i + 1} · {p.name}"] = document
    review = import_review(result)
    q.provenance["import_review"] = {k: v for k, v in review.items() if k != "report"}
    q.provenance["import_report"] = review["report"]
    q.validate()
    return q
