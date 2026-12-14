> Historical development record. For the current release, see [0.6.3 qualification](../validation/release-0.6.3/acceptance.md) and [capabilities](capabilities.md).

# Imaging engine release work

Implementation contract: the approved validated imaging-lens engine plan in this chat.

Sequence and gates:
1. Independent fixtures and predeclared tolerances; preserve existing build checkpoint.
2. Versioned transformed tracing, analytic normals/intersections, diagnostics, stop aiming.
3. Weighted 2D-field finite/polychromatic analysis and CUDA acceleration.
4. Merit-function optimization, alignment and manufacturing tolerancing with UI.
5. Compatibility, performance, independent verification, versioned portable ZIP and extracted-runtime checks.

Numerical gates (full-precision fixtures): ray positions 1e-6 mm + 1e-8 times optical length scale; direction 1e-8 rad; first-order relative error 1e-5; matched RMS spots max(1%, 0.0001 mm); converged MTF and encircled energy 0.02 absolute. Rounded published values use their published precision, documented per fixture. Numerical disagreement is investigated, not hidden by changing these gates.

Checkpoint: `.build-tmp/imaging-baseline`. Independent environment: `.build-tmp/reference-env` with RayOptics 0.9.8. No commercial comparison is claimed. Original requirements remain authoritative if this progress record is abbreviated.

Status: 0.4.0 locally verified tester build. 141 regression tests pass; independent triplet ray/spot and analytic wave gates pass. Extracted CUDA/CPU runtime and desktop launch/relaunch pass. See imaging-capability-report.md for the explicitly qualified subset and limitations; clean-machine qualification remains outstanding.
