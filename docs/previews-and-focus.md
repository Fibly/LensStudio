# Previews, navigation and focal surface

Fast uses sampled optical footprints. It traces a 25×17
field grid with 48 weighted pupil rays per wavelength, caches optical calibration,
and renders at the selected preview resolution. Factory settings use a
1,280-pixel output longest side and 50% preview scale. Focus, dispersion, clipping and
enabled physical models affect those rays. Tiny or disconnected pupil lobes can
escape the calibration; Fast is a labeled estimate. Reference progressively traces
the image, and imported meshes use Reference. Selecting Fast changes quality
without leaving Flare. Selecting Image restores the previous image scene and
retains the selected quality. Edits cancel obsolete jobs and outdated images
cannot be exported.

Open Render settings to choose linked output dimensions, preview scale and
reference samples. Output follows the physical sensor ratio. Export image
completes a reference at output resolution; Save preview image saves the current
completed preview. Factory reference sampling is 1,024, rounded up to complete
all wavelengths. Saved explicit sample counts remain supported. File > Defaults
saves a startup template with the design and workspace or restores factory defaults.

## Editing and 3D

The layout starts with solid lens surfaces generated from the prescription sag and
transforms. Select Solid + wire or Wire to inspect the outlines. Middle-drag orbits,
Shift+middle-drag pans, and the wheel zooms. View offers front, side, top, isometric,
Frame selected and Frame all. Z lock starts enabled for lens dragging and G moves;
disable the visible toggle for free movement. X/Y/Z constraints and exact pose
fields take precedence over the default lock.

Drag numeric fields horizontally, or click and type an exact value. Shift changes
editing sensitivity to one tenth, including during an existing gesture. Release
creates one undo step; Escape restores the starting value. The zoom field and
slider are disabled unless active configurations, motion laws or dependencies
produce zoom motion. A saved factor is retained while disabled.

Help > Search help works offline. Search a control name, shortcut, unit or optical
term. F1 opens the topic for the focused control; hover for the same shared help.
Scientific topics explain sampling and interpretation. External reference links
are optional; they are not needed to use Help.

## Bokeh lights and point-source previews

Scene navigation moves the physical camera/lens assembly or the complete light
grid. Image inspection pans and zooms the displayed image. These are distinct
controls in the Scene inspector. Middle-drag orbits the camera around the grid
center; Shift+middle-drag pans; the wheel dollies. Select Camera or Light grid and
Translate or Rotate for XYZ gizmos. Exact translation is in mm and rotation in
degrees. Reset camera and Reset grid restore the original poses. The current lens
focus settings remain unchanged while the scene moves.

Each light is a finite oriented disc. Rotating the grid changes depth and blur
across the image. CPU and CUDA use analytic discs; OptiX Reference uses a 512-sided
disc mesh with the same radiance and poses. Its visibility tessellation is a
sampling approximation. Fast reuses traced exit rays for scene navigation.

Open Bokeh and focal surface to inspect a traced point-source irradiance footprint.
Choose X/Y field angles; the caption gives the image width in µm and sampling
status. Geometric bokeh is the default. Wave diffraction explicitly invokes the
existing polychromatic diffraction solver. Sampling convergence requires
additional checks. The old Sensor blur ellipse has been replaced by the
traced bokeh inset; ray paths, physical geometry and numerical plots remain useful.

## Focal surface

Focal surface starts with a coarse asynchronous 9×9 map and 25×25 stop sampling.
Refine surface uses a 17×17 map and 49×49 stop sampling and compares pupil
convergence. Default coverage follows the current two-axis sensor field mapping.
Explicit field limits set independent positive X/Y angular extents.

Minimum blur circle finds the plane minimizing the smallest enclosing circle of
valid transmitted rays at the reference wavelength. RMS best focus minimizes
weighted spot variance. Select a wavelength to compare chromatic focus, or
Polychromatic RMS to retain all wavelength displacements in shared mm coordinates.
Directional focus shows the two principal spot-axis focus planes; with rotated or
decentered optics these need not be fixed tangential/sagittal directions.

Click a map location to see its focus offset, minimum blur diameter, current-sensor
blur and simulated bokeh at both planes on one physical scale. The 3D tab compares
best focus with a flat sensor; middle-drag orbits. Its depth magnification is labeled.
Offsets can be sensor-relative or center-focus-relative. Blocked fields, no finite
external focus and unbracketed or unconverged solutions remain labeled unavailable.
Compare results at higher pupil sampling when assessing fine numerical differences.
Export focus saves labeled CSV samples or JSON containing the prescription,
wavelength comparisons, convergence flags and raw focus measurements.

The view is inspired by [Photons to Photos Surface I](https://www.photonstophotos.net/GeneralTopics/Lenses/OpticalBench/OpticalBench.htm).
Field curvature measures variation in best focus. Distortion is a separate mapping
diagnostic and coma is a separate spot asymmetry; correcting one can change others.
See [the field-curvature reference](https://ansyshelp.ansys.com/public/Views/Secured/Zemax/v26102/en/OpticStudio_User_Guide/OpticStudio_Help/topics/Field_Curvature_and_Distortion.html).

## Flare, desqueeze and raw data

Flare transports rays through every crossed refracting interface and all enabled
reflection paths through the selected even order, 2 to 8. It includes dispersion,
Fresnel weights, aperture/barrel clipping and enabled coating/absorption models.
The explicit path budget stops an oversized request with an actionable message;
reducing spatial sampling retains the selected path coverage.

Drag the light direction dial to change incoming direction; the flare panel beside
the image gives X/Y angles. The source image is traced onto the sensor, with
blocked/off-sensor status.
Ghost centroids and selected bounds link to the path table. Fit selected and Fit
all help locate small or off-center ghosts; Show selected only renders that
path, and Show all paths restores full coverage. Interactive footprints refine clipping
boundaries and caustics after interaction stops, with at least a 65-point pupil grid
per axis for that refinement. Reference passes integrate randomized pupil cells
over the pixels, so every pass is a complete image and later passes refine it. Sampling warnings still apply to footprint reconstruction.

CUDA remains the default compute backend. OptiX shares FP64 optical transport and
can be selected explicitly; default admission also requires complete-frame timing.
Vulkan presents GPU views, with D3D11 recovery and CPU presentation fallback.
`LENSSTUDIO_GRAPHICS=vulkan`, `d3d11` or `cpu` selects presentation before startup;
`--cpu` forces CPU computation. Qt/PySide6 is pinned to 6.11.2; native ABI is 11.

Desqueeze applies a horizontal 1 to 4× display transform to images, overlays,
comparisons and pixel inspection. Presets include 1×, 1.33×, 1.5×, 1.8× and 2×.
Desqueeze saved images is an explicit opt-in. Raw sensor-space linear EXR remains the
default. Denoise and Firefly cleanup are optional display filters, disabled by
default; neither changes raw linear data. Cleanup can remove a real isolated
highlight, so inspect raw data when evaluating bright optical features.

Blender Rendered viewport leases still pause automatic image and flare work and
retain the last frame. Edits and explicit scientific analysis remain available;
leaving Rendered or expiry of the heartbeat resumes the current design.
