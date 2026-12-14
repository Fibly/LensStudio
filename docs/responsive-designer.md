# Designer workflows

This page describes the current Lens Studio designer workflows.

Factory startup uses Fast preview; a saved startup file preserves your chosen mode. Chart, Depth study and Bokeh lights use a cached field grid and Gauss pupil sampling for each wavelength: 25×17 fields with 48 pupil rays while editing, then up to 33×25 fields and 72 rays where needed. The image estimates geometric mapping, throughput and defocus, including directional blur. Optical changes recalibrate it, and chart blur uses an image pyramid. These estimates do not qualify a scientific result. Physical flare and imported glTF/GLB scenes use the reference renderer. An Updating badge identifies retained previews after edits; Save preview image waits for a current image. Export image captures the current project and completes a new render. Reference diagnostics distinguish aperture clipping, barrel clipping, total internal reflection and numerical failures.

Render settings provides output resolution, preview scale and reference samples. Width and height follow the sensor ratio. File > Defaults saves the active project and workspace as a startup template, loads it, or permanently restores factory startup. See the [user guide](user-guide.md) for exports and startup defaults.

Reference images now sample directions directly from the sensor. A conservative rear-aperture sphere bounds the angular domain, with a facing hemisphere fallback. Cached pupil proposals include 5% uniform support; weighting includes the complete mixture PDF, sensor cosine, optical transmission and index ratio. Built-in scenes and imported meshes use the same sampler. The saved Legacy stop option compares built-in images with the previous method. RGB output remains relative irradiance; exposure adjusts the display and PNG output while EXR preserves linear values.

Fast calibration traces sampled pupil-edge pilots on a 13×9 field grid before its final quadrature. When the release pass needs no extra fields or rings, it reuses the calibration made during the edit. Disconnected or very narrow pupil lobes can be missed by this estimate. Cold calibration is measured separately from cached raster updates. Scientific stop aiming keeps the requested physical targets, checks residuals and transmitted branches, and reports unresolved or ambiguous paths. Cooperative CPU/CUDA batches target 8 ms; an individual native ray cannot be preempted.

## Placement and editing

The layout starts in 2D; choose YZ, XZ or 3D above it. Z is the optical axis. The views share physical poses, selection and undo. Drag a complete glass element or assembly to place it freely; Tab enables individual profile handles. Reordering remains a separate insertion-slot command. Drag palette/library shapes to preview a placement ghost, insertion marker and dimensions.

| Editor key | Action |
|---|---|
| G / R / S | Move / rotate / uniformly scale complete geometry |
| X / Y / Z | Constrain a modal operation |
| Numbers, Enter / click | Enter a value, confirm |
| Escape / right click | Cancel without an undo entry |
| Shift | Fine mouse control |
| Ctrl / Ctrl+Shift | Snap / one-tenth snap increments |
| Wheel during a transform | Adjust its active value |
| Shift+D | Duplicate into placement |
| B / A / Alt+A | Box-select / select all / deselect |
| Left / Right, Shift | Step the selection through surfaces / extend it |
| F / Home | Frame selection / all |
| Alt+left drag | Pan (2D) or orbit (3D) without a middle button |
| Ctrl+arrows | Pan the view |
| F3 | Command search |

Keys stay local to the layout, so text inputs remain ordinary text inputs. Edit > Editor shortcuts and snapping configures bindings, detects conflicts with layout and window shortcuts, resets defaults and sets steps. During a transform, G, R and S switch the operation, the axis key cycles global, local and free, and the canvas shows the operation, axis and value. A right click or Escape cancels without an undo entry. Default grid is 1 mm and rotation 5°. Nearby surface vertices, assembly origins, stops and sensor references can snap. Each gesture has one undo entry. Scaling includes apertures, internal spacing, motion lengths and A4…A26 with their correct length powers; rotary angles remain angles.

Library is available in the main toolbar and with Ctrl+L. Projects, Lens presets and Shapes have search, tags, recent ordering, thumbnails and background paraxial summaries. Copies live under %LOCALAPPDATA%\LensStudio\library; Location selects another managed root. Saving a preset stores a reusable copy; opening creates an editable document. Save selected profiles, complete glass elements or contiguous assemblies. Applying a profile preserves destination medium/spacing; assembly insertion remaps identities, materials, coatings, controls, configuration references, solved focus sections and internal pickups. Designated stops are remapped, with conflicting host stops rejected. Added zoom knots remain linked to original cam endpoints. Source motion anchors become local translations; incompatible partial sections and external dependencies fail explicitly. Dependencies outside the selected shape require a local relationship or a wider selection.

## Imports

Native .lens/.lenspack, Lens Sim text, sequential text .zmx with companion .agf/.agf.identity.json, and Photons to Photos OpticalBench/GOI prescription URLs or downloaded text are supported. Text detection uses contents. Binary .zos and unsupported sequential records/types fail explicitly. Review every import report; source text, unsupported records, conversion reports and dependencies are retained. Third-party collections are imported from your installation/folder, never bundled with the app.

Lens Sim retains unit scaling, cylinder meridians, cemented interfaces, internal/external stops, twelve even-asphere coefficients, six zoom laws and five rack-focus laws. Older unitless files store geometry in metres; sensor metadata follows its separate source convention. Legacy rack-focus LUT positions become an independent normalized sample-index control; the original distance LUT is preserved. Imported factors have no assumed mapping to subject distance. nd/Vd dispersion is approximated by two-term Cauchy. Source camera/ray-guiding metadata not applied is listed. ZMX uses millimetres, angular X/Y fields and spectral weights. Its EVENASPH adapter supports A4 to A16, following the [Ansys surface definition](https://ansyshelp.ansys.com/public/Views/Secured/Zemax/v261/en/OpticStudio_User_Guide/OpticStudio_Help/topics/Even_Asphere.html); nonzero quadratic/higher orders and nonuniform field-weight exports are rejected. Native and Lens Sim prescriptions retain all twelve A4 to A26 terms. ENPD requests are reported separately from physical DIAM/stop sampling and require verification.

## Advanced mechanisms and barrel

Design > Linked motion defines independent controls, complete member sets, axes, pivots, endpoints and piecewise-linear factor/output tables. Live sliders appear in the System inspector. Equal/opposite rotary laws create counterrotating cylindrical pairs; linear and rotary laws can share a control. Fixed/bounded pickups, condition-specific merits and angular/control tolerances can constrain a mechanism. Move/rotate a complete mechanism to preserve its sweep geometry.

The Counterrotating anamorphic study is an original topology demonstration inspired by [Gottschalk US3428398A](https://patents.google.com/patent/US3428398A/en). It is not an exact patent prescription or a corrected commercial lens. Use measured full 2D chief-ray magnification, vector distortion, coupled paraxial power, principal focus estimates, spots and wave convergence to evaluate a design. Rotated/anamorphic systems cannot be reduced to one EFL or radial distortion value.

Design > Barrel and baffles controls housing visibility and optional absorbing annular sections. The housing is drawn in both layout views. Enabled bores block reference rays and Fast calibration rays, producing vignetting and explicit barrel-clipping diagnostics. Disabling blockage retains legacy optical behavior. Housing reflections and general scattering are outside this model.

The finite-distance focus overlay shows the sensor, geometric RMS best-focus plane, directional/principal waists, ray envelope and sensor blur ellipse. It is a sampled geometric estimate. Thermal layout geometry uses the enabled expansion model; edit values remain referenced to the prescription temperature.

## Engineering and physical models

Pickups use stable identities, checked units and cycle detection. Named entities can be addressed as assembly:Cell, material:Glass, control:front or group:Zoom@0 (zero-based configuration). Inputs use name=entity.property.axis. Fixed/bounded rules apply during editing, solving and tolerance trials. Merit selectors choose field, wavelength, zoom, distance and control factors; mean/worst reduction and limits produce individual residuals. Magnification xx/xy/yx/yy uses measured finite-conjugate chief derivatives. Solver termination and target achievement are reported separately.

Manufacturing profiles are optional. Adaptive geometry sampling checks thickness, clearance, slope, asphere departure and complete motion limits. Refinement change is empirical uncertainty, not a certified global bound. Tolerancing supports validated Gaussian-copula correlation matrices, sensitivity tables, compensators, achieved correlations, Wilson yield intervals, seeded resumable checkpoints and invalid-trial reasons.

Analyze → Reproducible analysis runs opens saved snapshots, settings, units, seeds, engine/ABI/backend provenance, raw results and convergence. Compare matching run types, export JSON/CSV or run a batch manifest. Explicit ray/wave/imaging reports save immutable runs. Headless example: `python -m studio.cli examples/counterrotating-anamorphic-study.lens --run system --output analysis-runs`. See `python -m studio.cli --help` for current arguments.

Each advanced physical model starts off and can be enabled independently in Lens > Physical models > Edit physical models. Coatings use complex isotropic transfer matrices; Jones/Mueller transport reports Stokes; absorption uses coefficient-per-mm tables; uniform temperature uses published thermo-optic/CTE conventions, mount expansion and optional dry-air pressure. Required data must cover the requested conditions. Preview fallback disables only the unusable model and shows a warning; scientific calculations reject incomplete enabled data, even when all sampled rays are blocked.

Radiometry supports calibrated unpolarized uniform spectral radiance. It integrates reference transmission over sensor solid angle and spectrum to report irradiance. Pixel area, QE and exposure are required for electrons; shot/read noise is optional. Calibrated radiance supplies absolute intensity independently of preview Stokes I. Pupil refinement, wavelength sampling and pixel-area approximations must be reviewed. No physical calibration is inferred from chart, flare, point-light or glTF brightness.
