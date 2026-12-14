"""Publish the measured preview results without turning misses into passes."""
import json
from pathlib import Path
root=Path(__file__).resolve().parents[1];base=root/'validation/preview8'
desktop_path=base/'packaged-final-desktop-vulkan/desktop.json'
if not desktop_path.exists():desktop_path=base/'desktop-final-source/desktop.json'
fast=json.loads((base/'fast-performance.json').read_text());dense=json.loads((base/'dense-final/dense-flare.json').read_text());desktop=json.loads(desktop_path.read_text());transport=json.loads((base/'transport/transport.json').read_text());render=json.loads((base/'flare-render-timings.json').read_text())
lines=['# Lens Studio 0.8.0 measured results','',
'Tester candidate on Windows x64, RTX 3090 24 GiB, NVIDIA driver 616.64, Python 3.13, Qt/PySide6 6.11.2, native ABI 8. Raw JSON and screenshots are in `validation/preview8` in the source workspace. The packaged release manifest retains incomplete acceptance gates. Optimizer changes are deferred.','',
'## Fast image preview','',
'Matched old Gaussian reconstruction versus sampled native footprints, same prescriptions, chart, wavelengths, source scaling and resolutions. Warm timings change chart scale each frame, so they do not measure cached-image returns. Cold optical calibrations are independently cleared. Image errors use a 384-sample CUDA Reference at 320×213. Reference itself has sampling uncertainty.','',
'| Lens | Old p95 at 640×427 | New p95 | Old raw L1 | New raw L1 | New CPU/CUDA maximum pixel difference |','|---|---:|---:|---:|---:|---:|']
for row in fast:
    frames={v['renderer']:v for v in row['frames'] if v['resolution']==[640,427]};old=frames['old_gaussian'];new=frames['sampled_native']
    lines.append(f"| {row['lens']} | {old['warm_p95_ms']:.2f} ms | {new['warm_p95_ms']:.2f} ms | {row['old_gaussian_error']['raw_l1']:.2%} | {row['sampled_native_error']['raw_l1']:.2%} | {row['cpu_cuda_max_abs']:.3g} |")
lines+=['','The new image uses 25×17 fields and 48 pupil rays instead of 13×9 fields and Gaussian blur. Default desktop output increases from 320 to 640 pixels across. Physical optical defocus remains visible. Small or disconnected pupil lobes and fine distortion/caustics still require Reference.','',
'## Refined flare accuracy','',
'Independent dense pixel accumulation bypasses the footprint rasterizer, using two scrambled Sobol seeds, each with 4,194,304 incident rays per path and wavelength. Transport is the shared FP64 solver; this qualifies reconstruction against independent accumulation, not an independent electromagnetic model. Resolution is 320×180, pupil grid 65, two adaptive refinement levels, complete second-order path coverage and raw linear sensor data. Energy limit is 2% per channel; normalized image L1 limit is 5%.','',
'| Lens/source X slope | Worst channel energy error | Image L1 | Dense seed difference L1 | CUDA/OptiX L1 | Result |','|---|---:|---:|---:|---:|---|']
for row in dense:
    r=row['grids'][0];lines.append(f"| {row['lens']} / {row['light_slopes'][0]:g} | {max(r['energy_error_rgb']):.3%} | {r['normalized_l1']:.3%} | {row['dense_seed_l1']:.3%} | {r['optix_cuda_l1']:.3g} | {'Passed' if r['passed'] else 'Failed'} |")
lines+=['','The clipped-source case is included. Interactive grid-33 frames and higher-resolution, higher-order or arbitrary prescriptions are not covered by this image-error admission. Default idle refinement uses at least grid 65; dense Physical reference remains available. Refinement is a quality pass, not a 33 ms operation.','',
'## Whole-desktop flare performance','',
'Vulkan desktop, 1280×720 raw sensor image, grid 33, refinement disabled during timing, all paths, default three wavelengths, source Y slope 0.05 and source X changed per frame. Timing includes document publication, background tracing, diagnostics, accumulation, display conversion, ghost-table/overlay updates and a submitted RHI frame. Each row has one cold frame and 30 warm frames. Cold OptiX includes lazy initialization. Display uses normalized flare, 0 EV, 1× desqueeze and no cleanup.','',
'| Lens | Compute | Paths | Cold | Warm p50 | Warm p95 | ≤33 ms |','|---|---|---:|---:|---:|---:|---|']
for r in desktop['performance']:lines.append(f"| {r['lens']} | {r['backend']} | {r['paths']} | {r['cold_ms']:.1f} ms | {r['warm_p50_ms']:.1f} ms | {r['warm_p95_ms']:.1f} ms | {'Passed' if r['target_33ms_passed'] else 'Missed'} |")
lines+=['','**The 33 ms target is unmet.** These are desktop-session measurements; WDDM reported background GPU utilization varying from 30% to 100% outside the probes. An uncontended hardware qualification is outstanding. CUDA remains the default; OptiX is explicitly selectable and falls back to CUDA/CPU. Do not interpret a close timing ratio on this host as universal default-backend admission.','',
'The original private GPUFlareSim archive was inspected but an equivalent controllable timing run has not been obtained. The Fast comparison above is against the prior Lens Studio renderer, not the original simulator. No claim of matching its speed is made.','',
'## Cold starts, edits and larger path sets','',
'These are renderer timings, excluding Qt presentation. Optical edits change the first radius each frame. The 24-interface stacked study is a stress prescription, not a corrected optical design.','',
'| Case | Resolution | Paths | Cold/elapsed | Edit p95 |','|---|---|---:|---:|---:|']
for r in render['cases']:lines.append(f"| {r['case']}"+(f" order {r['order']}" if 'order' in r else '')+f" | {r['resolution'][0]}×{r['resolution'][1]} | {r['paths']} | {r.get('cold_ms',r.get('elapsed_ms')):.1f} ms | "+(f"{r['edit_p95_ms']:.1f} ms" if 'edit_p95_ms' in r else '—')+' |')
floor=render['bulk_return_floor_ms'];lines+=['',f"The full 11.06 MB bulk image-return floor (clear, zero-flux raster and transfer) is {floor['p50']:.2f} ms p50 / {floor['p95']:.2f} ms p95. This is not an isolated memcpy test, but it does not explain the whole frame gap. External-memory interop has not been added.",'',
'Zoom orders 2–8 retain all 6/37/194/987 paths. Double Gauss order 4 exceeds the current explicit 2,048-path resource ceiling and is rejected with a budget message. All measured stress renders had finite output and zero numerical failures.','',
'## Sampling, scene parity and focus','',
'CPU/CUDA finite-disc scene transforms agree within 2.99e−8 maximum pixel error in the tested default, rotated-grid and moved/rotated-camera cases. OptiX/CUDA raw L1 is below 9e−9 there. OptiX discs use 512-sided visibility tessellation, so these sample-point passes do not eliminate boundary approximation. Compact ghost diagnostics preserve images within 1.75e−10 and integrated energy within 3.19e−10 in the tested case.','',
'Matched render-time noise checks use four seeds on the counterrotating anamorphic chart, complete PDFs and the 5% uniform component. This compares the former thin-ring histogram proposal with the repaired pupil-area proposal, using the same current transport and scrambled sequence.','',
'| Proposal | Samples per seed | Mean pixel variance | Mean integrated energy | Maximum averaged pixel |','|---|---|---:|---:|---:|']
for r in transport['matched_time_noise']:lines.append(f"| {r['sampler']} | {r['samples']} | {r['mean_pixel_variance']:.6g} | {r['mean_integrated_energy']:.3f} | {r['maximum']:.3f} |")
lines+=['','Pupil-area proposals improve the tested thin-ring failure substantially. Uniform sampling is faster and less noisy on this broad-pupil case; the proposal is not a universal variance win. Raw highlights are retained. Optional cleanup preserves a resolved bright patch in the fixture but can remove a real isolated unresolved feature; it stays off by default.','',
'Focus tests compare enclosing-circle minima with independent through-focus tracing and cover flat focus, curved focus, directional astigmatism, rotated/decentered anamorphic fields, custom reference wavelength, chromatic displacement, clipping and blocked/no finite focus. In the explicit 49-versus-25 pupil convergence probe, only 1 of 9 Double Gauss fields met the strict convergence threshold. The result is correctly marked unqualified; increasing sampling is required before trusting those numerical minima.','',
'## Runtime and delivery boundaries','',
'Source tests, native Vulkan/D3D11/CPU desktop probes, undo/cancellation/stale-frame checks, help coverage, transformed bokeh, desqueeze coordinates and raw EXR readback are exercised. Final packaged runtime and frozen-source verification are recorded separately in the candidate evidence. The tester guide provides reproducible commands and a concise checklist. Packaged CPU self-tests include scientific records, native project/bundle round trips and EXR, STEP, PDF, DXF and ZMX consumer readback.','',
'Clean-machine installation, CPU-only hardware, lower-memory GPUs, additional drivers, long endurance and production Blender scenes remain external gates. The existing Blender pause/resume workflow is preserved and checked in the owned desktop runtime. No optimizer update is included.']
(root/'docs/preview8-results.md').write_text('\n'.join(lines)+'\n',encoding='utf8')
print('Wrote docs/preview8-results.md')
