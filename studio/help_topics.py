"""Shared offline help and tooltip content."""
from dataclasses import dataclass,replace


@dataclass(frozen=True)
class Visual:
    image:str
    caption:str


@dataclass(frozen=True)
class Topic:
    title:str
    body:str
    keywords:str=''
    links:tuple=()
    visuals:tuple[Visual,...]=()
    steps:tuple[str,...]=()


TOPICS = {
    'welcome': Topic(
        'Start here',
        'Open an example, make one change and compare the result. Your first lens walks through those steps without needing an optics background.\n\nUse Layout to see the lens, Design to edit its surfaces, Look to inspect images and Analyze to measure them. Optimize searches for improvements; Tolerance studies how manufacturing changes affect a design. All six workspaces share the same document.\n\nFor an unfamiliar control, point at it and press F1. Search Help using a task, a control name or the message you see. Ctrl+K or Ctrl+Shift+P finds program commands.\n\nSave a project with Ctrl+S. Undo and Redo are on the lens strip. A saved .lens project keeps the editable design; an exported image is a separate result.',
        'welcome help begin beginner learn first lens quick start getting started tour save undo workflow',
        (('Your first lens', 'help:learning_path'), ('Workspace and window reference', 'help:workspace_basics'), ('Understand a result', 'help:reading_results'), ('Solve a problem', 'help:troubleshooting'), ('Optics in plain language', 'help:glossary'))),
    'learning_path': Topic(
        'Your first lens',
        'Start with a built-in example and change just one thing. This gives you a useful comparison before you build or optimize a lens.\n\nThe surface table, Layout and Properties edit the same lens. A surface is one optical boundary, often the front or back of a glass element. Select it in Layout or the table to see its controls.\n\nA blurred image can be the expected result of the current focus and lens shape. Check subject distance and focus before judging sharpness.\n\nWhen you are ready, use the linked guides to inspect image quality, run Jitter or export a result. Examples are starting points for studies and need validation before production use.',
        'first lens tutorial walkthrough new example beginner learn change compare focus save quick start',
        (('Select, move and frame the lens', 'help:navigation'), ('Image modes and quality', 'help:preview'), ('Understand a result', 'help:reading_results'), ('Try Jitter search', 'help:jitter'), ('Save an image', 'help:render_settings'))),
    'troubleshooting': Topic(
        'Solve a problem or understand a message',
        'Search Help with the message you see, or describe the symptom in a few words. Message entries explain what happened and what to do next.\n\nStart with the action you were using: editing, rendering, analysis, Jitter, saving or Blender. Keep the active document and any results visible while checking their settings.\n\nUpdating, Ready and sample counts usually describe progress. Stale means a result belongs to an earlier design or settings. Failed means that calculation could not finish; read its accompanying reason. Unavailable means the requested value cannot be supplied under the current conditions.\n\nActivity on the bottom status line opens the message log. Use Copy to keep the wording. If a problem remains, save the project and use Preferences > Diagnostics > Export diagnostics… for a report that includes build details and logs. Include the action that led to the message.',
        'troubleshoot error warning status message problem failed unavailable stale stuck blank no image diagnostics activity log help',
        (('Blank, black or old image', 'help:image_troubleshooting'), ('Jitter problems', 'help:jitter_troubleshooting'), ('Understand a result', 'help:reading_results'), ('Startup and GPU problems', 'help:startup'), ('Blender connection', 'help:blender'))),
    'image_troubleshooting': Topic(
        'Fix a blank, black or out-of-date image',
        'Start with the image status, then check the view and the calculation. A dark display, a stopped update and a blocked optical path need different actions.\n\nNo image or black image: choose Chart in the Image editor header if you want the normal scene image. Use Compare > Stop comparing if a held image is hiding the live result. Fit and Auto below the image reset the view and choose a display exposure. Hover over the image to inspect its linear RGB values. Exposure can reveal dim values; it cannot create rays or fix a failed calculation.\n\nUpdating or sample counts: let the current update finish before judging it. Stopped: choose Restart image in the Image header to calculate again. Paused while Blender is Rendered: change the connected Blender viewport to another shading mode or disconnect the bridge to resume previews.\n\nIf the completed image remains black, check Subject and Lighting under Properties > Render for the intended scene and light levels. Check subject distance and focus under Properties > Lens > Format and focus. In an Analysis editor, choose Transmission or Pupil map to inspect ray acceptance and clipping. Review the aperture stop, clear apertures, surface spacing and pose when rays are blocked. Keep your original design before changing its optics.\n\nFailed, Unsupported or Unavailable: read the complete reason and search it in Help. A calculation may not support the selected scene, geometry or physical model. Use a supported mode only when it fits the intended calculation. Imported mesh scenes use Final. A device error needs its device-specific recovery; increasing exposure or samples does not repair unsupported input.\n\nOld or out-of-date result: read the status and design revision. Choose Restart image for the current scene image. For Bokeh, choose Update bokeh; for an Analysis marked Stale or No result yet, choose Update in that editor. Check that the expected document is active before comparing or exporting.',
        'blank image black image no image empty image dark image missing image frozen stopped paused unsupported unavailable out of date outdated stale old result preview display exposure fit auto restart clipping transmission',
        (('Image modes and quality', 'help:preview'), ('Render settings', 'help:render_settings'), ('Read results and status', 'help:reading_results'), ('Aperture and clipping', 'help:aperture'), ('Startup and GPU problems', 'help:startup'), ('Blender connection', 'help:blender'))),
    'jitter_troubleshooting': Topic(
        'Fix a Jitter setup or result problem',
        'Jitter checks your inputs before searching and checks its result before allowing Apply. Read the message, then return to the named tab to correct that setting.\n\n“The referenced surface was removed.” An input in Allowed changes points to a surface identity that is absent from this design. This can follow deleting or replacing a surface, or loading settings from a different design. Choose Allowed changes > Refresh list to load the current surfaces. Remove the outdated input and add the intended current surface again. Refreshing the list keeps your existing rows and bounds; it does not guess which replacement surface you intended.\n\n“Select independent variables or permitted structural changes.” Choose surfaces in Layout, then use Allowed changes > Add selected surfaces, or choose an input and Add input. Check the lower and upper bounds. Locked or derived inputs must be changed through their independent inputs.\n\nApply unavailable: read Run results for the reason. A candidate may be unchanged, worse, outside constraints, insufficiently sampled or unverified. Editing the document, goals, inputs or bounds after a run also requires a new run. More time can help a search explore; it cannot correct an invalid setup.\n\nCheckpoint mismatch: use Saved runs to restore the original project and resume with the same assets, settings and engine. If the engine changed or the saved budget is exhausted, choose Use candidate as new start to open a separate design and measure it again. Use as new start in Run results does the same for the selected current result. A preset stores settings; a checkpoint stores a partially completed run.\n\nNo improvement: check that useful inputs are allowed, their ranges permit a meaningful change and the goals describe the intended result. Try fewer inputs first. A completed search does not guarantee that it found a better lens.',
        'jitter optimizer error removed missing surface stale reference id input invalid bounds locked unchanged no movement no improvement disabled apply checkpoint mismatch resume failed',
        (('Allowed changes and bounds', 'help:jitter_variables'), ('Goals', 'help:jitter_goals'), ('Constraints and verification', 'help:jitter_constraints'), ('Results and checkpoints', 'help:jitter_results'))),
    'reading_results': Topic(
        'Understand a result',
        'Read the result together with its units, conditions and status. An image or number answers a question about the particular design and settings used to calculate it.\n\nCheck the design revision, field position, wavelength and subject distance when comparing results. A center-field result does not describe every corner. Different settings can produce different answers.\n\nStale: the design changed after this result was calculated. Choose Update before treating it as current. Updating: a calculation is running. Failed or Unavailable: read the reason beside the result; it is not a measured zero.\n\nSampling describes how many rays or image points were evaluated. Increase sampling and compare results to check whether they settle. A convergence warning means the calculation has not established a stable answer at those settings.\n\nFast and Final keep the same enabled physical models. Final refines integration more closely; sampled subjects show their actual sample budgets. Read each analysis\'s sampling and model limits before relying on a result for engineering decisions. Exported reports retain the calculation conditions and warnings.',
        'read understand result measurement status stale updating failed unavailable convergence sampling rays warning revision units accuracy compare',
        (('Analysis and Update', 'help:analysis'), ('Image modes and quality', 'help:preview'), ('Sampling', 'help:sampling'), ('Optics in plain language', 'help:glossary'))),
    'glossary': Topic(
        'Optics in plain language',
        'These are the terms you will meet while editing and inspecting a lens. The linked topics explain the controls and their units.\n\nSurface: one optical boundary, such as the front or back of a lens. Element: one piece of glass, usually bounded by two surfaces. Prescription: the table of surface shapes, spacing and materials.\n\nRadius: how strongly a spherical surface curves, in mm. Curvature is its reciprocal, in 1/mm. Following gap or thickness: the distance from one surface to the next. Clear aperture: the part of a surface through which rays may pass. Stop: the aperture used to control the ray bundle.\n\nFocal length: a measure of lens power and image scale. F-number: an aperture measure; smaller values generally allow a wider light bundle. Subject distance: the distance to the object being imaged. Sensor gap and focus offset position the receiving plane.\n\nField: a viewing direction or position away from the image center. Wavelength: the light color used for a calculation, usually entered in micrometres. Bokeh: the point-source blur pattern. Vignetting: reduced light toward parts of the frame. Flare: light reaching the image through reflected paths.\n\nRMS spot radius: a spread measure for a group of rays, in mm. PSF: the point-source intensity pattern. MTF: how much contrast remains at a stated detail frequency. These measure different aspects of image quality.\n\nFast and Final: the two image qualities. Fast is a quick estimate while you edit. Final requests a more closely resolved image. Complete-frame subjects finish once; sampled subjects show their actual sample budgets. Reflection path: one route by which light reflects inside the lens before reaching the sensor. Flare images add up these paths. Stale: a result calculated for an earlier version of the design.\n\nJitter: the search optimizer in the Optimize workspace. It tries many small changes and keeps the ones that measure better. Goal: a result you want Jitter to reach. Variable or input: a setting it is allowed to change. Bound: the allowed range of that setting. Constraint: a design limit. Merit: the combined goal score used by the optimizer; compare scores only with matching goals and conditions.',
        'glossary beginner terms meaning optics surface element prescription radius curvature thickness gap aperture stop focal length f number field wavelength bokeh vignetting flare reflection path fast final stale jitter rms psf mtf goal variable bound constraint merit',
        (('Surface radius', 'help:radius'), ('Aperture', 'help:aperture'), ('Sensor and focus', 'help:sensor'), ('Analysis', 'help:analysis'), ('Jitter goals', 'help:jitter_goals'))),
    'workspace_basics': Topic(
        'Workspace and window reference',
        'Use workspaces to edit a lens, inspect its image and run analyses. Choose File > New from example…, or File > New design to start from your startup file.\n\nThe six workspaces show different views of the same document. Layout combines the lens layout, image and properties. Design adds the surface prescription. Look pairs chart and bokeh images. Analyze contains optical analyses. Optimize contains search tools. Tolerance contains the tolerance workbench. Switch with the workspace tabs or Ctrl+1 to Ctrl+6. Ctrl+Page Up and Ctrl+Page Down cycle through them.\n\nEach workspace contains areas. The first button in an area\'s header chooses its editor. Layout, Outliner, Table and Properties are grouped under Lens. Image is in the Image group, and Analysis is in Measure. Optimizer and Tolerance are under Improve. The ⋯ button at the right of the header lets you split, join, swap or maximise areas, open an area in a window, or close it. Layouts are saved per user and restored at launch.\n\nProperties has tabs down its left edge: Lens, Element, Surface, Render, Flare, Analysis, Optimize and Physics. Element and Surface appear for the corresponding selection. Settings editors for tables, such as zoom configurations and physical models, open at the top of the matching Properties tab. Apply commits edits and Cancel leaves them unapplied. If the design changes while an editor is open, Apply is disabled. Choose Reopen to edit the current design.\n\nThe lens strip below the top bar contains Undo, Redo and the document switcher. Click the document name to switch documents, or use Ctrl+Tab. Find a lens searches the Library by name, focal length or f-number. Press Enter to open a match in a new document. The lens summary shows focal length, f-number, focus distance, format and read-only squeeze. Click a key metric to open its analysis. Choose the metrics in Preferences > Key metrics.\n\nThe lens strip also opens Library, History, Export, Blender, Preferences and Help. Library contains Projects, Lens presets, Shapes and Glass, with Open and Insert into design actions. These global windows open from any workspace and keep its layout in place. Each has a pin button, closes with Escape and remembers its position. Activity on the bottom status line opens the message log. The line also shows the calculation device and progress for the longest job, with Stop.\n\nOpen Properties > Render for output resolution, preview scale and samples. Render settings in the Image editor header opens the same tab. File > Defaults saves the current design and workspaces as the startup file. New design and new tabs use that file.\n\nPress F1 over a control to open its topic. Search Help accepts control names, optical terms and shortcuts. Ctrl+K or Ctrl+Shift+P opens command search. Help > Getting started opens the user guide for a longer walkthrough. Click an illustration to see it at full size.',
        'welcome help workflow guide layout design look analyze optimize tolerance render shortcuts tour workspace area split join maximise editor properties global window library history export preferences lens strip',
        (('Navigation and shortcuts', 'help:navigation'), ('Image modes and flare', 'help:preview'), ('Jitter step by step', 'help:jitter'))),
    'jitter': Topic(
        'Jitter search',
        "Jitter search tries many small changes to the lens and keeps the ones that measure better. You choose the goals, the inputs it may change and the conditions to test. Before you can apply a result, Jitter measures it again on the CPU at finer sampling.\n\nChoose Optimize > Jitter search, or choose Optimizer with the first button in an area's header and open the Jitter search tab. Jitter works on a copy of the document, so editing the lens during a run never applies an old result.\n\nThe settings at the top apply to the next run. Run budget chooses Quick (64 evaluations or 15 seconds), Balanced (256 or 60 seconds) or Deep (2,048 or 600 seconds). The run stops at whichever limit it reaches first, and the final check is included in the budget. Custom shows that you changed Evaluations or Time limit yourself. Seed fixes the random proposals, although timing can still change the result. Save preset… and Load preset… keep settings in a file. Save to document stores them in the design.\n\nStart new run starts from the current document with a fresh budget. Pause run finishes the current calculation batch and saves a checkpoint. Resume run continues that run with its original settings and remaining budget. Saved runs… opens earlier checkpoints and results. The heading and the message under it say what happened and what to do next. Explain message opens help for the message.\n\nThe tabs set up the run. Goals sets what to improve. Allowed changes sets what may change and by how much. Conditions sets the fields, wavelengths and distances to test. Constraints sets design limits and sampling. Run results shows the outcome.\n\nApply verified candidate replaces the design in one Undo step. Pareto alternatives that are not verified are for comparison only. Use as new start opens any candidate in a new document for a fresh run.\n\nFixed sensor position is the default focus policy, and structural changes are off by default. Pretrained guidance is experimental. Models only rank proposals; every accepted result is measured.",
        'optimizer jitter goals bounds conditions parameters structural search machine learning pretrained cancellation pause resume start new run saved runs preset Pareto editor properties',
        (('Goals and scoring', 'help:jitter_goals'), ('Allowed changes and focus', 'help:jitter_variables'), ('Conditions', 'help:jitter_conditions'), ('Constraints and guidance checks', 'help:jitter_constraints'), ('Results and checkpoints', 'help:jitter_results'))),
    'fake_glass': Topic(
        'Transparent glass display',
        'Fake glass makes lens surfaces transparent for inspection. Open View in the Layout editor header and choose Fake glass.\n\nGlass opacity is in the same menu. Opacity ranges from 10 to 70 percent and defaults to 25 percent. The view uses the actual lens sag and transforms, with transparent faces drawn in depth order and selection outlines. This display preference leaves optical materials, simulated images and exports unchanged. Solid remains the default.',
        'glass solid transparent opacity wire layout editor',
        ()),
    'startup': Topic(
        'Startup recovery and GPU checks',
        'A failed desktop launch gets one recovery attempt with GPU rendering disabled. You can still edit the design and run CPU analyses. Startup checks graphics and compute support in separate helper processes with timeouts.\n\nStartup logs record the build, stages, adapters and fallback decisions. In Preferences > Performance, Retry GPU on next launch clears the recorded fallback and reruns the checks. Keep the tester executable and matching startup logs when reporting a crash.\n\nOpen Preferences from the lens strip or press Ctrl+,. Preferences > Diagnostics contains installation checks and diagnostic export. Open Activity on the status line for the message log and Copy.',
        'crash launch fallback driver graphics vulkan cuda recovery preferences global window diagnostics activity',
        ()),
    'preview': Topic(
        'Image modes and quality',
        'Use the Image editor header to choose Chart, Depth, Lights, Flare or Bokeh. Fast and Final set quality.\n\nFast is the editing quality. Final requests a more closely resolved calculation. Both keep the same enabled optical models and wavelengths. Flare and Lights each render one complete frame; their modes use different integration tolerances. Sampled subjects show the actual sample budget instead. Imported mesh scenes use Final.\n\nWhile a frame is calculating, the previous image stays visible. Stop cancels the pending calculation. Restart image or Recalculate starts it again. Editing the optics makes the previous image out of date and disables saving it as the current preview. A display exposure change does not change transport.\n\nComplete means the requested calculation finished. An accuracy-unresolved message means some transport or integration still needs work. Use Final for closer refinement, or correct the reported lens/model issue. Completion and independent physical qualification are separate.\n\nRender settings in the Image header opens Properties > Render. Below the image are Fit, 1:1, display exposure, Auto, the pixel readout and the output and preview size. Click the size to open Properties > Render.\n\nOpen Compare and choose Hold current image. Drag the wipe line to compare the held and live images. Choose Stop comparing to end the comparison. Display contains desqueeze, denoise and firefly cleanup. Export image completes a captured Final render at output resolution. Save preview image saves the current completed preview at its actual size.',
        'render mode scene image chart depth lights flare bokeh fast final quality editor compare wipe export properties',
        ()),
    'navigation': Topic(
        'Navigation and shortcuts',
        "Navigate the lens in section YZ, section XZ or 3D. Choose the view at the left of the Layout editor header, or open View for standard views and shading.\n\nMiddle-drag orbits around the framed lens or selection with an upright horizon. Shift+middle-drag pans. Changing Shift during a drag keeps movement continuous. The wheel zooms around the pointer. Escape restores the camera to its position before the drag. F frames selected objects and Home frames all.\n\nSide shows the optical axis horizontally. Front looks along it, and Top looks down from above. Orbit stops before flipping at the poles. Camera views belong to each document and leave optics and Undo unchanged. Solid surfaces use the current physical sag, aperture and pose. Wire overlays show the prescription.\n\nCtrl+K and Ctrl+Shift+P open command search in the lens strip. Ctrl+1 to Ctrl+6 switch workspaces. Ctrl+Page Up and Ctrl+Page Down cycle through them. Ctrl+Tab switches documents. Ctrl+L opens Library, Ctrl+E opens Export, Ctrl+, opens Preferences and F1 opens Help.\n\nThe ⋯ button at the right of each area header offers Split side by side, Split stacked, Join with a neighbour, Swap with another area, Maximise, Open in window and Close area. Ctrl+Space maximises the area. Drag the 2 px gap between areas to resize them. Double-click it to make the two areas equal.\n\nCtrl+Z over an area header or gap undoes layout changes. Elsewhere, it undoes design edits. Window > Reset workspace restores the current workspace's factory arrangement. Window > Reset all workspaces restores all of them.",
        'camera orbit pan frame navigation shortcuts command search workspace area split join maximise editor library export preferences',
        ()),
    'precision': Topic(
        'Enter and adjust numbers',
        'Type an exact value or drag horizontally across a number field to adjust it. Hold Shift for 10× finer changes.\n\nEscape cancels a drag. A completed value change creates one undo step. Display formatting preserves the full stored floating-point value.',
        'scrub slider keyboard units',
        ()),
    'z_lock': Topic(
        'Z lock',
        'Z lock keeps lens movement on the optical axis. Find it in the Layout editor header.\n\nDisable Z lock for free movement. During G, X/Y/Z choose an explicit axis. Pressing the same axis key again cycles through global, local and unconstrained movement. Exact pose fields remain available.',
        'move lens forward backward',
        ()),
    'zoom': Topic(
        'Zoom position',
        'Zoom position changes the optical zoom setting. Open Properties > Lens > Zoom and mechanisms to use it.\n\nThe control interpolates active zoom configurations or zoom-driven motion. It is disabled when the prescription has no zoom dependency. Independent rotary or focus controls remain available on non-zoom lenses.\n\nZoom configurations, mechanisms, focus groups and barrel settings open inline at the top of the matching Properties tab. Use Apply or Cancel. If the design changes, choose Reopen before applying further edits.',
        'wide tele mechanism properties inline editor configurations',
        ()),
    'bokeh': Topic(
        'Bokeh',
        'Bokeh shows point-source irradiance through the current lens, stop, sensor and wavelengths. Choose Bokeh in the Image editor header.\n\nUse Update bokeh to recalculate. Focal surface shows focus across the frame. The geometric image preview samples the front surface with incident projected-area and solid-angle weights, and traces aperture clipping directly. It preserves sensor position and focus.\n\nField X/Y are object angles in degrees. Physical image width is reported in micrometres. Geometric sampling resolves defocus and aperture shape. Wave diffraction models coherent pupil propagation.\n\nScientific focal and wave analyses use physical stop-target inversion and report aiming failures. Sampling checks and checks of physical-model validity are separate.',
        'sensor blur psf aperture incident pupil irradiance image editor',
        ()),
    'focal_surface': Topic(
        'Focal surface and field curvature',
        'Focal surface maps best focus across both field axes against the flat sensor. Choose Bokeh in the Image editor header, then Focal surface.\n\nMinimum blur circle minimizes the smallest enclosing circle of transmitted geometric rays. RMS minimizes weighted squared spot radius. These criteria can give different planes. Polychromatic RMS retains chromatic displacement.\n\nCurvature changes where the image is sharp. Distortion changes image position, and coma changes spot shape. Flattening focus can introduce other aberration tradeoffs. Treat the sampled best-focus surface separately from a pure paraxial Petzval measurement.\n\nDirectional overlays show the two principal spot axes and their RMS focus planes. For an asymmetric lens, these can differ from the sagittal/tangential planes. Unavailable and unconverged fields stay labeled.',
        'surface i petzval focus curvature astigmatism coma',
        (('Surface I inspiration: Photons to Photos Optical Bench', 'https://www.photonstophotos.net/GeneralTopics/Lenses/OpticalBench/OpticalBench.htm'), ('Field curvature and distortion: OpticStudio reference', 'https://ansyshelp.ansys.com/public/Views/Secured/Zemax/v26102/en/OpticStudio_User_Guide/OpticStudio_Help/topics/Field_Curvature_and_Distortion.html'))),
    'bokeh_scene': Topic(
        'Move the camera and light grid',
        "Scene navigation moves the physical camera or light grid while keeping lens focus fixed. Choose it in the Image editor's Lights mode.\n\nMiddle-drag rotates, Shift+middle-drag translates, and the wheel changes depth. The camera orbits around the grid center. Dolly movement changes defocus.\n\nImage inspection pans and zooms the displayed pixels. Reset camera and Reset grid restore their poses. Exact position and rotation fields use millimetres and degrees.",
        'lights camera grid scene distance',
        ()),
    'flare': Topic(
        'Flare and reflection order',
        'Flare shows light that reaches the sensor after reflecting inside the lens. Choose Flare in the Image editor header, then open Properties > Flare.\n\nProperties > Flare contains light source angles, calculation progress, reflection order, path budget and the reflection path list. Show selected only isolates the selected path; Show all paths restores the complete set. Fit selected, Fit all and Outline every path use the measured path bounds when available. The energy column integrates linear RGB irradiance over the sensor. Unavailable measurements are labeled rather than shown as zero.\n\nFast and Final each calculate one complete image. Final refines the integration more closely. Pass counts and rays per pass from older documents do not repeat the new frame. Stop cancels the calculation and keeps the last completed display. Recalculate retries the current prescription.\n\nEach enabled reflection path is traced completely, including refraction, dispersion, Fresnel transport and enabled coatings, polarization, absorption and aperture/housing clipping. Reflection order chooses an even order from 2 through 8. All requested paths must fit the explicit path budget. Missing enabled model data raises an error and is never silently disabled. Numerical limits and unresolved transport remain in the frame diagnostics.',
        'flare fast final reflection refraction path budget properties image editor',
        ()),
    'light': Topic(
        'Light direction',
        'Angle X and Angle Y set the direction of a distant light source. Find them in Properties > Flare.\n\nThe angles use degrees relative to the optical axis. The source marker shows the irradiance centroid of sampled, refracted light at the reference wavelength. The light direction dial stays visible when that light is clipped, numerically unavailable or off sensor.\n\nReflection path centroids and bounds locate reflected footprints. Select a row in the reflection path list in Properties > Flare to highlight a path.',
        'source slope position angle centroid',
        ()),
    'desqueeze': Topic(
        'Anamorphic desqueeze',
        'Desqueeze stretches the displayed sensor image horizontally by the selected factor. Open Display in the Image editor header to choose it.\n\nImages, overlays, comparisons and pixel inspection use the same coordinate transform. Raw linear pixels keep their original values. Default exports stay in sensor coordinates. To save a desqueezed image, open the global Export window, choose Image and turn on Desqueeze saved images.',
        'squeeze aspect ratio export image display global window',
        ()),
    'cleanup': Topic(
        'Display denoising and firefly cleanup',
        'Denoise and Firefly cleanup are optional display filters for inspecting sampled images. Find them under Display in the Image editor header.\n\nCleanup is off by default and leaves raw linear data and scientific results unchanged. Isolated-firefly filtering can remove real highlights that sampling has yet to resolve. Use the raw image to assess those peaks. Increase sampling and compare results to check convergence.',
        'noise denoise fireflies',
        ()),
    'radius': Topic(
        'Surface radius and curvature',
        'Base radius sets the surface curvature in millimetres; zero denotes a plane. Select a surface in Layout, Outliner or Table, then open Properties > Surface.\n\nPositive and negative radii follow the prescription orientation. Aspheric departure and cylinder orientation have additional controls. Invalid surface domains or collisions are rejected.',
        'sphere surface radius',
        ()),
    'aperture': Topic(
        'Clear aperture',
        "A surface's clear radius is its physical aperture in millimetres. Edit it in Properties > Surface.\n\nRays outside a surface aperture are clipped. The aperture stop determines the pupil that admits light and affects exposure, depth of field, bokeh and diffraction. Housing apertures can add further vignetting.\n\nOpen Properties > Lens > Aperture for stop settings. To assign a stop, select a surface in Layout, right-click the canvas and choose Set aperture stop. Editing f-number in the lens strip resizes the aperture stop. It requires an explicit stop. Otherwise, the strip shows No stop.",
        'stop f number pupil',
        ()),
    'sensor': Topic(
        'Sensor plane and dimensions',
        'Sensor gap and focus offset set the physical sensor plane in millimetres. Open Properties > Lens > Format and focus to edit them.\n\nFormat width and Format height set the captured image area. Format in the lens strip offers sensor presets. Moving the sensor changes focus while keeping the lens design. Clipping outside the sensor affects the captured image.',
        'sensor gap offset width height focus properties format',
        ()),
    'distance': Topic(
        'Subject distance',
        'Subject distance sets the distance used for finite-conjugate analysis, in millimetres measured in the optical coordinate system. Set it in Properties > Lens > Format and focus.\n\nEditing focus distance in the lens strip sets subject distance and refocuses by moving the sensor. Infinity analysis uses parallel incident bundles. Configured floating-focus mechanisms may depend on subject distance. Bokeh camera and grid poses move the scene separately and leave this focus setting unchanged.',
        'conjugate focus subject',
        ()),
    'wave': Topic(
        'Wave optics, PSF and MTF',
        "PSF shows point-source intensity, and MTF measures retained contrast against spatial frequency in cycles/mm. Open Properties > Analysis > Wave optics at one field to calculate them.\n\nChoose the field, wavelength, pupil grid and image, then Calculate. To show the analysis in an area, open the Analysis editor's type menu and choose Image quality > Wave optics at one field.\n\nWave propagation uses optical path length and pupil amplitude. Results need supported physical models and convergence checks for the pupil and image window.\n\nAfter an optical change, a slower analysis shows Stale. Use Update to recalculate, or enable Automatic for updates after each change. Automatic is off by default. Preferences > Analysis sets the default for new areas.\n\nWave optics at one field has no Automatic option. After its first calculation, it recalculates after optical changes with its last sampling settings. Use Update to calculate it again.",
        'diffraction airy wavefront aberration',
        ()),
    'coating': Topic(
        'Coatings and absorption',
        'Enabled coatings and wavelength-dependent reflectance change interface reflection and transmission. Select a surface and open Properties > Surface for its coating.\n\nEnabled coating stacks take part in these calculations. Absorption acts over the distance traveled inside materials. Geometry, numerical sampling and physical-model support each need separate checks.\n\nOpen Properties > Physics > Physical models for physical models. Settings tables, including surface reflectance, open inline at the top of the matching Properties tab with Apply and Cancel. If the design changes, Apply is disabled. Choose Reopen to edit the current design.',
        'fresnel absorption wavelength dispersion properties physics inline editor',
        ()),
    'analysis': Topic(
        'Analysis results and checks',
        "Use an Analysis area to inspect one optical analysis at a time. Choose Analysis with the first button in an area's header, then choose the analysis from its type menu.\n\nTypes are grouped under Image quality, Field, System and Tolerance. Set fields, wavelengths, conditions and sampling in Properties > Analysis.\n\nEach calculation uses a captured copy of the document. Results record the field, wavelength, units, sampling, calculation engine and validity checks. The header shows conditions and the Updating, Stale or Failed status. Areas of the same type share one calculation. Clicking a field in one analysis selects it in the others.\n\nSpot, distortion, field curvature, lateral color, transmission, pupil map and ray numbers update after every design change. MTF, PSF and other slower analyses show Stale after a change. Update recalculates them. Automatic recalculates after each change and is off by default. Preferences > Analysis sets the default for new areas. F5 recalculates ray analysis. Shift+F5 updates every analysis in the workspace.\n\nAnalyze menu commands show a report in an open Analysis area of that type, or in a report window if no matching area is open. Sampling convergence and independent scientific accuracy need separate verification. Recalculate stale results before exporting current measurements. Export in the Analysis header saves the numbers shown as JSON with their design revision and reported limits.\n\nThe global History window contains Runs for reproducible analysis runs, Pinned for the dashboard, Sweeps, Compare designs and Storage. The global Export window contains Reports for configuration reports and sampled PSF and MTF tables.",
        'rays numerical report validity analysis editor area properties history global window export compare automatic stale',
        ()),
    'blender': Topic(
        'Blender preview pause',
        'Automatic previews pause while the authenticated, connected Blender lens camera uses Rendered viewport. The last image stays visible.\n\nSolid/Material Preview, disconnecting or expired viewport status resumes local previews. Lens editing and explicitly requested analysis remain available.\n\nOpen the global Blender window from the lens strip for connection status, port, session token and setup steps. Show and Copy are available for the token.',
        'bridge live viewport lease global window',
        ()),
    'jitter_goals': Topic(
        'Set Jitter goals',
        'A goal is a measured result you want, such as a smaller spot or less distortion. Open the Goals tab in Jitter search.\n\nThe goal list shows artist goals first, such as Sharper center, Sharper corners and Less distortion. Each adds its engineering goal. Every goal type is also listed under Other goals. Choose one and click Add goal. Remove selected removes the selected goals.\n\nIn the table, Target / range is the value to reach. Relation is Equal to, At least, At most or Within range. Tolerance is how much error counts as one unit, in the metric\'s units; a smaller tolerance makes the goal stricter. Weight sets how much the goal counts, and 0 turns it off. Reduction chooses Mean, the average over the selected conditions, or Worst, the largest error.\n\nMerit is the combined score of all goals. Lower is better. Compare merit only between runs with the same goals and conditions.\n\nConditions… limits the selected goal to chosen fields, wavelengths, distances, zoom positions or light directions. Leave a box empty to use every condition. The same dialog holds the metric settings, such as MTF frequency, pupil samples or a reference image.\n\nRMS and circle radius use mm. Polychromatic RMS keeps the wavelengths in shared sensor coordinates. Geometric coma is a third-moment estimate of the spot. Fitted wavefront coma is a separate metric, reported in waves. Wave and MTF goals need enough pupil samples and image window.\n\nImage matching needs a raw linear NumPy reference, saved with Export image, and fixed image dimensions. Bokeh matching also needs image bounds. Image goals combine the selected wavelengths unless Spectrum is set to one wavelength per condition. Flare goals keep complete reflected paths and the explicit path budget.',
        'jitter optimizer goal metric MTF wavefront circle distortion transmission image target selector tolerance range',
        ()),
    'jitter_variables': Topic(
        'Jitter allowed changes and focus',
        "Allowed changes are the inputs Jitter may vary, each with a lower and upper bound. Open the Allowed changes tab in Jitter search.\n\nAdd selected surfaces adds the radius and following gap of the surfaces selected in Layout. To add another input, choose it in the list and click Add input. Grayed-out inputs cannot vary on their own; their tooltip explains why. Remove selected removes rows. Refresh list reloads the inputs from the current design and keeps your rows and bounds.\n\nSearch range sets how far inputs may move from their current values. The defaults are 10% for radii and glass thickness and 15% for air gaps. New inputs use it. Apply to radii and spacings resets those bounds to the range. A wider range can reach other designs but needs more evaluations. After a run, Run results shows the largest change and how many inputs ended at a bound. If many did, widen the range and run again.\n\nRadii, gaps, apertures and positions use mm. Curvature uses 1/mm, angles use degrees, and coating thickness uses micrometres. Asphere coefficients follow the prescription powers. Glass inputs use a list of catalog choices. Radius and curvature describe the same shape, so only one of them can vary for a surface.\n\nFocus policy: Fixed sensor position keeps the sensor plane in place when gaps change. Permit sensor compensation lets you add sensor inputs; it does not refocus each proposal. Fit selected focus groups across conditions fits the ticked focus groups at each chosen distance and zoom.\n\nAllow structural changes for this run is off by default. When it is on, you can permit inserting, removing or reordering elements and changing surface types, and set element and asphere limits. Cemented and rigid assemblies stay together. Tick surfaces or assemblies under Protect from structural changes to keep them. Configure inserted and converted surface inputs… sets bounds for new elements and newly available shape inputs. A surface that other settings depend on cannot be removed.",
        'jitter parameters radius asphere A11 coating barrel cylinder assembly structural insertion reorder focus sensor bounds material',
        ()),
    'jitter_conditions': Topic(
        'Jitter conditions and scene settings',
        "Jitter measures every combination of the values in the Conditions tab: fields, wavelengths, subject distances, zoom positions, light directions and mechanism controls.\n\nEnter fields as X, Y pairs in degrees separated by semicolons, for example 0, 0; 5, 0. Enter wavelengths in micrometres and distances in mm or infinity, separated by commas. Zoom positions and mechanism controls range from 0 to 1. Light directions are X, Y slopes and are used by flare goals. Keep both field axes for rotated, decentered or anamorphic lenses.\n\nThese conditions do not change the document's scene or exposure. A goal's Conditions… dialog can limit that goal to some of them.\n\nJitter records a fingerprint of imported geometry, textures and reference images. If one changes, the run or checkpoint is rejected. A blocked field or a failed ray aim counts as a failed measurement.",
        'jitter conditions wavelength spectral field xy distance zoom source controls scene fingerprint',
        ()),
    'jitter_constraints': Topic(
        'Jitter constraints and verification',
        'Constraints are design limits that every candidate must meet in every condition. Open the Constraints tab in Jitter search. Bounds and the focus policy also stay enforced throughout the search.\n\nCheck geometry and manufacturing limits applies the minimum pupil throughput, glass edge thickness and air clearance, and the maximum surface slope and asphere departure. If the starting design is steeper than the slope limit, the limit is raised to match it and a note explains the change.\n\nSearch pupil grid sets the ray sampling used while searching. Validation pupil grid sets the sampling for the final CPU check, which measures the best design and the starting design at two pupil densities. Some goals raise both grids to their minimum. Incomplete, infeasible, outdated or unconverged results disable Apply.\n\nUse bundled pretrained guidance lets the bundled model rank proposals for familiar lenses. The approval check for a lens family is called model admission. No family is approved in this release, so the model usually skips. Allow the experimental guidance model is off by default. Learn from measurements during the run fits local models to the measurements so far. Reuse measurements from earlier compatible runs starts those models from earlier measurements of the same setup.\n\nModels only rank proposals; predictions never replace measurements. At least 20% of proposals come from conventional exploration, and guidance must stay within a 10% time allowance. Wave, image, flare and structural goals use measured local learning or conventional search.',
        'jitter constraints feasibility sampling convergence machine learning pretrained experimental trust region model training',
        ()),
    'jitter_results': Topic(
        'Jitter run results, pausing and checkpoints',
        'Run results shows the outcome of the last run. A run stops at its evaluation or time budget: Quick uses 64 evaluations or 15 s, Balanced 256 or 60 s, and Deep 2,048 or 600 s. The final check is part of the budget.\n\nThe candidate list shows the best candidate first, then Pareto alternatives that trade one goal against another. Apply verified candidate replaces your design in one Undo step. It is available only for a verified result while the design, goals, inputs and bounds still match the run. Compare candidate compares the candidate with your design. Use as new start opens the selected candidate, verified or not, as a new unsaved document with these settings. Choose a budget and click Start new run to measure it again. Your original document and its Undo history stay as they were. Export results… saves the measurements as JSON.\n\nThe Search history tab lists each evaluation. Measured objectives shows each goal\'s value. Validation and provenance shows the largest change, the inputs that ended at a bound, the CPU check and the full record, including the model source and why guidance was skipped.\n\nSearch merit uses the search sampling. The CPU check measures the candidate and your starting design again at two finer pupil grids. If they disagree, Jitter refines the grid automatically, up to 129, within the same budget and with the original convergence tolerance. If it still cannot confirm the result, Run results names the metric and its measured and allowed change, or the rejected measurement. Elapsed time includes ranking proposals and validation.\n\nPause run saves a checkpoint, and Resume run continues it. Saved runs… lists the latest save of each run with its design, date, verification and remaining time. Resume run there opens the original design if needed and needs the same assets, settings and calculation engine. A run that finished verified, used up its budget or was made with an older engine can still supply a candidate through Use candidate as new start. Browse… opens a checkpoint or exported result file. Each new run keeps its own checkpoint and results.\n\nA preset stores settings only; a checkpoint stores a partly finished run. Seed 42 fixes the random proposals, but timing can still change the result. Resume keeps the measured costs, the remaining budget and the learning snapshot. Stored measurements are reused only with the same engine, inputs and bounds, conditions, goals, assets and sampling. Turn off reuse for a comparison that starts without them.',
        'jitter run result apply undo cancel resume checkpoint preset Pareto seed provenance budget local learning',
        ()),
    'sampling': Topic(
        'Final sampling and timings',
        'Choose Final in the Image editor header for a more closely resolved image. Flare and Lights each calculate one complete frame across all wavelengths. Their progress stays busy until the frame is ready. Stop cancels pending work and leaves the previous completed display visible.\n\nFor imported subjects, Properties > Render > Final sampling sets the sample budget. The renderer balances the samples across wavelengths. Increasing the budget reduces sampling noise.\n\nComplete-frame rendering integrates finite footprints over physical pixel areas. The report records its quality settings, rays, integration limits, unknown outcomes and backend. A complete frame may still report unresolved integration; completion alone is not physical qualification.\n\nUnchanged validated frames can be reused from a bounded cache. Enabled physical data is checked before reuse. Changing a computational input calculates a new frame; display exposure only changes presentation. If a GPU frame fails, the previous image stays visible. Check the GPU error and use Restart image to retry.\n\nLinear exports retain the raw values. Optional display denoising and firefly cleanup do not establish accuracy and do not alter those exports. Use raw comparisons, numerical convergence and independent references when assessing a prescription.',
        'render speed noise firefly PDF MIS variance timing resident CUDA GPU memory pupil sampling final properties image editor',
        ()),
    'render_settings': Topic(
        'Render resolution and samples',
        'Output resolution sets the saved image size, while Preview scale sets live preview size. Open Properties > Render to change them.\n\nRender settings in the Image header and the size summary below the image open the same tab. Changes apply at once. Choose a resolution preset or enter width or height in pixels. The other dimension follows the physical sensor aspect ratio. No cropping or stretching is applied.\n\nPreview scale leaves export resolution unchanged. Factory settings use a 1,280-pixel longest side and 50% preview scale. A 36 by 24 mm sensor renders at 1,280 by 853 pixels and previews at 640 by 427.\n\nFlare and Lights each render one complete frame. During edits, a smaller draft follows the lens and light. Releasing the control renders the selected quality at the configured preview size. Sample and pass controls are hidden where they do not change the calculation. For imported subjects, the Final sample budget rounds up to complete every wavelength.\n\nSubject contains the image scene, chart scale, Fit focus chart and Import subject. Lighting and Imported subject have their own sections. Output contains resolution and dimensions. Preview contains scale. CUDA handles lens and flare transport. OptiX handles visibility and shadows. The analysis device setting has no effect on image rendering.\n\nExport image completes a captured Final render at output resolution. Save preview image saves the current completed preview at its actual pixel size. A stale or unresolved complete-frame result cannot be saved as a resolved preview. Queue entries capture the document and settings when they are added. The queue shows one frame for complete-frame subjects instead of an obsolete sample budget.\n\nPNG uses display exposure. Linear EXR and NumPy keep raw values. Desqueeze saved images is optional and changes the final width. Numerical completion and calibrated physical/color qualification remain separate.',
        'render settings resolution output export pixels width height size samples preview scale final properties global window',
        (('Image modes and quality', 'help:preview'), ('Sampling details', 'help:sampling'), ('Startup defaults', 'help:startup_file'))),
    'startup_file': Topic(
        'Save and reset the startup file',
        'Save startup file keeps a template for later launches, New design and new tabs. Arrange the active design and workspaces, then choose File > Defaults > Save startup file.\n\nThe template includes the active project, scene assets, render settings and workspace layouts. Later launches and new designs load a clean, untitled copy.\n\nLoad startup file replaces the active design with the template. Restore factory startup removes the saved override and loads factory defaults now and on future launches. Unsaved changes receive the usual Save, Discard or Cancel prompt. Other tabs, library entries and readability preferences remain available.\n\nThe template leaves out calculations, render results, job queues, save paths and undo history. Saving replaces the previous template only after the new file is complete. If the template cannot be read, Lens Studio reports the problem and loads factory defaults.',
        'startup file defaults save load reset factory template new design workspace',
        (('Render settings', 'help:render_settings'), ('Startup recovery', 'help:startup'))),
}

_VISUALS={
 'workspace-map':('welcome','learning_path','workspace_basics','startup_file'),
 'navigation':('navigation',),
 'z-movement':('z_lock',),
 'scene-navigation':('bokeh_scene',),
 'glass-display':('fake_glass',),
 'precision':('precision',),
 'optical-train':('radius','aperture','distance','coating','glossary'),
 'zoom-configurations':('zoom',),
 'focus-planes':('bokeh','focal_surface','sensor'),
 'preview-modes':('preview','sampling','render_settings','image_troubleshooting'),
 'flare-paths':('flare','light'),
 'jitter-workflow':('jitter','jitter_goals','jitter_variables','jitter_troubleshooting'),
 'jitter-conditions':('jitter_conditions',),
 'jitter-validation':('jitter_constraints','jitter_results'),
 'linear-exports':('desqueeze','cleanup'),
 'analysis-results':('analysis','reading_results'),
 'blender-pause':('blender',),
 'startup-recovery':('startup','troubleshooting'),
 'wave-optics':('wave',),
}
_CAPTIONS={
 'workspace-map':'The six workspaces share one document: Layout, Design, Look, Analyze, Optimize and Tolerance.',
 'navigation':'Middle-drag orbits, Shift+middle-drag pans, and the wheel zooms. F frames the selection; Home frames all.',
 'z-movement':'Z lock keeps physical lens movement on the optical axis. Camera navigation moves the view.',
 'scene-navigation':'Moving the physical camera or light grid changes the scene. Image inspection changes the displayed view.',
 'glass-display':'Each shading style shows the same surfaces. Fake glass changes their appearance and leaves optical materials unchanged.',
 'precision':'Type an exact value or drag the number. Hold Shift for finer changes. Units stay with the control.',
 'optical-train':'Sizes and spacing are illustrative. Materials and geometry affect light transport. Display shading leaves transport unchanged.',
 'zoom-configurations':'Illustration of configured group motion. Zoom changes the optical setting. Zooming the view changes its display.',
 'focus-planes':'Illustrative ray cone: a sensor away from best focus receives a larger footprint. Use measured analysis for actual focus planes.',
 'preview-modes':'Chart, Depth, Lights, Flare and Bokeh are Image modes. Fast and Final set image quality. Each reports its sampling and physical limits.',
 'flare-paths':'This illustrative order-2 path has two reflections. Flare calculations keep every complete enabled reflected path.',
 'jitter-workflow':'Set goals, allowed changes, conditions and constraints. Run the search and review independent verification before Apply.',
 'jitter-conditions':'The condition grid sets every operating combination the search evaluates.',
 'jitter-validation':'Apply requires a fresh candidate that meets constraints, has converged and is CPU-verified. Predictions guide the search.',
 'linear-exports':'Display exposure, desqueeze and cleanup affect image inspection. Raw sensor data and explicit export options remain separate.',
 'analysis-results':'Reports record calculation conditions. Slower analyses show Stale after optical edits. Use Update or Automatic to recalculate them.',
 'blender-pause':'An authenticated Rendered-viewport connection pauses automatic previews. Disconnecting or changing the viewport resumes them.',
 'startup-recovery':'Installation checks identify the active engines. Retry GPU schedules new checks for the next application launch.',
 'wave-optics':'Pupil, PSF and MTF symbols are illustrative. Numerical plots require supported physics and sampling convergence.',
}
for _name,_keys in _VISUALS.items():
    for _key in _keys:
        TOPICS[_key]=replace(TOPICS[_key],visuals=(Visual(_name+'.png',_CAPTIONS[_name]),))

_STEPS={
 'welcome':('Open Your first lens for a short guided exercise.',
            'For a specific task, search Help using the control name or what you want to do.',
            'For a problem, paste the message into Help search or open Solve a problem.'),
 'learning_path':('Save any work you want to keep. Choose File > New from example…, select a study and choose Create.',
                  'In Layout, use the wheel to zoom. Press Home to frame the whole lens.',
                  'Open Design. Select a surface in the Table or Layout and inspect Properties > Surface.',
                  'In Look, choose Chart and Fast in the Image header. Use Compare > Hold current image before making a change.',
                  'Change one surface radius slightly in Properties. Compare the image, then use Undo to restore the starting lens.',
                  'Open Analyze to inspect spot diagrams and other measurements. Choose Update if a result is Stale.',
                  'Press Ctrl+S to save the editable project. Open Render settings to set image size and use Export image when you need a rendered file.'),
 'workspace_basics':('Choose a workspace tab for the task you want to do.',
                     'Use the first button in an area header to change its editor, or ⋯ to rearrange the areas.',
                     'Select a surface to show its Properties. Use F1 for the control under the pointer.'),
 'troubleshooting':('Read the complete message. Open Activity on the status line and choose Copy if the message appears in its log.',
                    'Paste it into Help search. If you do not have the wording, search a symptom such as blank image, missing surface or disabled Apply.',
                    'Follow the matching explanation and recovery steps, then repeat the original action.',
                    'If it still fails, save the project and export diagnostics from Preferences > Diagnostics. Include the action and message in your report.'),
 'image_troubleshooting':('Read the image status. Wait for an active update, choose Restart image after Stop, or resolve a Blender Rendered-viewport pause.',
                          'Choose Chart for the normal scene image. Use Compare > Stop comparing, then Fit and Auto below the image.',
                          'If a completed image is black, check Subject and Lighting in Properties > Render, then inspect Transmission or Pupil map in an Analysis editor.',
                          'Search the full Failed, Unsupported or Unavailable reason. Keep model limits and do not treat a missing result as zero.',
                          'For an old result, use Restart image, Update bokeh or the Analysis editor’s Update, as appropriate. Check the active document before exporting.'),
 'jitter_troubleshooting':('For a missing surface, choose Allowed changes > Refresh list, remove the outdated input and add the intended current surface again.',
                           'For an unavailable Apply button, read Run results and its verification or constraint reason.',
                           'After changing the document or search settings, choose Start new run before comparing or applying.',
                           'Resume a checkpoint only with its original project and assets. Otherwise, choose Use candidate as new start in Saved runs… or Start new run.'),
 'reading_results':('Read the status and units before the value.',
                     'Check the design, field, wavelength and subject distance used for the calculation.',
                     'Choose Update for a Stale analysis. Read any failure, sampling or convergence reason.',
                     'Compare matching settings and retain the warnings when exporting or reporting a result.'),
 'navigation':('Middle-drag to orbit, Shift+middle-drag to pan, and use the wheel to zoom around the pointer.',
               'Without a middle button, Alt+left drag pans the 2D layout and orbits 3D.',
               'Press F to frame the selection and Home to frame everything.',
               'Open View in the Layout editor header for standard views and shading. Use Ctrl+K or Ctrl+Shift+P for command search.'),
 'precision':('Click a number field and type a value. Units such as mm or in are converted.',
              'Drag horizontally across the field to change it; hold Shift for finer steps.',
              'Press Escape during a drag to cancel it.'),
 'z_lock':('Turn on Z lock in the Layout editor header to keep moves on the optical axis.',
           'Press G to move a selection, then X, Y or Z to constrain an axis.'),
 'fake_glass':('Open View in the Layout editor header and choose Fake glass.', 'Set Glass opacity in the same menu.'),
 'preview':('Choose Chart, Depth, Lights, Flare or Bokeh in the Image editor header.',
            'Choose Fast for interactive estimates or Final for a render that refines over time.',
            'Open Display in the Image editor header for desqueeze, denoise and firefly cleanup.',
            'Open the global Export window and choose Image to save the current preview. Choose EXR or NumPy to keep linear values.'),
 'flare':('Choose Flare in the Image editor header, then open Properties > Flare.',
          'Set the light angles, reflection order and path budget. Properties > Flare shows calculation progress. Stop is on the status line.',
          'Select a reflection path in the list. Use Show selected only, Show all paths or Outline every path to inspect it.'),
 'light':('Set Angle X and Angle Y in Properties > Flare.', 'Drag the light direction dial in the Image editor to set the same angles.'),
 'desqueeze':('Open Display in the Image editor header and choose a desqueeze factor.',
              'In the global Export window, choose Image and turn on Desqueeze saved images.'),
 'cleanup':('Open Display in the Image editor header.', 'Turn on Denoise or Firefly cleanup.'),
 'bokeh':('Choose Bokeh in the Image editor header, then Update bokeh.', 'Set field X and Y in degrees.', 'Increase sampling and compare the shape until it stops changing.'),
 'focal_surface':('Choose Bokeh in the Image editor header, then Focal surface.', 'Compare the best-focus surface with the flat sensor.'),
 'bokeh_scene':('Choose Lights in the Image editor header, then use scene navigation.', 'Middle-drag to rotate, Shift+middle-drag to translate and the wheel to change depth.'),
 'sensor':('Open Properties > Lens > Format and focus.', 'Set Sensor gap, Focus offset, Format width and Format height.'),
 'aperture':('Open Properties > Lens > Aperture for stop settings, or edit f-number in the lens strip.', 'To assign a stop, select a surface in Layout, right-click the canvas and choose Set aperture stop.'),
 'distance':('Set Subject distance in Properties > Lens > Format and focus, or edit focus distance in the lens strip.', 'Use infinity in the analysis conditions in Properties > Analysis for parallel incident bundles.'),
 'zoom':('Open Edit zoom configurations in Properties > Lens > Zoom and mechanisms. Edit inline and choose Apply.', 'Change Zoom position in Properties > Lens > Zoom and mechanisms.'),
 'coating':('Select a surface and open Properties > Surface for its coating. Open Properties > Physics > Physical models for physical models.',),
 'wave':('In Properties > Analysis > Wave optics at one field, choose the field, wavelength, pupil grid and image, then Calculate.', 'After the first calculation, it recalculates after optical changes with its last sampling settings. Use Update to calculate it again. Read the sampling notes before relying on a result.'),
 'analysis':('Set fields, wavelengths, conditions and sampling in Properties > Analysis. Choose the analysis type in an Analysis editor header.',
             'Ray analysis updates after each optical change. F5 recalculates it immediately; Shift+F5 updates every analysis in the workspace.',
             'Slower analyses show Stale after a change. Use Update, or enable Automatic for updates after each change.'),
 'jitter':('Choose Optimize > Jitter search, or open the Jitter search tab in the Optimizer editor.',
           'Set Run budget to Quick for a first try.',
           'Check the Goals and Allowed changes tabs. Add a goal, or select surfaces in Layout and choose Add selected surfaces.',
           'Choose Start new run. Pause run saves progress; Resume run continues with the remaining budget.',
           'When the heading shows Finished · improvement verified, choose Compare candidate, then Apply verified candidate. Undo reverts it in one step.'),
 'jitter_goals':('Choose a goal in the list and click Add goal. Start with an artist goal, or use Other goals.',
                 'Set its target, relation, tolerance and weight.',
                 'Select a goal and choose Conditions… to limit it to fields, wavelengths or distances.'),
 'jitter_variables':('In Allowed changes, use Add selected surfaces for surfaces selected in Layout, or choose an input and Add input.', 'Set its lower and upper bounds, or set Search range and choose Apply to radii and spacings.', 'If the design surfaces changed while Jitter was open, choose Refresh list to update the chooser. Remove outdated rows and add the intended current inputs.'),
 'jitter_conditions':('List fields as X, Y pairs separated by semicolons.', 'List wavelengths, distances and zoom positions separated by commas.'),
 'jitter_results':('Wait for the run to finish, or choose Pause run to save a checkpoint.',
                   'Read the heading and message. Choose Compare candidate to see the result beside your design.',
                   'Choose Apply verified candidate to change the document. Undo restores the previous design.',
                   'To continue a paused run later, choose Saved runs…, select the run and choose Resume run.'),
 'startup':('Open Preferences from the lens strip, then choose Diagnostics to check installation.',
            'After a driver update, open Preferences > Performance, choose Retry GPU on next launch and restart.',
            'Use Preferences > Diagnostics > Export diagnostics… when reporting a problem.'),
 'blender':('Open the global Blender window from the lens strip and follow its setup steps.', 'Previews pause while Blender shows the Rendered viewport.'),
 'sampling':('Choose Final in the Image editor header.', 'Read the progress and integration status. Sampled subjects expose a sample budget; complete-frame subjects calculate once.'),
}
for _key,_steps in _STEPS.items():
    TOPICS[_key]=replace(TOPICS[_key],steps=_steps)

# Contents of the Help window, by task. Command and control topics are found by search and F1.
GROUPS=(
 ('Workspace basics',('welcome','learning_path','workspace_basics','glossary','navigation','precision','z_lock','fake_glass')),
 ('Lens design',('radius','aperture','sensor','distance','zoom','coating')),
 ('Images and flare',('preview','sampling','flare','light','desqueeze','cleanup')),
 ('Bokeh and focal surface',('bokeh','bokeh_scene','focal_surface')),
 ('Understand measurements',('reading_results','analysis','wave')),
 ('Optimization',('jitter','jitter_goals','jitter_variables','jitter_conditions','jitter_constraints','jitter_results')),
 ('Solve a problem',('troubleshooting','image_troubleshooting','jitter_troubleshooting','startup','blender')),
)

CORE_TOPICS=tuple(TOPICS)


def topic_for(text):
    value=text.lower()
    for needle,key in [('blank image','image_troubleshooting'),('black image','image_troubleshooting'),('no image','image_troubleshooting'),('out-of-date image','image_troubleshooting'),('disabled apply','jitter_troubleshooting'),('no improvement','jitter_troubleshooting'),('jitter problem','jitter_troubleshooting'),('missing surface','jitter_troubleshooting'),('referenced surface','jitter_troubleshooting'),('troubleshoot','troubleshooting'),('system message','troubleshooting'),('error message','troubleshooting'),('first lens','learning_path'),('glossary','glossary'),('understand a result','reading_results')]:
        if needle in value:return key
    for needle,key in [('startup file','startup_file'),('factory startup','startup_file'),('defaults','startup_file'),('render settings','render_settings'),('resolution','render_settings'),('export image','render_settings'),('save preview','render_settings'),('jitter','jitter'),('optimizer','jitter'),('optimization','jitter'),('fake glass','fake_glass'),('retry gpu','startup'),('installation','startup'),('workflow guide','welcome'),('search help','welcome'),('desqueeze','desqueeze'),('focal','focal_surface'),('bokeh','bokeh'),('firefl','cleanup'),('denois','cleanup'),('z lock','z_lock'),('zoom','zoom'),('radius','radius'),('aperture','aperture'),('sensor','sensor'),('distance','distance'),('coating','coating'),('wave','wave'),('psf','wave'),('mtf','wave'),('light','light'),('flare','flare'),('blender','blender'),('3d','navigation'),('frame','navigation'),('render','preview'),('preview','preview')]:
        if needle in value:return key
    return 'precision' if any(word in value for word in ('rotation','position','factor','coefficient','spacing','tilt','decenter','conic')) else None
