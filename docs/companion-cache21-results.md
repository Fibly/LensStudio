# Coordinated cache and scene repairs, October 21, 2026

This pass repaired eight issues in `studio/fast_preview.py`, `studio/trace_cache.py`
and `studio/scene.py`, while the primary hardening chat handled window lifecycle,
optical workers and program-wide acceptance. Existing rendering, Jitter and
persistence changes were preserved.

## Repairs

| Issue and trigger | Result |
| --- | --- |
| Shared transport raises `TimeoutError`. The subscriber treated the finished failure as another polling timeout and spun indefinitely. | Finished futures propagate their actual result or exception. |
| A cancelled Fast request finds a cached calibration or image. | Cancellation is checked before reuse and after raster completion. |
| A Fast image is reused. Its report lost the backend that produced it. | Cached images retain their CPU/CUDA backend. |
| An unchanged bokeh frame is requested. The image cache was checked after rebuilding every light-plane footprint. | The cache is checked before reprojection. |
| Repeated large preview sizes fill a cache limited only to 16 images. | Retained image pixels are limited to 32 MiB per FastPreview instance, with recent-use eviction. |
| A glTF mesh is instanced with the same texture. Each node decoded and copied that texture again. | Decoded images share one immutable scene-owned texture and one upload identity. Geometry transforms remain distinct. |
| Fast rasterization reports a lost GPU device. Local fallback swallowed the typed device error. | The existing PreviewService CPU retry receives the error and identifies the device for retirement. |
| Large spectra or depth studies fill a cache limited only to eight calibrations. | Retained calibration buffers are limited to 64 MiB per instance. Views count their full owning allocation once. |

Frames and calibrations larger than the cache limits still render and return
normally, without retention. Bokeh retains its transient exit rays through that
render even when the calibration is too large to cache. The limits cover retained
cache arrays, not the current frame, temporary work, other caches or native/GPU
allocations. Optical equations, quadrature, wavelength weights and sample counts
were unchanged.

## Verification

Ten focused regression tests in `tests/test_companion_cache_findings.py` cover
these repairs. Their failure paths were observed before the corresponding fixes,
including weak-reference checks proving that evicted buffers are released.

- 41 cache/calibration/preview tests passed after the final production change:
  `validation/companion21/cache-tests.xml`.
- 14 additional bokeh, scheduler, native scene-shading and idle-calibration
  consumer tests passed: `validation/companion21/consumer-tests.xml`.
- Targeted Ruff checks passed. The configured Mypy boundary passed for 19 files.
- The existing Blender loopback regression passed outside the network-restricted
  sandbox. Its initial socket permission failure was environmental.
- Native CPU and CUDA calibration checks included the supported 65-band spectrum;
  scene coverage included actual CUDA/OptiX shading and host/device pixel agreement.

This is 55 affected tests after the final source change, plus the separate
loopback check. The primary chat owns full-suite, packaged runtime and endurance
qualification. These focused results do not establish clean-machine, scientific
accuracy, whole-render performance or release readiness.

## Cached bokeh timing

The runnable probe is `scripts/benchmark_fast_cache21.py`. It loads the original
FastPreview module from commit `08864d8432704869b29a4a6f8414e55d0f886e24`
alongside the repaired module, using the same current dependencies and native
binary. Each case uses CPU rasterization at 80 by 53 pixels, verifies identical
pixels, then measures 160 warm cache hits per implementation in alternating
blocks. It measures reuse of an unchanged image, not navigation, a new frame or
Reference rendering. Other chats were active on the host, so these are local
comparisons rather than isolated performance admission.

| Scene | Original median | Repaired median | Original p95 | Repaired p95 |
| --- | ---: | ---: | ---: | ---: |
| Studio singlet | 5.804 ms | 0.272 ms | 5.937 ms | 0.361 ms |
| Double Gauss study | 9.045 ms | 0.910 ms | 9.603 ms | 0.985 ms |

The measured median improvement was 21.3 times and 9.9 times respectively, with
bit-identical returned pixels. Exact hashes, settings and timings are in
`validation/companion21/cache-benchmark.json`.

Run from the project root:

```powershell
./.venv/Scripts/python.exe scripts/benchmark_fast_cache21.py
```

The primary chat owns the shared StorageGuard run. Companion output stayed in
`validation/companion21` and `.build-tmp/companion21`; no package or build tree was
copied. File identities and the companion patch are in the evidence directory.
