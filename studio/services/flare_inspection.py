"""Selected reflection paths, measured intersections and numerical diagnostics."""

import numpy as np


def inspect(snapshot, path, wavelength, cancel):
    from ..physical_models import render_project
    from ..render import validate_path
    from ..optics import system_trace, packed
    from ..render import ray_status_summary

    project, warnings = render_project(snapshot.project(calculation=True))
    validate_path(project, path)
    z = project.positions()[0] - max(20, project.surfaces[0].aperture)
    origins = np.zeros((7, 3))
    origins[:, 0] = np.linspace(-0.8, 0.8, 7) * project.surfaces[0].aperture
    origins[:, 2] = z
    direction = np.array([project.preview.get("light_x", 0.1), project.preview.get("light_y", 0.05), 1.0])
    direction /= np.linalg.norm(direction)
    if cancel.is_set():
        raise InterruptedError("Flare path inspection cancelled")
    rays, events, counts = system_trace(
        project,
        packed(project, wavelength),
        origins,
        np.tile(direction, (7, 1)),
        project.image_plane(),
        path=list(path),
        events=True,
        wavelength=wavelength,
    )
    segments = []
    witnesses = []
    for ray, origin, record, count in zip(rays, origins, events, counts):
        point = origin.copy()
        positions = [point.tolist()]
        entries = []
        for event in record[:count]:
            point = point + event[2:5] * event[1]
            positions.append(point.tolist())
            entries.append(
                {
                    "surface": int(event[0]) + 1,
                    "point_mm": point.tolist(),
                    "segment_length_mm": float(event[1]),
                    "reflected": bool(event[13]),
                    "incoming": event[2:5].tolist(),
                    "outgoing": event[8:11].tolist(),
                }
            )
        if ray[8] > 0:
            positions.append(ray[:3].tolist())
        segments.append(positions)
        witnesses.append(entries)
    return {
        "path": [int(i) + 1 for i in path],
        "wavelength_um": wavelength,
        "paths_mm": segments,
        "events": witnesses,
        "diagnostics": ray_status_summary(rays[:, 9].astype(int)),
        "model_warnings": warnings,
        "method": "Seven sparse physical path witnesses; image energy and sampling remain in the complete flare calculation.",
    }
