> Historical development record. For the current release, see [0.6.3 qualification](../validation/release-0.6.3/acceptance.md) and [capabilities](capabilities.md).

# Remaining-plan execution

The approved five-part plan is implemented as a development build. These are the remaining completion and qualification gates, not a declaration of a finished engineering release.

| Workstream | Current result | Remaining work |
|---|---|---|
| Artist/engineering editing | Structured controls, stop/f-number, target reporting, comparison and snapshots | Broader artist usability testing |
| Solvers and focus | Multi-condition jitter, selective asphere cost, consistent sampled constraints, complete focus sections and joint zoom/focus fitting | Larger independent reference fixtures and manufacturing-specific limits supplied by users |
| Analysis | Pupil maps/estimates, field/chromatic diagnostics, scalar Huygens PSF/MTF and convergence warnings | Broad independent optical references, high-NA validation and convergence studies |
| Rendering | Cached fast flare, progressive orders 2–8, scene transforms/light/shadows, CPU fallback and budgets | Broad energy/order/occlusion convergence qualification; full application interaction benchmark under complex scenes |
| Exchange and portability | Preflight, ZMX configuration bundles, AGF identity/metadata, explicit Lens Sim approximation/stop conversion, STEP assembly, report sets and bundled assets | Actual OpticStudio consumer verification; additional independent CAD/document consumers |
| Blender | Revision/status/capability/reconnect handling; five CPU/OptiX fixtures in stock Blender | Production-scene rollback/disconnect stress testing and version matrix |
| Real-lens learning | Archive audit, reviewed manifest workflow, screening, family split and near-duplicate exclusion | Qualified complete real prescriptions, trained model and held-out equal-budget benchmarks; no real model shipped |
| Release | Regression suite, local native/GPU builds, desktop and packaged self-test, notices and documentation | Clean Windows qualification, installer/signing decisions, remaining engineering gates above |

## Data gate

The private archive contains 1,342 lens JSON records. The audit admits zero automatically: altered apertures, omitted aspheres, stop conventions and source provenance require per-prescription review. Review original sources and validate complete geometry/materials before training. Private archive data is not included in the distributable.

## Next order

1. Qualify complete reference prescriptions and broaden optical/flare numerical fixtures.
2. Exercise production Blender failure/reconnection scenarios and independent format consumers.
3. Evaluate a trained reference model on unseen families against equal-budget plain jitter.
4. Verify the packaged build on a clean Windows machine and perform interactive artist acceptance.

See capabilities.md and ../validation/acceptance.md for precise model limits and observed results.

