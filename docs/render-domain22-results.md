# Canon chart sampling seam

The circular band of noisy wedges is fixed in the common image sampler. The
reported Canon 35 mm f/1.8 prescription reproduced the defect on the RTX 3090
using the existing CUDA renderer, including at the completed 1,026-sample budget.

When the sensor plane intersected the rear aperture's enclosing sphere, the old
sampler used a fixed hemisphere inside the sphere and tilted cones outside it.
This created a circular discontinuity in pupil coordinates. Neighboring field
calibrations then guided samples in different frames, leaving some pupil regions
to the rare uniform samples and producing large, noisy weights.

The sampler now selects the hemisphere across the entire intersecting sensor
plane. CPU calibration and device proposals use the same selection; the device
proposal cache also distinguishes the selected domain when the sensor moves.
The existing native interface already accepts the hemisphere through an infinite
bound, so CUDA and OptiX use the fix without replacing compiled binaries.
Planes behind the complete enclosing sphere retain their tighter cone domain.
R2 coordinates, wavelength balance, sample budgets, the 5% uniform mixture,
transport, and physical irradiance weights are preserved.

## Reproduction and verification

Evidence is in `validation/render-bug22/`. The original prescription is preserved
as `canon-source.lens`. The comparison uses a 40 × 26.666667 mm sensor, a 2,000 mm
subject, autofocus to 12.320741 mm rear clearance, and a fitted 1,999.493076 mm
chart. These framing operations reproduce the supplied screenshot's chart view.

- At 640 × 427 pixels, both the 156-sample preview and completed 1,026-sample
  corrected render remove the circular wedges and report zero numerical ray
  failures. The original sampler retains the wedges at 1,026 samples.
- The seven regression cases fail against the preserved original sampler and
  pass against the fix. They cover hemisphere directions and PDFs, native CUDA
  coordinates and weights, sensor/domain cache changes, weighted rendering,
  partial batches, and an independent CPU scene versus OptiX rendering.
- All 53 focused renderer, calibration, and sampling checks pass together;
  `focused-tests.xml` and `focused-tests.log` record the result. Scoped Ruff and
  whitespace checks also pass.
- Native DLL/PTX hashes match the starting runtime. Source, input, image, and
  runtime provenance is recorded in the JSON manifests. No portable package was
  rebuilt or modified.

`comparison.png` uses the same display gain for both completed images. This gain
is for inspecting the artifact; raw float32 irradiance is retained separately.
The completed images' mean linear RGB differs by 0.00805%, while the spurious
high values in the wedge regions disappear. This is a matched rendering check,
not an independent physical qualification or a release/endurance campaign.

StorageGuard finished within budget with 29.0 MiB of net project growth. Unused
native build output and redundant runtime copies totaling 48.8 MiB were retired;
`validation/render-bug22-cleanup.json` records the exact files and hashes.

To repeat the reproduction from the repository root:

```powershell
./.venv/Scripts/python.exe validation/render-bug22/probe.py --label before-1026 --framed --width 640 --samples 1026 --baseline
./.venv/Scripts/python.exe validation/render-bug22/probe.py --label after-1026 --framed --width 640 --samples 1026
./.venv/Scripts/python.exe validation/render-bug22/compare.py
```
