"""Computational identities exclude history and presentation-only metadata."""

import copy
from dataclasses import asdict, fields
import hashlib
import json
from .model import Project
from typing import Any

DISPLAY_PREVIEW_KEYS = frozenset({"exposure","desqueeze","display_denoise","display_fireflies"})
METADATA_FIELDS = frozenset({"name", "snapshots", "provenance", "adapters"})
DATA_METADATA_KEYS = frozenset(
    {"metadata", "provenance", "spectral_source", "spectral_sources", "absorption_source", "source_url"}
)


def _computational_data(value):
    if isinstance(value, dict):
        return {
            key: _computational_data(child) for key, child in value.items() if key not in DATA_METADATA_KEYS
        }
    if isinstance(value, list):
        return [_computational_data(child) for child in value]
    return copy.deepcopy(value)


def computational_document(project: Project, *, scene: bool = False) -> dict:
    document: dict[str, Any] = {"schema": 4}
    for field in fields(project):
        name = field.name
        if name in METADATA_FIELDS or name == "preview":
            continue
        if name == "surfaces":
            document[name] = [asdict(s) for s in project.surfaces]
        elif name == "materials":
            document[name] = {
                k: {
                    f.name: copy.deepcopy(getattr(m, f.name))
                    for f in fields(m)
                    if f.name not in ("metadata", "catalog")
                }
                for k, m in project.materials.items()
            }
        else:
            document[name] = _computational_data(getattr(project, name))
    document["preview"] = (
        {k: copy.deepcopy(v) for k, v in project.preview.items() if k not in DISPLAY_PREVIEW_KEYS}
        if scene
        else {"distance": project.preview["distance"]}
    )
    # Housing visibility changes presentation; its physical dimensions are retained.
    document.get("barrel", {}).pop("visible", None)
    return document


def calculation_project(project: Project) -> Project:
    """The project a renderer sees: computational fields only, without the
    fingerprints, hashing and JSON round trip of a full snapshot."""
    document = computational_document(project, scene=True)
    document["name"] = project.name
    return Project.from_dict(document)


def fingerprint(value: dict) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


def optical_fingerprint(project: Project) -> str:
    return fingerprint(computational_document(project))


def scene_fingerprint(project: Project) -> str:
    return fingerprint(computational_document(project, scene=True))
