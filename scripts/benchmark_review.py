"""Measured review improvements; comparisons use the same host and fixtures."""
import importlib.util
import json
import os
from pathlib import Path
import statistics
import sys
import time

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
import numpy as np
import trimesh
from PySide6.QtWidgets import QApplication
from studio.app import LensView
from studio.model import example
from studio.optics import analyze, autofocus, trace_segments
from studio.render import GPU
from studio.scene import MeshScene


def milliseconds(fn, repeats=20):
    fn()
    samples = []
    for _ in range(repeats):
        start = time.perf_counter(); fn(); samples.append((time.perf_counter()-start)*1000)
    return statistics.median(samples)


def main():
    app = QApplication.instance() or QApplication([])
    baseline = json.loads((root/'validation/review-performance-baseline.json').read_text())
    baseline_root=root/'.build-tmp/review-baseline/studio'
    def load(name,path):
        spec=importlib.util.spec_from_file_location(name,path);module=importlib.util.module_from_spec(spec);sys.modules[name]=module;spec.loader.exec_module(module);return module
    old_model=load('studio._review_model',baseline_root/'model.py')
    old_optics=load('studio._review_optics',baseline_root/'optics.py')
    old_optics._core=load('studio._review_native._core',next(baseline_root.glob('_core*.pyd')))
    old_render=load('studio._review_render',baseline_root/'render.py')
    old_gpu=old_render.GPU();gpu = GPU(); results = []
    try:
        for snapshot in baseline:
            old_p=old_optics.autofocus(old_model.example(snapshot['lens']),2000)
            p = autofocus(example(snapshot['lens']), 2000)
            origins = np.column_stack([np.zeros(7), np.linspace(-p.surfaces[0].aperture*.8, p.surfaces[0].aperture*.8, 7),
                                       np.full(7, p.positions()[0]-5)])
            directions = np.tile([0., 0., 1.], (7, 1))
            def old_section():
                for origin in origins:
                    for j in range(len(old_p.surfaces)):
                        q=old_p.clone();q.surfaces=q.surfaces[:j+1]
                        old_optics.trace(q,[origin],[[0,0,1]],image=False)
                    old_optics.trace(old_p,[origin],[[0,0,1]])
            before=dict(snapshot)
            before['section_ms']=milliseconds(old_section)
            section_ms = milliseconds(lambda: trace_segments(p, origins, directions))
            view = LensView(); view.set_project(p); view.resize(1000, 300)
            repaint_ms = milliseconds(view.grab)
            sample = [0]
            def old_frame():
                sample[0] += 1; return old_gpu.render(old_p,320,200,sample[0])
            def frame():
                sample[0] += 1; return gpu.render(p, 320, 200, sample[0])
            before['gpu_preview_ms']=milliseconds(old_frame)
            preview_ms = milliseconds(frame)
            before['analysis_ms']=milliseconds(lambda:old_optics.analyze(old_p),10)
            analysis_ms = milliseconds(lambda: analyze(p, distance=np.inf), 10)
            results.append(dict(lens=p.name, baseline=before,
                section_ms=section_ms, cached_repaint_ms=repaint_ms,
                gpu_preview_ms=preview_ms, infinity_analysis_ms=analysis_ms,
                section_speedup=before['section_ms']/section_ms,
                gpu_preview_speedup=before['gpu_preview_ms']/preview_ms,
                analysis_speedup=before['analysis_ms']/analysis_ms))
    finally: gpu.close()
    mesh = trimesh.creation.icosphere(subdivisions=3)
    vertices = mesh.vertices[mesh.faces]
    scene = MeshScene(vertices, np.ones((len(vertices),3)), np.zeros((len(vertices),3,2)), [None]*len(vertices))
    rng = np.random.default_rng(42)
    origins = np.column_stack([rng.uniform(-1.5,1.5,(8192,2)), np.full(8192,3.)])
    directions = np.tile([0.,0.,-1.],(len(origins),1))
    imported = dict(triangles=len(vertices), rays=len(origins), backend=scene.backend)
    try:
        imported['intersection_ms'] = milliseconds(lambda: scene.intersect(origins,directions))
        old_file = root/'.build-tmp/review-baseline/studio/scene.py'
        old_dll = old_file.with_name('lens_scene.dll')
        if old_dll.exists():
            spec = importlib.util.spec_from_file_location('studio._review_baseline_scene', old_file)
            module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
            old = module.MeshScene(vertices,np.ones((len(vertices),3)),np.zeros((len(vertices),3,2)),[None]*len(vertices))
            try:
                assert old.backend == 'OptiX' and scene.backend == 'OptiX'
                assert np.allclose(old.intersect(origins,directions),scene.intersect(origins,directions))
                imported['baseline_intersection_ms'] = milliseconds(lambda: old.intersect(origins,directions))
                imported['speedup'] = imported['baseline_intersection_ms']/imported['intersection_ms']
            finally: old.close()
    finally: scene.close()
    if '--smoke' not in sys.argv:sys.argv.append('--smoke')
    old_app=load('studio._review_app',baseline_root/'app.py');old_app.GPU=old_render.GPU
    old_app.trace=old_optics.trace;old_app.analyze=old_optics.analyze
    from studio.app import Window
    desktop=[]
    for kind,window_type in [('baseline',old_app.Window),('current',Window)]:
        window=window_type();window.auto_timer.stop();window.render_timer.stop()
        window.autosave=root/'.build-tmp/review-baseline'/('benchmark-'+kind+'.autosave')
        p=autofocus(example('Double Gauss study'),2000);p.preview['render_samples']=24
        window.commit(p);window.dirty=False;window.show();app.processEvents()
        start=time.perf_counter();window.render_timer.start(100)
        deadline=start+20
        while window.sample<24 and time.perf_counter()<deadline:
            app.processEvents();time.sleep(.001)
        elapsed=time.perf_counter()-start
        desktop.append(dict(version=kind,samples=window.sample,seconds=elapsed,samples_per_second=window.sample/elapsed))
        window.dirty=False;window.close();app.processEvents()
    report = dict(fixtures=results, imported_scene=imported, desktop_progressive=desktop,
        method='Same host and run, warm median timings; original Python and native CPU/CUDA/OptiX code rebuilt in an isolated baseline directory. Original snapshot timings are also retained separately. GPU preview 320x200; seven section rays; ray analysis n=25 with infinity conjugate. Corrected launch pupil uses 0.995 rather than 0.999 clear radius. Repaint timings include QPainter and snapshot overhead, not full desktop FPS.')
    (root/'validation/review-performance.json').write_text(json.dumps(report,indent=2),encoding='utf8')
    print(json.dumps(report,indent=2))


if __name__ == '__main__': main()
