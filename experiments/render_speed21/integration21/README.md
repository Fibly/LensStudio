# Rejected conditional-mapping integration

This inactive snapshot passed targeted CPU/CUDA/OptiX, PDF, endpoint, cancellation
and whole-image checks. It improved image error but slowed real singlet
refinement and CPU frames, so it failed default admission. The application keeps
its original mapping.

`conditional-integration.patch` applies to preserved source
`7d4eb2f7d4878c671784fa9bf0e8e0b849bb44c093615669192f0c67c4ff018b`.
This identifies a dirty source inventory, not a Git commit. Check the patch in an
isolated snapshot first; the current CPU sampler has a later performance repair.
The two proposed production files and their hashes are retained for inspection.
No DLL is installed by this directory.

The prefix is 96 total spectral samples; proposal pilots stay unchanged. The
common native header feeds CUDA and OptiX, with a matching Python transform.
Half-open cell guards handle arbitrary grid widths. Schema and ABI are unchanged.

See [the follow-up report](../../../docs/field-sampling21-results.md). Local proofs
are `validation/finish21/contracts.json`, `device-proof.json`, `host-proof.json`,
`quality.json` and `performance.json`. The GPU endpoint proof names the exact
archived header hash. Timings compare the preserved application with the
integration. Within-prototype timings are not an application baseline. The
rejected full-architecture build was interrupted; no release or hardware
qualification is claimed for this snapshot.
