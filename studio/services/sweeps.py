"""Resumable parameter grids using the same calculation engine as CLI batches."""

import hashlib
import itertools
import json
from pathlib import Path
import numpy as np
from ..parameters import put, reference_key
from ..storage import atomic_json, destination_lease


def run(snapshot, specification, root, cancel=None, *, checkpoint=None, resume=False, progress=None):
    from ..analysis_runs import execute, save_run, serial, read_run
    from ..validation import ANALYSIS_KINDS, result_qualification

    axes = specification.get("axes", [])
    if not 1 <= len(axes) <= 2 or specification.get("kind") not in ANALYSIS_KINDS:
        raise ValueError("Select one or two parameter axes and an existing analysis")
    for axis in axes:
        values = axis.get("values", [])
        if (
            not values
            or len(values) > 1000
            or not np.isfinite(values).all()
            or len(set(values)) != len(values)
        ):
            raise ValueError("Sweep axis requires unique finite values (at most 1000)")
        ref = axis["reference"]
        if any(reference_key(link["target"]) == reference_key(ref) for link in snapshot.project().links):
            raise ValueError("Sweep an independent input rather than a linked target")
    total = int(np.prod([len(axis["values"]) for axis in axes]))
    if total > 10000:
        raise ValueError("Sweep exceeds 10000 conditions")
    identity = hashlib.sha256(
        json.dumps(
            {"optics": snapshot.optical_fingerprint, "specification": specification},
            sort_keys=True,
            allow_nan=False,
        ).encode()
    ).hexdigest()
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    checkpoint = Path(checkpoint or root / "sweep-checkpoint.json")
    with destination_lease(checkpoint, cancel):
        rows = {}
        if resume:
            saved = json.loads(checkpoint.read_text(encoding="utf8"))
            if saved.get("fingerprint") != identity:
                raise ValueError("Resume checkpoint does not match the prescription and sweep settings")
            for row in saved.get("rows", []):
                key = tuple(row["coordinates"])
                if key in rows:
                    raise ValueError("Duplicate checkpoint conditions")
                rows[key] = row
        coordinates = list(itertools.product(*(a["values"] for a in axes)))
        if set(rows) - set(coordinates):
            raise ValueError("Checkpoint contains unknown conditions")

        def publish():
            state = {
                "schema": 1,
                "fingerprint": identity,
                "specification": specification,
                "total": total,
                "rows": [rows[c] for c in coordinates if c in rows],
            }
            atomic_json(checkpoint, serial(state), indent=2)
            return state

        for index, coordinate in enumerate(coordinates):
            if cancel is not None and cancel.is_set():
                raise InterruptedError("Sweep cancelled; completed conditions are checkpointed")
            previous = rows.get(coordinate)
            if previous and previous.get("success"):
                try:
                    read_run(previous["run"])
                except (ValueError, OSError, KeyError):
                    pass
                else:
                    if progress:
                        progress(index + 1, total)
                    continue
            project = snapshot.project()
            settings = dict(specification.get("settings", {}))
            settings["sweep_coordinates"] = list(coordinate)
            row = {"coordinates": list(coordinate), "completed": False, "qualified": None, "success": False}
            try:
                for axis, value in zip(axes, coordinate):
                    put(project, axis["reference"], value)
                project.validate()
                result = execute(project, specification["kind"], settings, cancel)
                path = save_run(project, specification["kind"], settings, result, root, cancel)
                qualified = result_qualification(serial(result))
                row.update(
                    completed=True,
                    qualified=qualified,
                    success=qualified is not False,
                    run=str(path),
                    result=serial(result),
                )
            except InterruptedError:
                raise
            except (ValueError, OSError, RuntimeError, KeyError) as error:
                row["error"] = str(error)
                if hasattr(error, "diagnostics"):
                    row["run"] = str(
                        save_run(
                            project,
                            specification["kind"],
                            settings,
                            {"error": str(error), "diagnostics": error.diagnostics, "qualified": False},
                            root,
                            cancel,
                            completion="failed",
                        )
                    )
            rows[coordinate] = row
            publish()
            if progress:
                progress(index + 1, total)
        return publish()
