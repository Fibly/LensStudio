# Jitter optimization

Jitter search is the Lens Studio optimizer that tries many small changes to a lens and keeps the ones that measure better. You choose what to improve (goals), what it may change (allowed changes) and the conditions to test. Jitter measures each proposal with the optical solver. Before you can apply a result, it checks the result again on the CPU at finer sampling.

Jitter works on a copy of the document. Editing the lens while a run is in progress never applies an old result by accident.

## Open Jitter

Use one of these:

- Choose **Optimize > Jitter search**.
- In the **Optimize** workspace, open the **Optimizer** editor and choose the **Jitter search** tab. **Local least squares** is the other tab.
- In any area, choose **Optimizer** with the first button in the area header, then **Jitter search**.

Press **F1** or click **Help** for the topic of the active tab.

## Your first run

A new design already has three goals (spot size, coma and distortion) and allows every radius and spacing to change within the search range. You can run these defaults to see how Jitter works.

1. Open the **Double Gauss study** with **File > New from example…**.
2. Open **Jitter search**. Set **Run budget** to **Quick**.
3. Open the **Goals** tab. To add a goal, choose one in the list, for example **Sharper corners**, and click **Add goal**.
4. Open **Allowed changes**. Check that the table lists the radii and spacings you want Jitter to change. To add surfaces, select them in Layout and click **Add selected surfaces**.
5. Click **Start new run**. Jitter opens **Run results** and shows progress.
6. When the heading shows **Finished · improvement verified**, click **Compare candidate** to see the result beside your design.
7. Click **Apply verified candidate** to change your document. To go back, use **Undo** (**Ctrl+Z**). The whole change is one Undo step.

If the heading shows a different result, read the message under it. **Explain message** opens help for that message.

## Run settings

These controls are at the top and apply to the next run. In a narrow or short editor, **Run settings…** shows the time limit, evaluation count, seed and preset controls. The **Inputs**, **Limits** and **Results** tabs are the compact names for **Allowed changes**, **Constraints** and **Run results**.

| Control | What it does |
|---|---|
| **Run budget** | Chooses a preset budget. **Quick** allows 64 evaluations or 15 s, **Balanced** 256 or 60 s, and **Deep** 2,048 or 600 s. The run stops at whichever limit it reaches first. **Custom** shows that you changed the evaluations or time limit yourself. |
| **Evaluations** | The largest number of measured designs in the run. Choosing a preset fills this in. |
| **Time limit** | The longest run time in seconds. Choosing a preset fills this in. |
| **Seed** | Starts the random proposals at a fixed point (42 by default). Timing can still change the result, so two runs with the same seed can differ. |
| **Save preset…** / **Load preset…** | Save all Jitter settings to a JSON file, or load them from one. |
| **Save to document** | Stores the settings in the design, so they come back when you open it. This is one Undo step. |

The final CPU check is part of the budget. Jitter reserves time and evaluations for it.

## Run controls

| Control | What it does |
|---|---|
| Heading and message | Show the state of the run and what to do next. |
| **Explain message** | Opens Help for the current message. |
| Progress bar | Shows evaluations done out of the budget. |
| **Start new run** | Starts from the current document with the settings shown and a fresh budget. Earlier runs stay in **Saved runs…**. |
| **Pause run** | Finishes the current calculation batch and saves a checkpoint. The button reads **Pausing…** until that batch is done. |
| **Resume run** | Continues the paused run with its original settings and remaining budget. Changes you made to the settings while paused are not used. |
| **Saved runs…** | Opens earlier checkpoints and results. See [Saved runs](#saved-runs). |
| **Help** | Opens the topic for the active tab. |

**Start new run**, **Resume run** and **Saved runs…** are unavailable while a run is in progress.

### What the heading means

| Heading | Meaning and next step |
|---|---|
| **Ready to start** | Set goals and allowed changes, then click **Start new run**. |
| **Ready for a new run** | A candidate was opened as a new starting design. Choose a budget, then click **Start new run**. |
| **Running** / **Resuming run** | The search is in progress. **Pause run** saves a checkpoint. |
| **Run paused** | A checkpoint is saved. **Resume run** continues it. |
| **Finished · improvement verified** | A better design passed the CPU check. Compare it, then **Apply verified candidate**. |
| **Finished · no verified improvement** | No better design passed the CPU check. Your starting design is kept. Try other goals, inputs or a larger budget. |
| **Validation incomplete** | The best design has not passed the CPU check, so Apply is unavailable. The message gives the reason. |
| **No feasible candidate** | No design met the conditions and constraints. Review the rejected measurements in **Run results**, adjust the setup and start a new run. |
| **Run failed** | The run stopped with an error. If a checkpoint exists, **Resume run** is available. Your document is unchanged. |
| **Could not start run** | The setup has a problem. Correct it and click **Start new run**. |
| **Design changed since this run** | You edited the lens after the run. Run again before applying. |
| **Candidate applied** | The result is now your design. **Undo** restores the previous design. |

## Goals

A goal is a measured result you want, such as a smaller spot or less distortion.

- **Goal list and Add goal**: The artist goals come first: Sharper center, Sharper corners, Sharper overall, More contrast, Less distortion, Less color fringing, Flatter focus, Keep focal length, Keep squeeze, Rounder bokeh, Weaker flare, Brighter corners, Shorter lens and Smaller diameter. Each one adds the matching engineering goal. Every goal type is also listed under **Other goals**.
- **Remove selected**: Removes the selected goals.
- **Conditions…**: Limits the selected goal to some fields, wavelengths, distances, zoom positions or light directions, and holds its metric settings. Leave a box empty to use every condition from the **Conditions** tab.

The goals table has these columns:

| Column | Meaning |
|---|---|
| **Metric** | What is measured. |
| **Target / range** | The value to reach. For **Within range**, enter the limits. |
| **Relation** | **Equal to**, **At least**, **At most** or **Within range**. |
| **Tolerance** | How much error counts as one unit, in the metric's units. A smaller tolerance makes the goal stricter. |
| **Weight** | How much the goal counts. A weight of 0 turns it off. |
| **Reduction** | **Mean** averages all selected conditions. **Worst** uses the largest error. |
| **Units** | The units of the target and tolerance. |

Merit is the combined score: each error is divided by its tolerance, squared, multiplied by its weight and added up. Lower is better. Compare merit only between runs with the same goals and conditions.

## Allowed changes

Allowed changes are the inputs Jitter may vary, each with a lower and upper bound.

| Control | What it does |
|---|---|
| Input list and **Add input** | Adds the chosen input. Inputs that cannot vary on their own are grayed out. Their tooltip gives the reason. |
| **Add selected surfaces** | Adds the radius and following gap of the surfaces selected in Layout. |
| **Remove selected** | Removes the selected rows. |
| **Refresh list** | Reloads the input list from the current design. It keeps your rows and bounds. |
| **Search range ±** | How far radii, glass thickness and air gaps may move from their current values. The defaults are 10%, 10% and 15%. New inputs use these ranges. |
| **Apply to radii and spacings** | Resets the bounds of every radius and spacing row to the search range around the current design. |
| **Focus policy** | **Fixed sensor position** (default) keeps the sensor where it is. **Permit sensor compensation** lets you add sensor inputs. **Fit selected focus groups across conditions** fits the focus groups you tick under **Defined focus groups** at each distance and zoom. |
| **Allow structural changes for this run** | Off by default. When on, you can permit inserting, removing or reordering elements, changing surface types, and set limits on element and asphere counts. Tick items under **Protect from structural changes** to keep them as they are. |

Available inputs include radius or curvature, thickness and gaps, apertures, conics, asphere coefficients, cylinder angles, surface and assembly poses, sensor position, catalog glass, index and dispersion adjustments, coating layers, barrel sections, and independent zoom, focus and mechanism inputs. Coating inputs only affect the result when their physical model is enabled.

Bounds must be real numbers, and the lower bound must be smaller than the upper bound. Glass inputs use a list of catalog names instead of bounds. Radius and curvature describe the same shape, so only one of them can vary for a surface. Cemented and rigid assemblies always move together.

**Permit sensor compensation** allows the sensor inputs you add to vary. It does not refocus each proposal automatically. With structural changes on, **Configure inserted and converted surface inputs…** sets the bounds used for new elements and for shape inputs that become available after a surface-type change. A surface that other settings depend on cannot be removed.

A wider range lets Jitter reach other designs, but it needs more evaluations to search well. After a run, **Run results** shows the largest change and how many inputs ended at a bound. If many ended at a bound, widen **Search range** and run again.

## Conditions

Jitter measures every combination of these values:

| Field | Format |
|---|---|
| **Fields X, Y (°)** | X, Y pairs in degrees, separated by semicolons, for example `0, 0; 5, 0`. |
| **Wavelengths (µm)** | Values separated by commas. |
| **Subject distances (mm)** | Values separated by commas, or `infinity`. |
| **Zoom positions** | Values from 0 to 1. |
| **Light directions X, Y (slope)** | X, Y pairs, used by flare goals. |
| **Mechanism controls** | `name: value, value; name: value`, with values from 0 to 1. |

Keep both field axes for rotated, decentered or anamorphic lenses. These conditions do not change the document's scene or exposure. A blocked field or a failed ray aim counts as a failed measurement.

## Constraints

| Control | What it does |
|---|---|
| **Check geometry and manufacturing limits** | Rejects designs that break the limits below. On by default. |
| Limits | **Minimum geometric pupil throughput**, **Minimum glass edge thickness**, **Minimum air clearance**, **Maximum surface slope** and **Maximum asphere departure**. If the starting design is steeper than the slope limit, the limit is raised to match it and a note explains the change. |
| **Search pupil grid** | Ray sampling used while searching (11 by default). |
| **Validation pupil grid** | Ray sampling for the CPU check (31 by default). Some goals raise both grids to their minimum. |
| **Use the built-in guidance model where it is qualified** | Lets the bundled model rank proposals for lenses it was trained on. On by default. No bundled lens family is currently approved, so it usually skips. |
| **Allow the experimental guidance model** | Off by default. |
| **Learn from measurements during the run** | Fits local models to the measurements so far to suggest better proposals. On by default. |
| **Reuse measurements from earlier compatible runs** | Starts the local models from earlier measurements of the same unchanged setup. On by default. Turn it off for a clean comparison. |

Models only rank proposals. Every accepted result is measured, and Apply always needs the CPU check.

## Run results

| Control | What it does |
|---|---|
| Candidate list | The best candidate first, then any Pareto alternatives (designs that trade one goal against another). Alternatives marked **comparison only** have not passed the CPU check. |
| **Apply verified candidate** | Replaces your design with the verified best candidate in one Undo step. Available only for a verified result while the design, goals, inputs and bounds match the run. |
| **Compare candidate** | Compares the selected candidate with your design. The candidate is then also available in the Image header under **Compare > Optimizer candidate**. |
| **Use as new start** | Opens the selected candidate, verified or not, in a new unsaved document with these settings. Choose a budget and click **Start new run** to measure it again. Your original document and its Undo history stay as they were. |
| **Export results…** | Saves the measured results as JSON. |

The tabs below hold the details:

- **Search history** shows periodic updates during a run. When it finishes, the table lists every evaluation with its merit, best merit so far, method and time.
- **Measured objectives** opens after a successful CPU check. Compare the **Start** and **Result** columns for each goal at the same sampling density. **Error / tolerance** is the absolute error divided by the goal tolerance. A value of 1 or less meets that tolerance. Comparison-only alternatives omit the starting value because their sampling can differ.
- **Validation and provenance**: the largest change and inputs at a bound, the CPU check result and the full record.

Search merit uses the search sampling. A low search merit does not guarantee a low verified merit. The CPU check measures the candidate and your starting design again at two finer pupil grids. If the two grids disagree, Jitter refines the grid automatically, up to 129, within the same budget. If it still cannot confirm the result, Run results names the metric and the measured and allowed change.

## Saved runs

Jitter saves two kinds of file in `%LOCALAPPDATA%\LensStudio`:

- A **checkpoint** (in `jitter-checkpoints`) records a run so it can continue later: the request, measurements, random state and remaining budget. Pausing saves one.
- A **result** (in `jitter-results`) records the finished report and its candidates.

Click **Saved runs…** to open the **Saved Jitter runs** window. It lists the latest save for each run with **Design**, **Saved**, **Candidate** (Verified or Unverified), **Evaluations** and **Time left**.

1. Select a run in the table.
2. To continue it, click **Resume run**. If the original design is not the active document, it opens in a new document first.
3. To start fresh from one of its designs, choose it in the candidate list and click **Use candidate as new start**.
4. To open a file from elsewhere, click **Browse…** and choose a checkpoint or exported result.

Resume is unavailable when the run finished with a verified result, the budget is used up, or the calculation engine has changed since the run. In those cases, use the candidate as a new start. The window explains which case applies.

A preset stores settings only. A checkpoint stores a partly finished run. **Save to document** stores settings inside the design.

## Apply and Undo

**Apply verified candidate** replaces the design in one step. Use **Undo** (**Ctrl+Z**) to restore the previous design. Apply stays unavailable when:

- the result has not passed the CPU check,
- you selected a Pareto alternative,
- you edited the design, goals, inputs or bounds after the run.

For an unverified or alternative design, use **Use as new start** and run again.

## Metric reference

Targets, minimums, maximums and ranges use the units shown in the goals table.

Available metric families include spot RMS and smallest enclosing circle radius, polychromatic RMS, a geometric coma proxy, focal length X/Y, squeeze, distortion, chromatic displacement, field curvature, directional X/Y focus, transmission, illumination, clipping, wavefront RMS, fitted wavefront coma, MTF, bokeh shape and encircled energy, image matching, flare energy, position, size and image matching, lens length, diameter, glass assembly count, mechanism travel and pose, and tolerance robustness.

- The geometric coma proxy is a normalized third moment of the spot. Fitted wavefront coma is a separate coefficient, fitted from Noll modes on the actual pupil and reported in waves.
- Field curvature measures best focus relative to the reference field.
- Wave and MTF goals need enough pupil samples and image window. If a goal is rejected for sampling, raise **Pupil samples** in its **Conditions…** dialog and the pupil grids under **Constraints**.

The **Conditions…** dialog shows metric settings for the selected goal type:

| Goal type | Settings |
|---|---|
| MTF | **Frequency** (cycles/mm), **Direction** (tangential or sagittal) and **Pupil samples**. |
| Wavefront RMS and fitted wavefront coma | **Pupil samples**. |
| Bokeh energy | **Radius** in mm. |
| Bokeh image matching | **Image pixels** and **Image bounds (mm)**. |
| Scene image matching | **Image width (px)**, **Image height (px)** and **Samples**. |
| Flare goals | **Image width (px)** and **Image height (px)**. Goals for one path also have **Reflection path**, as surface numbers. Leave it empty for all paths. |
| All image matching goals | **Spectrum** (all selected wavelengths together, or one wavelength per condition) and **Reference image**. |
| Tolerance robustness | **Trials**. Perturbations use the design's tolerance definitions. |

An image goal needs a finite subject distance and a reference image saved as a raw linear `.npy` file with **Export image** (file type **Linear NumPy reference**). Do not bake exposure, desqueeze or display cleanup into the reference. Jitter records a fingerprint of imported scenes and reference images. If one changes, the run or checkpoint is rejected, so Jitter never measures against a changed target.

Flare goals keep every reflected path up to the chosen reflection order. Jitter does not drop paths to stay within the path budget. Change the budget yourself in **Properties > Flare** if needed.

## How the search works

This section is background. You do not need it to use Jitter.

The conventional search combines bounded differential evolution, structural mutations when they are allowed, and a counted local least-squares stage for small problems. Local Gaussian-process models in several trust regions learn from the exact measurements, keeping different lens structures separate. At least 20% of proposals always come from conventional exploration. The approach is inspired by [TuRBO](https://proceedings.neurips.cc/paper/2019/file/6c990b7aca7bc7058f5e98ea909e924b-Paper.pdf), with its own region and selection rules.

Search usually measures at pupil grid 11, promotes promising designs to 21, and checks the final result on the CPU at 31 and 47. Metrics with higher minimum grids raise these. Every promotion and final check counts toward the budget. Within a run, a CPU check of the same design at the same grid is measured once and reused. The reported count of physical evaluations includes only measurements actually made, so it can be lower than the evaluation count.

Pause and resume stop between calculation batches. A batch in progress must finish first. A checkpoint stores the request, solver identity, exact measurements, random state, trust regions, measured costs and remaining budget. Resume needs the same original document, assets, settings and calculation engine.

Local measurement reuse keeps at most 192 measurements for the unchanged starting design, with matching engine, bounds, goals, conditions, constraints, assets and sampling. It only seeds the local models. The current best design and every accepted improvement are still measured and checked. A damaged or unwritable store is reported without stopping the search.

### Pretrained guidance

Pretrained guidance is experimental. No bundled lens family has passed the held-out speed and merit targets, and all six bundled studies currently fall outside its approved coverage. When guidance cannot predict a goal or lens, the search continues with measured local learning and conventional exploration. Guidance setup and ranking share a 10% allowance of the measurement time. Structural changes, barrel inputs and enabled physical models always use measured search.

The model runs in NumPy and needs no network. Its coverage is 2 to 32 surfaces, fields within 12°, 486 to 656 nm, and distances from 700 to 10,000 mm or infinity, with a familiarity check for each design. Prediction accuracy alone does not show that the search becomes faster.

See [model provenance](jitter-model-provenance.md) for the training data, splits, model choice and admission results.

### For developers

For source training, install `scripts/requirements-jitter-training.txt` alongside the pinned environment. `scripts/train_jitter11.py --records 5000 --workers 4` generates the paired pilot and compares the models. `scripts/train_fidelity11.py` fits the separate error ensemble. `scripts/qualify_jitter11.py` qualifies all four search methods. Run timing qualification without other benchmarks competing for the machine. Older schema 4 projects adapt their earlier Jitter settings when opened.
