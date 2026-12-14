# Sampling and RTX research, October 20, 2026

October 21 follow-up: [whole-frame native comparisons](sampling21-results.md)
tested these candidates at screening and normal preview sizes. All candidates
had preview or final-error regressions, so the existing R2 sampler was retained.

Prototype a band-local R2 sequence and scrambled Sobol first, then evaluate PMJ
and blue-noise error distribution for short previews. Investigate better pupil
and emitter proposals for sparse bokeh. Keep the current default until complete
images show a repeatable reduction in error at equal time. These priorities are
engineering judgments from the implementation and the screening results below;
the papers do not establish speedups for Lens Studio.

## What is already implemented

- `studio/pupil_sampling.py:104` and `native/image_sampling.h:29` implement the
  same R2 sequence: two irrational increments with a per-pixel hashed shift. The
  renderer already uses low-discrepancy samples, rather than independent noise.
- `PupilDomain.sample()` and `image_sample()` transform those coordinates using
  a field-dependent pupil proposal. The density retains 5% uniform coverage.
  Irradiance includes sensor cosine, transmission, index ratio and the complete
  mixture PDF. `refine_importance()` adds scene-weighted pilot measurements.
- `studio/render.py` interleaves wavelengths using the global sample index. With
  three wavelengths, one band sees indices 1, 4, 7, and so on. A new sequence must
  account for the samples actually assigned to each band.
- `native/query.cu` traces the optical prescription with the FP64 lens routines
  before calling `optixTrace()` for imported triangles and visibility. Its flare
  branch calls `flare_transport()` directly. Running lens code in an OptiX
  ray-generation shader does not itself make that lens arithmetic RT-core work.
- `sensor_origins()` and `image_sample()` currently launch at pixel centers.
  Pupil sampling and finite-pixel antialiasing are separate changes.

## Bounded screening experiment

`scripts/probe_reference_sampling20.py` evaluates actual FP64 CUDA transport at
15 sensor locations and one wavelength. All candidates use the same fixed pupil
importance distribution and PDF. Eight randomized trials use 8, 32, 128 and 342
samples per location. Two independently jittered 256 by 256 grids provide the
reference, totaling 131,072 samples per location. Nothing in the production
sampler was replaced.

The Sobol candidate is SciPy's **LMS+shift** scrambling; this experiment does not
implement nested Owen scrambling. The R2 band-local candidate retains the first
sample phase and advances by one per band instead of three. Sobol balance is
strongest for power-of-two prefixes; arbitrary prefixes such as 342 must still
be measured. Skipping or thinning a Sobol sequence can break its balance.
[SciPy Sobol documentation](https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats.qmc.Sobol.html)

Mean relative RMSE over eight trials, measured against the reference integrals:

| Case | Samples per band | Current R2 | Band-local R2 | Scrambled Sobol |
| --- | ---: | ---: | ---: | ---: |
| Singlet chart | 8 | 0.21598 | 0.31332 | 0.27839 |
| Singlet chart | 128 | 0.06463 | 0.04851 | 0.04486 |
| Singlet chart | 342 | 0.02652 | 0.02559 | 0.02559 |
| Double Gauss chart | 8 | 0.29910 | 0.29705 | 0.32510 |
| Double Gauss chart | 128 | 0.09019 | 0.06296 | 0.05898 |
| Double Gauss chart | 342 | 0.04325 | 0.03658 | 0.02908 |

At 128 samples, scrambled Sobol reduced this error by 30.6% and 34.6% on the two
chart cases. Its eight-sample results were worse. The two dense chart references
disagreed by about 0.20 to 0.22%, well below these screening errors.

The sparse bokeh reference replicas disagreed by **13.36%**. At 342 samples all
three methods still had large errors. Those data cannot reliably rank bokeh
samplers. They motivate a separate investigation of rare emitter hits and
proposal quality; they do not prove the cause or qualify a replacement.

This screen measures equal ray counts, one wavelength and a few pixel-center
integrals. It does not measure native sample-generation cost, full-image noise
spectra, temporal stability, chromatic errors or equal-time convergence. It
cannot justify lowering factory samples or changing the default. Raw results,
trial errors, SciPy version and native binary hashes are in
`.build-tmp/render-jitter20/sampling-screen.json`.

Reproduce with:

```powershell
& ./.venv/Scripts/python.exe scripts/probe_reference_sampling20.py `
  --output .build-tmp/render-jitter20/sampling-screen.json
```

## Methods worth testing

| Method | Expected role in this renderer | Next experiment |
| --- | --- | --- |
| Band-local R2 | Small change that gives each wavelength a contiguous sequence | Preserve the first-sample phase, use a separate ordinal per band, and compare full-image convergence at the existing total budgets |
| Owen-scrambled Sobol | Candidate for progressive Reference sampling | Implement matching CPU/CUDA integer generation; compare ordinary prefixes, per-band prefixes and independent randomizations |
| Progressive multi-jittered (PMJ) | Candidate for good early 2D pupil coverage | Compare 2D stratification and arbitrary prefixes against both R2 and Sobol |
| Spatial/spatiotemporal blue noise | Candidate for less objectionable low-sample preview noise | Measure screen-space and temporal error after the actual pupil warp, including navigation and accumulation resets |
| Better pupil/emitter proposals and MIS | Candidate for narrow bright bokeh and disconnected pupils | Measure missed support in pilots, test more targeted proposals, and evaluate every contributing PDF |
| Four-dimensional pixel and pupil sampling | Separate finite-pixel antialiasing feature | Integrate subpixel area with explicit filter/normalization semantics and test focused edges as well as defocus |
| Area ReSTIR | Larger research project for defocus sample reuse | Derive mappings and density changes through the real lens before attempting spatial/temporal reuse |
| NILE | Longer-term sampler architecture for combined low-dimensional domains | Revisit if pixel, pupil, spectral or temporal dimensions need coordinated sampling |

Owen scrambling and Sobol variants address distribution and error structure;
unscrambled Sobol can show strong patterns. PBRT also distinguishes global Sobol,
padded 2D Sobol and ZSobol, which distribute error differently. No variant is
established as the best fit here.
[PBRT, Sobol samplers](https://pbr-book.org/4ed/Sampling_and_Reconstruction/Sobol_Samplers)

PMJ sequences are progressive and stratify both 1D and 2D projections, with
variants targeting blue-noise spectra and interleaved classes. That makes them
a relevant alternative for this renderer's two pupil coordinates.
[Christensen, Kensler and Kilpatrick, 2018](https://seanet.com/~myandper/abstract/egsr18.htm)

Blue noise can improve perceptual error distribution without delivering the
lowest integration error. NVIDIA's work specifically distinguishes low-sample
spatiotemporal stability from high-sample convergence. Lens Studio does not
currently have the same TAA pipeline, so those published temporal gains cannot
be transferred directly.
[NVIDIA STBN, part 1](https://developer.nvidia.com/blog/rendering-in-real-time-with-spatiotemporal-blue-noise-textures-part-1/),
[part 2](https://developer.nvidia.com/blog/rendering-in-real-time-with-spatiotemporal-blue-noise-textures-part-2/)

For rare emitters, a second proposal aimed at bright contributing regions could
matter more than the point pattern. Any lens-aware proposal needs valid density
evaluation and the appropriate mapping/Jacobian through refraction; disconnected
branches must retain support. This is a hypothesis to test using measured pilot
coverage. The existing uniform mixture remains part of that test.
[PBRT, multiple importance sampling](https://www.pbr-book.org/4ed/Monte_Carlo_Integration/Improving_Efficiency)

Area ReSTIR explicitly extends reuse to the four-dimensional film/lens domain
for defocus and antialiasing. Its real-lens applicability still needs new mapping,
visibility and weighting work. Lens edits would invalidate reuse, and reused
estimates could not replace Jitter's independent physical validation.
[Zhang et al., Area ReSTIR, 2024](https://research.nvidia.com/publication/2024-07_area-restir-resampling-real-time-defocus-and-antialiasing)

NILE, published in July 2026, coordinates specialized low-dimensional samplers
with a higher-dimensional sequence. It is relevant to a future combined camera
sampler, but its additional architecture is not yet justified by this 2D screen.
[Ahmed et al., NILE, 2026](https://research.nvidia.com/labs/rtr/publication/ahmed2026nile/)

## RTX acceleration

The existing imported-scene path already uses a triangle BVH with OptiX. On the
RTX 3090, dedicated RT hardware accelerates BVH traversal and triangle tests;
the FP64 lens intersections and refraction remain programmable arithmetic.
GA102's FP64 throughput is 1/64 of its FP32 throughput. My assessment is that
lowering the number of rays needed for the same error is the most direct way to
reduce expensive lens work while preserving the optical model.
[NVIDIA GA102 architecture, pages 10 and 17–18](https://www.nvidia.com/content/PDF/nvidia-ampere-ga-102-gpu-architecture-whitepaper-v2.pdf)

Profile imported mesh traversal and shading separately from the sequential lens
trace before expanding OptiX. Converting exact optical surfaces into triangles
would introduce a geometry approximation requiring its own accuracy contract;
there is no evidence here that such a conversion would meet the reference goals.

Shader Execution Reordering is worth investigating for divergent scene workloads
on newer hardware. Hardware SER was introduced with Ada, so it is not a speedup
target for this Ampere RTX 3090. Any future integration needs capability checks
and the current path as fallback.
[NVIDIA OptiX programming guide, section 8](https://raytracing-docs.nvidia.com/optix9/guide/optix_guide.250130.A4.pdf)

## Acceptance for a production sampler

1. Keep transport, all enabled physical models, full pupil support, PDFs and
   spectral normalization unchanged. Version the sampling choice and its seeds.
2. Establish identical CPU/CUDA coordinates and matching diagnostics. Verify
   progressive prefixes, tiles, cancellation and resume, wavelength interleaving
   and partial batches. Preserve explicit sample counts.
3. Compare full images at equal time as well as equal rays. Include focused chart
   edges, deep defocus, small bright emitters, clipped/disconnected pupils,
   cylinders/aspheres, physical weighting and an imported mesh.
4. Use multiple independent randomizations and a reference whose own error is
   below the comparison. Measure linear-image error, energy, spatial error and
   temporal behavior using the existing feature-specific acceptance limits.
5. Retain conventional Jitter exploration and independent CPU verification.
   Neither cleaner-looking noise nor a faster unchanged candidate is evidence
   of improved optical accuracy.
