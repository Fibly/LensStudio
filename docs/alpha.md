# Lens Studio 0.16.0-alpha.1

This Windows x64 alpha is for testing lens design, analysis and GPU previews. Save copies of existing designs. Independently check numerical results before using them to manufacture optics.

## Install and try it

1. Clone the repository or extract the source ZIP. Follow the [Windows build instructions](../README.md#build-from-source). The CPU build works without the NVIDIA SDKs.
2. Start the editor with `./run.ps1`. For image previews and exports, build the GPU libraries locally with `./build-gpu.ps1` before launching.
3. Open **File > New from example…** and choose **Double Gauss study**. Switch **Layout** to **3D** to inspect the elements. Follow the [tester walkthrough](TESTER-QUICKSTART.md) to try editing, saving and exporting.

## What to test

- Change the radius of a surface and compare the focus chart before and after. The new chart includes a central star, line pairs, gray steps and slanted edges.
- Check flare and bokeh after changing the sensor position or switching lenses. Resident adaptive flare and bokeh reconstruction now integrate the variation in power across each triangle.
- Load a project with an unbounded rear aperture and try the focus chart. Switch between workspaces, undo an edit, then reopen the saved file.

## Requirements and limits

Editing and CPU analysis work without a rendering device. Live images and image export require a compatible NVIDIA GPU and driver. The first image can take several seconds while OptiX initializes. If initialization fails, open **Preferences > Performance**. Launch `./.venv/Scripts/python.exe launch.py --cpu` to continue with editing and analysis.

Development testing used an RTX 3090. In Blender 5.2 beta, the bridge rendered five small checkerboard scenes on CPU and OptiX. Other drivers, lower-memory GPUs and production Blender scenes still need independent testing. Fast previews may miss fine detail. Review warnings and compare Final output before drawing conclusions. See [renderer measurements and unresolved checks](render-qualification27-results.md).

## Report a problem

Include the version, Windows build, GPU, driver, example lens, steps, expected result and actual result. **Preferences > Diagnostics > Export diagnostics…** saves a local ZIP. Review it for private file names and project details before sharing. You can keep an earlier build in a separate folder. Preferences and recovery data are shared between builds.
