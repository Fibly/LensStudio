# Illustrated Help and workflow guide

The current 0.14 tester candidate includes 19 offline diagrams across all
32 core Help topics, plus screenshots of the real Overview, Design,
Analyze and imaging-condition interfaces. Contextual control and command topics
inherit the relevant illustration. The SVG sources remain editable; the native
Help browser uses bundled PNGs and does not require a network connection.

Search help starts with a visual tour. Its topics cover navigation and precision,
optical surfaces and configured zoom, focus and bokeh, preview modes, reflected
flare paths, Jitter conditions/verification, raw exports, wave optics, analysis,
Blender preview coordination, render resolution, startup defaults and recovery. Explanatory optics diagrams
are identified as schematics; their shapes and curves are not measured results.

Images fit the Help window without distortion and open at full size when clicked.
F1 routes to the exact control topic. Linked local guide chapters render as
Markdown, retain their relative images, and provide Back and Guide home navigation.
The Help menu groups its guides separately from installation checks and Retry GPU.

The user guide now describes the 0.13 Jitter workbench, all twelve even-asphere
terms and complete shape-preserving flare. It retains raw-export distinctions and
the absence of admitted pretrained families. The separate performance and release
limits in [the current results](performance14-results.md) remain applicable.

## Earlier Help verification

The 110 affected tests pass, including image availability/context inheritance,
exact-topic selection, resizing/aspect ratio, nested Markdown image resolution
diagram label bounds and an actual click that opens a fitted image at full size.
Ruff and configured mypy checks pass. Native validation
opens every core topic, checks images at normal and narrow widths, follows related
Help links, expands an illustration, navigates a linked guide chapter and returns
with Back. It confirms that these actions leave the document unchanged.

The source-matched candidate at `dist/help15-20261010b/LensStudio` passes all
30 topic checks with 19 bundled diagrams, normal/narrow layouts, related-topic
navigation, illustration expansion, linked Markdown and Back, and document
preservation. Normal cold and warm packaged startup both pass with owned workers
and supervisors exiting with code zero.

Evidence is retained in `.test-tmp/help15`: `tests-delivered.log`,
`ruff-delivered.log`, `mypy.log`, `packaged/help.json`, `packaged-startup/report.json`,
native captures, `packaged-source.json` and `final-summary.json`.
These checks cover Help and interface behavior only.
Earlier packages and their evidence are preserved.

Regenerate the diagrams and real workspace screenshots from the repository root:

```powershell
.venv/Scripts/python.exe scripts/generate_help_visuals.py
.venv/Scripts/python.exe scripts/capture_doc_screenshots.py --output docs/images
.venv/Scripts/python.exe launch.py --cpu --help15-validate <fresh-output>
```

The last command runs the owned Help checks with an isolated settings directory;
also set `LOCALAPPDATA` to a workspace-owned directory when capturing or validating.
