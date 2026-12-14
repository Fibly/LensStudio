"""Typed immutable boundaries between documents, services and task workers."""

from dataclasses import dataclass, field
from enum import Enum
import json
from typing import Any
from .model import Project


class Completion(str, Enum):
    DONE = "done"
    FAILED = "failed"
    CANCELLED = "cancelled"


class Freshness(str, Enum):
    CURRENT = "current"
    STALE = "stale"


@dataclass(frozen=True)
class ProjectSnapshot:
    session_id: str
    revision: int
    document: bytes
    optical_fingerprint: str
    scene_fingerprint: str
    calculation_document: bytes = b""

    def project(self, *, calculation: bool = False) -> Project:
        return Project.from_dict(
            json.loads(
                self.calculation_document if calculation and self.calculation_document else self.document
            )
        )


@dataclass(frozen=True)
class ParameterRef:
    property: str
    surface_uid: str | None = None
    assembly: str | None = None
    material: str | None = None
    axis: int | None = None
    control: str | None = None
    group: str | None = None
    configuration: int | None = None

    def to_dict(self) -> dict:
        return {key: value for key, value in vars(self).items() if value is not None}


@dataclass(frozen=True)
class EngineCapabilities:
    cpu: bool
    cuda: bool
    optix: bool
    abi: int
    fallback_reasons: tuple[str, ...] = ()
    hashes: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class TaskRequest:
    identity: str
    kind: str
    snapshot: ProjectSnapshot
    settings_json: bytes = b"{}"
    requested_backend: str = "auto"

    @property
    def settings(self) -> dict:
        return json.loads(self.settings_json)


@dataclass(frozen=True)
class TaskProgress:
    identity: str
    revision: int
    completed: int
    total: int | None
    message: str


@dataclass(frozen=True)
class TaskResult:
    request: TaskRequest
    completion: Completion
    data: Any = None
    qualified: bool | None = None
    effective_backend: str | None = None
    fallback_reason: str | None = None
    provenance: dict = field(default_factory=dict)
    error: str | None = None

    def freshness(self, snapshot: ProjectSnapshot) -> Freshness:
        current = self.request.snapshot
        return (
            Freshness.CURRENT
            if (
                current.session_id == snapshot.session_id
                and current.optical_fingerprint == snapshot.optical_fingerprint
            )
            else Freshness.STALE
        )
