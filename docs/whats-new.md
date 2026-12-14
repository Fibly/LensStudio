# What's new

## 0.16.0-alpha.1

See the [Windows alpha notes](alpha.md) for installation, testing and known limits.

- Inspect focus with the new line pairs, central star and slanted edges. Small brightness differences from earlier builds are expected in flare and bokeh reconstruction.
- Edit elements with the Layout handles and adjust image overlays without recalculating the image.
- Compare Fast and Final previews on the GPU. Flare and Lights now calculate a complete frame across wavelengths. On long lenses, moving the light shows a temporary preview until you release it.
- Open the Focus chart for imported designs with an unbounded rear aperture.
- Edit lenses and run optical analyses on the CPU. Image previews and image exports now require a compatible NVIDIA GPU. If rendering fails, check **Preferences > Performance** for device details.

See the [tester checklist](TESTER-QUICKSTART.md) for a walkthrough and the [renderer measurements](render-qualification27-results.md) for the tested configurations and remaining limits.

## Tester fixes in 0.15.2

- Jitter's settings pages scroll and control rows wrap in smaller areas. Run budget shows Custom when the evaluation or time limit differs from a preset. Apply verified candidate explains why it is unavailable, and paused or applied runs keep their status message.
- Saved runs lists each execution separately, labels completed runs Finished and rejects damaged budget records. A run that cannot be saved keeps its warning.
- Cancelling an autosave write preserves the previous recovery file.
- The optical path certifier recognizes valid paths through the side of a rear spherical surface when the source lies outside the sphere. Analysis prefetch reuses the populated pupil launch cache.
- Flare cancellation recognizes the CUDA not-ready status during refinement.
- Help opened from a modal editor stays open after the editor closes. Related message results remain clickable when no exact match exists. The user guide, tester checklist and Jitter guide explain the current controls in plain language.

This remains a tester candidate. Performance, independent optical accuracy, endurance, clean-machine, other hardware and production Blender qualification remain separate gates.

## Render fixes in 0.15.1

- Final image sampling stays continuous across the sensor, removing circular bands of noisy wedges on short-clearance and wide-field lenses.
- Importance samples remain inside their selected probability cells at floating-point boundaries.
- Empty field probability maps are rejected clearly, and very large finite weights normalize without overflowing.
- Concurrent Final render batches keep their accumulations separate. Cancellation during the final image transfer discards the cancelled frame, and waiting batches can still be stopped.
- Imported-scene device failures reach the existing CPU recovery path and retire the failed rendering device.
- A device failure during the final adaptive flare image transfer retries the complete frame on CPU.
- Queued image exports retain a healthy GPU after a recoverable frame error and resume CUDA rendering on subsequent batches.
- The portable quickstart's guide and image links resolve from the package root. Internal planning documents stay out of the portable documentation.

## Interface redesign in 0.15.0

### Reliability and optical calculations

- Scientific pupil analysis recognizes complete physical path exclusions and reuses aiming maps between cancellable batches. All 243 frozen historical targets are proved excluded within the supported sequential model; original prescriptions and stop tolerances are unchanged.
- Independent supplied-path checks now verify polynomial-asphere intersection order with bounded rational covers. Model ranking follows edits to goal settings, and training/qualification protects installed models and enforces matching data, engine and independent-family evidence.
- CPU **Final** rendering (formerly **Reference**) chooses samples more efficiently and produces the same pixels.
- Closing windows releases hidden editors, workers and preview caches. One-use modal dialogs release their controls after Apply or Cancel. Fast preview and full-frame pixel-grid caches now have memory limits, and imported mesh instances share decoded textures.
- Worker timeouts report their failure, and device errors reach the existing CPU recovery path.
- Pupil metrics preserve rigid lateral translations. Scalar f-number controls show Unavailable for noncoaxial systems, with an explanation.
- ZMX interchange preserves refracting planar stops, stops inside glass, finite object distances and physical field coordinates. Finite exports use Object Height fields.
- Infinity analyses use the matching focusing configuration. Relative illumination integrates the full stop with area weights, checks refinement and reports unresolved convergence.
- Optimizers reject unqualified enabled manufacturing constraints and insufficient wavefront sampling. Invalid or excessively large sampling settings are rejected before allocation.

### Saving and recovery

- Save includes pending values in prescription cells, design details and Properties areas opened in separate windows. Pending edits also receive the unsaved-changes prompt before a design is replaced.
- Switching documents keeps a pending entry with the document where it was typed. A command waiting for a save cannot replace another document after a switch.
- Saving, discarding or returning to saved content retires pending autosaves. Discarding recovered work also removes its original autosave.

### Workspaces

- Workspaces are layouts of areas. Six defaults: **Layout**, **Design**, **Look**, **Analyze**, **Optimize** and **Tolerance**. The first button in each area header chooses its editor.
- The header menu offers **Split side by side**, **Split stacked**, **Join with a neighbour**, **Swap with another area**, **Maximise** (**Ctrl+Space**) and **Open in window**.
- **Ctrl+Z** over an area header or gap undoes layout changes; elsewhere it undoes design edits.
- Layouts follow window size: smaller windows use fewer areas and may show **Outliner** and **Properties** as tabs; very wide windows add areas.

### Lens strip

- The lens summary shows focal length, f-number, focus distance, format and squeeze. Editing **focus distance** sets the subject distance and refocuses by moving the sensor.
- Editing **f-number** resizes the aperture stop; an explicit stop is required, otherwise the field shows **No stop**. **Format** offers sensor presets; squeeze is read-only.
- **Spot center**, **Spot corner** and **Distortion** are the default key metrics. Click a metric to open its analysis; choose metrics in **Preferences > Key metrics**.
- **Find a lens** searches the **Library** by name, focal length or f-number. **Enter** opens the lens in a new document.

### Properties

- **Properties** has **Lens**, **Element**, **Surface**, **Render**, **Flare**, **Analysis**, **Optimize** and **Physics** tabs. **Element** and **Surface** appear for matching selections.
- The new **Element** tab edits position, thickness, glass, clear diameter, front and back radius and conic, and decenter of the whole element.
- Settings editors open at the top of the matching tab with **Apply** and **Cancel**. If the design changes, **Apply** is disabled; **Reopen** restarts the editor for the current design.

### Image

- **Image** has **Chart**, **Depth**, **Lights**, **Flare** and **Bokeh** modes.
- **Fast** is the interactive estimate. **Final**, formerly **Reference**, accumulates the physically sampled image.
- **Compare** uses **Hold current image** or **Optimizer candidate** as its source, shown with **Wipe** or **Side by side**. **Stop comparing** returns to the live image.
- While **Final** refines, a progress strip under the header shows the samples done; **Stop** keeps the image as it is. An Image area that is hidden or in a minimised window pauses rendering.
- Examples and the factory startup design open with a display exposure measured for each lens, so slower lenses no longer open nearly black. **Auto** sets it again from the current image.

### Analysis

- Each **Analysis** area shows one analysis. **Update** recalculates it; slower analyses show **Stale** after design changes. **Automatic** recalculates them after each change and defaults to off.
- Headers show **Updating**, **Stale** or **Failed**. Areas of the same type share one calculation.
- **Shift+F5** updates every analysis in the workspace.

### Elements and optimization

- **Outliner** shows elements with their surfaces, groups, the stop and the sensor. Selecting an element selects both of its surfaces.
- The **Optimizer** offers artist goals in **Jitter search**, such as **Sharper center**, **More contrast** and **Rounder bokeh**, each expanding to its engineering goal. **Other goals** keeps every goal type available.
- **Allowed changes > Add selected surfaces** adds the radius and following gap of surfaces selected in **Layout**.

### Global windows

- **Library** includes **Glass** for catalog browsing and comparison. **History**, **Export**, **Blender** and **Activity** open from any workspace.
- **Preferences > Interface** sets interface scale from 80 to 160%, high contrast and comfortable or compact density. **Key metrics** chooses the metrics in the lens strip.
- The pin button keeps a global window above the main window. **Escape** closes it; it reopens where it was left.

### Appearance and compatibility

- A token-based theme and new icons refine the interface.
- **RMS spot radius** now integrates the whole pupil with area weights, including its edge. Where a field is vignetted, it finds the clipping edge in each direction and integrates up to it. Values are typically 1 to 5% larger than in 0.14 and match independent exact traces and Monte Carlo checks within 0.5%. The key metrics, Spot diagram, polychromatic spots and optimizer goals use the new values; spot diagrams still draw the same square grid of rays.
- **Relative illumination** now uses the pupil grid in **Properties > Analysis** (25 by default, previously a fixed 17), making values slightly more accurate than in 0.14. Other optics and rendering calculations, file formats and the Blender bridge are unchanged.
- Saved 0.14 panel layouts are replaced by factory workspaces the first time 0.15 starts.

### Fixes

- The **Double Gauss study** example has an aperture stop in its central air gap, at f/8. **f-number** and the stop controls now work on it. Its spot sizes, vignetting and distortion differ slightly from earlier builds.

- **Delete** removes the selected surfaces in the Layout again.
- During a zoom or mechanism slider drag, pressing **Escape**, right-clicking or switching windows restores the starting value and adds no Undo step.
- Each exposure drag creates a separate Undo step. Cancelling a drag preserves the Redo history.
- Undoing changes back to the saved design clears the unsaved mark.
- Linked values are saved with their evaluated result.
- **Jitter search** enables **Apply verified candidate** only while the design, goals, inputs and bounds match the verified run.
- **Shift+F5** also calculates a **Wave optics at one field** area that has not yet been calculated.
- Optimizer and tolerance inputs now label asphere coefficients **A4** to **A26**, matching **Properties**.
- File errors explain the problem in plain language. Technical details remain under **Show details**.
- A damaged glTF subject is rejected instead of loading another file from its folder.
- Failed exports and Library saves leave no temporary or unregistered files behind.
- **Cancel** buttons are available only while a run is in progress.
- Automatic spot analyses keep at most 50 saved runs in **History > Runs**, both during a session and at launch.

## Jitter search and element movement in 0.14.2

### Jitter search

- **Allowed changes** shows **Search range** for radii, glass thickness and air gaps, defaulting to 10%, 10% and 15% of current values. **Apply to radii and spacings** sets their bounds from it. New inputs use it; it is saved with other settings.
- **Run results** reports the largest change as a share of its range and counts inputs ending at bounds. If none did, the range did not limit the result. Inputs left outside bounds are reported separately.
- Wider ranges need more evaluations to search well.

### Moving elements

- Moving whole elements along the optical axis changes spacings. Moving the whole lens changes the sensor gap; the subject distance, measured from surface 1, is unchanged. Previously, every surface received the same Z decenter without changing gaps.
- Other spacings retain their exact values. With manufacturing constraints on, moves are checked for sampled clearance.
- Designs with parameter links, motion mechanisms or transforms retain the previous move behavior.
- The inspector titles selections as, for example, **Surfaces 1 to 16**.

## Flare, analysis and editing in 0.14.1

### Flare

- **Reference** flare passes integrate over image pixels. Each pass is a complete image, refined by later passes; wide ghosts no longer appear as scattered single pixels.
- Passes are about twice as fast on complex lenses (a 16-surface f/1.1 lens: 5.8 s to 2.8 s per pass).
- The panel beside the flare image holds **Light source**, **Calculation** (progress, remaining time, **Recalculate**, **Stop**), **Quality** and **Reflection paths**, independently of inspector tabs.
- Overlays are labelled **Light direction** and **Source image**. Unused image width and height fields were removed.
- **Render settings** combines output resolution, live preview, **Reference** image sampling and calculation devices on one page.

### Analysis

- Ray analysis recalculates shortly after opening or editing; **F5** recalculates immediately. **Wave optics** repeats with its last sampling after changes.
- Ray analysis and **Polychromatic spots** use the **Pupil grid** from the **Analysis** tab; previously both always used 25.
- **Wave optics** panel sampling: **Field**, **Wavelength**, **Pupil grid**, **Image**. Fields include Y angles.
- The **Analyze** workspace shows the **Bokeh and focal surface** panel.
- Lens Sim imports focus the sensor at subject distance. Earlier imports retain sensor position; use **Focus on subject**.

### Jitter search and optimization

- A starting design outside search limits stops the run immediately and reports the surface, measured value and limit.
- The **Maximum surface slope** limit is raised to match the starting design, with a note under the field.
- For unconfigured designs, **Local least squares** sets **Focal target** to current focal length. Its buttons stay visible.

### Editing and menus

- Each command has one menu location: exports in **File > Export**, layout editing in **Construct**, **Compare designs** in **Analyze**.
- The prescription table shows asphere, cylinder axis and group columns only when the design uses them, with A4 to A26 in order. Copy and paste preserve column meaning.
- Fixed: **Aperture stop and f-number** discarding a new stop when accepting an unchanged f-number; **Zoom configurations** rejecting unchanged data on steep lenses.
- Fixed: deletion of a complete moving element failing; plot **Copy sample values** copying nothing.
- Fixed: AGF export refusing designs with transforms; **Reorder selected** staying active after another edit.

## Analysis, accuracy and speed in 0.14

### Reports

- Reports for **Polychromatic PSF / MTF / encircled energy**, **Ray fans**, **Polychromatic spots**, **Through focus**, **Relative illumination**, **System cardinal / coupled-axis report**, **Evaluate manufacturing constraints**, **Calibrated radiometry**, **Tolerance sensitivity…** and **Monte Carlo tolerancing…** now include plots, maps and tables.
- **Numerical record** retains the numbers; export includes every sample if the display is shortened. Sampling problems appear above the tabs.
- **PSF** offers **Linear** and **Logarithmic** scales. Axial **MTF** shows the diffraction limit. Ray fans show tangential and sagittal fans for every field and wavelength; **Through focus** brackets best focus.

### Analysis definitions

- Y fields plot correctly. Field curvature shows tangential (solid) and sagittal (dashed) parabasal focus.
- Distortion and field curvature values differ from 0.13: chief ray replaces spot centroid for distortion against the linear image mapping; parabasal focus replaces finite-aperture RMS focus by direction, which remains in the ray analysis table. Distortion's sign can also differ.
- Lateral color is measured along the field direction relative to the reference wavelength.
- Reference wavelength also controls EFL, autofocus and pupil estimates. **Focus on subject** puts the image plane on focus with **Focus offset** set.
- Focal surface calculations reach sensor corners exactly on distorted lenses and mark positions no chief ray reaches.

### Tolerancing and radiometry

- Compensators start within range after a perturbation. Yields count each stage separately; Monte Carlo reports a compensated nominal.
- The **Tolerance workbench** picks up settings changed in linked editors while keeping your edits. **Run** works on first use.
- **Calibrated radiometry** counts sensor QE features between source spectrum samples.

### Speed

- Drafts on complex lenses approach the 30 Hz cap. Samsung 18-200: **Fast** about 22 ms at 320 px, 36 ms after release at 640 px; flare drafts 15 to 17 ms. Very heavy lenses use coarser flare launch grids while dragging and refine after release.
- Samsung **Flare** at **Reference** quality refines about 1.5 times faster.
- Samsung zoom Jitter: 62 evaluations in 13 to 17 s instead of 31 to 34 s. Double Gauss **Quick** results match.

## Interface changes since 0.13

### Preview and flare

- The preview header has two separate choices: **Image** or **Flare** for the content, and **Fast** or **Reference** for the quality. Flare works at both qualities.
- Flare no longer opens a panel at the bottom of the window. Its light angle, quality and reflection path table are in the **Flare** section of the inspector, and the flare image appears in the preview.
- The light direction is entered as Angle X and Angle Y in degrees.
- Desqueeze, denoise and firefly cleanup are in the **Display** menu of the preview header. **Auto** sets the display exposure from the image.

### Layout

- Document tabs share a row with the design summary.
- Analysis results (rays, diagnostics and wave optics) share one tab group in Analyze. A result that no longer matches the design is marked **Out of date** in its panel header.
- **File > New design** starts from your startup file; **File > New from example** opens a picker of built-in studies.
- The layout header holds Z lock and a **View** menu for shading, glass opacity and standard views.

### Inspector

- The new **Analysis** tab edits fields, wavelengths, the object, the aperture stop and sampling in one place.
- The System tab groups the sensor, subject and focus, zoom and mechanisms, and physical models, with links to the full editors.
- The Scene tab holds lighting, imported subject placement and Reference sampling. **Render settings** adds output resolution, preview scale, flare sampling and the engine choices.

### Optimization and tolerancing

- **Optimize** is one window with two methods: Local least squares and Jitter search.
- Jitter goal conditions use a form instead of JSON, and the Conditions tab takes plain lists such as `0, 0; 5, 0`.
- The Tolerance workbench links to every tolerance editor, and the Sensitivity and Monte Carlo commands open it in the matching mode.

### Status and feedback

- The status bar names one current activity, with the others in its tooltip. Hover CUDA or CPU to see why that engine is in use.
- Optimization, tolerancing and Jitter runs report progress in their own window, and the taskbar entry flashes when a run ends while Lens Studio is in the background.
- The hint under the layout follows what you are doing: editing keys, transform keys during G, R or S, or navigation keys in 3D. **View > Shortcut hints** hides it.

### Menus and help

- The Design menu is split into **Design** and **Optimize**. Physical models and surface reflectance are a Design submenu, and Bokeh and focal surface moved to Analyze.
- The Glass catalog and glass search are one window.
- Commands are named after the windows they open.
- Help opens one window with grouped topics, a Back button and the user guide. Each topic starts with a summary and steps. **Help > Keyboard shortcuts** lists every shortcut, and installation checks are under **Help > Troubleshooting**.
- F1 opens the topic of the control under the pointer.
