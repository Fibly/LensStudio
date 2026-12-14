# Rendering speed and quality research, October 21, 2026

**Follow-up: conditional mapping was tested and rejected as a default.**
The [integration follow-up](field-sampling21-results.md) found runtime overhead
against the preserved application. The original timing pairs compared modes
inside one larger prototype kernel; they do not establish application throughput.
The current CPU sampler received a separate bit-preserving field-search repair.
The remainder records the original research pass and its quality gains.

The original guarded method showed the following results.
It reduced complete-image error on every analytical scene tested. At normal
preview size it retained the first 96 samples exactly and reduced final RMSE by
6.3–11.2%, with elapsed time about unchanged. It remains an inactive experiment:
the boundary-hardened version still needs native coordinate, CPU-renderer and
OptiX qualification. The working renderer and portable package were not changed.

The separate render/accumulation fusion experiment was rejected. It returned
identical images but did not improve normal-size render time.

## Coordination and current speed improvements

The renderer, hardening, cache/scene and scientific-audit chats coordinated exact
file ownership, storage accounting and GPU timing. The hardening chat stopped its
baseline GPU work before this experiment and resumed ownership afterward. All
experimental DLLs loaded only in the benchmark processes; no shared DLL was
swapped. The hardening chat owns final application/package/endurance validation.

The cache chat also repaired repeated projection on an unchanged Fast bokeh cache
hit. Its recorded CPU medians fell from 5.804 to 0.272 ms for the singlet and from
9.045 to 0.910 ms for Double Gauss, with identical returned pixels. I checked the
saved timings, source identities and report. These are 80 × 53 warm cache hits,
160 samples per implementation, on a shared host; they do not measure a fresh
Reference image or establish a 10–21 times whole-render speedup. See
[the cache repair report](companion-cache21-results.md).

## Resident render/accumulation fusion

The candidate combined the Reference ray kernel and the separate accumulation
kernel. It retained a rounded float32 sample, a rounded weighted product and the
original addition order, plus one synchronization/cancellation boundary per tile.
All lanes, including clipped and partial-block rays, reached the shared status
reduction. Transport, sampling, proposals and sample counts were unchanged.

On the RTX 3090, driver 617.42:

- 48 alternating A/B pairs covered eight scenes at 320 × 214.
- 80 pairs covered five scenes at 640 × 427.
- Every compared frame was bit-identical, with all 13 ray-status counts equal.
- Twenty-seven additional paired cases covered irregular dimensions, partial
  wavelength batches, nonzero starts, thermal/scene changes and reset after a
  pre-cancelled request. Separate CPU image comparisons passed at existing
  `rtol=3e-6`, `atol=1e-9`; input projects stayed unchanged and warmed allocation
  counts stayed bounded. The same checks also passed for the separate warp DLL
  in its unchanged baseline mode.

Normal-size six-sample updates, median over 16 alternating pairs:

| Workload | Original | Fused | Original / fused |
| --- | ---: | ---: | ---: |
| Singlet | 7.899 ms | 7.901 ms | 1.000 |
| Zoom | 10.672 ms | 10.707 ms | 0.997 |
| Double Gauss | 22.556 ms | 22.393 ms | 1.007 |
| Double Gauss bokeh | 22.815 ms | 23.055 ms | 0.990 |
| Double Gauss, polarization | 93.771 ms | 93.799 ms | 1.000 |

These differences do not justify additional kernel complexity. Fusion stays
inactive; there is no claimed Reference throughput improvement from it.

## Conditional pupil sampling

The existing renderer inverts one flattened CDF to select a radial/angular pupil
cell. The new experiment samples the radial marginal with one R2 coordinate and
the angular conditional with the other. Cell probabilities, the 5% uniform
component, solid-angle PDF, sensor-cosine factor, spectral response and FP64 lens
transport stay the same. The R2 sequence and wavelength interleaving also stay
the same. This changes how the existing sequence covers a nonuniform proposal.

The derivation follows marginal/conditional inversion of a piecewise-constant
2D density. It does not imply that one mapping must have lower finite-sample
error. [PBRT, Piecewise-Constant 2D Distributions](https://www.pbr-book.org/4ed/Sampling_Algorithms/Sampling_Multidimensional_Functions#Piecewise-Constant2DDistributions)

An unrestricted switch lowered final error but worsened the three-sample bokeh
preview by 11.5%. Protecting the first 24 samples still raised 96-sample error by
about 3% on Gauss and polarization. Both fail the preview gate. The retained
research candidate protects the first **96 total samples**, then uses conditional
inversion for later draws. Early 3/24/96-sample images were bit-identical at every
tested seed. Importance pilots were completed before timing and were not changed
by randomizing or switching final sample draws.

Three seeds were used: 0, 2654435769 and 2246822507. Seven 96 × 64 analytical
scenes covered singlet/Gauss/anamorphic charts, defocus, small bright bokeh,
decentering/clipping and polarization. Every final 1026-sample RMSE improved,
by 5.2–13.7%. The seven-scene guarded comparison has 42 whole-frame trials.

The normal-size follow-up used complete 640 × 427 linear RGB images and three
trials per method and scene. Below, ratios are candidate RMSE divided by current
R2 RMSE; a ratio below one is better. Times include draws, diagnostics, readback
and trial accumulation, excluding the shared completed importance pilots.

| Scene | RMSE ratio at 384 samples | RMSE ratio at 1026 | Prototype flat mode at 1026 | Prototype conditional mode |
| --- | ---: | ---: | ---: | ---: |
| Singlet chart | 0.744 | 0.937 | 0.921 s | 0.929 s |
| Double Gauss chart | 0.694 | 0.888 | 3.446 s | 3.449 s |
| Double Gauss bokeh | 0.736 | 0.928 | 3.548 s | 3.582 s |

![Conditional pupil mapping error relative to current R2](images/render-speed21-convergence.png)

The measurements support a quality improvement at a similar sample/time budget
in these scenes. They do not establish a general speedup at matched error or
justify reducing factory samples. The actual balanced 1026-sample budget was
retained, including the less favorable arbitrary 342-sample per-band prefix.

Dense reference means and their exact scene sources were reused from
[sampling21](sampling21-results.md). Their estimated relative RMSE is 0.003547,
0.002546 and 0.004187 respectively. These are Sobol-family reference estimates,
not sampler-independent ground truth or absolute optical validation. Small
candidate differences near that floor need fresh independent references.

## Endpoint/PDF proof and remaining admission

The exact candidate conditional-transform block also ran as a separate host DLL.
Hand-derived binary-probability cases passed. Three independent million-sample
frequency tests included uneven weights, exact zero rows/columns in the learned
input, and tiny weights. The complete mixture kept all cells positive. Returned
PDFs agreed with independently identified output cells; PDF integrals were one
to floating precision. Chi-squared p-values were 0.283, 0.059 and 0.175.

Adversarial inputs at CDF and near-one boundaries exposed a finite-precision
problem: the original prototype could produce one, or a value just outside its
selected cell. A separate hardened prototype clamps to that cell's half-open
bounds. It passed the same literal, three-million-sample PDF and explicit
boundary checks with no escapes. **The GPU image measurements above are from
the pre-clamp prototype.** The hardened header was tested on the host only.

The original admission checklist was:

1. Integrate the hardened mapping in the real Python CPU and shared CUDA/OptiX
   sampling paths, keeping pilots and the protected 96-sample prefix unchanged.
2. Check actual CPU/CUDA coordinates and PDFs, field selection, boundary cases,
   tiles, partial batches, scene/state isolation and mid-render cancellation.
   Retain per-tile synchronization and failed-batch publication behavior.
3. Recheck complete images on the final paired binaries, including imported
   meshes, aspheres/cylinders, physical models, early previews and fresh references
   from an independent sampling family. Measure equal-time and matched-error
   behavior without a competing owned GPU producer.
4. Have the hardening chat run affected/full-suite and packaged acceptance on the
   final source identity. Keep scientific, hardware and clean-machine gates open.

## Research priorities

| Technique | Decision from this pass |
| --- | --- |
| Guarded conditional pupil mapping | Later targeted integration passed quality/backend checks but failed runtime admission; retained as inactive research. |
| Resident render/accumulation fusion | Rejected at present; no useful measured time gain. |
| Reference CUDA graphs | Defer until profiling shows launch overhead dominates. Existing flare graphs are separate. Graphs can reduce submission overhead, but published microbenchmarks do not establish a gain for this renderer. |
| Better scene/emitter proposals | Next quality investigation after mapping; preserve full support and every contributing PDF. Sparse bright emitters can need better proposal information rather than a different point sequence. |
| PMJ/blue noise/NILE | Later sampling research. Prior Sobol/R2 replacements regressed some complete images; no global replacement is qualified. |

Relevant primary research:
[NVIDIA CUDA graph launch measurements](https://developer.nvidia.com/blog/constant-time-launch-for-straight-line-cuda-graphs-and-other-performance-enhancements/),
[Practical Product Sampling](https://research.nvidia.com/publication/2020-07_practical-product-sampling-fitting-and-composing-warps),
[NILE, July 2026](https://research.nvidia.com/labs/rtr/publication/ahmed2026nile/).

## Reproduction and evidence

Source preparation and both benchmark runners are retained in `scripts/`.
[Experiment instructions](../experiments/render_speed21/README.md) describe
isolated builds. The scripts never install a DLL. Candidate builds here target
sm_86 only; they are development experiments, not release payloads.

Local evidence is under `validation/render-speed21/`: `candidate/`, `fusion-screen/`,
`fusion-default-size/`, `warp/`, `warp-baseline-parity/`, `warp-screen/`,
`warp-guard-screen/`, `warp-guard96-screen/`, `warp-guard96-default-size/`,
`warp-clamped/`, and `summary.json`. It includes raw per-trial errors/times, images,
source/native SHA-256 identities, compiler logs and host PDF proofs. No additional
dense-reference copies or complete runtimes were made.

The relevant production native sources and all three runtime DLL/PTX files still
match the preserved baseline byte for byte. Scoped Ruff and `git diff --check`
passed. This pass made no production renderer changes and does not claim package
or release qualification. Its evidence occupies about 24 MB logical bytes within
the primary chat's shared StorageGuard campaign; the primary owns final accounting.
