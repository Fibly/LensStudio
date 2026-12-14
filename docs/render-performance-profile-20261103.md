# Renderer performance profile, November 3, 2026

This report profiles the current redesign renderer, the native area-map engine
behind `studio/frame.py`, on the RTX 3090, driver 621.01. It covers Fast and
regular flare, Fast bokeh and the Fast Focus chart. The renderer was unchanged.
Every measured flare and bokeh frame reported `numerical_qualified`; this profile
makes no accuracy claim.

Evidence and scripts are in `validation/render-perf-profile-20261103/`. Source
and binary hashes are recorded in `source-identity.txt`. At measurement, the
production `studio/lens_gpu.dll` was newer than every native source.

## Method

- `profile_case.py` renders the Double Gauss study example through
  `frame.prepare` / `frame.render_frame` after a 32-pixel warm-up. It records
  wall time, native phase timers and a cProfile of the host Python.
- Nsight Systems CUDA traces record GPU kernel time and GPU idle time.
- `instrument.py` copies `native/` and adds region timers to the adaptive engine
  (`native/flare_adaptive.h`) without changing control flow or arithmetic.
  `build.ps1` builds that copy (sm_86 only) outside the project. The harness
  loads the instrumented copy only inside the profiling process; the shipped
  DLL is untouched. Each region reports host seconds and seconds spent waiting
  for device downloads. Waits inside the raster's final sync and the
  shared-prefix DAG trace count as host time.

The host was shared with desktop applications (GPU 8-22% busy before runs).
Most cases have one or two repeats, so differences under about 10% should be
treated as noise.

## Results

| Case | Frame | Host C++ | Waiting on GPU | Notes |
| --- | ---: | ---: | ---: | --- |
| Flare, Fast, 160 px | 2.5-2.8 s | 2.09 s | 0.29 s | 15 native calls, 66 paths x 3 bands |
| Flare, regular, 160 px | 8.0-8.4 s | 7.13 s | 0.56 s | 15 native calls |
| Flare, Fast, 640 px | 12.0-15.1 s | 13.46 s | 0.80 s | 21 calls (6 workspace splits) |
| Bokeh, Fast, 160 px | 6.0-6.9 s | 4.55 s | 0.99 s | 105 calls: one per light and band |
| Focus chart, Fast, any size | about 1 hour (extrapolated) | | | 105,216 target maps; GPU-bound |

Python accounts for negligible time on every route: more than 99% of frame time
is spent inside native calls.

### Flare and bokeh are host-bound

In the traced Fast flare frame at 160 px, the GPU was busy for 0.45 s of 3.06 s
(15%). The adaptive engine keeps the refinement mesh on the CPU. Each refinement
level, edge bisection step and boundary-chord probe requires a synchronous round
trip: build vectors, upload, launch, wait, download and update hash maps. GPU
work per step is small, so CPU bookkeeping dominates.

Largest regions, summed over the frame (host + wait seconds):

| Region | Flare Fast 160 | Flare regular 160 | Flare Fast 640 |
| --- | ---: | ---: | ---: |
| Witness leaf search (setup) | 0.34 | **2.90** | 0.50 |
| Edge bisection: trace launch and classify | 0.35 | 0.87 | **2.48** |
| Midpoint cache hash work, per level | 0.22 | 0.63 | **2.21** |
| Trace and split round trip, per level | 0.16 | 0.35 | 1.36 |
| Mesh rebuild (green splits), per level | 0.15 | 0.38 | 1.01 |
| Index/candidate vectors and sort, per level | 0.14 | 0.35 | 1.01 |
| Final mesh assembly and uploads | 0.13 | 0.33 | 0.99 |
| Raster (including its GPU sync) | 0.10 | 0.23 | 0.39 |

- **Witness leaf search.** For each witness point, setup scans launch triangles
  until it finds one containing the point (O(witnesses x triangles)). The launch
  mesh and witnesses are identical across calls within a frame, but the search
  repeats for each band and path batch. Regular uses 4,096 witnesses on the
  grid-49 mesh; this loop accounts for 36% of the regular frame.
- **Hash maps and full-array uploads.** The midpoint cache, split-edge map and
  shared-position deduplication in `trace_new` use `std::unordered_map`s rebuilt
  or probed for every new point. Although the point array is append-only, the
  whole array is re-uploaded from pageable memory twice per level. These costs
  grow with the mesh and dominate at 640 px.
- **Bokeh** uses the same engine, with one native call per light per band
  (35 x 3), each carrying about 12 maps. Fixed per-call setup and the bisection
  round-trip chain therefore repeat 105 times.

### The Focus chart is GPU-bound and algorithmically expensive

On the Double Gauss example, the chart route creates a 692 mm object disc and
105,216 aperture target maps (1,728 base cells, almost all subdivided to depth
4). The 16-pixel qualification reference fixture had 1,728 maps, so its 6-second
timing did not expose this scaling. Map count does not depend on image size.

The 73 calls observed before stopping took 2.0-3.9 s each per 256 maps (median
2.9 s, mean 3.0 s; `chart-example-calls.log`). The frame needs about 1,230
calls, giving an extrapolated Fast frame time of about an hour. With subdivision
disabled (`target_depth=0`, 5,184 maps), the trace shows
`footprint_texture_kernel<true>` at 2.52 s per launch, 98.6% of GPU time. The
kernel integrates the bilinear 3072 x 1728 chart texture exactly over every
launch triangle by clipping it against each texel row it covers. Each map
re-integrates the visible chart through its own mesh.

Two independent multipliers set the cost: target-map count (61x the base cells)
and per-map texture integration, which scales with texels covered. No measured
Fast chart frame on the example completed within 30 minutes.

## Recommendations

Flare and bokeh do not need a renderer redesign. The GPU is idle 80-95% of each
frame, and specific host loops account for the time. These can be replaced
without changing results:

1. **Locate witnesses once per launch mesh.** Cache the leaf per witness across
   calls within a frame, or bucket triangles on a grid and test candidates in
   index order. Preserving the first containing triangle keeps results
   bit-identical. Expected saving: about 2.9 s of 8.1 s (regular 160 px) and
   0.3-0.5 s in Fast.
2. **Replace the hash-map bookkeeping and full re-uploads.** Use flat sorted
   arrays or open addressing for the midpoint cache, split edges and position
   deduplication. Upload only appended points through pinned staging. The
   affected regions account for about 1.5 s of regular 160 px and 6-7 s of
   Fast 640 px.
3. **Batch bokeh maps across lights.** Carry each map's light colour in the map
   record so one call per band can hold up to 256 maps from many lights. This
   requires an ABI change and would reduce 105 calls to about 6, removing most
   per-call setup and round trips.

If 1-3 do not reach the matched-quality target, consider moving refinement
bookkeeping onto the GPU so each level costs one launch sequence with no host
traversal. Decide whether to make this larger change from the post-fix profile.

The Focus chart and Depth study share textured object-role maps and need an
estimator redesign before either can be a usable default. Evaluate the following
against the existing chart, black, checker and Depth references:

- integrate the bilinear texture over each clipped polygon from 2D moment tables
  (edge integrals of summed-area moments), so per-triangle cost scales with
  polygon edges instead of covered texel rows;
- revisit the target subdivision rule, which currently subdivides almost every
  cell when the object disc is large;
- compare with a reverse camera-node estimator for the chart plane, which the
  route already uses for the surround.

Any renderer or estimator change must pass the existing accuracy gates; this
profile sets no tolerance.
