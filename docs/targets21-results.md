# Remaining-target follow-up, October 21

The current development source includes resident CUDA adaptive flare refinement,
explicit scientific pupil exclusions, corrected model-overhead accounting and
the user-approved maximum of 31 draft updates per second. The 33 ms target,
scientific convergence requirements and verified model-admission thresholds
remain unchanged. Installed models, private prescriptions and the preceding
portable package are preserved.

## Resident refinement

Sparse ray states, midpoint transport, split tests, physical path summaries and
image accumulation remain on the device. The host handles mesh connectivity and
reads candidate/split flags. Bit-identical midpoint positions share existing
reflection-prefix transport; no position quantization or optical approximation
is introduced. Sparse state growth has a hard bound and an unsupported mesh
restarts the complete frame through the existing bounded host route. Cancellation
drains the current operation before a new frame can reuse its context.

`scripts/probe_adaptive21.py` compares complete 1280 by 720 frames, every selected
reflection path and wavelength, with the frozen preceding host implementation.
The development comparison used eight alternating warm pairs per lens. Images,
split counts, traced-ray counts and triangle counts passed. Median paired
speedups were 2.28 for Zoom, 2.91 for Double Gauss, 3.23 for Samsung 18–200 and
3.93 for Sigma 24 asphere. These observations include transfer and diagnostics;
they do not establish whole-desktop latency or controlled-idle qualification.

`scripts/qualify_adaptive21.py` compares physical area averages with the retained
dense Sobol ray-bin references. Zoom meets the image tolerances at grid17 with
one refinement level. Double Gauss requires more work: grid33/one level meets
the slope-0.1 case, and grid65/two levels meets slope 0.35. The latter settings
still exceed 33 ms. The dense estimator shares physical transport and is useful
independent integration evidence, rather than independent optical ground truth.
The new deterministic refinement does not itself prove a 50% variance reduction
for stochastic reference rendering.

## Scientific contributions

`PupilLaunch` retains the original sample layout and pupil areas. A finite-object
aim that has a complete full-chain exclusion contributes exactly zero power;
its placeholder direction is never traced. Jones and Stokes arrays retain that
zero contribution. Unsupported geometry, budget exhaustion and surviving cover
boxes remain scientific errors. They cannot become dark samples. The legacy
launch API remains available to callers that require every launch to exist.

The full-chain native proof includes surfaces after an internal stop. The
original backward proof retains its default subchain behavior. Analytic fixtures
cover complete exclusion, a real retained path, changed geometry, weighted
transport and exhausted budgets. Two off-axis Vivitar full-chain searches still
exhausted their 30-second budgets. The independently observed clipping of one
known path does not certify absence of every possible path; those requests remain
unresolved. The earlier 243 frozen historical witnesses have their separate
complete exclusions in `validation/aim21/` and are replayed for this follow-up.

## Model experiment and scheduling

Common engine verification remains part of every search's elapsed time. Only
the additional staged-model fingerprint is charged to guidance overhead, along
with model initialization and ranking. The optional `paraxial_v1` prior learns
transformed residuals around linear unvignetted optics, using the same 5,000
physical records and frozen family split. It affects staged models only.
Literal finite-conjugate and thick-lens fixtures constrain its RMS, centroid and
focal-length calculation. Training/runtime inference parity is checked on export.
Predictions continue to rank proposals; fresh CPU measurements and convergence
still govern Apply. No model is admitted by prediction error alone.

The paraxial pilot improved calibration RMS ranking compared with the preceding
trained candidates. A three-family search screen nevertheless failed speed,
merit and overhead targets. Complete calibration and held-out evidence belongs
in the current qualification ledger; neither more training epochs nor a lower
prediction error authorizes corpus expansion or installed-model replacement.

The draft scheduler uses `DRAFT_MAX_HZ=31` with one running draft and the newest
pending request. The user explicitly selected this rate to resolve the former
30 Hz/33 ms conflict. A passing scheduling regression is separate from measured
desktop presentation intervals. Optical movement, independent merit checks and
conventional exploration remain required.

## Evidence and qualification

Workspace switching retains at most eight empty layout framesets with 64 areas
in total. Editors still transfer through the existing ownership path. Cached
frames bind the current tree, tabs and state on reuse; interface scale and
density changes build fresh frames. Pop-out windows retain their normal
lifetime, and closing the manager discards cached frames. Regression checks
cover state restoration, editor ownership and bounded repeated layout creation.

Native Windows validation also reproduced a shutdown access violation after a
hidden preview returned from a pop-out window. Qt 6.11 kept its former graphics
device pointer until another paint, which might never occur while the editor
was parked. The canvas now rebinds after a top-level window change and retains
its visibility and pixels. Resource release also invalidates the old completed
frame fence. Native D3D11/Vulkan regressions check hidden ancestor moves, old
window destruction and unchanged pixels, including the first visible frame in
a never-shown destination. Application and package qualification must include
this change; earlier source identities remain preserved.

Current outputs are kept under `validation/targets21/`, including raw alternating
times, dense-reference errors, GPU telemetry, staged model comparisons, native
parity, scientific replays and source-bound desktop/test results. The current
status ledger is `validation/targets21/report.md`; exact inputs and engine hashes
are retained with each campaign. Development outputs live under
`.build-tmp/targets21/`. These paths are local and do not redistribute private
prescriptions.

The complete-frame 33 ms gate, stochastic matched-time variance/bias gate, model
family admission and wider release acceptance remain distinct targets. Clean
Windows installation, CPU-only hardware, lower-memory GPUs, other drivers and
production Blender scenes require their named environments. No source test or
local RTX 3090 comparison substitutes for those acceptance checks.

## Direct repairs after the user stopped long campaigns

Scene and display edits now update their controls without resetting an unchanged
prescription table, selection, motion controls or optical metrics. This also
preserves text being typed into a prescription cell when a light changes.
The short CPU profile reduced changed light commits from 5.97 to 2.22 ms.
This is a GUI commit measurement, not a whole-window 33 ms qualification.

The flare renderer now honors configured refinement when callers omit sampling
options. Refined calls with an omitted grid use the existing idle-quality
minimum of 65. Interactive services and initial Fast requests explicitly ask
for refinement zero; reports identify those results as drafts. Three single
complete final-quality frames passed the retained 2% energy and 5% image-error
limits. Final refinement is slower than the 33 ms target; explicit draft
sampling retains its earlier accuracy limitations.

Bokeh stores only exact triangulation topology in a user cache, keyed by exact
coordinate bytes, library versions and triangulator settings. Atomic records
retain the original triangle order and are bounded to 32 entries and 8 MiB.
Corruption, unavailable storage and lock contention fall back without changing
optical output. Four separate-process comparisons preserved triangles, areas,
rays, incident weights and images bit for bit. Later-launch calculations took
about 50-59 ms instead of 447-471 ms on this host. The first distinct mesh still
initializes SciPy; these measurements exclude process startup.

Spectral model ranking now groups selected conditions once. Excluded fields no
longer create empty wavelength groups that abort chromatic ranking or produce
invalid polychromatic means. The short 96-condition comparison preserved merit
while reducing selector checks from 9,312 to 96. This repairs ranking correctness
and overhead; it does not admit a trained model or authorize corpus expansion.

The two Vivitar targets previously listed as unresolved exclusion searches
already have transmitted rays in the normal solver. A surviving interval cover
for such a ray is expected. They are retained as positive witnesses, separately
from genuinely unresolved scientific edge targets. The direct-repair record
keeps this correction and the user-stopped CUDA endurance result explicit.
