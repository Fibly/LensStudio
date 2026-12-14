# Aiming, scientific checks and model tooling

The frozen 243-case aiming backlog is resolved. Complete outward interval covers
exclude every transmitted sensor-to-stop path for all 243 original conditions,
at the existing 1e-8 mm stop tolerance. These are physically excluded conditions
within the sequential model. Their prescriptions, converted surfaces, sensor
origins, targets and wavelengths were retained unchanged.

The current replay is [qualified-cases.json](../validation/aim21/qualified-cases.json).
The corpus SHA-256 remains
`9397f746d219e218137f34a25fe18dcf1a1b0d742f8d7ff6219295a9383d4bc3`.
The complete campaign, source identities and checks are recorded in the
[validation report](../validation/aim21/report.md).

## Physical paths and exclusion

Unbounded imported apertures no longer spread reverse-aiming seeds across a
billion-mm disc when the rotational surface has a smaller real sag domain.
A generated, demonstrated physical path that previously failed now aims and
reaches its unchanged stop target. This seed chart remains a search heuristic.

The separate exclusion routine covers the complete physical rear cap. It retains
possible cap roots, chooses an earlier root only when its admission is proved,
and carries uncertain normal orientations as separate alternatives. Unit-vector
constraints and, for centered rotational surfaces with consistent media, axial
optical angular momentum keep the bounds useful. Unsupported poses, exhausted
budgets and surviving boxes remain unresolved.

Scientific reverse-pupil analysis distinguishes complete exclusion from failed
aiming. Excluded paths have zero solid-angle contribution. Unresolved or ambiguous
paths still prevent an illumination result from being qualified. Proofs use an
exact-condition bounded cache; cancellation and the operation time budget apply
across the bundle. Heuristic recovery retains its separate finite limit.
An operation owns at most eight immutable reachability maps and reuses them across
eight-ray batches and illumination refinements. Maps own their packed inputs;
changes in geometry, indices, origin or stop select a different map. Cancellation
continues between small batches.

The positive-path audit preserves 698 demonstrated native paths. A separate
80-digit Decimal replay checks 235 full chains. The independent verifier now
also covers polynomial-asphere ordering using exact rational Bernstein bounds
on that 80-digit ray. It rejects proved earlier physical intersections, skips
roots outside the circular aperture or vertex conic branch, and retains uncertainty
when its finite subdivision budget is exhausted. Ordering has a 1e-30 mm resolution;
it does not establish global boundary-value uniqueness. The native exclusion proof
and the supplied-path verifier have different scopes.

## Model and qualification corrections

Ranking caches now follow the content of goal settings, including edits made in
the same settings object. Selecting an unsupported goal cannot reuse a score
computed for an earlier supported goal.

The current paired corpus uses a 0.5875618 µm analysis reference. The descriptors
do not independently encode that reference, so guidance abstains when it changes
unless the model declares a separately trained reference. Trainers record the
reference and reject mixed reference labels that their descriptors cannot
distinguish. Conventional and measured local search remain available.

Legacy training commands write fresh staging directories. Existing candidates
and installed assets are protected from accidental replacement. The v2/v3
qualification entry points use the current calibration and held-out protocol
with an explicit model and matching corpus. Calibration must describe the same
model files, data and engine, use complete trials and select conventional or local
reference methods. Three distinct families per optical kind and three distinct
paired seeds per family are required; repeated trials cannot replace independent
families. Qualification checks immutable inputs again before writing results.
Candidate metadata stays beside the evidence. The historical v1 tool
uses its own v1 model and retains its provisional, non-admitting status.

These corrections do not admit the experimental learned model. Search admission
still requires the existing measured speed, merit, feasibility and overhead gates.

## Numerical and performance scope

CPU interval endpoints now step directly to the adjacent IEEE-754 double.
Both directions agree with the standard library on 2,000,000 tested bit patterns,
including zeros, subnormals, extrema, infinities and NaNs. The device operation
and optical precision are retained. Complete CPU-frame comparisons and raw-pixel
identities are recorded in the validation report.

Qualification here concerns the supported sequential optical model and these
inputs. Spectral, wave, coating and scene-model limits remain documented in their
respective reports. Whole-desktop GPU targets, model admission and external-host
acceptance retain their separate gates.
