"""Asynchronous index summaries; detailed immutable reports load on demand."""

from pathlib import Path
import json
from datetime import datetime
from ..analysis_runs import read_run
from ..validation import IncompatibleRecord


def valid_summary(entry, stat) -> bool:
    if not isinstance(entry, dict):
        return False
    if (
        entry.get("index_schema") != 1
        or entry.get("record_size") != stat.st_size
        or entry.get("record_mtime_ns") != stat.st_mtime_ns
    ):
        return False
    if any(
        not isinstance(entry.get(key), str)
        for key in ("id", "created_utc", "kind", "backend", "completion", "state", "error")
    ):
        return False
    if any(not isinstance(entry.get(key), dict) for key in ("units", "settings")):
        return False
    if entry.get("completion") not in ("done", "failed", "cancelled"):
        return False
    if entry.get("state") != "Healthy" or entry.get("error"):
        return False
    if entry.get("qualified") is not None and type(entry["qualified"]) is not bool:
        return False
    try:
        datetime.fromisoformat(entry["created_utc"])
    except ValueError:
        return False
    return bool(entry["id"] and entry["kind"])


def scan_runs(root: Path, cancel=None) -> list[dict]:
    entries = []
    for path in root.glob("*/run.json"):
        if cancel is not None and cancel.is_set():
            raise InterruptedError("Run indexing cancelled")
        try:
            summary = path.with_name("summary.json")
            if summary.exists():
                try:
                    entry = json.loads(summary.read_text(encoding="utf8"))
                    stat = path.stat()
                    if valid_summary(entry, stat):
                        entry["path"] = str(path)
                        entries.append(entry)
                        continue
                except (OSError, ValueError, TypeError):
                    pass
            record = read_run(path)
            entry = {key: record[key] for key in ("id", "created_utc", "kind", "units", "settings")}
            entry.update(
                path=str(path),
                backend=record["engine"].get("effective_backend")
                or record["engine"].get("reported_backend")
                or "Not reported",
                completion=record.get("completion", "done"),
                qualified=record.get("qualified"),
                state="Healthy",
                error="",
            )
        except (OSError, ValueError) as error:
            entry = {
                "id": path.parent.name,
                "path": str(path),
                "created_utc": "",
                "kind": "",
                "state": "Incompatible" if isinstance(error, IncompatibleRecord) else "Damaged",
                "error": str(error),
                "backend": "",
                "completion": "unreadable",
                "qualified": None,
            }
        entries.append(entry)
    return sorted(entries, key=lambda row: row["created_utc"], reverse=True)


def load_run(path, cancel=None):
    if cancel is not None and cancel.is_set():
        raise InterruptedError("Run loading cancelled")
    record = read_run(path)
    if cancel is not None and cancel.is_set():
        raise InterruptedError("Run loading cancelled")
    return record
