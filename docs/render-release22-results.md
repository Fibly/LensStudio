# Rendering corrections and the 0.15.1 build

The October 22 pass uses three independent work areas: pupil sampling, render
lifecycle, and package integrity. All pre-existing design, UI, scientific and
optimizer work remains in the checkout. Run-specific identities, test logs,
renders and package checks are recorded under `validation/render-release22`.

## Rendering changes

The shared pupil sampler uses one hemisphere over a sensor plane that intersects
the rear bound. A fixed helper axis also removes the separate frame rotation at
the former cosine threshold. Matching native CUDA/OptiX code keeps calibration,
sample coordinates and mixture PDFs consistent. Coordinates reconstructed from
CDF cells stay inside those cells' half-open bounds, including rounded endpoints.
Every field distribution must have positive total weight. Overflowing finite
weight rows are rescaled before normalization; ordinary rows retain their values.
R2 coordinates, wavelength balance, sample budgets, uniform support and physical
irradiance weights are preserved.

Resident progressive batches acquire a separate accumulator lock through image
readback. The device context still yields between samples, so independent
nonresident optical work can proceed. Waiting batches and final image transfers
honor cancellation. Imported-scene device errors now reach the preview service's
existing CPU recovery and device-retirement path; other scene errors retain the
available rendering device.
Queued exports also honor that distinction: a recoverable frame error retains
the healthy GPU for later batches instead of switching the entire job to CPU.
Adaptive flare rendering also retries the entire frame on CPU if the final
device readback fails, preserving the frame's path and wavelength accounting.

## Package and evidence

The portable quickstart resolves relative guide/image links from the package
root. Package documentation excludes internal plans. The generic sealing tool
binds the source proof, executable and validated payload, creates a fresh ZIP,
and verifies its members against the payload hashes before recording a checksum.

Release CUDA builds include every architecture in `studio/assets/release.json`
and its forward PTX target. A development-only SM 8.6 build is insufficient for
this artifact. CPU/CUDA/OptiX comparisons, cancellation/state regressions and
exported-pixel readback remain distinct from build success.

The delivered release manifest records the actual source identity and supplied
gate evidence. Missing performance, independent optical, endurance, clean-machine,
additional-hardware/driver and production-Blender evidence must remain pending or
failed. A new portable build does not establish those separate qualifications.
