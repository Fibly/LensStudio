"""Explicit retention through same-volume quarantine, with recovery receipts."""

from pathlib import Path
import uuid
from ..storage import atomic_json, destination_lease, replace_file


def inventory(root, cancel=None):
    root = Path(root).resolve()
    rows: list[dict] = []
    if not root.exists():
        return rows
    for folder in root.iterdir():
        if cancel is not None and cancel.is_set():
            raise InterruptedError("Storage inventory cancelled")
        if not folder.is_dir() or folder.name.startswith("."):
            continue
        paths = [p for p in folder.rglob("*") if p.is_file() and not p.is_symlink()]
        size = sum(p.stat().st_size for p in paths)
        rows.append(
            {
                "id": folder.name,
                "bytes": size,
                "files": len(paths),
                "path": str(folder),
                "bundle": (folder / "prescription.lenspack").exists(),
            }
        )
    return sorted(rows, key=lambda r: r["bytes"], reverse=True)


def checked(root, identity):
    root = Path(root).resolve()
    candidate = root / identity
    path = candidate.resolve()
    if (
        path.parent != root
        or path == root
        or not identity
        or identity.startswith(".")
        or candidate.is_symlink()
        or candidate.is_junction()
    ):
        raise ValueError("Choose a direct saved-run directory within managed storage")
    return path


def archive(root, identities, cancel=None):
    root = Path(root).resolve()
    paths = [checked(root, i) for i in identities]
    if len(paths) != len(set(paths)) or any(not p.is_dir() for p in paths):
        raise ValueError("Selected runs must exist and be unique")
    receipt = {"id": uuid.uuid4().hex, "runs": [p.name for p in paths]}
    quarantine = root / ".retained" / receipt["id"]
    quarantine.mkdir(parents=True)
    with destination_lease(root / "retention", cancel):
        moved = []
        try:
            for path in paths:
                if cancel is not None and cancel.is_set():
                    raise InterruptedError("Retention cancelled")
                replace_file(path, quarantine / path.name)
                moved.append(path)
            atomic_json(quarantine / "receipt.json", receipt, indent=2)
        except BaseException:
            for path in reversed(moved):
                replace_file(quarantine / path.name, path)
            raise
    return receipt


def restore(root, receipt, cancel=None):
    root = Path(root).resolve()
    identity = receipt["id"]
    if len(identity) != 32 or any(c not in "0123456789abcdef" for c in identity):
        raise ValueError("Invalid retention receipt")
    quarantine = root / ".retained" / identity
    paths = [checked(root, name) for name in receipt["runs"]]
    if len(paths) != len(set(paths)) or quarantine.is_symlink() or quarantine.is_junction():
        raise ValueError("Invalid duplicate or redirected retained data")
    if any(p.exists() for p in paths) or any(not (quarantine / p.name).is_dir() for p in paths):
        raise ValueError("Restore would overwrite a run or lacks retained data")
    with destination_lease(root / "retention", cancel):
        moved = []
        try:
            for path in paths:
                if cancel is not None and cancel.is_set():
                    raise InterruptedError("Restore cancelled")
                replace_file(quarantine / path.name, path)
                moved.append(path)
        except BaseException:
            for path in reversed(moved):
                replace_file(path, quarantine / path.name)
            raise
    return receipt
