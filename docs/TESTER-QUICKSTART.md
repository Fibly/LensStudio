# Lens Studio 0.16.0-alpha.1 tester walkthrough

For a first project, start with the [new user quickstart](quickstart.md).

Read the [alpha limits](alpha.md) before working on an existing project. Keep a backup of the original.

This checklist walks you through the current build. Record anything slow, surprising or unclear, with the lens and the steps you took.

## Before you start

1. For the source alpha, follow the [Windows build instructions](../README.md#build-from-source) and launch `./run.ps1`. If you have a packaged build, extract the entire ZIP, keep `_internal` beside `LensStudio.exe` and start the executable.
2. Rendering requires a compatible NVIDIA GPU and driver with CUDA and OptiX support. To diagnose startup with rendering disabled, use `./.venv/Scripts/python.exe launch.py --cpu` from source or `LensStudio.exe --cpu` in a packaged build.
3. On first launch, the user guide opens in the Help window. **Help > Learn Lens Studio** has a short first-lens exercise. Press **F1** over any control for its help.
4. To report a problem, use **Preferences > Diagnostics > Export diagnostics…**. It saves a local ZIP with the build details and logs. Nothing is uploaded automatically.

Preferences, the library, recovery files and logs use per-user locations, so the application folder can stay read-only.

A few terms used below: **Fast** is the editing image quality, and **Final** requests a more closely resolved calculation. **Jitter** is the search optimizer in the Optimize workspace. A **stop** is the aperture that limits the light bundle. A **reflection path** is one route by which light reflects inside the lens; flare images add these paths together.

## Walk through the new layout

1. **Open an example.** Choose File > New from example… and open the Double Gauss study or `examples/Geiser-Sasian-triplet.lens`. Note the time to the first window and image.

   The lens strip's document switcher lists open documents. Ctrl+Tab cycles through them. Find a lens searches the Library by name, focal length or f-number. Press Enter to open a result in a new document.

2. **Visit the six workspaces.** Use the tabs or Ctrl+1 to Ctrl+6. Layout contains Outliner, Layout, Image and Properties. Design adds the Table prescription editor. Look places Chart and Bokeh images side by side above Layout, with Properties on Render.

   Analyze contains Spot diagram, MTF, Distortion and Field curvature Analysis areas, with Image and Properties on Analysis. Optimize contains the Optimizer, Layout, Image, spots and Properties on Optimize. Tolerance contains the Tolerance editor, Layout, Tolerance yield analysis and Properties.

   Ctrl+Page Up and Ctrl+Page Down cycle workspaces. Windows under 1500 px wide use fewer areas and may hold Outliner and Properties as tabs. Very wide windows add areas.

3. **Edit the lens in Outliner and Properties.** Select an element in the Outliner. Both surfaces should select. Use the Surfaces toggle and filter to find an individual surface.

   Properties > Element edits thickness, glass, clear diameter, both radii and conics, position and decenter. Properties > Surface edits the selected surface, following gap, coating, pose and asphere coefficients. These tabs appear for the corresponding selection. Check the same prescription in Table.

   Properties > Lens contains focus, aperture, zoom, mechanisms, relationships and design details. In the lens strip, f-number resizes an explicit stop. Without one, it shows No stop. Focus distance changes subject distance and moves the sensor to refocus. Format offers sensor presets. Squeeze is read-only.

4. **Compare Fast and Final.** In an Image header, choose Chart, Depth or Lights, then Fast or Final. Flare and Lights each calculate one complete frame across all wavelengths. Final refines the numerical integration more closely. Subjects that use sampled rendering show their actual sample budget. Check that mode and quality can be changed independently.

   Open Properties > Render directly, use Render settings in the Image header, or click the size summary below the image. Changes to output dimensions and preview scale should apply at once. Sample and pass controls are hidden for complete-frame subjects.

   Stop during a calculation. The previous image should stay visible. Recalculate or Restart should finish the current frame. Try changing display exposure while it calculates: this should keep the same transport result. Changing the lens or light must make the previous result out of date. An unresolved-accuracy message must remain visible and disable saving that preview as resolved.

   Choose Compare > Hold current image, drag the wipe line and choose Stop comparing. Try Restart image, Fit, 1:1, exposure, Auto, the pixel readout and Display controls. Export image completes a captured Final render at output resolution. Export > Image > Save preview image… saves the completed preview at its actual size.

5. **Inspect flare.** Choose Flare in Image and open Properties > Flare. Drag the light direction dial and compare its values with Angle X and Angle Y. Inspect calculation progress and quality, the Source image cross and the reflection path list.

   Test Show selected only, Show all paths and Outline every path, selected bounds, higher reflection orders and explicit rejection when the path budget is exceeded. Switch between Fast and Final while keeping Flare selected.

6. **Inspect bokeh and the focal surface.** Choose Bokeh in Image and use Update bokeh. Open Focal surface. Compare current and best-focus bokeh on the µm scale. Inspect both field axes, the 2D map and the 3D sensor comparison. Check RMS/wavelength criteria, directional overlays and blocked or unconverged positions.

   In Lights, move and rotate Camera and Light grid with gizmos and exact values. Optical subject distance and focus should stay fixed. Image inspection should change only the displayed view.

7. **Update analysis areas.** Visit Analyze and choose a type in an Analysis area's header. Properties > Analysis sets fields, wavelengths, conditions and sampling.

   Change the design. Spots, distortion, field curvature, lateral color, transmission, pupil map and ray numbers should update automatically. MTF, PSF and other slower analyses should become Stale. Click Update, then enable Automatic and repeat. Automatic defaults off. Preferences > Analysis sets the default for new areas.

   Check Updating, Stale and Failed badges. Areas of the same type should share calculations and linked field selection. F5 recalculates ray analysis. Shift+F5 updates every analysis in the workspace. Export in the header saves the numbers shown as JSON with their design revision.

8. **Run an artist goal in the Optimizer.** In Optimize, choose Jitter search in the Optimizer. Local least squares is the other tab. Add Sharper corners and inspect its expanded engineering goal. Other goals keeps every goal type available.

   Select surfaces in Layout, then use Allowed changes > Add selected surfaces to add their radius and following gap. Use inputs that can vary independently and have bounds. Include both field axes, wavelengths and distances. Keep the default fixed sensor and leave structural changes off.

   Set **Run budget** to **Quick**, then click **Start new run**. **Pause run** finishes the current calculation batch and saves progress; wait for **Run paused**, then use **Resume run** to continue the same run and remaining budget. Resume restores the original run settings. **Start new run** uses the current document and a fresh budget. **Saved runs…** lists the latest save for each run and explains when resume is unavailable.

   Review sampled Search merit and CPU verified progress in **Run results**. The heading distinguishes a verified improvement, no verified improvement, incomplete validation and a failed run. Read the reason and next action after a failure. **Use as new start** opens the selected candidate in a separate document for a fresh run. Apply only after independent CPU measurements and convergence checks enable **Apply verified candidate**; applying should create one Undo step. Properties > Optimize links to the Optimizer, merit function, bounds, relationships, constraints and tolerance definitions.

9. **Open the global windows.** The lens strip opens Library, History, Export, Blender, Preferences and Help. The status line opens Activity.

   Library (Ctrl+L) contains Projects, Lens presets, Shapes and Glass. History contains Runs, Pinned, Sweeps, Compare designs and Storage. Export (Ctrl+E) contains Design, Image, Queue and Reports. Blender shows connection status, port, token and setup steps.

   Preferences (Ctrl+,) contains Interface, Key metrics, Editing, Analysis, Library, Performance and Diagnostics. Help (F1) contains topics, search and illustrations. Activity contains the message log and Copy.

   Each window has one instance, preserves the workspace arrangement and can be pinned above the main window. Escape closes it. Reopening returns it to its previous position.

10. **Split and reset areas.** The first button in an area header chooses its editor. Use ⋯ > Split side by side or Split stacked, then change the new area's editor. Drag the 2 px gap to resize. Double-click it to make the two areas equal.

    Try Join with a neighbour, Swap with another area, Maximise (Ctrl+Space), Open in window and Close area. Ctrl+Z over a header or gap undoes layout changes. Elsewhere, it undoes design edits.

    Window > Reset workspace restores the current factory arrangement. Window > Reset all workspaces restores all of them. Layouts are saved per user. Try + to add a workspace, double-click to rename, drag to reorder and right-click for Duplicate, Reset to default or Delete.

## Tester checks

1. Extract to a path with spaces and launch. Check the chart, area resizing and Layout editing.
2. Edit, undo/redo, cancel a drag, save, close and reopen the project.
3. Run analysis, a bounded optimization and a small seeded tolerance study. Export reports.
4. Relaunch with `--cpu` and repeat. Compare results, allowing only documented numerical tolerances.
5. Run `LensStudio.exe --self-test "verification output"`, then repeat with `--cpu --self-test "CPU verification output"`.
6. Run `LensStudio.exe --ui-self-test "desktop verification"`, then repeat with `--cpu --ui-self-test "CPU desktop verification"`. These explicit checks exercise the packaged interface, rendering, keyboard edits, workspaces, precise values, undo, stale export protection and bundled icons. They leave a screenshot and JSON report.
7. Use **Preferences > Diagnostics > Export diagnostics…** to create a local ZIP when reporting a problem. Nothing is uploaded automatically.

Preferences use the Windows per-user Qt settings store. Recovery files and rotating logs are under `%LOCALAPPDATA%/LensStudio`. Each running instance has a separate recovery file. Recovery offers only sessions that have stopped. Each library copy updates the catalog in one operation coordinated across running instances. Failed saves preserve the previous file.

See [candidate development](development.md) for current candidate verification and [capabilities](capabilities.md) for the limits of the calculations. This is a tester candidate. Clean-machine installation, physical mouse/keyboard acceptance and additional hardware still need external checks.

For a local launch/screenshot check, use `LensStudio.exe --smoke --smoke-output "verification output\desktop.png"`. The default capture is `%LOCALAPPDATA%\LensStudio\smoke.png`.

See [interface design](interface-design.md) for screenshots and the workspace navigation.

## Editing basics

Open an example, including `examples/Geiser-Sasian-triplet.lens`. Layout contains Outliner, Layout, Image and Properties. Design includes the Table prescription editor. Analyze contains numerical Analysis areas. Look contains Chart and Bokeh images with Properties on Render.

Each workspace remembers its area arrangement. Change editors through the first button in an area header. Use ⋯ for area actions and Window > Reset workspace for the factory arrangement. Ctrl+K or Ctrl+Shift+P searches commands.

Select surfaces in Outliner, Layout or Table, including with keyboard arrows. Shift-click selects a contiguous group. Select Sensor to inspect lens values in Properties > Lens.

Numerical fields retain full precision. Tables accept scientific notation and use lists for materials and surface types. Drag a handle to change axial position, aperture, curvature or sensor gap. Middle-drag pans, the wheel zooms, F fits, and Escape cancels a gesture. Construction operations and accepted designs support Undo/Redo.

The focusing chart is bundled unchanged. Chart scale changes its physical width. Fit focus chart sets framing for the current design. Later optical edits change framing. Preview brightness and color are illustrative. The prescription can defocus the chart.

## Imaging and manufacturing

Use Properties > Analysis for imaging conditions, Properties > Render > Devices for flare and bokeh devices, and Preferences > Performance for the calculation device. Properties > Optimize links to merit operands and optimization. Analysis areas show reports. The Tolerance editor contains alignment, deviations and trials.

Set finite subject distance in Properties > Lens > Format and focus. Optional **Distances** (mm or `infinity`) and **Zoom factors** (0 to 1) under **Optimization conditions** in **Properties > Analysis** add solve conditions. Otherwise, the solve evaluates all declared zoom configurations and the current conjugate.

Ray fans, polychromatic PSF, MTF curves, OPD maps, encircled energy, through-focus and relative-illumination reports retain raw numerical data. Export in an Analysis header saves displayed numerical JSON. Report windows provide full numerical exports. Export > Reports contains configuration reports and sampled PSF/MTF tables.

Analyze commands use an open Analysis area of the matching type, or a report window if no matching area is open. Inspect sampling flags. Repeat with larger pupil/image grids to check convergence. Wavelengths stay registered to one physical image grid.

Merit operands define targets, weights and tolerances. Optimization settings include bounds, evaluation budget and deterministic starting points. A solver can finish with targets unmet. Failed targets are listed. Review a candidate before applying it. The last optimization report keeps convergence history.

Tolerance definitions start empty. Supply signed deviations for radius/thickness, including air gaps, index/dispersion, decenter or tilt. Set a trial seed and optional compensators with bounds for sensor gap or group position. Invalid trials remain in pass-rate denominators. Percentiles describe valid assemblies only. These studies provide no manufacturing certification.

Use Stop in the status line or **Edit > Cancel calculations** to stop long work. The status line shows the render device, its availability and progress for the longest job. Calculation details retain sampling information. Activity opens detailed messages with Copy.

Fast analyses update after edits. Slower analyses show Stale until Update or Automatic recalculates them. Update before exporting current results. Drafts and outdated images cannot be exported.

Linked settings editors open at the top of the matching Properties tab with Apply and Cancel. Apply commits valid values. Cancel leaves the design unchanged. If the design changes while an editor is open, Apply is disabled. Reopen starts the editor for the current design. Render settings in Properties apply at once. Exports and Blender transfers are explicitly rejected when they cannot represent transforms or index perturbations.

Install the included **lens_studio_bridge.zip** (companion 0.3.0) in Blender 4.5 or later. Use **Edit > Preferences > Get Extensions > Install from Disk**, or drag the file into Blender. Open the **Blender** global window to link an existing Lens Sim camera.

Lens Studio pauses its image preview when any connected viewport using that camera's scene or local camera enters **Rendered** shading. This includes Fast calibration and flare passes. The last image stays visible with a pause label. Editing, bridge updates and explicitly requested scientific analyses remain available.

Switching to Solid/Material Preview, disconnecting, or losing the viewport heartbeat automatically resumes the current design. A lost heartbeat expires after two seconds, plus the 300 ms monitor interval. Older companions still transfer designs but need updating to report viewport mode.

## Earlier tester notes

These checks preserve measurements and notes from earlier releases. Their interface instructions use the 0.15.0 layout. Read the measurements in their original release context.

### 0.14 checks

These checks were supplied for the Lens Studio 0.14.2 tester candidate.

1. In Image, choose Chart, Depth, Lights or Flare, then Fast or Final. Content and quality should stay independent. Edit conditions in Properties > Analysis. Local least squares and Jitter search share one Optimizer editor. Help topics share one window.
2. Drag lens controls on the Samsung 18-200 and other many-element or aspheric presets. **Fast** drafts should keep up near the 30 Hz cap. Samsung measurements were about 22 ms at 320 px and 36 ms after release at 640 px. Flare drafts took 15 to 17 ms. On very heavy lenses, flare drafts should use a coarser launch grid and refine after release.
3. Select **Flare** and **Final** on the Samsung 18-200. Refinement should be about 1.5 times faster than before.
4. Run **Jitter search** in the Optimizer on the Samsung zoom. A 62-evaluation run took 13 to 17 s, compared with 31 to 34 s before. Repeat on the Double Gauss study with **Quick**. In 0.14, results matched earlier builds. 0.15 measures spot RMS more accurately and adds an aperture stop to this example, so values differ.
5. In Analysis areas, open **PSF**, **MTF**, **Encircled energy**, **Ray fan**, **Polychromatic spots**, **Through focus**, **Relative illumination**, **System data**, **Manufacturing checks**, **Radiometry** and **Tolerance sensitivity**. Use the Tolerance editor for Monte Carlo trials.

   Check system cardinal and coupled-axis values, manufacturing constraints and calibrated radiometry. Inspect plots, maps, tables and raw numerical records. Full report exports retain every sample when the display is shortened. Export in an Analysis area saves the numbers shown as JSON with their design revision.

   **PSF** should offer **Linear** and **Logarithmic** scales. Axial **MTF** should show the diffraction limit. Ray fans should show tangential and sagittal fans for every field and wavelength. **Through focus** should bracket best focus. Sampling problems should stay visible with the results. Check values and units, and report any analysis that fails to open.
6. Use fields along Y. Plots should show their Y values. Field curvature should show tangential (solid) and sagittal (dashed) parabasal focus. In this release, distortion uses the chief ray against the linear image mapping, so values and sign may differ from earlier builds. Lateral color should follow the field direction relative to the reference wavelength.
7. Change the reference wavelength. EFL, autofocus and pupil estimates should follow it. Set **Focus offset**, then use **Properties > Lens > Format and focus > Focus on subject**. The image plane should land on focus.
8. Run tolerancing after a perturbation. Compensators should start within range. Yields should count each stage separately, and Monte Carlo should report a compensated nominal. Change settings in linked editors. The workbench should pick them up and keep its own edits. **Run** should work on first use.
9. Try sensor QE features between source spectrum samples. **Radiometry** should count them.
10. Calculate the focal surface on a distorted lens. Sensor corners should be reached exactly. Positions that no chief ray reaches should be marked.

Read [the full list](whats-new.md). Use **Preferences > Diagnostics > Export diagnostics…** when reporting problems.

### 0.13 checks

1. Open Properties > Render from the size summary below the Image area. Edit either dimension, choose a preset and change preview scale. Dimensions should follow the sensor ratio. The summary should show output and preview sizes.
2. Export image should complete a Final render at output resolution. Export > Image > Save preview image… should keep the preview's actual dimensions. Check PNG, linear EXR, optional desqueeze and cancellation. New factory projects use 1,024 Final samples, rounded up to complete every wavelength.
3. Save a startup file with a distinctive design and workspace using File > Defaults. Relaunch, create a new design and open a new document. Each should use a clean copy of the template. Use Restore factory startup, then relaunch again. The override should stay removed. Check that other documents and library entries remain available.

Also check these earlier interaction and performance targets:

1. Drag a numeric field. It should change without a text caret and land on clean values: a tenth of the step, or a hundredth with Shift. A click without dragging selects the value for typing. Tab should still move between fields. Escape cancels the drag.
2. Run **Optimize > Jitter search** on the Double Gauss study with Quick and Balanced, with and without guidance. It should finish in about half the 0.12 time with comparable verified merit.
3. Choose Bokeh in Image while a Final render refines. The bokeh image should appear within about one Final sample.
4. Drag the flare light direction dial. Frames should keep up as in 0.12.

### 0.12 notes

The [0.12 results](polish12-results.md) contain earlier speed and interaction measurements and deferred work. The [user guide](user-guide.md) describes the current controls and opens from **Help > Getting started**.

### 0.12 checklist

Record anything slow, surprising or unclear, including the lens and steps. **Preferences > Diagnostics > Export diagnostics…** captures the build and logs.

1. Launch and note the time to the window and first image. Close the last document. A new design should use the startup file. With factory defaults, the workflow guide should also appear.
2. Drag a lens element in Layout. The preview should update throughout the drag and Properties should follow. Release should refine the image with no blank frame. Try Escape, a right click and switching windows mid-drag. Each should restore the original. Undo once after a normal drag.
3. Drag a numeric field. The pointer should hide. Screen edges should not stop the drag. Try Shift for fine changes and Ctrl for coarse changes, then Escape during the drag.
4. Type `12,5`, `12.5mm`, `1 in`, `=25.4*2`, `+=0.5` and an invalid value into fields. Then right-click a field that has a default value, such as display exposure, and choose its Reset entry. Scroll Properties with the wheel over fields. Values should change only in a field you clicked into.
5. Drag the display exposure field, then Undo once. The whole drag reverts in one step, with no re-render.
6. Without a middle button, Alt+left drag should pan the 2D layout and orbit 3D. Ctrl+arrows should pan. Left/Right should step the selection. Insert or delete a surface after zooming in. The view should stay in place.
7. Check Ctrl+1 to Ctrl+6 for workspaces, Ctrl+Page Up/Down to cycle workspaces, Ctrl+Tab for documents, Ctrl+Shift+N, Ctrl+W, Ctrl+Shift+S, F5, Shift+F5, Ctrl+. and Ctrl+K or Ctrl+Shift+P. Hover over toolbar buttons for tooltips with shortcuts.
8. On the Double Gauss study, choose Flare in Image, open Properties > Flare and drag the light direction dial. Frames should keep up. Compare Fast and Final on a chart scene.
9. Check an import review, History > Runs and the surface reflectance table.
10. Make the window smaller than 1100×720, change Preferences > Interface > Interface scale and try high contrast. Record clipped or overlapping text.

### 0.11 notes

The 0.11 update added display of linear images on the GPU, reuse of traced rays when rebuilding bokeh at different planes, GPU calibration with physical weights, reuse of shared starting portions of complete flare paths, and Jitter guidance with a time allowance across multiple sampling levels.

It retains upright 3D navigation, compact number dragging, Fake glass and the [Jitter workbench](jitter-optimizer.md). Read [measured results and limits](performance11-results.md). Performance and machine-learning requirements that failed remain listed. This is a tester candidate.

### Stability and Jitter checks

These are earlier stability and Jitter checks.

1. Launch from an extracted folder. Opening should stay visible until the window is stable. Close and relaunch rapidly. If startup fails, keep this exact EXE. Use **Preferences > Diagnostics > Export diagnostics…**, including the build, startup stages, helper stderr and native-fault logs. Preferences > Performance > Retry GPU on next launch clears a remembered fallback. `--cpu` is available for diagnosis.
2. Focus a field containing `0.3`. It should stay compact. Type `0.12345678901234567`, drag, hold and release Shift during the drag, then Undo once. Repeat with Escape. An unchanged repaint must preserve the exact stored precision. Shift should reduce sensitivity without a jump.
3. In 3D, middle-drag vertically and horizontally. Orbit should stay upright and controllable. Hold and release Shift during the drag to pan without a jump. Wheel zoom should stay anchored under the pointer. F frames the selection. Home frames all. Compare Side, Front, Top and Isometric. Try Escape, switching documents and switching 2D/3D during navigation. Repeat in the 3D focal-surface view.
4. Select Fake glass in 3D. Test 10%, 25% and 70% opacity, overlapping elements, selected outlines and nearest-surface picking. Compare Solid and Wire. This view should leave the optical simulation and exports unchanged.
5. Try the Samsung 18-200, Sigma 70-210 APO Zoom, 24 mm superwide anamorphic and Sigma 24 mm Macro presets if installed. Choose Bokeh in Image and move the bokeh-light camera/grid in Lights. Compare Fast, Final and Flare with physical models enabled.

   Inspect preparation, trace/accumulation, readback and presentation timings. Optional cleanup starts off. Keep a raw linear EXR or NumPy export when reporting bright pixels. Bokeh remains a sampled physical preview. Final needs refinement to reduce noise. Jitter may explicitly reject a preset's slopes or clearance under the selected constraints.
6. Open **Optimize > Jitter search**. Select goals and inputs with bounds that can vary independently, then both field axes, wavelengths and distances. Run Quick. Compare sampled Search merit with CPU verified progress. Read the time spent proposing changes, reasons guidance was skipped, and final validation. Applying a verified candidate creates one Undo step. Incomplete validation disables Apply.
7. Repeat from the unchanged optical setup with local measurement reuse enabled, then compare with reuse disabled. Only compatible measured data is reused. The new paired 5,000-record model is experimental. Unfamiliar designs continue with conventional search and local learning. Inspect the 10% guidance credit, measured 11/21 search tiers and CPU 31/47 final checks.
8. Save and load a preset. Pause a run and resume its checkpoint against the original unchanged document. Edit an image reference or imported scene and confirm that the run is rejected. Check tradeoffs in the Pareto list. Alternatives remain comparison candidates until verified.
9. Keep structural changes off for normal use. In a copy, enable only permitted changes and protect important assemblies. Test limits, cemented assembly grouping and newly available asphere terms. Fixed sensor is the default. Compensation and defined focus-group fitting are explicit choices.
10. Search Help for Jitter goals, constraints, checkpoints, model admission, geometric coma and wavefront coma. F1 inside Jitter opens the active tab's topic. Repeat with CPU presentation/compute and D3D11 where available. Check that project/export behavior and connected Blender Rendered-viewport pause/resume remain intact.

For reproducible packaged checks, run `LensStudio.exe --stability9-validate "verification output"`. Add `--cpu` and set `LENSSTUDIO_GRAPHICS=cpu` for CPU presentation. Reports and screenshots stay local. Repeat the affected checks on the tester PC as well.

Run `LensStudio.exe --navigation10-validate "navigation output"` to check navigation and timings in the application's own window. The report identifies the executable, backend, viewport size and sampling scope. Keep the supplied ZIP and logs with a problem report so the tested executable can be identified.

### Preview update checklist

These are earlier preview update checks.

1. Select Final and Depth in Image. Switch to Flare and back to Depth, and check that both return. Select Fast while in Flare. Flare should stay selected at Fast quality. Repeat across documents and with an imported subject.
2. In 3D, test middle-drag orbit, Shift+middle-drag pan, wheel zoom, standard views, Frame selected/all, solid/wire display and surface selection.
3. Drag a numeric field, hold and release Shift during the drag, release and Undo once. Repeat with Escape. Try lens, sensor, aperture, curvature and source handles. Test Z lock and an explicit X/Y constraint.
4. Open a prime and a real zoom lens. Only the zoom lens should enable Zoom position. Undo a motion edit and switch documents. The stored factor must survive.
5. Search Help for desqueeze, Petzval, clipping and shortcuts. Focus a field and press F1. Inspect hover units and explanations for disabled controls.
6. Choose Lights in Image and use scene navigation. Move and rotate Camera and Light grid with gizmos and exact values. Depth and blur should change while Subject distance and optical focus stay fixed. Test both resets and Image inspection.
7. Choose Bokeh in Image, use Update bokeh and open Focal surface. Compare current and best-focus bokeh on the labeled µm scale. Calculate and refine the 2D map. Inspect the 3D sensor comparison, both field axes, RMS/wavelength criteria and directional overlays. Check blocked/unconverged labels.
8. Aim Flare with the light direction dial. Identify the source image and a selected reflection path. Test table linkage, selected bounds, Fit selected/all, higher reflection orders and explicit rejection when the path budget is exceeded.
9. Apply 2× desqueeze. Inspect pixels, overlays and comparisons, then export EXR. Default exports keep raw dimensions. Desqueeze saved images explicitly expands them. Optional cleanup must leave raw exports unchanged.
10. Edit rapidly during rendering, cancel work, switch documents, close and reconnect Blender. Rendered viewport pause must keep the last frame and resume on leaving Rendered.

For reproducible packaged checks, run `LensStudio.exe --preview8-validate "verification output"`.
Add `--quick` for short UI/fallback checks, or `--cpu --quick` for CPU compute.
Set `LENSSTUDIO_GRAPHICS` to `vulkan`, `d3d11` or `cpu` before launching to test presentation.
These explicit checks use isolated Qt settings and produce JSON reports and screenshots.

Motion controls in Properties > Lens > Zoom and mechanisms and the Library flag invalid source travel. Factors and lookup tables (LUTs) keep their original scale. A rejected drag keeps the last valid design. Axial range checks cover nominal vertex order and sensor clearance. Rotary mechanisms and linked parameters still need validation during use.

Read [new document, study and inspection workflows](roadmap-workflows.md) and [existing controls](responsive-designer.md) for Fast mode, Library, G/R/S editing, barrel rendering, counterrotating mechanisms and optional science. Start with all advanced models disabled. Enable each independently when its required data is available.

## Technical notes

These notes describe calculation details that matter when you compare results closely.

Direct previews do not require stop aiming. Unresolved intersections or invalid sequential order produce numerical warnings and incomplete previews. Scientific aiming is checked independently. A successful conversion still needs separate checks for scientific validity.

Subject meshes load in a background job. The previous document stays active until loading succeeds. An edit during loading discards the old request. On close, the window cancels work and keeps processing events while waiting for resources to be released.

Image transport preserves sensor cosine, transmission, refractive-index radiance scaling and the enabled physical models. Complete-frame routes integrate a physical pixel-area response. Sampled routes retain their full sampling densities. RGB intensity is relative, with the chosen spectral response recorded by the project.

For sampled subjects, Properties > Render > Final sampling selects the sample budget. Imported glTF uses OptiX visibility and direct solid-angle sampling. Flare and Lights use one-frame presets instead of legacy pass budgets. Display `exposure` is in EV. PNG uses it, and linear EXR preserves the unadjusted values. Export sidecars retain the prescription, quality, actual backend, numerical limits and engine identity. Finishing the requested work does not by itself establish physical qualification.

Unchanged complete frames are reused from a bounded cache after validating enabled physical data. Changing optical or scene inputs requests a new frame. Missing required model data remains an error. Unknown transport and unresolved integration remain separate from resolved physical losses; review the diagnostics and independent convergence evidence before relying on a result for scientific work.

Motion tooltips distinguish invalid travel in the current condition from restrictions across zoom configurations. Other controls stay fixed while each range is calculated. Rotary, transformed and linked geometry is checked during use; the full range is not certified. Original factors and LUTs remain editable.

Lens Sim imports place a coincident internal stop between its indexed element and the next element. A coincident external rear stop remains after its rear interface. Existing native documents and managed library copies keep their saved prescription. To apply this conversion correction to an older preset, re-import the original source. Backward spherical intersections are reported explicitly as numerical/sequential-order diagnostics.

Scientific aiming independently checks the requested stop coordinates along the physical clear-aperture path. If clipping selects a different asphere root and changes the stop intercept, the result remains unverified. Saves and exports retry temporary Windows file-sharing errors for at most half a second. Persistent permission errors stay visible and preserve the previous file.
