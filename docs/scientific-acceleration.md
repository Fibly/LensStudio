# Scientific reliability and acceleration in 0.6.4

Schema 4 is unchanged. Native engines and the OptiX shader use ABI 7 and must be
rebuilt together. The loader reports incompatible engines/shaders explicitly.

Scientific aiming uses physical clear-cap branches for residuals and implicit
derivatives. Extrapolated charts can still locate blocked geometric rays, while
surviving rays must reach their requested physical stop coordinates within the
existing 1e-8 mm tolerance. Physical and extrapolated charts use spatial indices
and bounded local refinement. Ambiguity and failed recovery remain diagnostics.

Reverse-pupil illumination includes bounded surface-coordinate Fermat/Snell
recovery. Each recovery has finite evaluation/time budgets and cooperative
cancellation. It never classifies an exhausted search as physical impossibility.
A separate 80-digit Decimal verifier checks supplied-path sag, refraction and
clear-aperture residuals against the exact packed prescription. It now verifies
first admitted intersections for analytic conics and planes. Polynomial-asphere
ordering uses bounded exact rational Bernstein covers on the 80-digit ray, at
1e-30 mm ordering resolution. Exhausted ordering budgets remain unqualified;
global chart coverage and path uniqueness retain separate limits.

The 243 historical targets and five backward-warning prescriptions are preserved
in local audit staging with source hashes, conversions, original targets and
settings. The [aiming21 pass](aiming21-results.md) completely excludes physical
paths for all 243 unchanged conditions at the existing tolerance. Scientific
illumination can give these proved exclusions zero contribution; exhausted or
ambiguous searches still leave a calculation unavailable. The earlier audit of 53 affected
prescriptions completed 34 spot, 37 reverse-illumination and 47 wave calculations;
wave sampling and convergence flags still determine scientific qualification.
Original source files were not changed. Raw third-party prescriptions and analysis
snapshots are excluded from the application package.

Reference CUDA previews generate the same half-cell hashed samples and complete
5-percent-uniform importance mixture on the device. Optical tracing remains
FP64, including barrel clipping. Imported-scene rendering keeps lens rays,
OptiX visibility, textures, diffuse shading and shadows on the device, returning
the finished image and native ray-outcome diagnostics. OptiX triangle visibility
retains its existing float precision and belongs to the illustrative scene
preview, not a new certified optical-surface intersection model.

CPU scenes use a cached native BVH with FP64 triangle tests. Complex coating,
Jones/Stokes and absorption transport share compiled FP64 CPU/CUDA code. The
compiled CPU engine is the automatic physical-weighting path because it beat
CUDA for the measured bundles. Explicit CUDA physical ray calculations are
available through the CUDA analysis backend; complex Huygens quadrature can use
CUDA independently of that choice. FFT postprocessing remains on CPU for the
small tested image grids. These changes retain the existing physical models,
data requirements and validity ranges.

Native sessions use monotonic managed handles and leases, reusable device/pinned
buffers, nondefault streams, interactive stream priority, memory limits and CUDA
event telemetry. A session permits at most 512 MiB of retained device buffers and
64 MiB of pinned download staging. Scene build and material limits preserve a
driver memory margin; allocation failure falls back through the normal preview
recovery path. Batches target 8 ms with cancellation between batches; this does
not claim to preempt an individual GPU kernel.

Fast calibration can use native CUDA diagnostics while retaining the same sparse
sampling and CPU estimate rasterizer. Fast remains an estimate. Exact-condition
analysis reuse is bounded to 32 MiB/16 results, includes prescription/settings,
units, engine ABI/version and backend selection, and returns independent copies.
Cancelled, failed, explicitly unqualified or insufficiently sampled results are
not reused. Merit operands share matching wave calculations within a condition;
polychromatic analysis reuses its identical reference wavelength calculation.

CUDA graphs, GPU FFT and a more general
nonsequential/scattering solver are not enabled by this release. Lower-memory
hardware and clean-machine acceptance require external testing.
