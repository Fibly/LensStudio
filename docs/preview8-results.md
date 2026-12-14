# Lens Studio 0.8.0 measured results

Tester candidate on Windows x64, RTX 3090 24 GiB, NVIDIA driver 616.64, Python 3.13, Qt/PySide6 6.11.2, native ABI 8. Raw JSON and screenshots are in `validation/preview8` in the source workspace. The packaged release manifest retains incomplete acceptance gates. Optimizer changes are deferred.

## Fast image preview

Matched old Gaussian reconstruction versus sampled native footprints, same prescriptions, chart, wavelengths, source scaling and resolutions. Warm timings change chart scale each frame, so they do not measure cached-image returns. Cold optical calibrations are independently cleared. Image errors use a 384-sample CUDA Reference at 320×213. Reference itself has sampling uncertainty.

| Lens | Old p95 at 640×427 | New p95 | Old raw L1 | New raw L1 | New CPU/CUDA maximum pixel difference |
|---|---:|---:|---:|---:|---:|
| Zoom study | 50.61 ms | 22.17 ms | 8.42% | 6.59% | 0 |
| Double Gauss study | 60.64 ms | 18.49 ms | 11.25% | 9.61% | 0 |

The new image uses 25×17 fields and 48 pupil rays instead of 13×9 fields and Gaussian blur. Default desktop output increases from 320 to 640 pixels across. Physical optical defocus remains visible. Small or disconnected pupil lobes and fine distortion/caustics still require Reference.

## Refined flare accuracy

Independent dense pixel accumulation bypasses the footprint rasterizer, using two scrambled Sobol seeds, each with 4,194,304 incident rays per path and wavelength. Transport is the shared FP64 solver; this qualifies reconstruction against independent accumulation, not an independent electromagnetic model. Resolution is 320×180, pupil grid 65, two adaptive refinement levels, complete second-order path coverage and raw linear sensor data. Energy limit is 2% per channel; normalized image L1 limit is 5%.

| Lens/source X slope | Worst channel energy error | Image L1 | Dense seed difference L1 | CUDA/OptiX L1 | Result |
|---|---:|---:|---:|---:|---|
| Zoom study / 0.1 | 0.231% | 1.776% | 3.131% | 9.84e-09 | Passed |
| Double Gauss study / 0.1 | 0.427% | 0.665% | 0.593% | 2.76e-08 | Passed |
| Double Gauss study / 0.35 | 1.232% | 2.803% | 3.453% | 8.74e-09 | Passed |

The clipped-source case is included. Interactive grid-33 frames and higher-resolution, higher-order or arbitrary prescriptions are not covered by this image-error admission. Default idle refinement uses at least grid 65; dense Physical reference remains available. Refinement is a quality pass, not a 33 ms operation.

## Whole-desktop flare performance

Vulkan desktop, 1280×720 raw sensor image, grid 33, refinement disabled during timing, all paths, default three wavelengths, source Y slope 0.05 and source X changed per frame. Timing includes document publication, background tracing, diagnostics, accumulation, display conversion, ghost-table/overlay updates and a submitted RHI frame. Each row has one cold frame and 30 warm frames. Cold OptiX includes lazy initialization. Display uses normalized flare, 0 EV, 1× desqueeze and no cleanup.

| Lens | Compute | Paths | Cold | Warm p50 | Warm p95 | ≤33 ms |
|---|---|---:|---:|---:|---:|---|
| Zoom study | cuda | 6 | 182.5 ms | 78.9 ms | 97.2 ms | Missed |
| Zoom study | optix | 6 | 2869.8 ms | 78.0 ms | 92.6 ms | Missed |
| Double Gauss study | cuda | 66 | 222.2 ms | 145.6 ms | 192.7 ms | Missed |
| Double Gauss study | optix | 66 | 163.9 ms | 159.2 ms | 189.4 ms | Missed |

**The 33 ms target is unmet.** These are desktop-session measurements; WDDM reported background GPU utilization varying from 30% to 100% outside the probes. An uncontended hardware qualification is outstanding. CUDA remains the default; OptiX is explicitly selectable and falls back to CUDA/CPU. Do not interpret a close timing ratio on this host as universal default-backend admission.

The original private GPUFlareSim archive was inspected but an equivalent controllable timing run has not been obtained. The Fast comparison above is against the prior Lens Studio renderer, not the original simulator. No claim of matching its speed is made.

## Cold starts, edits and larger path sets

These are renderer timings, excluding Qt presentation. Optical edits change the first radius each frame. The 24-interface stacked study is a stress prescription, not a corrected optical design.

| Case | Resolution | Paths | Cold/elapsed | Edit p95 |
|---|---|---:|---:|---:|
| Zoom study | 1280×720 | 6 | 43.0 ms | 21.6 ms |
| Double Gauss study | 1280×720 | 66 | 91.9 ms | 103.5 ms |
| 24-interface stacked study | 1280×720 | 276 | 187.5 ms | 233.1 ms |
| Zoom higher order order 4 | 320×180 | 37 | 13.5 ms | — |
| Zoom higher order order 6 | 320×180 | 194 | 39.6 ms | — |
| Zoom higher order order 8 | 320×180 | 987 | 146.1 ms | — |

The full 11.06 MB bulk image-return floor (clear, zero-flux raster and transfer) is 2.49 ms p50 / 2.70 ms p95. This is not an isolated memcpy test, but it does not explain the whole frame gap. External-memory interop has not been added.

Zoom orders 2–8 retain all 6/37/194/987 paths. Double Gauss order 4 exceeds the current explicit 2,048-path resource ceiling and is rejected with a budget message. All measured stress renders had finite output and zero numerical failures.

## Sampling, scene parity and focus

CPU/CUDA finite-disc scene transforms agree within 2.99e−8 maximum pixel error in the tested default, rotated-grid and moved/rotated-camera cases. OptiX/CUDA raw L1 is below 9e−9 there. OptiX discs use 512-sided visibility tessellation, so these sample-point passes do not eliminate boundary approximation. Compact ghost diagnostics preserve images within 1.75e−10 and integrated energy within 3.19e−10 in the tested case.

Matched render-time noise checks use four seeds on the counterrotating anamorphic chart, complete PDFs and the 5% uniform component. This compares the former thin-ring histogram proposal with the repaired pupil-area proposal, using the same current transport and scrambled sequence.

| Proposal | Samples per seed | Mean pixel variance | Mean integrated energy | Maximum averaged pixel |
|---|---|---:|---:|---:|
| quadrature_histogram | [57, 60, 60, 60] | 0.00194855 | 484.128 | 0.564 |
| uniform_solid_angle | [96, 96, 99, 102] | 1.19578e-05 | 476.451 | 0.085 |
| field_conditioned | [36, 39, 39, 39] | 6.69285e-05 | 475.955 | 0.107 |

Pupil-area proposals improve the tested thin-ring failure substantially. Uniform sampling is faster and less noisy on this broad-pupil case; the proposal is not a universal variance win. Raw highlights are retained. Optional cleanup preserves a resolved bright patch in the fixture but can remove a real isolated unresolved feature; it stays off by default.

Focus tests compare enclosing-circle minima with independent through-focus tracing and cover flat focus, curved focus, directional astigmatism, rotated/decentered anamorphic fields, custom reference wavelength, chromatic displacement, clipping and blocked/no finite focus. In the explicit 49-versus-25 pupil convergence probe, only 1 of 9 Double Gauss fields met the strict convergence threshold. The result is correctly marked unqualified; increasing sampling is required before trusting those numerical minima.

## Runtime and delivery boundaries

Source tests, native Vulkan/D3D11/CPU desktop probes, undo/cancellation/stale-frame checks, help coverage, transformed bokeh, desqueeze coordinates and raw EXR readback are exercised. Final packaged runtime and frozen-source verification are recorded separately in the candidate evidence. The tester guide provides reproducible commands and a concise checklist. Packaged CPU self-tests include scientific records, native project/bundle round trips and EXR, STEP, PDF, DXF and ZMX consumer readback.

Clean-machine installation, CPU-only hardware, lower-memory GPUs, additional drivers, long endurance and production Blender scenes remain external gates. The existing Blender pause/resume workflow is preserved and checked in the owned desktop runtime. No optimizer update is included.
