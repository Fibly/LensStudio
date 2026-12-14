"""Precise failed conditions and an evidence-preserving scientific ledger."""

import hashlib
import json
from pathlib import Path


class ScientificConditionError(ValueError):
    def __init__(self, message, diagnostics):
        super().__init__(message)
        self.diagnostics = diagnostics


def historical_ledger(path):
    path = Path(path)
    raw = path.read_bytes()
    report = json.loads(raw)
    entries = []
    for index, row in enumerate(report.get("rows", [])):
        classification = row.get("classification", "unresolved")
        proof = row.get("proof") or {}
        excluded = classification == "certified_absent" and proof.get("coverage_complete") is True and proof.get("remaining_boxes") == 0
        status = (
            "qualified"
            if classification == "verified_stop_hit"
            else "invalid"
            if classification in ("invalid_source", "invalid_condition")
            else "physically blocked"
            if excluded or classification in ("physical_blocked", "physically_blocked", "verified_clipping")
            else "unresolved"
        )
        entries.append(
            {
                "case": row.get("id", index + 1),
                "status": status,
                "historical_classification": classification,
                "evidence": row,
            }
        )
    return {
        "schema": 1,
        "source": str(path),
        "source_sha256": hashlib.sha256(raw).hexdigest(),
        "cases": entries,
        "counts": {
            s: sum(e["status"] == s for e in entries)
            for s in ("qualified", "physically blocked", "invalid", "unresolved")
        },
        "promotion_requirements": [
            "Independent physical path and first-intersection evidence",
            "FP64 stop residual below existing 1e-8 mm tolerance",
            "Coverage and uniqueness remain separate",
            "Matched sampling and complete-job CPU/CUDA timing",
        ],
    }
