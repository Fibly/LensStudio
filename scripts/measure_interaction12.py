"""Interaction latency harness for the 0.12 polish pass.

Drives the real desktop window in-process with synthetic Qt input and records,
in milliseconds:

* cold start to window and to first presented image;
* schematic body drag: GUI time per move event, first draft latency and the
  interval between presented drafts;
* release to the next refined image;
* exposure changes: GUI time per change and whether optical work was queued;
* spinbox scrub: GUI time per move event and presented drafts;
* first bokeh request to presentation.

Usage::

    python scripts/measure_interaction12.py --output .build-tmp/polish12/latency.json [--cpu]

Timings are wall-clock on the current machine and include whatever else the GPU
is doing; record GPU load alongside them before comparing runs.
"""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

START = time.perf_counter()
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def ms(seconds):
    return round(seconds * 1000.0, 3)


def percentiles(values):
    if not values:
        return {'count': 0}
    ordered = sorted(values)

    def pick(q):
        position = (len(ordered) - 1) * q
        low = int(position)
        high = min(low + 1, len(ordered) - 1)
        return ordered[low] + (ordered[high] - ordered[low]) * (position - low)
    return {'count': len(ordered), 'p50': round(pick(.5), 3), 'p95': round(pick(.95), 3), 'max': round(ordered[-1], 3)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--output', required=True)
    parser.add_argument('--cpu', action='store_true', help='force the CPU backend')
    parser.add_argument('--moves', type=int, default=90)
    args = parser.parse_args()
    profile = Path(tempfile.mkdtemp(prefix='lensstudio-latency-'))
    os.environ['LOCALAPPDATA'] = str(profile / 'local')
    os.environ['LENSSTUDIO_SETTINGS_DIR'] = str(profile / 'settings')
    (profile / 'settings').mkdir(parents=True, exist_ok=True)
    if args.cpu:
        os.environ['LENSSTUDIO_BACKEND'] = 'cpu'
    sys.argv.append('--smoke')  # suppresses first-run dialogs and recovery prompts

    from PySide6.QtCore import Qt, QPoint
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication
    from studio.ui.theme import apply_theme
    from studio.ui.image_view import ImageView
    import studio.jobs as jobs_module

    app = QApplication(sys.argv)
    apply_theme(app)
    presented = []
    original_show = ImageView.show_array

    def recording_show(self, *a, **k):
        result=original_show(self, *a, **k)
        presented.append((time.perf_counter(), self))
        return result
    ImageView.show_array = recording_show
    submitted = []
    original_submit = jobs_module.Jobs.submit

    def recording_submit(self, revision, kind, fn, **k):
        submitted.append((time.perf_counter(), kind))
        return original_submit(self, revision, kind, fn, **k)
    jobs_module.Jobs.submit = recording_submit

    from studio.app import Window
    window_start = time.perf_counter()
    w = Window()
    w.show()
    completed_frames=[]
    phase='cold'
    canvas=w.preview_image.rhi_canvas
    views={'primary':w.preview_image,'sensor_bokeh':w.optical_previews.sensor_image,'best_bokeh':w.optical_previews.best_image}
    seen={}
    for name,view in views.items():
        surface=view.rhi_canvas
        if surface is None:continue
        def completed(name=name,view=view,surface=surface):
            frame=view.display_frame;prior=seen.get(name)
            fresh=prior is None or prior[0] is not frame or phase=='exposure' and prior[1]!=surface.completed_serial
            if surface.fence_enabled and surface.frame_completed(frame) and fresh:
                seen[name]=(frame,surface.completed_serial)
                completed_frames.append({'seconds':time.perf_counter(),'serial':surface.completed_serial,
                                         'phase':phase,'view':name,
                                         'fence_ms':surface.last_completion_ms,'commands_ms':surface.last_commands_ms,
                                         'upload_bytes':surface.last_upload_bytes})
        surface.frameSubmitted.connect(completed)
    window_ready = time.perf_counter()
    report = {'backend': w.backend, 'cold': {'process_to_window_ms': ms(window_ready - START), 'window_construct_ms': ms(window_ready - window_start)}}

    def pump(seconds, until=None):
        deadline = time.perf_counter() + seconds
        while time.perf_counter() < deadline:
            app.processEvents()
            if until is not None and until():
                return True
            time.sleep(.001)
        return False

    def preview_shown_after(t):
        return any(when > t and view is w.preview_image for when, view in presented)
    pump(60, lambda: preview_shown_after(window_ready))
    first = next((when for when, view in presented if view is w.preview_image), None)
    report['cold']['process_to_first_image_ms'] = ms(first - START) if first else None
    pump(3)
    # Let the idle render converge so later measurements start from rest.
    pump(20, lambda: not w.render_busy and not w.jobs.pending)
    primary=[r for r in completed_frames if r['view']=='primary']
    report['cold']['process_to_first_completed_ms']=ms(primary[0]['seconds']-START) if primary else None

    # Schematic body drag on the middle of surface 2's profile.
    phase='body_drag'
    view = w.lens_view
    view.setFocus()
    index = min(1, len(w.p.surfaces) - 1)
    ys, xs = view.section_curves[index]
    k = len(ys) // 2 + len(ys) // 5
    start = view.point(float(xs[k]), float(ys[k]))
    begin = time.perf_counter()
    marker = len(presented)
    QTest.mousePress(view, Qt.LeftButton, Qt.NoModifier, start.toPoint())
    handling = []
    first_move = None
    for step in range(args.moves):
        pos = QPoint(int(start.x()) + 4 + step % 30 * (1 if step // 30 % 2 == 0 else -1), int(start.y()))
        t0 = time.perf_counter()
        QTest.mouseMove(view, pos)
        handling.append(ms(time.perf_counter() - t0))
        first_move = first_move or t0
        pump(1 / 60)
    drafts = [when for when, v in presented[marker:] if v is w.preview_image]
    release = time.perf_counter()
    phase='release_refinement'
    QTest.mouseRelease(view, Qt.LeftButton, Qt.NoModifier, pos)
    pump(30, lambda: any(when > release and v is w.preview_image for when, v in presented))
    refined = next((when for when, v in presented if when > release and v is w.preview_image), None)
    report['drag'] = {
        'gui_ms_per_move': percentiles(handling),
        'first_draft_ms': ms(drafts[0] - first_move) if drafts and first_move else None,
        'draft_interval_ms': percentiles([ms(b - a) for a, b in zip(drafts, drafts[1:])]),
        'drafts_presented': len(drafts),
        'moves': args.moves,
        'duration_ms': ms(release - begin),
        'release_to_image_ms': ms(refined - release) if refined else None,
    }
    phase='restoration'
    if w.undo_stack:
        w.undo()
    pump(20, lambda: not w.render_busy and not w.jobs.pending)

    # Exposure changes through the inspector field.
    phase='exposure'
    exposure = w.image_exposure
    handling = []
    marker = len(submitted)
    for step in range(20):
        t0 = time.perf_counter()
        exposure.setValue(.1 * (step + 1))
        handling.append(ms(time.perf_counter() - t0))
        pump(1 / 60)
    queued = [kind for when, kind in submitted[marker:] if kind in ('render', 'draft', 'flare', 'flare_fast', 'flare_physical')]
    report['exposure'] = {'gui_ms_per_change': percentiles(handling), 'optical_jobs_queued': len(queued), 'undo_depth': len(w.undo_stack)}
    phase='restoration'
    while w.undo_stack:
        w.undo()
    pump(20, lambda: not w.render_busy and not w.jobs.pending)

    # Scrub the radius field.
    phase='scrub'
    spin = w.radius
    edit = spin.lineEdit()
    handling = []
    marker = len(presented)
    center = edit.rect().center()
    QTest.mousePress(edit, Qt.LeftButton, Qt.NoModifier, center)
    for step in range(60):
        t0 = time.perf_counter()
        QTest.mouseMove(edit, center + QPoint(6 + step, 0))
        handling.append(ms(time.perf_counter() - t0))
        pump(1 / 60)
    drafts = [when for when, v in presented[marker:] if v is w.preview_image]
    QTest.mouseRelease(edit, Qt.LeftButton, Qt.NoModifier, center + QPoint(66, 0))
    report['scrub'] = {'gui_ms_per_move': percentiles(handling), 'drafts_presented': len(drafts), 'draft_interval_ms': percentiles([ms(b - a) for a, b in zip(drafts, drafts[1:])])}
    phase='restoration'
    while w.undo_stack:
        w.undo()
    pump(20, lambda: not w.render_busy and not w.jobs.pending)

    # First bokeh after startup.
    phase='bokeh'
    previews = getattr(w, 'optical_previews', None)
    if previews is not None:
        w.reveal_image('bokeh');previews.tabs.setCurrentIndex(0)
        completion_marker=len(completed_frames)
        marker = len(presented)
        t0 = time.perf_counter()
        previews.request_bokeh()
        pump(60, lambda: any(v is previews.sensor_image for when, v in presented[marker:]))
        shown = next((when for when, v in presented[marker:] if v is previews.sensor_image), None)
        pump(20,lambda:any(r['view']=='sensor_bokeh' for r in completed_frames[completion_marker:]))
        finished=next((r['seconds'] for r in completed_frames[completion_marker:] if r['view']=='sensor_bokeh'),None)
        report['bokeh'] = {'request_to_image_ms': ms(shown - t0) if shown else None,'request_to_completed_ms':ms(finished-t0) if finished else None}

    # Flare bench: a source drag as the compass produces it.
    w.open_flare()
    pump(30, lambda: any(v is w.preview_image for when, v in presented[-5:]) and not w.jobs.pending)
    pump(5, lambda: not w.jobs.pending)
    phase='flare_drag'
    marker = len(presented)
    w.begin_interaction()
    handling = []
    for step in range(60):
        q = w.p.clone()
        q.preview['light_x'] = .1 + .004 * step
        t0 = time.perf_counter()
        w.update_draft(q)
        handling.append(ms(time.perf_counter() - t0))
        pump(1 / 60)
    drafts = [when for when, v in presented[marker:] if v is w.preview_image]
    w.cancel_interaction()
    report['flare_drag'] = {'gui_ms_per_update': percentiles(handling), 'drafts_presented': len(drafts),
                            'draft_interval_ms': percentiles([ms(b - a) for a, b in zip(drafts, drafts[1:])])}

    output = Path(args.output)
    report['job_timings']=list(getattr(w.jobs,'timings',[]))
    report['completed_frames']={'fence_enabled':bool(canvas and canvas.fence_enabled),
                                'error':getattr(canvas,'completion_error',None),'frames':completed_frames,
                                'limits':'Only the requested uploaded raw frame qualifies. Optical phases exclude repeated paints of the same image; exposure records graphics-only updates. View/phase intervals exclude unrelated frames. DWM/monitor scanout is excluded.'}
    report['gpu_completed_by_phase']={}
    for name in dict.fromkeys(frame['phase'] for frame in completed_frames):
        stamps=[frame['seconds'] for frame in completed_frames if frame['phase']==name and frame['view']=='primary']
        report['gpu_completed_by_phase'][name]={'frames':len(stamps),
            'interval_ms':percentiles([ms(b-a) for a,b in zip(stamps,stamps[1:])])}
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2), encoding='utf-8')
    print(json.dumps({k:v for k,v in report.items() if k!='completed_frames'}, indent=2))
    print('Completed GPU frames:',len(completed_frames),'fence error:',getattr(canvas,'completion_error',None))
    w.close()
    pump(10, lambda: not w.isVisible())


if __name__ == '__main__':
    main()
