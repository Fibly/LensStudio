# Glossary

Lens Studio labels use the terms camera lens and VFX artists use. The details line under a field and its tooltip give the engineering term. This table maps every label to the quantity the code calculates, so labels can be checked against the optics.

| Label | Engineering term | Definition | Unit | Calculated by |
| --- | --- | --- | --- | --- |
| Focal length | Effective focal length | Paraxial focal length at the analysis reference wavelength and the current zoom, from rays traced 0.1 µm off axis | mm | `optics.focal_lengths` |
| f-number | Paraxial entrance-pupil f-number | Focal length divided by the entrance pupil diameter on the X axis (Y can differ on anamorphic designs); needs one explicit aperture stop with a finite entrance pupil | | `optics.pupil_info` (`f_number_xy`), set with `optics.set_f_number` |
| Focus distance | Object distance | The object plane is at Z = -distance from the lens origin, normally the first surface vertex. The focus distance in the lens strip refocuses by moving the sensor; Subject distance in Properties changes only the distance | mm | `project.preview['distance']`, `optics.autofocus` |
| Format | Sensor size | Sensor width and height | mm | `project.sensor_width`, `project.sensor_height` |
| Squeeze | Anamorphic squeeze | Ratio of vertical to horizontal focal length | × | `optics.focal_lengths` (Y / X) |
| Sensor gap | Nominal sensor spacing | Nominal distance from the last surface to the sensor plane. The sensor plane is at the sum of the nominal spacings plus the sensor gap and the focus offset; zoom and focus motion change the actual clearance | mm | `project.sensor_distance`, `project.image_plane` |
| Focus offset | Sensor offset | Additional axial shift of the sensor plane, added to the sensor gap. Focus on subject keeps it and adjusts the sensor gap | mm | `project.sensor_offset` |
| Element | Lens element | A glass between two surfaces: the surface whose medium is a glass and the surface after it | | `properties.current_element` |
| Thickness | Center thickness | Axial distance between the two surfaces of an element | mm | `surface.thickness` of the front surface |
| Following gap | Nominal axial spacing | Nominal axial distance from a surface to the next surface; zoom configurations, focus groups and motion add their offsets | mm | `surface.thickness` |
| Glass | Material | Optical material and its dispersion model | | `surface.material`, `project.materials` |
| Front radius, back radius | Signed vertex radius of curvature | Radius of the element's front and back surface; a positive radius places the center of curvature on the image side (+Z) | mm | `surface.radius` |
| Clear diameter | Clear aperture | Twice the clear radius; the smaller of the element's two surfaces | mm | `surface.aperture` |
| Conic | Conic constant | Conic of the surface sag | | `surface.conic` |
| Decenter | Surface decenter | Sideways offset of a surface; in the Element tab it applies to both surfaces, which moves the element rigidly. Tilt is per surface, in the Surface tab | mm, ° | `surface.decenter`, `surface.tilt` |
| Spot diagram | Geometric spot | Ray intercepts on the sensor for each field and wavelength, centered on the centroid | µm | ray analysis `rows`, `spots` |
| Spot center, spot corner | RMS spot radius | Root-mean-square radius of the geometric spot at the smallest and largest analysis field, at the sampled wavelength nearest the reference wavelength. Stored in mm | µm | ray analysis `rms_mm` |
| MTF | Modulation transfer function | Polychromatic modulation of a sinusoid at a spatial frequency, tangential and sagittal | 0 to 1 | `imaging.polychromatic_wave` (`mtf_curves`) |
| PSF | Point spread function | Polychromatic image of a point source, normalized to unit energy in the sampled window and displayed relative to its peak | relative | `imaging.polychromatic_wave` (`psf`) |
| Encircled energy | Encircled energy | Fraction of the PSF energy in the sampled window that lies within a radius of the reference-wavelength chief-ray image point | fraction | `imaging.polychromatic_wave` (`encircled_energy`) |
| Wavefront | Optical path difference | Monochromatic wavefront error over the pupil relative to the reference sphere, mean removed; stored in µm and displayed in waves | waves | `optics.wave_analysis`, `polychromatic_wave` `spectral_results[*]['opd_um']` |
| Distortion | Chief-ray mapping distortion | Image height error relative to the ideal mapping at each field | % | ray analysis `distortion_percent` |
| Field curvature | Tangential and sagittal focus shift | Focus shift from the current sensor plane across the field; parabasal when chief-ray probes are available, otherwise finite-aperture RMS focus | mm | ray analysis `parabasal_tangential_focus_mm`, `parabasal_sagittal_focus_mm`, `tangential_focus_shift_mm`, `sagittal_focus_shift_mm` |
| Lateral color | Lateral chromatic displacement | In the chart: centroid shift of each wavelength along the field, relative to the sampled wavelength nearest the reference. In the lens strip: the largest centroid shift from the reference wavelength at the corner field | µm | `DiagnosticCharts`, `shell.metric_values` |
| Transmission | Geometric transmission | Fraction of launched pupil rays that reach the sensor | fraction | ray analysis `throughput_fraction` |
| Relative illumination | Relative illumination | Sensor irradiance at a field relative to the axial field (axial = 1) at the reference wavelength, for uniform scene radiance | ratio | imaging report `relative_illumination` |
| Through focus | Through-focus RMS | RMS spot radius over a range of sensor shifts | µm | imaging report `through_focus` |
| Ray fan | Transverse ray aberration | Intercept error against normalized pupil coordinate, tangential and sagittal | µm | imaging report `ray_fans` |
| System data | First-order properties | Cardinal points, pupils, magnification and the ray transfer matrix | | imaging report `system_report` |
| Flare | Reflection paths | Light that reflects an even number of times inside the lens before reaching the sensor | relative energy | flare calculation (`ghost_metrics`) |
| Light direction | Source direction | Direction of the bright light for flare, as X and Y angles | ° | `project.preview['light_x']`, `['light_y']` (tangents) |
| Bokeh | Defocused point image | Geometric image of a point light at a field, at the sensor and, when a focal-surface sample is selected, at that focus; wave diffraction uses `polychromatic_wave` | | `bokeh.bundle_image` |
| Focal surface | Best-focus surface | Best-focus sensor offset across the frame | mm | `focal_surface` imaging analysis |
| Fast | Fast preview | Sampled geometric footprint estimate for interaction | | `fast_preview` |
| Final | Reference render | Accumulated physically sampled render of the subject | | `render` reference sampling |
| Tolerance yield | Monte Carlo yield | Share of perturbed lenses that meet the goals, with its 95% interval | % | tolerance Monte Carlo `summary` |

## Optimizer goals

Artist goals are presets of existing goal types. Each one expands to its engineering form in the Optimizer, where its fields, target, tolerance and weight can be changed. "Every field" means the fields in the run Conditions.

| Artist goal | Goal type | Applies to |
| --- | --- | --- |
| Sharper center | `rms_spot` | Smallest analysis field when the goal is added; the field must also be in the run Conditions |
| Sharper corners | `rms_spot` | Largest analysis field when the goal is added, worst case |
| Sharper overall | `polychromatic_rms` | Every field |
| More contrast | `mtf` | Every field, 30 cycles/mm |
| Less distortion | `distortion` | Every field |
| Less color fringing | `chromatic_displacement` | Every field |
| Flatter focus | `field_curvature` | Every field; equal to zero, worst case, so focus shifts of either sign count |
| Keep focal length | `focal_length`, and `focal_length_y` on anamorphic designs | Current measured values |
| Keep squeeze | `squeeze` | Current value |
| Rounder bokeh | `bokeh_axis_ratio` | Every field |
| Weaker flare | `flare_energy` | Every reflection path |
| Brighter corners | `illumination` | Largest analysis field when the goal is added |
| Shorter lens | `total_length` | Whole lens |
| Smaller diameter | `package_diameter` | Whole lens |
