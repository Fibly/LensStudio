# Native schema 4 and ABI 11

.lens is UTF-8 JSON; schemas 1 to 3 migrate to schema 4 with optional settings disabled. Unknown schemas and mismatched CPU/CUDA ABIs are rejected. Lengths are mm, wavelengths µm, angles degrees. Surface identities are stable; legacy identities are deterministic when missing.

Surfaces are ordered object-to-image. Thickness is nominal spacing to the next vertex; material is the medium after an interface. Stops preserve the current medium. Aperture is clear semi-diameter; aperture_unbounded preserves source no-aperture semantics with finite display geometry. Sphere, plane, even asphere, rotated cylinder and stop are supported. Asphere coefficients are twelve even terms A4 through A26, in mm^(1−order). Uniform scaling multiplies each coefficient by scale^(1−order).

Schema 4 adds sensor_offset, stable unit-checked links and parameter_rules, optional constraints, independent/tabulated axial/rotary motion, coatings, glass absorption/thermooptic data, physics, calibrated sensor_response and barrel sections. Surface coating names reference project stacks. All physical flags default off; barrel visibility and optional absorbing blockage are separate. Keep native projects for complete fidelity; other formats have explicit conversion limits.

Configurations interpolate named group offsets in zoom. Focusing supports up to five complete contiguous sections, inverse-distance/zoom interpolation and bounded solved travel. Imported focus factors remain independent mechanical controls. Motion law members and anchors use surface UIDs, with factor controls, endpoints, optional piecewise-linear tables and axes/pivots. Rigid/glass groups may not be split. Free editor poses do not reorder the sequential prescription. The sensor remains fixed under group motion.

The centrally defined packed optical layout in studio/optical_layout.py has ABI 11, stride 33 and twelve coefficient slots. CPU/CUDA/OptiX share FP64 transport. Barrel data, physical model tables and interaction events are separate optional side buffers. Thermal geometry/index data are packed for all engines. Runtime expanded prescriptions remain private copies. Rebuild CPU, CUDA, scene DLL and PTX together; older binaries are rejected.

Native saves validate and replace atomically. .lenspack contains project.json, a SHA-256 assets.json manifest and rewritten local scene/model/snapshot dependencies. Import copies a bundle into managed staging before extraction; original directories remain untouched. Paths, checksums and a 512 MiB uncompressed limit are checked. Managed library copies retain originals, companion catalogs/identity sidecars, converted prescriptions, provenance and reports. Analysis runs retain immutable prescription bundles, settings and raw results with backend/version provenance.


Schema 4 supports an optional `preview.sampler` (`direct_solid_angle` or `legacy_stop`). Absent settings use the new direct image renderer. Scientific analyses keep physical stop targets and do not consume preview calibration. `preview.exposure` is a display adjustment in EV. Render export metadata records sampler probabilities, sample index, native ABI, revision and failure counts; linear EXR values retain relative irradiance.

`preview.output_long_edge` sets the longest output dimension in pixels; the sensor
ratio determines both axes. `preview.preview_scale` is an integer percentage from
1 to 100. Missing values use the legacy flare dimensions as the output longest
side and a 50% preview scale. `preview.render_samples` defaults to 1,024 only when
absent; explicit saved values are retained. Completed reference budgets round up
to a whole wavelength cycle. Dimensions must be 16 to 8,192 pixels per output axis
and no more than 32 million output pixels. These limits apply after export desqueeze.

The per-user `defaults/startup.lensstartup` file contains a versioned manifest,
a portable project bundle and a workspace snapshot with SHA-256 checksums.
Replacement is atomic. Loading uses an immutable asset directory, so later saves
or factory reset do not invalidate assets held by another document or render.
The template excludes document save paths, results, job queues and undo history.

ABI 8 retains owned GPU sessions and stride 33 and adds field-conditioned sampling, complete reflection-path transport, batched footprint tracing/rasterization, compact GPU ghost diagnostics and oriented light-grid buffers. Shared host/device intersections use outward-rounded interval arithmetic for polynomial aspheres and checked analytic branches for conics/cylinders. Exhausted searches and grazing uncertainty remain numerical diagnostics.

ABI 9 adds persistent Reference/flare accumulation and compact readback with
weighted physical transport and independently owned footprint input buffers.
Memory-aware path batches retain full coverage. GPU work shares one execution
lease across preview, diagnostics and scene visibility.

ABI 10 adds owned tile-footprint buffers, bounded allocation, explicit legacy/tile
raster selection and compact overflow/footprint diagnostics. Large footprints use
pixel-owned double accumulation; tiny/degenerate footprints conserve energy.
Overflow footprints execute the complete original raster rather than dropping
paths or energy. The FP64 optical transport and optical layout remain shared.

ABI 11 adds resident pupil calibration, outgoing-plane reconstruction, incremental
weighted image transport and complete reflection-prefix DAGs with bounded CUDA
Graph caches. Scientific event/Jones APIs remain available for independent checks.
The exit-only sentinel is negative infinity; NaN retains legacy full-barrel
propagation. Finite plane projection applies only the traveled outgoing segment's
absorption, optical path length and barrel clipping. Compact CSR tiles are an
explicit prototype; measured regressions keep fixed tiles as the default.
FP64 pupil reductions preserve all quadrature samples before FP32 image output.
The shared execution queue yields only at synchronized native batch boundaries;
each owner retains separate buffers and a reentrant frame lock.

Schema 4 retains optional `preview.bokeh_scene` and display settings. Fake glass
is a display preference. `jitter.workbench` stores optional optimizer settings;
legacy settings adapt when the workbench opens. Immutable Jitter request/result
contract 1 includes variables, goals, conditions, permissions, budgets, seed,
sampling evidence and provenance. Checkpoint contract 2 also stores the original
project, asset/engine identity, measured records, RNG and local-model state.
It now also retains the compatible local-learning snapshot and verified-progress
history. Descriptor contract 2 has 1,323 ordered lens/condition features; model
heads and coverage are versioned independently of the project schema. Learning
stores contain measured results only and are isolated by the starting optical
setup, engine, variables/bounds, goals, conditions, constraints and fidelity.

Optional schema-4 preview settings include `bokeh_scene` camera/grid XYZ translations in mm and rotations in degrees, disc spacing/radius, `desqueeze` (1 to 4), display cleanup flags, `flare_backend`/`bokeh_backend`, reflection order/path budget and footprint sampling/refinement. Missing settings preserve the original grid, 1× display and disabled cleanup. Focal-surface analysis requests return both field axes, wavelength/reference criteria, focus shifts, blur measurements, directional axes and explicit sampling qualification. Preview results carry session/revision generation, physical coordinates, source projection and ghost metrics.
