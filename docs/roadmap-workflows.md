# Lens Studio workflows

Use Overview to see the lens and image, Design to edit the prescription and
geometry, Analyze to inspect conditions and numerical diagnostics, and Render
to inspect images, flare and exports.
Ctrl+Shift+P finds commands and explains why an unavailable command needs more
data. F1 opens searchable, illustrated Help for the focused control.

## Documents and precise editing

Use Ctrl+Shift+N for an independent document tab. Each tab retains selection,
undo, dirty state and results; only the active document schedules preview work.
New design and new tabs use the startup template saved from File > Defaults.
Restore factory startup removes that override for the current session and future
launches. Other tabs and library entries are preserved.
An asynchronous save captures a revision. Editing during that save keeps the
newer revision dirty. Native schema 4 projects and existing bundles remain
readable. Imported prescriptions first show configurations, materials, units,
unsupported records and retained source information for review.

Opening a portable bundle stores its extracted assets in the Lens Studio user
directory. These assets remain available after saving a native `.lens` document;
automatic cleanup retains them because saved documents can reference them.

The surface inspector exposes type, conic, all twelve asphere coefficients,
local pose, coating assignments and links. Selecting an assembly exposes its
pose; selecting Sensor exposes sensor dimensions and focus geometry. Clicking
a surface again leaves Sensor context. The prescription has a column menu and
remembers widths, order and visibility. Copy uses exact values. Paste a
rectangular tab-separated block: all cells must validate, and the accepted
block creates one Undo entry. Motion factors have exact numeric controls and
show the resulting translation or rotation in physical units.

For a compact window, Reset current workspace layout uses larger central views
in Overview and larger numerical tools in Analyze. Browser and inspector
remain available through View > Panels. Construction is available through the
Insert menu when the drag palette is hidden. Readability controls provide font
scaling and high contrast. Modeless workbenches scroll on reduced work areas.

## Image and plot inspection

Render settings provides linked output dimensions, preview scale and reference
samples. Export image completes a Physical reference render at output resolution;
Save preview image saves the current completed preview at its actual pixel size.

Image controls provide Fit, 1:1 physical pixels, zoom/pan, linear RGB pixel
values, exposure in EV, histogram and clipping information. Exposure changes
reprocess retained linear pixels and preserve valid optical analyses. EXR
retains linear values; PNG uses display exposure. Design comparisons use shared
conditions and synchronized image zoom, with an optional wipe control. A
completed reference image still needs independent convergence checks before
being treated as scientific evidence.

Click a spot cell, chart sample or numerical row to select its field and
wavelength across linked diagnostics. Arrow keys navigate conditions. Plot
menus expose exact numerical values and copy; scales and units remain explicit.
Selected physical flare paths and sampled constraint witnesses can be inspected
in the lens canvas. Canvas accessibility descriptions explain available
operations; numerical tables provide alternatives to the plots.

## Physical models and scientific status

Optional models remain disabled unless explicitly enabled. The physical-model
editor has coating-layer and assignment tables, glass absorption and thermal
forms, source Stokes/radiance calibration, and sensor response/noise forms.
Spectral editors show range plots and import validated CSV with explicit
wavelength units (`wavelength_nm` or `wavelength_um`) and the requested value
column. Samples must be finite, strictly ordered and physically valid. Source
hashes, original units and validity information are preserved. Advanced
structured editing remains available.

Completion, freshness, target satisfaction and scientific qualification are
separate states. Fast is a completed estimate. Scientific failures retain the
field, wavelength, stop target, branch status, residual and recovery budget;
missing qualification remains unknown. Saved runs include immutable
prescriptions, settings, units, seeds, requested/effective backends, fallback
reasons, and engine/dependency identities. Damaged or incompatible saved runs
remain visible with a reason, and their contents are preserved.

Scene import lets you choose legacy fitting or explicit units, scale, centering
and translation. Existing projects keep their original appearance. Blender
companion 0.2.0 negotiates protocol and units, reports version/camera identity,
and distinguishes published and applied revisions. Protocol 1 and rendered
viewport pause remain supported. Unsupported integrations explain the missing
capability instead of applying a partial conversion.

## Studies and productivity

Optimization and tolerance workbenches remain open while you edit. Pick
variables, bounds or signed deviations and inspect progress, residuals and
candidates. Acceptance is explicit and requires the captured document revision
to remain current. Changing documents or editing after a run cannot overwrite
newer work with an old candidate. Tolerance checkpoints have one active writer.

Parameter sweep builder uses one or two independent parameters, complete
reference calculations, curves/maps and failed-condition markers. It writes a
resumable checkpoint and can save an equivalent headless batch manifest.
Resuming requires the same optical fingerprint and study specification.
Linked parameters remain dependent rather than independently adjustable.

Dependencies and constraint checks shows a parameter graph, exact
relationships, quantity-specific margins and sampled physical witness points.
Sampled constraints describe their scope and do not certify an unsampled
manufacturing domain. Glass comparison shows dispersion, validity and source
information. The pinned analysis dashboard saves reusable metrics and targets;
reference deltas require matching analysis type, units and conditions.

Render/export queue captures each document revision and a named preset, runs
sequentially with cancellation, and exports image/metadata pairs atomically.
Required reference passes and numerical warnings gate quality; completion does
not invent convergence qualification. Analysis storage reports sizes and
dependencies and archives only selected runs with an explicit receipt. Restore
the receipt to recover them. Archiving preserves the original records and does
not delete the retained data.

## Headless commands

Existing arguments remain supported by `python -m studio.cli` and
`LensStudio-cli.exe`. `--doctor` reports engine compatibility, hardware,
dependencies, writable user state and fallback causes. `--batch manifest.json`
validates the manifest before execution. Exit codes are 0 for successful work,
1 for failed or explicitly unqualified work, 2 for invalid invocation or
manifest/settings, and 130 for interruption. A failed scientific calculation
preserves an inspectable failure record when a prescription is available.
