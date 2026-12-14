# Quickstart · Your first lens

How does the shape of one piece of glass affect a whole lens? Open the **Double Gauss study**, make its front surface a little flatter and watch the focal length change. Then save your own editable copy.

The whole exercise works on the CPU. **If Lens Studio is already open, start at step 1.**

## First launch on Windows

This alpha comes as source code. On 64-bit Windows, install **64-bit Python 3.13** with the `py` launcher, **CMake 3.25 or newer** and **Visual Studio 2022 Build Tools** with **Desktop development with C++** and a Windows SDK.

On the [Lens Studio repository](https://github.com/Fibly/LensStudio), choose **Code > Download ZIP**. Extract the ZIP and open the folder containing `build.ps1` and `requirements.lock`. In File Explorer, type `powershell` in the address bar and press **Enter**.

Run these commands one at a time. Wait for each to finish before starting the next.

```powershell
py -3.13 -m venv .venv
./.venv/Scripts/python -m pip install -r requirements.lock
./build.ps1
./run.ps1
```

Next time, just run `./run.ps1` from the same folder. If PowerShell can't find `py` or `cmake`, check that the corresponding tool is installed and on your PATH, then open a new PowerShell window.

## 1. Open the example

1. If you have a design open that you want to keep, choose **File > Open new tab** first. Creating an example replaces the current tab.
2. Choose **File > New from example…**, select **Double Gauss study** and click **Create**.
3. Switch to **Design**. Find **Focal length** at the top of the window. It should read **146.6 mm**.

![Design before the edit. The first row of the table below the ray diagram shows a radius of 55 mm.](images/design.png)

[View the full-size screenshot](images/design.png). The chart on the right is a GPU preview. If you see **GPU unavailable**, you can still use the ray diagram, table and analysis tools.

## 2. Change the front surface

Each row in **Table** describes one surface. Row **1** is the front of the first piece of glass.

1. In row **1**, double-click **55** under **Radius · mm**. Leave **Clear radius · mm** at **9**. That column controls the size of the opening.
2. Replace the value with `60` and press **Enter**.
3. Check **Focal length** again. It should now read **166.5 mm**.

A larger radius makes this surface flatter. It bends the incoming rays less, so the focal length of the whole lens increases.

To see the difference again, press **Ctrl+Z**. Check that the focal length returns to **146.6 mm**, then repeat the edit to **60**.

## 3. Inspect the rays

Switch to **Analyze**. If the results say **Stale**, choose **Update**. Each spot diagram shows where rays from a single point in the scene land on the sensor. Compare the center and edge of the image. At the same scale, a tighter cluster means those rays meet more closely.

## 4. Save and reopen

Press **Ctrl+S** and save the project as `My first lens.lens`. Press **Ctrl+O**, open that file and return to **Design**. Check that row **1** still reads **60** and the focal length is **166.5 mm**.

Use **File > Save project as…** to try another variation while keeping this one.

## Where to go next

- **Explore the glass.** In **Layout**, switch **YZ** to **3D**. Drag with the middle mouse button to orbit. Press **Home** to bring the lens back into view.
- **Compare images.** With GPU rendering enabled, open **Look**, choose **Chart** and **Fast**, then select **Compare > Hold current image**. Change the radius back to **55** in **Design** and return to **Look** to compare the views.
- **Find help.** Point at a control and press **F1**, or press **Ctrl+K** to find a command. See the [user guide](user-guide.md), [optics glossary](glossary.md) and [troubleshooting guide](message-reference.md).

## Optional GPU setup

Image previews and image exports require a compatible NVIDIA GPU and driver. To add them to the source build, close Lens Studio and install **CUDA Toolkit 12.8** and **OptiX SDK 9.1**. Run `./build-gpu.ps1` from the same folder as before, then launch with `./run.ps1`.

The first image can take several seconds. If the preview stays blank, check **Preferences > Performance** and the message below the preview.
