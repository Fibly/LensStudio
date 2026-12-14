# Lens Studio licensing and source

Copyright © 2026 Lens Studio contributors

Lens Studio is free software. You can redistribute it and modify it under the terms of the GNU General Public License as published by the Free Software Foundation, either version 3 of the License or, at your option, any later version.

Lens Studio is distributed in the hope that it will be useful, but without any warranty, including the implied warranties of merchantability or fitness for a particular purpose. See the [GNU General Public License](LICENSE) for details.

The project's original code, documentation, example designs and generated focus target use GPL-3.0-or-later. The Blender bridge also uses GPL-3.0-or-later. Third-party works keep their own licenses.

## Additional permission under GNU GPL version 3 section 7

For the Lens Studio code to which the copyright holders grant this permission, you may link or combine that code with NVIDIA CUDA and NVIDIA OptiX components, including their runtime libraries and SDK headers, and convey the resulting work. This permission applies only to those combinations. It does not change the license of any NVIDIA component, grant rights in other third-party code or remove the requirement to provide the corresponding source of Lens Studio. The Blender bridge does not need or use this permission.

## Source and build instructions

The source alpha omits compiled CUDA and OptiX components. Build them locally with your own SDK installations. The linking permission above does not authorize distribution of NVIDIA software. Before sharing a Windows binary, review the [OptiX distribution conditions](https://github.com/NVIDIA/optix-dev/blob/main/LICENSE.txt) in section 1.1(ii), including the requirement for an enforceable agreement with recipients, and the [CUDA distribution requirements](https://docs.nvidia.com/cuda/archive/12.8.1/eula/index.html).

The Windows distribution includes the corresponding Lens Studio source in `source/LensStudio-source.zip`, including the build scripts and the source of the Blender bridge. Extract it to a writable directory and follow **Build from source** in the [README](README.md). Use `requirements.lock` for exact Python package versions. The GPU build uses separately installed SDKs. The SDKs and NVIDIA driver are not part of this source archive.

## Third-party software

The Windows package includes a dependency inventory and individual notices in `third-party-notices/`. The inventory also names build tools in the packaging environment. It does not imply every listed tool is shipped.

- The application uses Qt 6.11.2, PySide6 and Shiboken 6.11.2 from the unmodified Qt for Python wheels. The Qt libraries and bindings are dynamically loaded. Their open-source terms include [LGPLv3](COPYING.LESSER) and [GPLv3](LICENSE). You may replace compatible shared libraries and debug those changes. Use the [Qt 6.11.2 sources](https://download.qt.io/archive/qt/6.11/6.11.2/single/) and [Qt for Python 6.11.2 sources](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.11.2-src/) to rebuild them. See [Qt module and third-party attributions](https://doc.qt.io/qt-6.11/licenses-used-in-qt.html) and [Qt for Python notices](https://doc.qt.io/qtforpython-6.11/licenses.html).
- STEP support uses CadQuery and [OCP](https://github.com/CadQuery/OCP). [Open CASCADE Technology](https://github.com/Open-Cascade-SAS/OCCT/tree/V7_9_3) uses [LGPL 2.1](licenses/LGPL-2.1.txt) with the [Open CASCADE exception](licenses/OCCT_LGPL_EXCEPTION.txt).
- The frozen runtime includes Python and the PyInstaller bootloader under their own terms. The [Python sources](https://www.python.org/downloads/source/) and [PyInstaller sources](https://github.com/pyinstaller/pyinstaller) are available upstream.
- The NVIDIA driver is supplied by the system. CUDA runtime components and OptiX interfaces remain subject to NVIDIA's terms. See the SDK notices in the Windows package and NVIDIA's [CUDA license](https://docs.nvidia.com/cuda/archive/12.8.1/eula/index.html) and [OptiX SDK terms](https://github.com/NVIDIA/optix-dev/blob/main/LICENSE.txt).
