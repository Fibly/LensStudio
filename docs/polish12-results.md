# Lens Studio 0.12 results

Measurements for the 0.12 polish pass.
All timings are wall-clock on the development machine (RTX 3090, Windows 11,
CUDA backend unless noted) with no other GPU work running. Each "before" value
was recorded before the related change landed, using the same script.

Scripts:

- `scripts/measure_interaction12.py`: desktop interaction latency, driven with
  synthetic Qt input in the real window.
- `scripts/benchmark_flare12.py`: warm flare frames at 1280×720.
- `scripts/qualify_flare11_accuracy.py`: dense-reference flare accuracy gate.
- `scripts/capture_doc_screenshots.py`: documentation screenshots.

## Interaction

| Measurement | Before | After |
| --- | --- | --- |
| Process start to window | 3,421 ms | 1,667 ms |
| Process start to first image | 4,033 ms | 2,663 ms |
| Drag: drafts presented over 90 moves | 1 | 42 (every 40 ms, p95 48 ms) |
| Drag: first draft after the first move | 615 ms | 117 ms |
| Drag: GUI time per move, p50 | 5.2 ms | 2.3 ms |
| Exposure: GUI time per change, p50 | 9.3 ms | 3.5 ms |
| Field scrub: drafts presented over 60 moves | 0 | 30 |
| Exposure: Undo entries for 20 changes | 20 | 1 |
| Exposure: optical jobs queued | 0 | 0 |
| Flare bench drag: interval between drafts, p50 | 38 ms | 18 ms |
| First bokeh request to image | 10.2 ms | 18 to 20 ms |

Release after a drag keeps the draft on screen until the refined image
arrives (85 ms); no blank frame is shown.

First bokeh is slower than the 10.5 ms measured after Phase 2 because the
request now waits behind whichever progressive reference sample holds the
preview GPU (about 12 ms each). The bokeh image itself takes 0.9 ms on an idle
context. Across repeated requests in the window it varied from 4 to 35 ms,
inside the 100 ms target.

## Rendering throughput

| Measurement | Before | After |
| --- | --- | --- |
| Flare frame, Double Gauss (66 paths) | 31.8 ms | 12.2 ms |
| Flare raster stage, Double Gauss | 21.2 ms | 3.0 ms |
| Flare trace stage, Double Gauss | 4.0 ms | 3.0 ms |
| Flare frame, Zoom study (6 paths) | 7.8 ms | 6.1 ms |
| Image presentation per frame | 17 ms | 3.5 ms |
| Fast calibration, Double Gauss | 24 ms | 15 ms |
| Reference sample, Double Gauss 640×427 | 15.3 ms | 11.8 ms |
| GUI accumulation per 1280×720 sample | 8.3 ms | 3.0 ms |
| Aspheric Double Gauss flare trace | 41.9 ms | 37.8 ms |
| Software 3D layout frame, Double Gauss | 37.6 ms | 12.6 ms |
| CPU footprint raster, 40-path bench | 491 ms | 146 ms |

Main contributors:

- Exact single-edge pixel coverage in registers instead of a polygon clip
  (raster 21.2 → 3.2 ms), per-tile constants for fully covered tiles and a
  compacted scatter list.
- Sine and cosine evaluated only for cylinder surfaces; sign-case interval
  products and reused endpoint residuals in aspheric root isolation.
- Small flare DAG levels launched over at least twice the SM count.
- One-pass RGBA packing with a gamma lookup table; read-only frames shared
  with the view without copies.
- Immutable quadrature origins and a cached sampling proposal, so per-sample
  setup is not repeated.
- In-place FP64 accumulation on the GUI thread.

## Accuracy

The dense-reference flare gate requires channel energy error below 2% and L1
below 5%.

| Case | Energy error | L1 |
| --- | --- | --- |
| Zoom study, light 0.1 | 0.23% | 1.78% |
| Double Gauss study, light 0.1 | 0.43% | 0.67% |
| Double Gauss study, light 0.35 | 1.23% | 2.80% |

These values are unchanged from before the pass. Native changes were checked
against saved reference images: transport and CPU raster changes are
bit-identical, and GPU raster changes differ only by the run-to-run atomic
accumulation order (one float32 ULP).

## Evaluated and not changed

| Item | Finding |
| --- | --- |
| 2.3 Coalesce moves with a 0 ms timer | Windows already delivers one coalesced move per event-loop pass. |
| 2.3 Paths from a numpy `QPolygonF` | Slower in PySide6 than `lineTo` (43 vs 18 µs per path). |
| 4c.3 FP32 compensated tile sums | No gain (3.34 vs 3.37 ms); the tile pass is limited by divergence, not FP64 rate. Two tiles per block also gave no gain. |
| 4e.2 GPU classification of blocked bokeh rays | The CPU check costs about 0.2 ms per band, less than a GPU round trip. |
| 4b.6 Polynomial flag in the packed surface | The type is already packed; the remaining scan is negligible and an ABI bump is not justified. |

## Deferred

| Item | Reason |
| --- | --- |
| 4b.4 One DAG launch for all bands | Needs per-band surfaces, models, outputs and raster colours in one native call. Expected gain about 1 ms per Double Gauss frame. |
| 4b.5 Forward-prefix cache for polynomial lenses | Forcing the shared-prefix DAG for an aspheric Double Gauss measured 52.3 ms against 38.0 ms for independent streaming. |
| Span-based tile raster | The remaining raster cost is per-pixel divergence over small footprints; this needs a different algorithm. |
| 4d.2 CUDA and Qt RHI interop | Presentation is already about 3.5 ms; interop needs a texture share per graphics backend plus device-loss handling. |
| Radiometric default exposure | The default preview is dim at 0 EV because images are in relative irradiance. Changing defaults would alter saved projects, so it is left to the EV control. |

## External checks still required

These need a person or other hardware and were not run in this pass:

- packaged desktop passes on CPU, Vulkan and D3D11 at DPR 1 and 1.5 and font
  scales of 80% and 160%;
- a keyboard-only walkthrough of the README first-design flow;
- physical mouse and keyboard confirmation of the input-widget fixes marked
  [Qt] in the plan;
- other GPUs and drivers, including the new SM 10.0 and 12.0 builds.
