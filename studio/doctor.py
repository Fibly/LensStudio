"""Local installation diagnostics; no remote uploads or persisted credentials."""

import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
from .contracts import EngineCapabilities


def diagnose() -> dict:
    from .optical_layout import ABI_VERSION
    from .provenance import engine_manifest
    from .runtime import user_directory

    report = engine_manifest()
    report.update(checks={}, fallback_causes=[], hardware={})
    checks = report["checks"]
    root = Path(__file__).parent
    cpu = cuda = optix = False
    try:
        from . import _core

        cpu = _core.ABI_VERSION == ABI_VERSION
        checks["cpu"] = {"compatible": cpu, "abi": _core.ABI_VERSION}
    except (ImportError, OSError, RuntimeError) as error:
        checks["cpu"] = {"compatible": False, "reason": str(error)}
    try:
        from .render import GPU
        from .model import example

        device = GPU(interactive=False)
        try:
            from .frame import prepare, render_frame
            _, probe = render_frame(prepare(example(), 8, 8, 'draft'), device)
            cuda = True
            checks["cuda"] = {"compatible": True, "probe": "8x8 " + probe["backend"] + " frame"}
        finally:
            device.close()
    except (OSError, RuntimeError, AttributeError) as error:
        checks["cuda"] = {"compatible": False, "reason": str(error)}
        report["fallback_causes"].append(str(error))
    try:
        library = ctypes.CDLL(str(root / "lens_gpu.dll"))
        library.scene_abi_version.restype = ctypes.c_int
        optix = (
            library.scene_abi_version() == ABI_VERSION
            and f"LensStudio ABI {ABI_VERSION} device-frame-v1" in (root / "query.ptx").read_text(encoding='utf-8')
        )
        checks["optix"] = {
            "compatible": optix,
            "abi": library.scene_abi_version(),
            "runtime_scene_probe": "passed" if cuda else "unavailable",
        }
    except (OSError, AttributeError) as error:
        checks["optix"] = {"compatible": False, "reason": str(error)}
    try:
        directory = user_directory()
        with tempfile.TemporaryFile(dir=directory) as stream:
            stream.write(b"doctor")
            stream.flush()
            os.fsync(stream.fileno())
        checks["state"] = {"writable": True, "path": str(directory)}
    except OSError as error:
        checks["state"] = {"writable": False, "reason": str(error)}
    checks["dependencies"] = {
        name: {"version": version, "available": version != "unavailable"}
        for name, version in report["dependencies"].items()
    }
    if shutil.which("nvidia-smi"):
        try:
            result = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            report["hardware"]["nvidia"] = (
                result.stdout.strip() if result.returncode == 0 else "GPU information unavailable"
            )
        except (OSError, subprocess.TimeoutExpired):
            report["hardware"]["nvidia"] = "GPU information unavailable"
    report["capabilities"] = vars(
        EngineCapabilities(
            cpu,
            cuda,
            optix,
            ABI_VERSION,
            tuple(report["fallback_causes"]),
            tuple(report["engine_hashes"].items()),
        )
    )
    from .services.resources import BUDGET

    report["worker_budget"] = {
        "background_calculations": BUDGET.workers,
        "preview_lane": 1,
        "native_CPU_threads_per_batch_maximum": 4,
        "policy": "IO is independent; preview batches have a reserved lane. Background calculations share the process budget.",
    }
    report["healthy"] = (
        cpu
        and checks["state"]["writable"]
        and all(row["available"] for row in checks["dependencies"].values())
    )
    return report
