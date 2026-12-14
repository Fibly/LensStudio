"""Unified source manifests, dependency costs and explicit qualification gates."""

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from studio.release import source_manifest, qualification_ledger
from studio.storage import atomic_json


def inventory(directory):
    costs = {}
    total = 0
    count = 0
    for path in directory.rglob("*"):
        if not path.is_file():
            continue
        amount = path.stat().st_size
        relative = path.relative_to(directory).parts
        name = relative[1] if relative[0] == "_internal" and len(relative) > 1 else relative[0]
        costs[name] = costs.get(name, 0) + amount
        total += amount
        count += 1
    return {
        "directory": directory.name,
        "bytes": total,
        "files": count,
        "components": dict(sorted(costs.items(), key=lambda item: -item[1])),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--proofs", type=Path)
    parser.add_argument("--package", type=Path)
    parser.add_argument("--require-qualified", action="store_true")
    args = parser.parse_args()
    proofs = json.loads(args.proofs.read_text()) if args.proofs else {}
    manifest = source_manifest()
    ledger = qualification_ledger(proofs)
    report = {"manifest": manifest, "qualification": ledger}
    if args.package:
        report["package"] = inventory(args.package)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    atomic_json(args.output, report, indent=2)
    print(
        json.dumps(
            {
                "output": str(args.output),
                "source_sha256": manifest["source_sha256"],
                "release_ready": ledger["release_ready"],
            },
            indent=2,
        )
    )
    return 1 if args.require_qualified and not ledger["release_ready"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
