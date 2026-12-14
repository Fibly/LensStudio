"""One release configuration and complete source identity for all release tools."""

import hashlib
import json
from pathlib import Path


def configuration() -> dict:
    return json.loads((Path(__file__).parent / "assets" / "release.json").read_text(encoding="utf8"))


def source_manifest(root: Path | None = None) -> dict:
    root = root or Path(__file__).resolve().parents[1]
    paths = []
    for name in ("studio", "native", "scripts", "tests", "docs", "blender_addon", "examples", "licenses", "experiments"):
        paths.extend(
            p
            for p in (root / name).rglob("*")
            if p.is_file() and "__pycache__" not in p.parts and p.suffix != ".pyc"
        )
    paths.extend(
        root / name
        for name in (
            "launch.py",
            "README.md",
            "LICENSE",
            "COPYING.LESSER",
            "NOTICE.md",
            ".gitattributes",
            ".gitignore",
            "run.ps1",
            "CMakeLists.txt",
            "LensStudio.spec",
            "requirements.txt",
            "requirements.lock",
            "requirements-dev.txt",
            "pyproject.toml",
            "build.ps1",
            "build-gpu.ps1",
            "package.ps1",
            "scripts/toolchain.ps1",
        )
        if (root / name).is_file()
    )
    files = {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(set(paths))
    }
    return {
        "version": configuration()["version"],
        "files": files,
        "source_sha256": hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest(),
    }


def qualification_ledger(proofs: dict | None = None) -> dict:
    current = source_manifest()["source_sha256"]
    proofs = proofs or {}
    gates = {}
    for name in configuration()["gates"]:
        proof = proofs.get(name)
        if proof is None:
            gates[name] = {"status": "pending", "reason": "No evidence supplied"}
        elif proof.get("source_sha256") != current:
            gates[name] = {"status": "stale", "reason": "Evidence describes a different source state"}
        else:
            gates[name] = {"status": "passed" if proof.get("passed") is True else "failed", "evidence": proof}
    return {
        "version": configuration()["version"],
        "source_sha256": current,
        "gates": gates,
        "release_ready": all(g["status"] == "passed" for g in gates.values()),
    }
