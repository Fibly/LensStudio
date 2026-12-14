# <img src="docs/images/lens-studio.svg" width="36" align="absmiddle" alt=""> Lens Studio

Design a camera lens, trace rays through the glass, and see how curvature and spacing change the image.

**Windows x64** · **0.16.0-alpha.1** · [Quickstart](docs/quickstart.md) · [Build from source](#build-from-source) · [Release notes](docs/alpha.md) · [User guide](docs/user-guide.md)

![Double Gauss study in Lens Studio. The 3D layout shows rays passing through six elements to the sensor. The focus chart below shows the resulting image.](docs/images/studio-layout.png)

## Get started

[**Quickstart · Your first lens**](docs/quickstart.md) walks you through the Windows source build, a first edit to the Double Gauss study and saving your own `.lens` project. You can follow the whole guide on the CPU.

**Image previews and image exports require a compatible NVIDIA GPU and driver.** This is an experimental build. Save a copy of existing projects before editing them.

To try the view above, choose **File > New from example…**, select **Double Gauss study** and click **Create**. In **Layout**, switch **YZ** to **3D**. Drag with the middle mouse button to orbit.

Press **F1** over a control for help or **Ctrl+K** to find a command. The [tester walkthrough](docs/TESTER-QUICKSTART.md) covers all six workspaces and explains how to report a problem.

<details>
<summary>Inspect the prescription and optical analysis</summary>

**Design** pairs the surface table with the ray diagram. Select a row to edit the corresponding element.

![The Design workspace with the prescription and selected surface](docs/images/design.png)

**Analyze** shows how spot size, contrast and focus vary across the image.

![The Analyze workspace with spot diagrams, MTF, distortion and field curvature](docs/images/analyze.png)

</details>

## Working with a design

- **Layout and Design** support spherical, cylindrical, planar and even-asphere surfaces. Edit the prescription in a table or move, rotate and scale elements in 2D or 3D.
- **Look** shows chart sharpness, depth of field, flare and bokeh. Import a glTF scene for a custom subject. Fast gives an estimate while editing. Final uses finer integration for Flare and Lights.
- **Analyze** measures spot radius, MTF, focal surface and chromatic focus shift. Optional models include thin-film coatings, polarization, absorption and diffraction.
- **Optimize and Tolerance** let you set bounds, run local least squares or [Jitter search](docs/jitter-optimizer.md), and estimate how manufacturing variation affects performance.
- **Export** saves images, prescriptions, STEP or DXF geometry, PDF reports and CSV results. The Blender bridge in `blender_addon/` sends a design to a Lens Sim camera.

See [supported features and limits](docs/capabilities.md), the [project format](docs/native-format.md) and [messages and troubleshooting](docs/message-reference.md).

## Build from source

Use PowerShell in the repository root with **64-bit Python 3.13**, **CMake 3.25 or newer** and **Visual Studio 2022 with the C++ build tools**.

```powershell
py -3.13 -m venv .venv
./.venv/Scripts/python.exe -m pip install -r requirements.lock
./build.ps1
```

For image rendering, install the **CUDA 12.8 toolkit** and **OptiX SDK 9.1** under NVIDIA's terms, then run `./build-gpu.ps1`. This builds the GPU libraries and compiles `native/query.cu` locally. If the SDK is outside the standard install location, set `OPTIX_ROOT` to the directory containing `include/optix.h`.

Launch the editor with `./run.ps1`. For CPU-only diagnosis, run `./.venv/Scripts/python.exe launch.py --cpu`. If an image fails to render, check **Preferences > Performance** and the message below the preview.

### Run an analysis or test the build

```powershell
./.venv/Scripts/python.exe -m studio.cli --example "Double Gauss study" --analyze
./.venv/Scripts/python.exe -m pytest tests -q
```

For CPU-only tests, set `$env:LENSSTUDIO_BACKEND = "cpu"` in a fresh PowerShell session. This skips tests marked for CUDA or OptiX. Use a separate session for GPU checks.

## Source and measurements

The Python application in `studio/` uses PySide6, NumPy and SciPy. The `native/` folder contains the C++ optics core, CUDA renderer and OptiX scene support. The `scripts/` folder contains benchmarks and packaging checks. Run `./package.ps1` to build a new candidate under `dist/`.

The [renderer report](docs/render-qualification27-results.md) covers image comparisons, timing and known limits on an RTX 3090. The [release checklist](docs/development.md) tracks the additional checks required for other hardware, clean installs and Blender workflows.

## License

Lens Studio is licensed under the [GNU GPL, version 3 or later](LICENSE), with [additional permission to link CUDA and OptiX](NOTICE.md). The Blender bridge is GPL-3.0-or-later. Third-party libraries retain their own terms. See [dependency notices and source downloads](NOTICE.md).
