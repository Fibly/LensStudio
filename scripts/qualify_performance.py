"""Complete-job parity/timing and revision/index scaling, with current-source proof."""

import argparse
import copy
import json
import os
from pathlib import Path
import sys
import time
import uuid

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from studio.release import source_manifest
from studio.storage import atomic_json


def timing(operation, count=9):
    values = []
    for _ in range(count):
        start = time.perf_counter()
        operation()
        values.append((time.perf_counter() - start) * 1000)
    return {
        "samples": count,
        "median_ms": float(np.median(values)),
        "p95_ms": float(np.percentile(values, 95)),
        "max_ms": max(values),
    }


def run(output):
    from studio.model import example
    from studio.render import GPU, cpu_preview
    from studio.fast_preview import FastPreview
    from studio.session import DocumentSession
    from studio.analysis_runs import save_run
    from studio.services.run_index import scan_runs
    from studio.library import Library
    from studio.provenance import engine_manifest

    source = source_manifest()["source_sha256"]
    folder = output.parent / ("performance-fixtures-" + uuid.uuid4().hex[:10])
    folder.mkdir(parents=True, exist_ok=False)
    os.environ["LOCALAPPDATA"] = str(folder / "user")
    report = {
        "source_sha256": source,
        "passed": False,
        "engines": engine_manifest(),
        "jobs": [],
        "fast": [],
        "revisions": [],
        "indexes": {},
        "method": "Same prescription, FP64 engines, dimensions and deterministic sample per complete CPU/CUDA render. Timings include optical preparation and image readback; no numerical tolerance changes.",
    }
    gpu = GPU()
    try:
        for name in ("Studio singlet", "Double Gauss study", "Counterrotating anamorphic study"):
            p = example(name)
            for scene in ("Focus chart", "Depth study", "Bokeh lights"):
                p.preview["scene"] = scene
                expected = cpu_preview(p, 128, 80, 3)
                actual = gpu.render(p, 128, 80, 3)
                np.testing.assert_allclose(actual, expected, atol=2e-5, rtol=2e-4)
                assert np.isfinite(actual).all() and actual.max() > 0.001
                row = {
                    "design": name,
                    "scene": scene,
                    "pixels": [128, 80],
                    "sample": 3,
                    "max_abs_error": float(np.max(abs(actual - expected))),
                    "cpu": timing(lambda: cpu_preview(p, 128, 80, 3), 5),
                    "cuda": timing(lambda: gpu.render(p, 128, 80, 3), 5),
                }
                report["jobs"].append(row)
            p.preview["scene"] = "Focus chart"
            for backend in ("cpu", "cuda"):
                fast = FastPreview()
                owner = gpu if backend == "cuda" else None
                cold = timing(lambda: fast.render(p, 320, 213, gpu=owner), 1)
                cached = timing(lambda: fast.render(p, 320, 213, gpu=owner), 50)
                assert cached["p95_ms"] < 33, (name, backend, cached)
                report["fast"].append(
                    {"design": name, "backend": backend, "estimate": True, "cold": cold, "cached": cached}
                )
            print(name + " complete CPU/CUDA jobs and Fast cache passed", flush=True)
        for count, snapshots in ((12, 0), (128, 0), (128, 250)):
            p = example("Double Gauss study")
            original = p.to_dict()
            p.surfaces = [copy.deepcopy(p.surfaces[i % len(p.surfaces)]) for i in range(count)]
            for surface in p.surfaces:
                surface.uid = uuid.uuid4().hex
            p.snapshots = {f"history-{i}": copy.deepcopy(original) for i in range(snapshots)}
            p.validate()
            creation = timing(lambda: DocumentSession(p), 3)
            session = DocumentSession(p)
            full = timing(lambda: session.snapshot(), 1)
            cached = timing(lambda: session.snapshot(), 100)
            calculation = timing(lambda: session.snapshot(calculation_only=True), 100)
            stripped = session.snapshot(calculation_only=True).project()
            assert not stripped.snapshots
            report["revisions"].append(
                {
                    "surfaces": count,
                    "snapshots": snapshots,
                    "session_creation": creation,
                    "first_full_snapshot": full,
                    "cached_full_snapshot": cached,
                    "calculation_snapshot": calculation,
                    "full_bytes": len(session.snapshot().document),
                    "calculation_bytes": len(session.snapshot(calculation_only=True).document),
                }
            )
        root = folder / "runs"
        base = save_run(example(), "system", {"grid": 17}, {"backend": "CPU", "power": 2.0}, root)
        raw = base.read_bytes()
        summary = json.loads(base.with_name("summary.json").read_text())
        for i in range(1999):
            destination = root / f"{i:032x}" / "run.json"
            destination.parent.mkdir(exist_ok=True)
            destination.write_bytes(raw)
            if i % 20:
                stat = destination.stat()
                atomic_json(
                    destination.with_name("summary.json"),
                    {**summary, "record_size": stat.st_size, "record_mtime_ns": stat.st_mtime_ns},
                )
        assert len(scan_runs(root)) == 2000
        report["indexes"]["runs"] = {
            "records": 2000,
            "legacy_fraction": 0.05,
            "timing": timing(lambda: scan_runs(root), 5),
        }
        library = Library(folder / "library")
        entries = [
            {
                "id": f"{i:032x}",
                "name": f"Fixture {i}",
                "kind": "preset",
                "surfaces": 12,
                "tags": ["qualification"],
                "opened": i,
            }
            for i in range(5000)
        ]
        atomic_json(library.catalog, entries)
        assert len(library.entries()) == 5000
        report["indexes"]["library"] = {
            "records": 5000,
            "scope": "Validated catalog indexing; synthetic metadata, no new optical qualification",
            "timing": timing(library.entries, 5),
        }
        assert source_manifest()["source_sha256"] == source
        report["passed"] = True
        return report
    finally:
        gpu.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    try:
        proof = run(args.output)
    except BaseException:
        import traceback

        proof = {"passed": False, "error": traceback.format_exc()}
        raise
    finally:
        atomic_json(args.output, proof, indent=2)
    print(
        json.dumps(
            {
                "passed": proof["passed"],
                "source_sha256": proof["source_sha256"],
                "complete_jobs": len(proof["jobs"]),
                "scaling_cases": len(proof["revisions"]),
            }
        ),
        flush=True,
    )
