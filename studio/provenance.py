"""Inspectable engine and dependency identities, without credentials or user data."""

from functools import lru_cache
import hashlib
from importlib import metadata
from pathlib import Path
import json
import platform


@lru_cache(maxsize=24)
def _digest(path: str, size: int, modified_ns: int) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def engine_manifest() -> dict:
    from .runtime import VERSION
    from .optical_layout import ABI_VERSION

    root = Path(__file__).parent
    hashes = {}
    for path in [
        *root.glob("_core*.pyd"),
        *root.glob("_core*.so"),
        root / "lens_gpu.dll",
        root / "lens_scene.dll",
        root / "query.ptx",
    ]:
        if path.is_file():
            stat = path.stat()
            hashes[path.name] = _digest(str(path), stat.st_size, stat.st_mtime_ns)
    versions = {}
    for name in (
        "PySide6",
        "numpy",
        "scipy",
        "OpenEXR",
        "pillow",
        "trimesh",
        "ezdxf",
        "reportlab",
        "cadquery",
    ):
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = "unavailable"
    return {
        "version": VERSION,
        "abi": ABI_VERSION,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "engine_hashes": hashes,
        "dependencies": versions,
        "dependency_versions_sha256": hashlib.sha256(
            json.dumps(versions, sort_keys=True).encode()
        ).hexdigest(),
    }


def calculation_provenance(project, requested, result, *, revision=None) -> dict:
    from .validation import result_qualification
    from .analysis_runs import serial

    return {
        **engine_manifest(),
        "requested_backend": requested,
        "effective_backend": result.get("backend") if isinstance(result, dict) else None,
        "fallback_reason": result.get("fallback_reason") if isinstance(result, dict) else None,
        "completion": "done",
        "qualification": result_qualification(serial(result)),
        "revision": revision,
        "units": {"length": "mm", "wavelength": "um", "angle": "deg"},
        "physics": dict(project.physics),
        "seed": project.tolerancing.get("seed"),
    }
