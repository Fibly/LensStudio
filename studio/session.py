"""Validated document transactions, independent history and result ownership."""

from dataclasses import dataclass
from enum import Enum
import json
from pathlib import Path
import time
import uuid
from .contracts import ProjectSnapshot
from .fingerprints import computational_document, fingerprint
from .model import Project


class ChangeCategory(str, Enum):
    OPTICS = "optics"
    SCENE = "scene"
    DISPLAY = "display"


@dataclass(frozen=True)
class ChangeSet:
    revision: int
    categories: frozenset[ChangeCategory]


# Consecutive commits that share a merge key within this window form one Undo step
# (slider drags, wheel ticks, arrow-key repeats and display scrubs).
MERGE_SECONDS = 1.0


class DocumentSession:
    def __init__(self, project: Project, path: Path | None = None):
        project.validate()
        self.identity = uuid.uuid4().hex
        self.project = project.clone()
        self.path = path
        self.revision = 0
        self.dirty = False
        self.selection: tuple[str, ...] = (self.project.surfaces[0].uid,)
        self.sensor_selected = False
        self.undo_stack: list[dict] = []
        self.redo_stack: list[dict] = []
        self.results: dict = {}
        self.view_state: dict = {}
        self.saved_revision = 0
        self._merge_key = None
        self._merge_time = 0.0
        self._update_identities()
        # The document last saved or opened; Undo back to it clears the unsaved mark. It is compared
        # as a dictionary, which skips unchanged shared data such as large preserved source text.
        self._saved_document = self._document

    @property
    def dirty(self):
        return self._dirty

    @dirty.setter
    def dirty(self, value):
        # Marking a document unsaved from outside means no saved content matches it yet.
        self._dirty = bool(value)
        if value:
            self._saved_document = None

    def _update_identities(self, document: dict | None = None):
        self._document = self.project.to_dict() if document is None else document
        optics = computational_document(self.project)
        scene = computational_document(self.project, scene=True)
        if optics != getattr(self, "_optical_document", None):
            self.optical_fingerprint = fingerprint(optics)
        if scene != getattr(self, "_scene_document", None):
            self.scene_fingerprint = fingerprint(scene)
        self._optical_document = optics
        self._scene_document = scene
        self._calculation_bytes = json.dumps(
            {**scene, "name": self.project.name}, allow_nan=False, separators=(",", ":")
        ).encode()
        self._snapshot: ProjectSnapshot | None = None
        self.motion_fingerprint = self.optical_fingerprint

    def _adopt(self, project: Project, document: dict | None = None) -> ChangeSet:
        previous_optics, previous_scene = self.optical_fingerprint, self.scene_fingerprint
        self.project = project
        self._update_identities(document)
        categories = set()
        if previous_optics != self.optical_fingerprint:
            categories.add(ChangeCategory.OPTICS)
        if previous_scene != self.scene_fingerprint:
            categories.add(ChangeCategory.SCENE)
        if not categories:
            categories.add(ChangeCategory.DISPLAY)
        if ChangeCategory.OPTICS in categories:
            self.results.clear()
        self.revision += 1
        saved = getattr(self, "_saved_document", None)
        self._dirty = saved is None or self._document != saved
        identities = {s.uid for s in project.surfaces}
        self.selection = tuple(uid for uid in self.selection if uid in identities) or (
            project.surfaces[0].uid,
        )
        return ChangeSet(self.revision, frozenset(categories))

    def commit(self, project: Project, merge=None, *, validated: bool = False,
               document: dict | None = None) -> ChangeSet | None:
        """Publish a validated edit. Commits sharing a merge key within
        MERGE_SECONDS extend the current Undo step instead of adding one."""
        if not validated:
            project.validate()
        document = project.to_dict() if document is None else document
        if document == self._document:
            return None
        now = time.monotonic()
        merging = (merge is not None and merge == self._merge_key and self.undo_stack
                   and now - self._merge_time <= MERGE_SECONDS)
        if not merging:
            self.undo_stack.append(self._document)
            self.undo_stack = self.undo_stack[-100:]
            # Kept until the group ends, so a group that returns to its start leaves Redo intact.
            self._merge_redo = list(self.redo_stack)
            self.redo_stack.clear()
        elif document == self.undo_stack[-1]:
            # The gesture ended where it started (a cancelled scrub): no Undo step remains.
            self.undo_stack.pop()
            self.redo_stack = list(getattr(self, "_merge_redo", []))
            merge = None
        self._merge_key, self._merge_time = merge, now
        return self._adopt(project.clone(), document)

    def seal(self):
        """End the current merge group: the next edit is a new Undo step."""
        self._merge_key = None

    def touch(self) -> ChangeSet:
        self.project.validate()
        self._merge_key = None
        return self._adopt(self.project)

    def undo(self) -> ChangeSet | None:
        self._merge_key = None
        if not self.undo_stack:
            return None
        project = Project.from_dict(self.undo_stack[-1])
        self.redo_stack.append(self._document)
        self.undo_stack.pop()
        return self._adopt(project)

    def redo(self) -> ChangeSet | None:
        self._merge_key = None
        if not self.redo_stack:
            return None
        project = Project.from_dict(self.redo_stack[-1])
        self.undo_stack.append(self._document)
        self.redo_stack.pop()
        return self._adopt(project)

    def replace(self, project: Project, path: Path | None = None, dirty: bool = False) -> ChangeSet:
        project.validate()
        self._merge_key = None
        self.identity = uuid.uuid4().hex
        self.path = path
        self.undo_stack.clear()
        self.redo_stack.clear()
        self.results.clear()
        change = self._adopt(project.clone())
        self.dirty = dirty
        self._saved_document = None if dirty else self._document
        self.selection = (self.project.surfaces[0].uid,)
        self.sensor_selected = False
        return change

    def snapshot(self, *, calculation_only: bool = False) -> ProjectSnapshot:
        if calculation_only:
            return ProjectSnapshot(
                self.identity,
                self.revision,
                self._calculation_bytes,
                self.optical_fingerprint,
                self.scene_fingerprint,
                self._calculation_bytes,
            )
        if self._snapshot is None:
            self._snapshot = ProjectSnapshot(
                self.identity,
                self.revision,
                json.dumps(self._document, allow_nan=False, separators=(",", ":")).encode(),
                self.optical_fingerprint,
                self.scene_fingerprint,
                self._calculation_bytes,
            )
        return self._snapshot

    def mark_saved(self, snapshot: ProjectSnapshot, path: Path) -> bool:
        if snapshot.session_id != self.identity:
            return False
        self.path = Path(path)
        self.saved_revision = snapshot.revision
        if snapshot.revision == self.revision:
            self._saved_document = self._document
        else:
            # Edits made while saving stay unsaved, unless they returned to the saved content.
            self._saved_document = json.loads(snapshot.document)
            self._dirty = self._document != self._saved_document
            return not self._dirty
        self._dirty = False
        return True
