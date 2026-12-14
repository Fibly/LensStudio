# User guide

New to Lens Studio? Follow the [quickstart](quickstart.md) to edit a sample lens, check the focal length and save your first project.

Choose **Start here** at the top right to open an example, find a window or jump to focus and image settings. Switching workspaces keeps the same design open. You can edit and analyze a lens on the CPU. Rendering an image requires a compatible NVIDIA GPU.

## Your first lens

1. **Open a study.** Save any work you want to keep. Choose **File > New from example…**, select a built-in study and choose **Create**. Examples are starting points for learning and design studies.
2. **See the whole lens.** In **Layout**, press **Home** to frame everything. Use the wheel to zoom. In the 2D section view, middle-drag pans. In 3D, middle-drag orbits and Shift+middle-drag pans. These only move the view.
3. **Find a surface.** Open **Design**. Select a surface in the table or Layout, then inspect **Properties > Surface**. A surface is one optical boundary, often the front or back of a glass element.
4. **Keep a comparison.** In **Look**, choose **Chart** and **Fast** in the Image header. When the image appears, open **Compare > Hold current image**. Look under **⋯** if a header control is hidden. Without a GPU, use **Analyze** to compare spot diagrams instead.
5. **Make one small change.** Change a surface radius in Properties and compare the live image with the held image. Use **Undo** on the lens strip, or **Ctrl+Z**, to restore the original. If the image is blurred, check subject distance and focus before judging sharpness.
6. **Measure it.** Open **Analyze** to see spot diagrams and other analyses. Read the units and calculation conditions. If a result says **Stale**, choose **Update**.
7. **Save your work.** Press **Ctrl+S** to save an editable project. To save a rendered image, open **Render settings**, set the output size and use **Export image**.

For an unfamiliar control, point at it and press **F1**. **Ctrl+K** or **Ctrl+Shift+P** finds commands. Help search accepts tasks, control names and messages copied from the program.

## Choose your next task

| I want to… | Start here |
|---|---|
| Edit glass, shape or spacing | [Select and edit the lens](#select-and-edit-the-lens). |
| Focus the lens or compare designs | [Design and compare](#design-and-compare). |
| Improve a lens with the Jitter optimizer | [Jitter and focusing sections](#jitter-and-focusing-sections), then [Jitter optimization](jitter-optimizer.md). |
| Inspect or save an image | [Rendering and flare](#rendering-and-flare). |
| Understand a measurement | [Read results and status](#read-results-and-status), then [Engineering analysis](#engineering-analysis). |
| Fix an error or warning | [Find a message and solve a problem](#find-a-message-and-solve-a-problem). |
| Fix a black, blank or old image | [Image troubleshooting](#image-troubleshooting). |
| Learn an optics term | [A short glossary](#a-short-glossary). |
| Save, export or connect Blender | [Files and reports](#files-and-reports) or [Blender](#blender). |

## Find a message and solve a problem

1. Read the full message and note the action you were using: editing, Jitter, rendering, analysis, saving or Blender.
2. Paste the wording into **Help search**. You can also search a short symptom such as `missing surface`, `blank image` or `disabled Apply`.
3. Read the matching message's meaning and follow its recovery steps. Keep the current document visible while checking the named controls.
4. Retry the action. If it still fails, save the project, open **Preferences > Diagnostics > Export diagnostics…**, and include the message and steps in your report.

**Help > Messages and troubleshooting** browses message explanations by area. In **Activity** on the bottom status line, choose a message and select **Explain message** to open its help directly. Use **Copy log** to keep the log. Jitter also has an **Explain message** button beside its status. Individual editors can show messages beside the control or result that needs attention.

### Image troubleshooting

Use this checklist for `blank image`, `black image` or `no image`. The illustrated Help topic [Fix a blank, black or out-of-date image](help:image_troubleshooting) contains the same steps.

1. **Read the status.** Updating or sample counts mean work is in progress. After Stop, choose **Restart image** in the Image header. If previews are paused while the connected Blender viewport is Rendered, change its shading mode or disconnect the bridge.
2. **Check what you are viewing.** Choose **Chart** for the normal scene image. Use **Compare > Stop comparing** to remove a held image, then choose **Fit** and **Auto** below the image. Hover to read linear RGB values. Display exposure can reveal dim values; it cannot create rays or fix a failed calculation.
3. **Check the scene and lens.** Check **Subject** and **Lighting** under **Properties > Render** for the intended scene and light levels. Subject distance and focus are under **Properties > Lens > Format and focus**. Choose **Transmission** or **Pupil map** in an Analysis editor to inspect accepted and clipped rays. If rays are blocked, review the stop, clear apertures, surface spacing and pose before changing the design.
4. **Read a failure or unsupported reason.** Search its full wording in Help. Use a supported mode only when it fits the intended calculation; imported mesh scenes use **Final**. A device failure needs its device-specific recovery. More exposure or samples cannot repair unsupported inputs.
5. **Refresh an old result.** Use **Restart image** for the scene image, **Update bokeh** for Bokeh, or **Update** in an Analysis editor marked Stale or No result yet. Confirm the intended document is active before comparing or exporting.

### Jitter says “The referenced surface was removed.”

One input in **Allowed changes** points to a surface identity that is absent from the current lens. This can happen after deleting or replacing surfaces, or loading settings made for another design. The surface number shown on screen and its stored identity are separate.

Choose **Allowed changes > Refresh list** to load the current surfaces. Select the outdated input and choose **Remove selected**. Select the intended current surface in Layout and choose **Add selected surfaces**, or choose an input and **Add input**. Check its bounds before running again. Refreshing keeps your existing rows and bounds; it does not choose a replacement surface for you.

If you did not remove or replace any surfaces, the workbench may be retaining an outdated reference. Include that fact and the message in a diagnostic report if rebuilding the inputs does not resolve it.

### Jitter cannot apply a result

Read **Run results** for the reason. Apply requires a fresh candidate that passes the required measurements, convergence checks and constraints. An unchanged or unverified result can still be useful for comparison, but it cannot be applied through **Apply verified candidate**.

If pupil sampling is unstable, Jitter refines the validation grids automatically within the run budget. The result names the metric and measured difference if it still cannot converge. A rejected field, constraint or reference file shows its actual reason. It is not necessarily a time or evaluation limit.

Choose **Use as new start** in **Run results** to open the selected result as a new starting design, including an unverified or Pareto candidate. The original document stays intact. Choose a budget and click **Start new run** for fresh measurements. **Saved runs…** lists recent runs with their validation status and remaining time. It can resume a compatible checkpoint (**Resume run**) or open a candidate as a new start (**Use candidate as new start**).

If you edited the design, goals, inputs or bounds after the run, click **Start new run** again. If the search found no improvement, first check that the allowed inputs and bounds permit a meaningful change. More evaluations can explore a valid setup further; a completed run does not guarantee a better lens.

## Read results and status

| What you see | Meaning and next step |
|---|---|
| **Ready** | The current task is idle or has finished. Inspect its result and any warnings. |
| **Updating**, progress or sample counts | A calculation is running. Let it finish, or use its Cancel control or the status line's Stop control. |
| **Stale** | The displayed result belongs to an earlier design or settings. Choose **Update** before relying on it as current. |
| **Failed** | A calculation did not finish. Read the reason and search that message in Help. |
| **Unavailable** | That value cannot be supplied for the current conditions. Read its explanation. It does not mean a measured zero. |
| **Sampling or convergence warning** | The current sampling has not established a stable answer. Follow the analysis's sampling guidance and compare results at greater density. |

Check **units, field position, wavelength, subject distance and design revision** when comparing numbers. A center-field result does not describe every corner. Keep these conditions and warnings with exported reports.

**Fast** is useful while editing. **Final** calculates the image more closely. Check the status under the image before using a result. See [Engineering analysis](#engineering-analysis) for the limits of each model.

## A short glossary

| Term | Plain-language meaning |
|---|---|
| **Surface / element** | A surface is one optical boundary. An element is a piece of glass, usually with front and back surfaces. |
| **Prescription** | The table of surface shapes, spacing and materials that defines the lens. |
| **Radius / curvature** | Radius describes spherical bending in mm. Curvature is its reciprocal, in 1/mm. |
| **Following gap / thickness** | The distance from a surface to the next surface. |
| **Clear aperture / stop** | The clear aperture admits rays through a surface. The stop controls the ray bundle. |
| **Focal length / f-number** | Focal length describes lens power and image scale. F-number describes aperture; a smaller value generally admits a wider light bundle. |
| **Field / wavelength** | Field describes a viewing direction or image position. Wavelength describes the light color used for the calculation. |
| **Bokeh / flare** | Bokeh is the point-source blur pattern. Flare is light reaching the image through reflected paths. |
| **RMS spot / PSF / MTF** | RMS spot radius measures ray spread. PSF is the point-source intensity pattern. MTF measures retained contrast at a stated detail frequency. |
| **Goal / input / bound / constraint** | A goal is a desired result. An input is a setting the optimizer can change. Its bounds limit the range; constraints limit the design. |
| **Merit** | The optimizer's combined goal score. Lower is better. Compare it only with matching goals and conditions. |
| **Fast / Final** | Fast estimates the image while you edit. Final spends more time resolving details. |
| **Reflection path / reflection order** | A reflection path is one route by which light reflects inside the lens before reaching the sensor. Its order is the number of reflections. Flare images add up these paths. |
| **Jitter** | The search optimizer in the Optimize workspace. It tries many small changes and keeps the ones that measure better. |
| **Verified candidate** | A Jitter result that passed a second, finer measurement on the CPU. Only a verified candidate can be applied. |

## The window

The top bar has the File, Edit, Lens, Render, Analyze, Optimize, Window and Help menus, followed by the workspace tabs.

The lens strip below the top bar contains Undo, Redo, the document switcher, Find a lens, the lens summary, key metrics and command search. It also opens the Library, History, Export, Blender, Preferences and Help windows.

Each workspace contains areas. Use the first button in an area's header to choose its editor: Layout, Outliner, Table, Properties, Image, Analysis, Optimizer or Tolerance. These choices are grouped under Lens, Image, Measure and Improve. The ⋯ button at the right of the header opens area actions. Use it to split, join or maximise areas, or open an area in a separate window.

The status line shows GPU availability and calculation progress. It also has Stop and Activity. Activity opens the message log.

In a small workspace, **Properties** and **Outliner** can share one panel. Click the name at the top to switch between them. In a short or narrow Properties panel, choose the category from the dropdown beside the design name. Select an element to see its **Element** and **Surface** settings.

The global windows open from any workspace and keep the area layout in place. Each has one instance, remembers its position and closes with Escape. Use its pin button to keep it above the main window.

The Help window holds grouped topics, search, illustrations and this guide, with a Back button. Each topic has a summary and details, and most include steps. All Help content is available offline. Click an illustration to see it at full size.

Choose Help > Search help… to find a topic. Press F1 to open help for the control under the pointer or the focused control. Help > Getting started opens this guide.

See [designer workflows](responsive-designer.md) for placement, imports and engineering models, [interface design](interface-design.md) for the layout, and [the capability matrix](capabilities.md) for the limits of the calculations. [Workflows](roadmap-workflows.md) covers documents, precise paste, physical-model forms and productivity tools.

![Diagram showing workspaces sharing one lens design](images/help/workspace-map.png)

## Find help and diagnostics

| Entry | Use it for |
|---|---|
| Learn Lens Studio | Follow the short first-lens walkthrough. |
| Getting started | Read this guide in the Help window. |
| Search help… / F1 | Find a task, control, shortcut or optical concept, or paste an error or system message. |
| Messages and troubleshooting | Browse errors, warnings and progress messages by area, with meanings and next steps. |
| Solve a problem in the Help contents | Find message meanings, recovery steps and diagnostic guidance. |
| Keyboard shortcuts | See every command, layout editor and canvas shortcut. |
| What's new | Read the changes in this version. |
| Preferences > Diagnostics > Check installation | Check which engines are installed and available, and inspect diagnostics. |
| Preferences > Performance > Retry GPU on next launch | Clear a recorded CPU fallback and check the GPU again on the next launch. |
| Preferences > Diagnostics > Export diagnostics… | Save build details and logs for a problem report. |
| About Lens Studio | See the version and active engine. |

## Workspaces and layout editing

The six default workspaces arrange editors around different tasks. They all use the same design.

| Workspace | Default areas |
|---|---|
| Layout | Outliner, Layout above Image, and Properties. |
| Design | Outliner, Layout above Table, Image and Properties. |
| Look | Image in Chart and Bokeh modes side by side above Layout, with Properties on Render. |
| Analyze | Four Analysis areas showing Spot diagram, MTF, Distortion and Field curvature, plus Image and Properties on Analysis. |
| Optimize | Optimizer, Layout, Image, an Analysis area showing spots, and Properties on Optimize. |
| Tolerance | Tolerance, Layout, an Analysis area showing Tolerance yield, and Properties. |

Windows under 1500 px wide use fewer areas. Some areas hold Outliner and Properties as tabs. Very wide windows add areas. Switching workspaces keeps the document, selection and calculated results. Layouts are saved per user and restored at launch. Invalid or off-screen arrangements recover to usable positions.

To change an area's editor, use the first button in its header. Open ⋯ for Split side by side, Split stacked, Join with a neighbour, Swap with another area, Maximise, Open in window or Close area. Ctrl+Space maximises the area.

Drag the 2 px gap between areas to resize them. Double-click the gap to make the two areas equal. Ctrl+Z over a header or gap undoes layout changes. Elsewhere, it undoes design edits.

Window > Reset workspace restores the current workspace's factory arrangement. Window > Reset all workspaces restores all of them. Each workspace remembers its own layout.

Use + beside the workspace tabs to add a workspace. Double-click a tab to rename it, drag it to reorder, or right-click for Duplicate, Reset to default and Delete.

Use the top-bar menus and area headers for the main commands. Ctrl+K or Ctrl+Shift+P searches enabled commands. Tooltips show shortcuts.

Ctrl+1 to Ctrl+6 switch workspaces. Ctrl+Page Up and Ctrl+Page Down cycle through them. Ctrl+Shift+N opens a new document, Ctrl+Tab cycles documents, and Ctrl+W closes the active document. Closing the last document opens a new design from the startup file. With factory defaults, the workflow guide also opens.

Ctrl+. cancels calculations. F5 recalculates ray analysis. Shift+F5 updates every analysis in the workspace.

Preferences > Editing sets editor shortcuts and snapping. Preferences > Interface sets interface scale from 80 to 160%, high contrast, comfortable or compact density, and key hints. The Window menu also controls key hints.

The status line shows progress and GPU availability. Stop cancels active work. Activity opens the timestamped message log. Select **Copy log** to copy the messages. Repeated messages are counted together. Save, open and export failures stay visible in a dialog. Optimizer, Jitter and focus results appear as notifications so editing can continue.

The document switcher in the lens strip lists open documents. Find a lens searches the Library by name, focal length or f-number. Press Enter to open a result in a new document.

The lens summary shows focal length, f-number, focus distance, format and squeeze. Editing f-number resizes the explicit aperture stop. Without one, the control shows No stop. Editing focus distance changes subject distance and moves the sensor to refocus. Format offers sensor presets. Squeeze is read-only.

Spot center, Spot corner and Distortion are the default key metrics. Click a metric to open its analysis. Choose other metrics in Preferences > Key metrics. As the window narrows, key metrics are hidden from the right first, followed by Find a lens. Lenses remain available through the Library window.

## Select and edit the lens

![Layout workspace showing the lens layout, rendered image, Outliner and Properties](images/layout.png)

![Design workspace with precise prescription editing](images/design.png)

![Middle-drag orbits; Shift plus middle-drag pans; wheel zooms](images/help/navigation.png)

Use the middle mouse button to orbit the 3D view. Shift+middle-drag pans, and the wheel zooms around the pointer. F frames selected objects. Home frames the complete lens. Escape restores the camera to its position before the drag. Camera navigation leaves the optics unchanged.

Z lock restricts lens movement to the optical axis by default. Disable it for free movement. G starts a move, and X/Y/Z choose an explicit axis.

In **Layout**, choose **3D** and select a surface. Use the controls below the view to change the handles on the selected element or assembly.

- **Move** lets you drag the blue Z handle along the optical axis. Turn off **Z lock** for X and Y. Orbit slightly if an axis points straight at you.
- **Rotate** lets you drag a letter around the dial to rotate about that axis.
- **Scale** lets you drag the square outward to enlarge the element or inward to shrink it.
- **Hide** clears the handles for inspection. Keyboard shortcuts still work.

Release the mouse to apply one edit. Press **Escape** during the drag to cancel, or **Ctrl+Z** afterward to undo.

![Z lock constrains physical lens translation along the optical axis](images/help/z-movement.png)

Click a surface curve to select it. Shift-click extends a contiguous selection. Double-click selects a named group. Properties and the Table editor follow the selection.

The Outliner lists elements with their glass and thickness, their surfaces, groups, the stop and the sensor. Its header has a filter and a Surfaces toggle. Selecting an element selects both surfaces. Properties shows the Element or Surface tab for the corresponding selection.

Gold handles change axial position, clear radius with a vertical drag, and base curvature with the round handle. The blue sensor handle changes sensor position. Use numeric fields for exact values. Asphere coefficients are in the Table editor and Properties > Surface.

Moving surfaces keeps unselected surfaces and the sensor fixed by adjusting adjacent spacings. Moving the front surface also shifts the coordinate origin. Moving a group changes the base prescription and preserves saved zoom offsets.

In Layout, choose section YZ, section XZ or 3D at the left of the header. Open View for shading, glass opacity, standard views, Frame selected and Frame all. Shading choices are Solid, Fake glass, Solid + wire, and Wire. Tools shows the insert tools at the left edge of the canvas.

Use Insert to add a complete two-surface element, sphere, plane, asphere, cylinder or stop. Duplicate selection, Delete selection, Group selection and Ungroup selection act on the selection. The canvas context menu also offers Insert after selection, Reorder selection, Set aperture stop, Frame selected and Frame all. The Lens menu contains further lens commands.

To reorder surfaces, choose Reorder selection, move the pointer to an insertion marker and click. Escape cancels placement. Focus assemblies cannot be split by deleting or reordering only part of them.

After a structural edit, surviving focus and optimizer references follow the remaining surfaces. The status line reports removed constraints. Regrouping preserves matching zoom motion. Before merging groups with different motion profiles or ungrouping a moving group, explicitly align or clear their configuration offsets.

Duplicated surfaces receive no duplicate optimization constraints or solved focus motion. Inserting or duplicating surfaces extends the optical train and keeps the rear sensor gap. Dragging keeps the sensor fixed.

Selecting a field in an Analysis area, such as a spot diagram cell, draws seven rays for that field through the lens in Layout. For a rotationally symmetric lens, the rays use the current section. Selecting the axis field clears the rays.

In the 2D layout, the wheel zooms around the pointer and middle-drag pans. F or Frame all restores the view. Without a middle button, Alt+left drag pans the 2D layout and orbits the 3D view. Ctrl+arrow keys pan. Left and Right arrows step the selection through the surfaces. Shift extends it.

Structural edits keep the current zoom. The view reframes only when new geometry would be off screen.

While dragging, the preview shows a temporary draft and Properties follows the change. Full sampling resumes on release. Each completed drag creates one Undo step. Escape, a right click or losing focus cancels the gesture and restores the original geometry and selection. Releasing past a constraint keeps the last valid position and reports the limit in the status line. Draft images cannot be exported.

## Numeric fields

![Type exact values or drag number fields with Shift precision](images/help/precision.png)

Numbers are right aligned, with units in labels or headers. Fields show a compact value. Focus or hover over a field to see its full stored value; hovering also shows a tooltip.

Drag horizontally across a field to change its value. The pointer stays hidden and fixed in place, so the drag can continue past screen edges. Shift uses one tenth of the step. Ctrl uses ten times the step. Every drag lands on the step grid. Escape restores the original value, and each completed drag creates one Undo step. Distance and radius use steps that grow with the value.

When selected elements have different values, the field shows Mixed. For example, the two surfaces of an element may have different clear diameters. Typing sets the same value for all selected elements. Dragging changes each value by the same amount.

You can type a comma or point as the decimal separator, scientific notation, or units such as `12.5mm` or `1 in`. Fields also accept expressions such as `=25.4*2`, arithmetic such as `2*25.4` without a leading `=`, and relative changes such as `+=0.5`.

Table editors also accept scientific notation and offer lists of valid choices, such as materials.

An invalid entry stays in the field with an outline and an explanation. A tooltip below the field shows the allowed range. The value is applied only when valid. Escape restores the previous value. Each completed entry creates its own Undo step. If a field has a default value, right-click it and choose Reset to restore that value.

The mouse wheel changes a field or list only after you click into it. Scrolling an area therefore leaves other values unchanged. Valid pending text is applied before Save, Undo, Export or any other command runs.

Display exposure (EV) changes the displayed image and PNG output. Linear EXR exports keep raw values. Consecutive exposure changes merge into one Undo step.

## Focusing chart

Choose the built-in Focus chart in Properties > Render > Subject. The supplied 3072 × 1728 target is bundled with the application.

Fit focus chart sizes the chart to the current lens and subject distance, with a margin. Chart scale changes its physical size. That size stays fixed when optics or distance change and is saved in the project. Older projects use a 1200 mm chart width unless you explicitly fit it.

Preview pixels follow the sensor aspect ratio. The chart keeps its proportions. The preview shows the lens's aberrations, vignetting and focus, so the chart can appear blurred.

## Design and compare

Choose **File > New from example…** and pick a study. The Double Gauss study is one starting point. The cross-section, prescription spreadsheet and lens tools all edit the same document. Source details record where each template came from. Validate a study before using it in production.

Set subject distance in Properties > Lens > Format and focus. Use Focus on subject to focus by moving the sensor. Focus offset and sensor gap are in the same section. For focusing with a fixed sensor, open focus groups in Properties > Lens > Zoom and mechanisms.

Changing the f-number resizes the explicit aperture stop. Other clear apertures stay as they are; when a glass surface is the stop, its clear aperture changes. The reported f-number is paraxial; another surface may still clip rays. Scalar pupil metrics require coaxial surfaces and support rigid lateral translations. A tilted or relatively decentered system shows Unavailable, with an explanation in the tooltip; use field-dependent analysis for that system. Direct edits change the design values. Focal-length and squeeze targets require optimization.

Use the material, wavelength/field, configuration and optimization forms to enter engineering values. The surface table accepts sphere, plane, asphere, cylinder and stop.

Surfaces are numbered from 1 throughout the interface, including the Outliner, Properties and optimizer variables. The optimizer uses 0 for the sensor gap. Asphere coefficient variables are named by their power, A4 to A26. Project files identify surfaces independently of their numbers, so inserting or reordering them keeps constraints attached. Bounds must contain the starting value.

Linked settings editors open at the top of the matching Properties tab. Apply commits valid edits, and Cancel leaves the design unchanged. Validation errors stay visible in the editor. If the design changes while an editor is open, Apply is disabled. Choose Reopen to edit the current design. Surface identities keep the selection attached through insertion, reorder and undo. Selecting Sensor opens lens controls and disables surface construction.

Properties > Lens contains Format and focus, Aperture, Zoom and mechanisms, Relationships and Design details. Edit design family, patent, source, designer and notes in place.

Properties > Element contains position, thickness, glass, clear diameter, front and back radius and conic, and whole-element decenter. Properties > Surface contains type, position, radius, following gap, clear radius, medium, conic, coating, pose and asphere coefficients. Properties > Physics summarises physical models and links to Physical models.

Creating a design clears its save path, so Save asks for a new destination. New and Open each start a separate undo history. Before replacing or closing a design with unsaved changes, choose Save, Discard or Cancel. A failed save keeps the design marked as unsaved. Save includes pending prescription cells, design details and numeric entries, including those in separate area windows. If you switch documents while a save-dependent command is waiting, the save finishes and the command asks you to repeat it for the intended document.

Ctrl+Z undoes an edit. Ctrl+Y or Ctrl+Shift+Z redoes it. Use Edit to save or restore named snapshots. Autosave runs every 20 seconds. After an interrupted session, startup offers recovery. Saving, discarding or returning to saved content removes obsolete recovery files and cancels their pending writes. Discarding recovered work also removes the original autosave; Decide later keeps it available.

History > Compare designs compares layouts, spots and image previews at matching subject distance, zoom, fields and wavelengths. Spot analyses use a common scale so their sizes can be compared. Solvers leave the design in place during a search and return a candidate to accept or discard.

## Startup defaults

Set up the active design, render settings and workspace, then choose File > Defaults > Save startup file. Lens Studio saves a portable template containing the active project, scene assets, workspace layouts, active workspace and 3D view. Future launches, New design and new documents load a clean copy with no save path or undo history.

Load startup file replaces the active design with the saved template. Restore factory startup removes the saved override and loads factory defaults immediately. Later launches and new designs also use those defaults. Other open documents, library entries and interface preferences are preserved. Unsaved edits receive the usual Save, Discard or Cancel prompt.

The template leaves out analysis results, rendered images, job queues and recovery history. Saving replaces the previous template only after the new file is complete. If a startup file is damaged, Lens Studio reports the problem and opens factory defaults. Save a new startup file or restore the factory startup to clear the override.

## Local least squares

Open **Optimize > Optimizer** and select **Local least squares**. Choose **Add all radii** for a starting set of independent curved surfaces, or choose a parameter such as **Sensor gap** and click **Add variable**. The new bounds extend 10% either side of each nonzero radius. Existing rows keep their bounds. Check the **Current** column before editing the limits. **Scale** is the typical size of a solver step for that variable.

The default goals are focal length, squeeze, RMS spot radius and transmission. **Edit goals and weights** opens the merit function. When a custom merit function is present, edit the focal target there. The separate focal target applies only to the default goals.

**Evaluations** limits the search, including the measurements used to estimate derivatives. **Starts** shares that budget across several starting designs. The first starts from your design. Later starts use **Seed** to pick values within the bounds. A very small budget may run out before every start can take a step.

Click **Run**. The **Search** plot shows the lowest cost so far. Lower is better. For sampled goals the optimizer rechecks the starting design and any improved candidate on the CPU at a finer pupil grid, up to grid 513. These checks are separate from the search budget. A search improvement that disappears at the finer grid leaves the starting design in place.

Review **Goals** for the measured values and tolerances and **Changes** for each parameter. **Run details** shows the sampling grids, rejected evaluations and stopping reason. Meeting every tolerance and reducing the total cost are separate outcomes. **Compare candidate** opens the two designs together. **Accept candidate** applies the result in one undoable edit. If you change the design or settings, run again before accepting.

## Jitter and focusing sections

![Jitter workflow from goals through independent verification](images/help/jitter-workflow.png)

Jitter search is the optimizer that tries many small changes to the lens and keeps the ones that measure better. Open it with **Optimize > Jitter search**, or choose the **Jitter search** tab in the Optimizer editor of the Optimize workspace. **Local least squares** is the other tab. Properties > Optimize links to the Optimizer, merit function, bounds, relationships, constraints and tolerance definitions. [Jitter optimization](jitter-optimizer.md) describes every control.

A new design already has three goals and allows every radius and spacing to change within the search range. For a first run:

1. Set **Run budget** to **Quick**. Quick allows 64 evaluations or 15 seconds, Balanced 256 or 60 seconds, and Deep 2,048 or 600 seconds. The run stops at whichever limit it reaches first. The final check is part of the budget.
2. In **Goals**, choose a goal such as **Sharper corners** and click **Add goal**. Set its target, tolerance and weight. **Conditions…** limits the selected goal to some fields, wavelengths or distances and holds its metric settings.
3. In **Allowed changes**, check the inputs and their bounds. Select surfaces in Layout and click **Add selected surfaces** to add their radius and following gap. **Search range** sets the default bounds: 10% for radii and glass thickness, and 15% for air gaps. **Apply to radii and spacings** resets those bounds.
4. Click **Start new run**. **Pause run** finishes the current batch and saves a checkpoint. **Resume run** continues it with its original settings and remaining budget.
5. Read the heading in **Run results**. After **Finished · improvement verified**, click **Compare candidate**, then **Apply verified candidate**. Applying creates one Undo step.

The artist goals are Sharper center, Sharper corners, Sharper overall, More contrast, Less distortion, Less color fringing, Flatter focus, Keep focal length, Keep squeeze, Rounder bokeh, Weaker flare, Brighter corners, Shorter lens and Smaller diameter. Each one adds its engineering goal. **Other goals** keeps every goal type available.

![Every selected condition is measured](images/help/jitter-conditions.png)

The **Conditions** tab sets the combinations Jitter measures. Enter fields and light directions as X, Y pairs separated by semicolons, for example `0, 0; 5, 0`. Enter other conditions as comma-separated lists. Field angles use degrees, wavelengths use micrometres and distances use millimetres or infinity. Light directions are slopes. Keep both field axes for asymmetric lenses. The **Constraints** tab sets design limits and sampling.

Fixed sensor position is the default focus policy. Sensor compensation and fitting defined focus groups are explicit choices. Structural changes are off by default. Cemented assemblies stay together.

![Fresh CPU verification is required before Apply](images/help/jitter-validation.png)

**Apply verified candidate** becomes available only after fresh, independent CPU measurements and convergence checks, and only while the design, goals, inputs and bounds match the run. Run results also shows the largest change and how many inputs ended at a bound, so you can see whether the search range limited the result. **Use as new start** opens any candidate in a new document for a fresh run. **Saved runs…** lists earlier runs to resume or start from. A fixed seed sets the random proposals, but timing can still change the result. F1 opens the active tab's illustrated topic.

Jitter's optional pretrained guidance is experimental, and no lens family is approved for it in this release. The search always measures proposals and uses conventional exploration and local learning from those measurements.

### Focusing sections

**Lens > Edit focus groups…** defines up to five sections, each with first and last surface numbers (starting at 1) and bounds on axial travel. Suggested sections keep glass elements and cemented assemblies whole. Select near and far distances and a sample count.

The solver keeps the sensor fixed. Where zoom motion exists, it refines zoom and focus samples together. Accepted offsets interpolate in inverse distance and zoom. Review residual spots and distortion after a run. A completed solve can still leave targets unmet.

## Rendering and flare

Built-in focus charts, depth arrangements and point lights use lens refraction and aperture clipping. In **Properties > Render**, choose a subject and adjust the lighting.

Use Fit focus chart or Import subject, then adjust the chart scale or the imported subject's placement, scale and rotation. Changes apply at once. Flare quality is in Properties > Flare.

Imported static glTF/GLB scenes support base-color textures, diffuse materials and shadows. Unsupported PBR, transparent and animated materials are not reproduced. OptiX handles scene intersections. Color response is illustrative and uncalibrated.

Open Properties > Render directly, choose Render settings in the Image header, or click the output and preview size summary below the image. Choose a resolution preset or enter width or height in pixels. The other dimension follows the physical sensor aspect ratio. Preview scale changes live preview resolution independently of exports.

Factory settings use a 1,280-pixel longest side and 50% preview scale. A 36 × 24 mm sensor produces 1,280 × 853 output pixels and a 640 × 427 preview.

Each built-in scene produces one complete image. Fast is the default while editing. Switch to Final for a closer calculation. Imported subjects require Final. Larger images take longer.

![Examples of Fast and Final image quality and flare rendering](images/help/preview-modes.png)

The Image header has **Chart**, **Depth**, **Lights**, **Flare** and **Bokeh** mode buttons, with **Fast** or **Final** quality. Chart, Depth, Lights and Flare are views of the same rendered image. Mode and quality can be changed independently.

During a drag, a draft can appear while the controls move. Release the pointer to calculate the selected quality. If the status says **accuracy unresolved**, try Final and review the status again.

The header also contains Restart image, Export image, Render settings and Compare. To compare images:

1. Open Compare and choose Hold current image or Optimizer candidate. Optimizer candidate is available after the Optimizer offers a candidate.
2. Choose Wipe and drag the dividing line between the source and live images, or choose Side by side to see them next to each other.
3. Choose Stop comparing to return to the live image.

While Final calculates, the progress strip below the header offers **Stop**. This keeps the last displayed image. **Restart image** begins again.

Display contains desqueeze, denoise and firefly cleanup. Below the image are Fit, 1:1, display exposure, Auto, a pixel readout and the output and preview sizes. Auto sets display exposure from the image. Sampling limits stay visible. Check convergence independently when using Fast results.

![A complete order-2 reflection path follows two reflected interfaces](images/help/flare-paths.png)

Choose Flare in Image and open Properties > Flare. Angle X and Angle Y set the direction of a distant light source in degrees. Dragging the light direction dial in the image corner changes the same angles. The Source image cross marks where refracted light lands.

In **Calculation**, choose **Stop** to cancel the flare or **Recalculate** to trace the enabled paths again. **Restart image** also retries the current flare selection.

Select a reflection path in the list to inspect its centroid and bounds. Show controls visibility. Solo calculates a path on its own. Outline all shows path outlines.

Set the maximum reflection order to 2, 4, 6 or 8 and set an explicit path budget. If too many paths are enabled, an error reports the problem. Spatial sampling changes quality while keeping complete reflection paths. Light transport retains refraction, dispersion, Fresnel weights and enabled coatings, absorption and clipping.

Imported subjects follow undo, redo and snapshot restoration. A replacement scene is applied only after loading succeeds.

If rendering is unavailable, read the reason below the image. Check **Preferences > Performance** for device details and **Preferences > Diagnostics** for installation checks. You can still edit the design and run CPU optical analyses.

Export image captures the active project and completes a Final render at output resolution. You can start it before a preview finishes. Editing or switching documents leaves the captured export unchanged. Cancel calculations stops the export and preserves any existing destination file.

Export > Image > Save preview image… saves the current completed preview at its actual pixel size. It stays disabled until an image for the current design and rendering generation is available. PNG uses display exposure. EXR and NumPy keep linear values. Optional desqueeze changes export width and is recorded in image metadata. Diffraction PSF/MTF is a separate analysis.

![Display adjustments are separate from raw sensor exports](images/help/linear-exports.png)

Display exposure, anamorphic desqueeze and optional cleanup affect image inspection. Raw linear sensor data stays intact. Desqueezed export is an explicit option and is off by default. Denoise and firefly cleanup are optional display filters. Cleanup can remove real highlights that sampling has yet to resolve, so increase sampling when assessing those features.

## Engineering analysis

Each Analysis area shows one analysis. Choose it from the type menu in the header. Charts label axes, units and wavelength series. Pupil details identify the field and analysis conditions.

The header contains fields, wavelengths, distance, Update, Automatic and Export. Use area actions to place analyses beside Layout or open them in a window.

| Type group | Analyses |
|---|---|
| Image quality | Spot diagram, Polychromatic spots, MTF, PSF, Encircled energy, Wavefront, Ray fan, Through focus, Wave optics at one field |
| Field | Distortion, Field curvature, Lateral color, Relative illumination, Transmission |
| System | System data, Pupil map, Ray numbers, Manufacturing checks, Radiometry |
| Tolerance | Tolerance yield, Tolerance sensitivity |

Spot, distortion, field curvature, lateral color, transmission, pupil map and ray numbers update after every design change. MTF, PSF and other slower analyses keep their previous results, marked Stale.

Update recalculates the analysis. Automatic recalculates after each change and is off by default. Preferences > Analysis sets the default for new areas. Header badges show Updating, Stale or Failed. Areas of the same type share one calculation. Clicking a field in one analysis selects it in the others.

F5 recalculates ray analysis. Shift+F5 updates every analysis in the workspace. Analyze menu commands show their report in an open Analysis area of the matching type, or in a report window if no matching area is open.

Properties > Analysis contains fields, wavelengths, conditions and sampling. Its Wave optics at one field section provides field, wavelength, pupil grid, image and Calculate.

Update stale results before exporting current numerical data. Export in the Analysis header saves the numbers shown as JSON, together with their design revision. Sampling and convergence warnings stay visible alongside raw values. Full report exports retain their numerical samples. Export > Reports provides configuration reports and sampled PSF/MTF tables.

![Analyze workspace showing Analysis areas and their conditions in Properties](images/analyze.png)

![Results belong to captured conditions and become stale after optical edits](images/help/analysis-results.png)

![Illustrative focus cone and displaced sensor plane](images/help/focus-planes.png)

Choose Bokeh in Image to see bokeh across the frame. Update bokeh recalculates it. Focal surface opens the focal-surface controls.

Bokeh shows point-source irradiance through the current lens, stop, sensor and wavelengths. Moving the physical sensor or scene changes defocus. Panning the displayed image leaves defocus unchanged.

Best focus varies across both field axes. Minimum-circle and RMS criteria can give different focus planes. Best-focus curvature, distortion and coma describe different effects.

![Bokeh scene navigation moves the camera or grid; image inspection only moves the view](images/help/scene-navigation.png)

![Illustrative pupil, PSF and MTF concepts](images/help/wave-optics.png)

Ray diagnostics show spots, distortion, throughput, field curvature, chromatic shifts, paraxial pupils and accepted/clipped pupil samples. Ray analysis, solver spot objectives and reports use the selected finite subject distance. EFL remains an infinity-conjugate quantity. In Python scripts, `analyze(project, distance=np.inf)` requests an infinity analysis. The displayed analysis identifies its object conjugate. Throughput is a ray fraction.

Wave optics uses the selected finite or infinity conjugate, optical paths and direct scalar Huygens integration. Increase pupil and image sampling and compare the displayed two-grid result. Phase-step, image-window and sampling warnings identify unresolved numerical limits. Folded or singular pupil mappings are rejected. Export sampled PSF/MTF arrays as CSV through Export > Reports.

The Tolerance editor in the Tolerance workspace contains definitions, variables, trials and Run. Results also appear in Analysis areas set to Tolerance yield or Tolerance sensitivity.

## Files and reports

Use Export > Design to export a design, a ZMX configuration bundle or a portable project. Save .lens for the full native prescription. Save portable .lenspack to include external scene and model assets, including snapshot dependencies.

Before conversion, a report lists unsupported features and information that would be lost. ZMX configuration export produces separate prescriptions, a configuration table and a material catalog. Keep AGF identity sidecars with their catalogs.

Finite-conjugate ZMX exports use Object Height fields to preserve the physical source coordinates. Finite ZMX Angle fields use an entrance-pupil reference; convert them to Object Height in the source application before import. Infinite-conjugate Angle fields remain supported.

Lens Sim supports a defined subset of the physical model. Reducing dispersion requires explicit acceptance and an approximation report. Unsupported stop locations cause conversion errors. Planar surfaces export as planes even if the table retains a previous curved radius. Lens Sim cannot represent reflectance curves, so they block export and bridge publication. Remove them explicitly if that loss is acceptable.

STEP exports named lens solids in an assembly at the selected configuration. Inspect the accompanying sampled tolerance file. DXF, SVG, CSV and PDF export sections, dimensions and prescriptions. The report-set action covers all configuration/focus combinations. Native optical surfaces define the design. CAD exports approximate those surfaces.

Library (Ctrl+L) contains Projects, Lens presets, Shapes and Glass, with import, location, Open and Insert into design controls. Glass contains the catalog and comparison. Preferences > Library sets the library location.

Linked table settings open inline in the matching Properties tab. These include glass catalog editing, zoom configurations, focus groups, mechanisms, barrel, physical models, surface reflectance, merit function and tolerances.

History contains Runs for reproducible analysis, Pinned for the dashboard, Sweeps, Compare designs and Storage. Export (Ctrl+E) contains Design, Image, Queue and Reports. Queue holds render and export jobs. Image contains image export, saving and Desqueeze saved images. Ctrl+, opens Preferences. F1 opens Help.

## Blender

![Rendered viewport pauses automatic previews and changing viewport resumes them](images/help/blender-pause.png)

1. Install lens_studio_bridge.zip from the Lens Studio folder in Blender 4.5 or later. Use Edit > Preferences > Get Extensions > Install from Disk, or drag the file into Blender. It is a Blender extension.
2. Enable Lens Sim 4 and create a camera with its normal workflow.
3. Open the Blender global window in Lens Studio. It shows connection status, the port and session token, Show and Copy controls, and setup steps.
4. In Blender, open **Camera Data > Lens Studio**, select the receiving camera and enter the session port/token. Connect.

The status shows published and applied revisions and reports disconnects.

Updates use an authenticated local loopback connection. Rapid edits are grouped before sending. A separate network thread polls for updates, and Blender's main thread applies them. Reconnecting receives the latest compatible design.

Before applying a design, the bridge duplicates camera data and shader text and checks the required Lens Sim capabilities. Failed conversion preserves the last compatible prescription. The installed Lens Sim source stays untouched. Production-scene recovery and versions beyond the tested stock Blender 5.2 beta/Lens Sim 4 still need validation.

## Further reading

- [Jitter optimization](jitter-optimizer.md): every Jitter control, saved runs and how the search works.
- [Messages and troubleshooting](message-reference.md): what common messages mean.
- [Capabilities and limits](capabilities.md): what each calculation does and does not model.
- [What's new](whats-new.md): changes in each release.
- [Performance and ML results](performance14-results.md), [model provenance](jitter-model-provenance.md) and [reference-library training](reference-training.md): measured release results and the status of pretrained guidance.

## Where things moved in 0.15

If you used Lens Studio 0.14, this table shows where its controls are now.

| 0.14 location | 0.15 location |
|---|---|
| Overview workspace | Layout workspace |
| Render workspace | Look workspace |
| Inspector Surface/System/Scene/Analysis tabs | Properties > Surface/Lens/Render/Analysis |
| Lens browser dock | Outliner editor |
| Surface prescription dock | Table editor |
| Ray analysis, Field and pupil diagnostics, Wave optics docks | Analysis editor types |
| Bokeh and focal surface dock | Image editor in Bokeh mode |
| Flare panel beside the image | Properties > Flare |
| Render settings dialog | Properties > Render |
| Readability dialog | Preferences > Interface |
| Editor shortcuts dialog | Preferences > Editing |
| Glass catalog window | Library > Glass |
| Pinned dashboard, analysis runs, sweeps, storage windows | History window |
| Render and export queue | Export > Queue |
| Connect Blender dialog | Blender window |
| Activity log dock | Activity window |
| View > Panels | Area header editor menu and Window menu |
| Design, Construct and Tolerance menus | Lens and Optimize menus |
| Reference quality | Final |
| Optimize window | Optimizer editor in the Optimize workspace |
| Tolerance workbench window | Tolerance editor in the Tolerance workspace |
| Table settings dialogs | Inline editors in Properties |
