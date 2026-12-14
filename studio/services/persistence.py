"""Background document IO with revision-specific save receipts."""

from dataclasses import dataclass
from pathlib import Path
import json
from threading import Event
from ..contracts import ProjectSnapshot
from ..storage import atomic_json, export_destination, destination_lease


@dataclass(frozen=True)
class SaveReceipt:
    snapshot: ProjectSnapshot
    path: Path
    portable: bool = False


def save_document(
    snapshot: ProjectSnapshot, path: Path, cancel: Event | None = None, *, portable: bool = False,
    recovery: bool = False
) -> SaveReceipt:
    path = Path(path)
    if cancel is not None and cancel.is_set():
        raise InterruptedError("Save cancelled")
    with destination_lease(path, cancel):
        published = False
        try:
            if portable:
                from ..project_bundle import save_bundle

                save_bundle(snapshot.project(), path, cancel=cancel)
            else:
                atomic_json(path, json.loads(snapshot.document), cancel=cancel, indent=2)
            published = True
        finally:
            # Cancellation can arrive between the final check and the atomic rename. Remove the
            # autosave this job published while still owning the destination, before another
            # writer can publish. A write cancelled earlier leaves the previous autosave intact.
            if recovery and published and cancel is not None and cancel.is_set():
                path.unlink(missing_ok=True)
    return SaveReceipt(snapshot, path, portable)


def open_document(path: Path, cancel: Event | None = None):
    from ..importing import import_project

    if cancel is not None and cancel.is_set():
        raise InterruptedError("Open cancelled")
    result = import_project(path)
    if cancel is not None and cancel.is_set():
        raise InterruptedError("Open cancelled")
    return result


def save_render(path, image, metadata, exposure=0.0, cancel=None):
    from ..render import save_image
    from ..analysis_runs import serial

    with export_destination(path, cancel) as staged:
        save_image(staged, image, exposure)
        atomic_json(str(staged) + ".json", serial(metadata), cancel=cancel, indent=2)
    return str(path)


class PersistenceService:
    def __init__(self, done, failed):
        from ..jobs import Jobs

        self.jobs = Jobs(done, failed)

    def save(self, snapshot: ProjectSnapshot, path, *, portable=False, recovery=False):
        kind = ("recovery" if recovery else "portable" if portable else "save") + "-" + snapshot.session_id
        return self.jobs.submit(
            snapshot.revision,
            kind,
            lambda cancel: save_document(snapshot, Path(path), cancel, portable=portable, recovery=recovery),
        )

    def open(self, revision, path):
        return self.jobs.submit(revision, "open", lambda cancel: (Path(path), open_document(path, cancel)))
