"""Complete matched-condition calculations, independent of Qt presentation."""

from threading import Event
import copy
from ..contracts import ProjectSnapshot


def calculate(before: ProjectSnapshot, after: ProjectSnapshot, cancel: Event, scene=None):
    from ..optics import analyze
    from ..render import GPU
    from ..frame import prepare, render_frame, render_imported

    first, last = before.project(calculation=True), after.project(calculation=True)
    first.fields = last.fields.copy()
    first.wavelengths = last.wavelengths.copy()
    first.preview = copy.deepcopy(last.preview)
    first.analysis = copy.deepcopy(last.analysis)
    first.zoom = last.zoom
    first.analysis["backend"] = last.analysis["backend"] = "cpu"
    results = []
    gpu = GPU()
    try:
        for project in (first, last):
            if cancel.is_set():
                raise InterruptedError("Comparison cancelled")
            analysis = analyze(project, n=17, cancel=cancel)
            if project.preview.get('scene_path') and project.preview['scene'] != 'Flare bench':
                image, _ = render_imported(project, scene, 320, 200, 8, gpu, cancel)
            else:
                image, _ = render_frame(prepare(project, 320, 200, 'fast'), gpu, cancel)
            results.append((project, analysis, image))
        return results
    finally:
        gpu.close()
