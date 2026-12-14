# Render resolution, writing and startup defaults

The implementation provides sensor-linked output dimensions, resolution presets,
an independent preview percentage and a size summary below the image. Export
image completes a Physical reference render at output resolution. Save preview
image retains the preview's actual pixel size. PNG uses display exposure; linear
EXR and NumPy retain raw values. Export desqueeze is explicit and recorded.

Factory settings use a 1,280-pixel longest side, 50% previews and 1,024 reference
samples. A 36 × 24 mm sensor produces 1,280 × 853 output pixels and a 640 × 427
preview. Three wavelengths complete at 1,026 samples. Explicit project sample
counts and legacy queue presets are preserved. Fast remains the factory mode;
flare passes and rays remain separate controls.

File > Defaults saves a portable startup project with assets and workspace state,
loads it, or permanently restores factory startup. Launches, new designs, new
tabs and closing the last tab use that template. Loaded copies are clean and
untitled, without results, jobs or undo history. Other tabs, readability preferences
and library entries are preserved. Atomic replacement keeps the previous template
on save failure or cancellation. Immutable asset directories remain available to
documents that still use them after later saves or reset.

The [writing audit](writing-audit.md) covers labels, messages, tooltips,
accessibility, reports, Help, the Blender bridge and 14 current guides. Its final
inventory contains 3,320 text entries across 146 modules, including internal
strings excluded from editorial changes. Technical meaning, units, provenance,
scientific limitations and historical evidence are retained.

## Verification

The full source run recorded 648 passes and ten failures caused by the sandbox's
loopback restriction. All ten passed in a 38-test rerun with local networking
available. Final targeted runs passed 59 UI/Help tests, 56 render/export tests and
26 startup/document tests. Two additional regressions verify forced CPU exports
and restoration of the camera target after dock layout. Ruff passes; configured
mypy checks report no issues in 19 files. Tests use isolated application data.

The final candidate is `dist/candidate-0.13.0-defaults16-20261011c/LensStudio`.
Frozen-source verification matches all 158 runtime modules and 112 native/asset
files. Packaged CPU and Vulkan/CUDA checks pass with no UI callback errors:

- Typed dimensions produce 1,920 × 1,280 output and a 480 × 320 preview at 25%.
- Independent pixel readback confirms preview PNG and completed linear EXR sizes.
- Full reference exports finish the wavelength-balanced budget. The 1,024-sample
  test finishes at 1,026 on CPU and CUDA, with matching linear pixels.
- Forced CPU exports never initialize CUDA. Optional desqueeze doubles width.
- Startup saves retain workspace, 3D camera target and scene assets after the
  original asset is deleted. Normal windows load the template; reset stays removed.
- All 32 core Help topics render with their illustrations, including narrow
  layouts, links, expanded images and guide navigation.
- Two normal packaged cold/warm launches reach a stable window and drain their
  owned workers and supervisors on close.

Reports and captures are under `validation/defaults16/delivered-*`. The portable
candidate includes selected reports in `verification/`. Archive member hashes and
ZIP readback are recorded beside the ZIP. Earlier development candidates and
their diagnostics remain available.

## Limits

These checks qualify the changed workflows on this host. They do not establish
sampling convergence, calibrated color, clean-machine installation, additional
GPU/driver support or production Blender acceptance. The existing performance,
scientific and pretrained-model admission limits in
[the earlier results](performance14-results.md) remain unresolved. The portable
build is a tester candidate; its release manifest remains `release_ready: false`.
