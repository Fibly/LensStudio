"""Current-release qualification entry point; owned outputs and explicit modes."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from studio.release import configuration, source_manifest
from studio.storage import atomic_json


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "gate",
        choices=(
            "tests",
            "desktop",
            "workflow",
            "layouts",
            "editing_stress",
            "endurance",
            "package_source",
            "blender",
        ),
    )
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--backend", choices=("cpu", "cuda"), default="cpu")
    parser.add_argument("--platform", choices=("offscreen", "windows"), default="offscreen")
    parser.add_argument("--seconds", type=float, default=1800)
    parser.add_argument("--operations", type=int, default=2500)
    parser.add_argument("--executable", type=Path)
    parser.add_argument("--blender", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    release = configuration()
    before = source_manifest()["source_sha256"]
    report = {
        "gate": args.gate,
        "version": release["version"],
        "source_sha256": before,
        "passed": False,
        "backend": args.backend,
        "platform": args.platform,
        "pid": os.getpid(),
        "steps": [],
    }
    env = {
        **os.environ,
        "LOCALAPPDATA": str(output / "user"),
        "QT_QPA_PLATFORM": args.platform,
        "LENSSTUDIO_BACKEND": args.backend,
    }
    commands = []
    python = sys.executable
    if args.gate == "tests":
        # GPU fixtures select their own backend and must actually execute it.
        env.pop("LENSSTUDIO_BACKEND", None)
        report["backend"] = "auto / explicit fixtures"
        commands = [[python, "scripts/qualify_release_tests.py", "--output", str(output / "tests")]]
    elif args.gate == "desktop":
        commands = [[python, "scripts/qualify_source064.py", "--output", str(output / "probes")]]
    elif args.gate == "workflow":
        commands = [[python, "scripts/qualify_workflow064.py", "--output", str(output / "workflow.json")]]
    elif args.gate == "layouts":
        for scale in ("1", "1.5", "2"):
            commands.append(
                [
                    python,
                    "scripts/qualify_professional_ui.py",
                    "--output",
                    str(output / ("scale-" + scale)),
                    *(["--virtual-screen"] if args.platform == "offscreen" else ["--allow-native-clamp"]),
                ]
            )
    elif args.gate in ("editing_stress", "endurance"):
        if args.gate == "endurance" and args.seconds < 1800:
            parser.error(
                "Release endurance requires at least 1800 seconds; use hardening_stress.py for a short preflight"
            )
        commands = [
            [
                python,
                "scripts/hardening_stress.py",
                "state" if args.gate == "editing_stress" else "soak",
                "--backend",
                args.backend,
                "--output",
                str(output / "run"),
                "--seconds",
                str(args.seconds),
                "--operations",
                str(args.operations),
            ]
        ]
    elif args.gate == "package_source":
        if args.executable is None:
            parser.error("package_source requires --executable")
        commands = [
            [
                python,
                "scripts/verify_packaged_source.py",
                "--executable",
                str(args.executable.resolve()),
                "--output",
                str(output / "frozen-source.json"),
            ]
        ]
    elif args.gate == "blender":
        if args.blender is None:
            parser.error("blender qualification requires --blender")
        commands = [
            [
                python,
                "scripts/qualify_blender_bridge.py",
                "--blender",
                str(args.blender.resolve()),
                "--output",
                str(output / "fixtures"),
            ]
        ]
    start = time.monotonic()
    owned = None
    try:
        for index, command in enumerate(commands):
            current_env = env.copy()
            if args.gate == "layouts":
                current_env["QT_SCALE_FACTOR"] = ("1", "1.5", "2")[index]
            with (output / f"step-{index}.log").open("w", encoding="utf8") as log:
                owned = subprocess.Popen(
                    command, cwd=ROOT, env=current_env, stdout=log, stderr=subprocess.STDOUT
                )
                row = {"pid": owned.pid, "command": command, "returncode": None}
                report["steps"].append(row)
                atomic_json(output / "gate.json", report, indent=2)
                print(f"{args.gate}: owned step {index}, PID {owned.pid}", flush=True)
                row["returncode"] = owned.wait()
            if row["returncode"] != 0:
                raise RuntimeError(
                    f"Qualification step {index} failed; inspect " + str(output / f"step-{index}.log")
                )
        report["source_sha256_after"] = source_manifest()["source_sha256"]
        if report["source_sha256_after"] != before:
            raise RuntimeError("Source changed during qualification")
        report["passed"] = True
    except KeyboardInterrupt:
        if owned and owned.poll() is None:
            owned.terminate()
            owned.wait(timeout=30)
        report["error"] = "Interrupted"
        return 130
    except Exception as error:
        report["error"] = str(error)
        return 1
    finally:
        report["elapsed_seconds"] = time.monotonic() - start
        atomic_json(output / "gate.json", report, indent=2)
        print(json.dumps(report, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
