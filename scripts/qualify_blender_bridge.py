"""Isolated real-Blender companion tests; originals and user preferences untouched."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import shutil
import hashlib

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
parser = argparse.ArgumentParser()
parser.add_argument("--output", type=Path, required=True)
parser.add_argument("--blender", type=Path)
parser.add_argument("--lens-sim", type=Path)
args = parser.parse_args()
output = args.output.resolve()
output.mkdir(parents=True, exist_ok=True)
discovered = args.blender or os.environ.get("BLENDER_EXECUTABLE") or shutil.which("blender")
if not discovered:
    raise RuntimeError("Supply --blender or BLENDER_EXECUTABLE for controlled companion qualification")
exe = Path(discovered).resolve()
if not exe.is_file():
    raise RuntimeError("The selected Blender executable is unavailable")
addons = args.lens_sim or os.environ.get("BLENDER_LENS_SIM_PATH")
if addons is None:
    installed = (
        Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        / "Blender Foundation"
        / "Blender"
    )
    found = sorted(installed.glob("*/extensions/user_default/lens_sim/__init__.py"))
    if found:
        addons = found[-1].parent
if addons is None:
    raise RuntimeError("Supply --lens-sim or BLENDER_LENS_SIM_PATH for the installed companion dependency")
addons = Path(addons).resolve()
addons = addons.parent if addons.name == "lens_sim" else addons
if not (addons / "lens_sim" / "__init__.py").is_file():
    raise RuntimeError("The selected directory does not contain Lens Sim")


def addon_hashes():
    return {
        p.relative_to(addons).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (addons / "lens_sim").rglob("*")
        if p.is_file() and p.suffix in (".py", ".osl") and "__pycache__" not in p.parts
    }


original_addon = addon_hashes()
from studio.model import example, Surface
from studio.optics import autofocus
from studio.bridge import payload
from PIL import Image
import numpy as np

results = []
for case, name in [
    ("sphere", "Studio singlet"),
    ("cylinder", "Anamorphic study"),
    ("asphere", "Studio singlet"),
    ("doublet", "Achromatic doublet"),
    ("stop", "Zoom study"),
]:
    directory = output / case
    directory.mkdir(exist_ok=True)
    p = example(name)
    if case == "asphere":
        p.surfaces[0].kind = "asphere"
        p.surfaces[0].coefficients[0] = 1e-6
    if case == "stop":
        p.surfaces[1].thickness = 7
        p.surfaces.insert(2, Surface(0, 8, 3, "Air", "stop"))
    p = autofocus(p, 3000)
    values = payload(p)
    (directory / "state.json").write_text(
        json.dumps(
            {
                "protocol": 1,
                "revision": 1,
                "surface_count": sum(k.startswith("r") and k[1:].isdigit() for k in values),
                "values": values,
            }
        )
    )
    env = os.environ.copy()
    env.update(
        APPDATA=str(directory / "appdata"),
        LOCALAPPDATA=str(directory / "local"),
        BLENDER_USER_CONFIG=str(directory / "config"),
        BLENDER_USER_SCRIPTS=str(directory / "scripts"),
        OPTIX_CACHE_PATH=str(output / "optix-cache"),
        LENSSTUDIO_BRIDGE_PROBE=str(directory),
        LENSSTUDIO_LENS_SIM_ROOT=str(addons),
    )
    for key in ("APPDATA", "LOCALAPPDATA", "BLENDER_USER_CONFIG", "BLENDER_USER_SCRIPTS"):
        Path(env[key]).mkdir(parents=True, exist_ok=True)
    run = subprocess.run(
        [
            str(exe),
            "--background",
            "--factory-startup",
            "--python",
            str(root / "scripts/blender_bridge_probe.py"),
        ],
        env=env,
        cwd=root,
        capture_output=True,
        text=True,
        timeout=180,
    )
    (directory / "blender.log").write_text(run.stdout + run.stderr, encoding="utf8")
    if run.returncode:
        raise RuntimeError("Blender bridge failed for " + case + "; inspect " + str(directory))
    report = json.loads((directory / "report.json").read_text())
    for device in ("CPU", "OPTIX"):
        image = np.asarray(Image.open(directory / (device + ".png")))[:, :, :3]
        report[device + "_image_std"] = float(image.std())
        assert image.std() > 10
    results.append({"case": case, **report})
    (directory / "report.json").write_text(json.dumps(report, indent=2))
    print(case, "CPU/OPTIX bridge render passed", flush=True)
assert addon_hashes() == original_addon, "Installed Lens Sim source changed during controlled qualification"
(output / "report.json").write_text(
    json.dumps(
        {
            "passed": True,
            "executable": str(exe),
            "lens_sim_root": str(addons),
            "lens_sim_source_unchanged": True,
            "lens_sim_source_hashes": original_addon,
            "method": "Factory-startup background Blender, isolated APPDATA/LOCALAPPDATA/config/scripts/cache, actual installed Lens Sim API/OSL compilation, five original optical fixtures rendered on CPU and OptiX. No preferences or existing scenes saved.",
            "cases": results,
        },
        indent=2,
    )
)
