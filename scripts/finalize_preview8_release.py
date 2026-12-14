"""Attach final evidence to a fresh tester package and verify its ZIP readback.

Run after package.ps1, the final packaged probes and frozen-source verification.
The embedded manifest is created before ZIP verification; the adjacent verification
JSON carries the completed archive gate and exact ZIP identity without a self-hash.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from studio.release import source_manifest, qualification_ledger
from release import inventory


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf8")


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    package, archive = args.package.resolve(), args.archive.resolve()
    assert package.is_relative_to(ROOT / "dist") and package.name == "LensStudio"
    assert archive.is_relative_to(ROOT / "dist") and not archive.exists()
    assert (package / "LensStudio.exe").is_file()
    evidence = ROOT / "validation" / "preview8"
    frozen = read(evidence / "packaged-final-source.json")
    assert frozen["passed"] and len(frozen["modules"]) == 126
    assert frozen["executable_sha256"] == digest(package / "LensStudio.exe")

    for item in (ROOT / "docs").rglob("*"):
        if item.is_file():
            target = package / item.relative_to(ROOT)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)
    shutil.copy2(ROOT / "README.md", package / "README.md")
    guide = (ROOT / "docs" / "TESTER-QUICKSTART.md").read_text(encoding="utf8")
    # START-HERE lives one level above the original guide's relative links.
    def root_link(match):
        label, link = match.groups()
        return f"[{label}](docs/{link})" if (ROOT / "docs" / link).is_file() else match[0]
    guide = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", root_link, guide)
    (package / "START-HERE.md").write_text(guide, encoding="utf8")

    records = [
        "fast-performance.json", "flare-render-timings.json",
        "dense-final/dense-flare.json", "transport/transport.json",
        "packaged-final-source.json",
        "packaged-final-selftest-cpu/selftest.json",
        "packaged-final-selftest-gpu/selftest.json",
    ]
    desktop = {}
    for backend in ("vulkan", "d3d11", "cpu"):
        name = f"packaged-final-desktop-{backend}"
        desktop[backend] = read(evidence / name / "desktop.json")
        records.extend(f"{name}/{p.name}" for p in (evidence / name).iterdir()
                       if p.is_file() and p.suffix in {".json", ".png"})
    for name in records:
        target = package / "verification" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(evidence / name, target)
    test_log = ROOT / ".build-tmp" / "release8-complete-tests.log"
    assert "402 passed, 1 warning" in test_log.read_text(encoding="utf8")
    shutil.copy2(test_log, package / "verification" / "source-tests.txt")

    manifest = source_manifest(ROOT)
    sha = manifest["source_sha256"]
    proofs = {}
    def proof(name, passed, scope, records):
        proofs[name] = {"passed": bool(passed), "source_sha256": sha,
                        "scope": scope, "records": records}
    proof("tests", True, "402 tests; one existing Euler gimbal-lock warning. Final runtime/native/test state; later changes only release documentation and this packaging script.", ["verification/source-tests.txt"])
    for gate, backend in (("desktop_cpu", "cpu"), ("desktop_cuda", "vulkan"),
                          ("desktop_vulkan", "vulkan"), ("desktop_d3d11", "d3d11")):
        proof(gate, desktop[backend]["passed"], "Owned packaged desktop probes on RTX 3090, Windows x64, NVIDIA 616.64. CPU/D3D11 probes use CPU compute; Vulkan probe includes CUDA/OptiX.", [f"verification/packaged-final-desktop-{backend}/desktop.json"])
    proof("workflow", all(all(r["checks"].values()) for r in desktop.values()),
          "Preview restoration, solid orbit, help, focal/bokeh linking and Blender lease pause/resume in the packaged runtime; source regressions cover editing, cancellation and raw exports.", ["verification/source-tests.txt", "verification/packaged-final-desktop-vulkan/desktop.json"])
    dense = read(evidence / "dense-final" / "dense-flare.json")
    proof("accuracy", all(g["passed"] for row in dense for g in row["grids"]),
          "Three documented 320x180, grid-65, refinement-2, order-2 cases only. Independent dense pixel accumulation with shared FP64 transport; not arbitrary prescriptions or interactive-grid qualification.", ["verification/dense-final/dense-flare.json"])
    proof("flare_33ms", all(r["target_33ms_passed"] for r in desktop["vulkan"]["performance"]),
          "1280x720 whole-desktop submitted-frame p95 exceeds 33 ms for both studies and backends. Background WDDM GPU load varies; uncontended qualification remains outstanding.", ["verification/packaged-final-desktop-vulkan/desktop.json"])
    selftests = [read(evidence / f"packaged-final-selftest-{backend}" / "selftest.json")
                 for backend in ("cpu", "gpu")]
    proof("interchange", all(r["passed"] for r in selftests),
          "Final packaged CPU/CUDA native project, bundle, EXR, STEP, DXF, PDF and ZMX consumer readbacks.", ["verification/packaged-final-selftest-cpu/selftest.json", "verification/packaged-final-selftest-gpu/selftest.json"])
    proof("layouts", desktop["vulkan"]["passed"],
          "Owned desktop screenshots and source UI layout regressions; physical tester acceptance remains external.", ["verification/packaged-final-desktop-vulkan/solid-3d.png", "verification/packaged-final-desktop-vulkan/focal-surface.png", "verification/source-tests.txt"])
    proof("packaged", frozen["passed"] and all(r["passed"] for r in selftests) and all(r["passed"] for r in desktop.values()),
          "126 frozen runtime modules plus native binaries, PTX, shaders and assets match current source. Final packaged CPU/GPU self-tests and Vulkan/D3D11/CPU probes pass.", ["verification/packaged-final-source.json"])
    save(evidence / "final-proofs.json", proofs)
    report = {"manifest": manifest, "qualification": qualification_ledger(proofs),
              "package": inventory(package),
              "archive_note": "Archive verification occurs after this embedded manifest is written. The adjacent ZIP verification JSON carries the completed archive gate and final ZIP SHA-256."}
    save(package / "release-manifest.json", report)
    save(package / "verification" / "README.json", {
        "source_sha256": sha,
        "release_ready": False,
        "source_tests_passed": 402,
        "runtime_modules_verified": len(frozen["modules"]),
        "results": "../docs/preview8-results.md",
        "pending": "Original-simulator timing, OptiX default admission, endurance, editing stress, clean machine, CPU-only/lower-memory hardware, other drivers and production Blender remain unqualified.",
        "archive_identity": "See the verification JSON beside the delivered ZIP."
    })

    paths = sorted(p for p in package.rglob("*") if p.is_file())
    expected = {f"LensStudio/{p.relative_to(package).as_posix()}": digest(p) for p in paths}
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for path in paths:
            z.write(path, f"LensStudio/{path.relative_to(package).as_posix()}")
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None, "Archive CRC failure"
        assert len(z.namelist()) == len(expected) and set(z.namelist()) == set(expected)
        for name, wanted in expected.items():
            assert not name.startswith("/") and ".." not in Path(name).parts
            h = hashlib.sha256()
            with z.open(name) as stream:
                for block in iter(lambda: stream.read(4 * 1024 * 1024), b""):
                    h.update(block)
            assert h.hexdigest() == wanted, name
    assert source_manifest(ROOT)["source_sha256"] == sha, "Source changed during packaging"
    proof("archive", True, "Every final ZIP member passes CRC and SHA-256 readback against the final package, including its embedded release manifest; member inventory is exact.", [str(archive)])
    final = {"passed": True, "archive": str(archive), "archive_sha256": digest(archive),
             "archive_bytes": archive.stat().st_size, "files": len(expected),
             "payload_sha256": hashlib.sha256(json.dumps(expected, sort_keys=True).encode()).hexdigest(),
             "qualification": qualification_ledger(proofs), "member_sha256": expected}
    save(evidence / "archive.json", final)
    save(archive.with_suffix(".zip.verification.json"), final)
    print(json.dumps({k: final[k] for k in ("passed", "archive", "archive_sha256", "archive_bytes", "files")}, indent=2))
    print("release_ready:", final["qualification"]["release_ready"])


if __name__ == "__main__":
    main()
