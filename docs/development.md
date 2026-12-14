# Candidate development and qualification

Lens Studio 0.16.0-alpha.1 uses Python 3.13, project schema 4 and native ABI 13.
Check `studio/assets/release.json` for the supported GPU targets and release
checks. The full offline edition includes CAD and imported scenes. Verify
interchange and runtime dependencies in the packaged application.

See the [0.16.0 renderer report](render-qualification27-results.md) for the
current measurements and unresolved checks. Earlier benchmarks are recorded in
[aiming21-results.md](aiming21-results.md),
[render-release22-results.md](render-release22-results.md),
[field-sampling21-results.md](field-sampling21-results.md),
[performance14-results.md](performance14-results.md), and the optimizer contract and
training workflow in [jitter-optimizer.md](jitter-optimizer.md). GPU release builds
compile all configured architectures; `build-gpu.ps1 -Development` is an SM 8.6
development build only. Use workspace-owned test temp and output directories.
Run `--navigation10-validate`, `--stability9-validate`, `--preview8-validate`, `--self-test` and frozen-source
verification against the final package before attaching a release ledger.

`--defaults16-validate <fresh-output>` checks the resolution dialog, live preview,
completed GPU image exports with pixel readback, linear EXR values, startup
assets, workspace restoration and permanent factory reset. It isolates both
application data and settings under the output directory. These feature checks
do not qualify the separate performance, scientific or external-hardware gates.

Generate paired training data with `scripts/train_jitter11.py --records 5000
--workers 4 --generate-only`. Train models and error heads in fresh versioned
staging directories; the legacy training commands also accept staging output
paths and protect installed assets. `scripts/qualify_jitter11.py --output
validation/<new-run>` performs calibration followed by held-out qualification
without changing the installed model. Use `--calibration-only` for an exploratory
partial run. Qualification must run without competing owned
benchmarks. It includes conventional, local-only, pretrained-only and hybrid
methods, matching budgets, proposal overhead and CPU pupil convergence. Training
frameworks are excluded from the portable runtime; deployed inference uses NumPy.

`scripts/benchmark_lenssim10.py` inventories the installed library read-only and
profiles four complex presets, including sensor-bokeh ray reuse, Fast and
Reference lights, complete-path flare and Quick Jitter. Supply repeatable
`--preset` options to change the cases. For final whole-desktop stress set
`LENSSTUDIO_STRESS_PRESETS=1` and use `--preview8-validate` on the final EXE; the
installed prescription files are never included in the package. Record GPU load
before comparing absolute timings. `scripts/run_performance11.py --output
validation/performance11/desktop-final --runs 5 --frames 61` records continuous
telemetry and 300 warm frames per case. Cold starts are separate. Run
`scripts/seal_release.py` after final runtime/frozen-source evidence and a
payload inventory captured before runtime validation. It creates a fresh ZIP,
reads back every member against that inventory, and preserves pending gates in
the release ledger.

## Architecture

`DocumentSession` owns document identity/revision, selection, dirty state,
undo/redo, immutable calculation snapshots and results. Edits validate before
publication. Optical and scene fingerprints exclude display and source/history
metadata, and are retained per relevant revision. Display exposure uses linear
image data. Calculation freshness checks use identity and the relevant
fingerprint; candidate acceptance and save receipts use exact revisions.

Frozen `ProjectSnapshot`, `TaskRequest`, `TaskResult`, `TaskProgress`,
`ParameterRef` and `EngineCapabilities` define service boundaries. Workers never
access widgets. Services handle calculations, imaging, previews, comparisons,
file persistence, exports, sweeps, queues, indexing and retention. Existing
Qt thread pools retain cooperative native batching, with a shared background
calculation budget and a reserved preview lane. Native resources retire only
after their workers drain. Window composition and editing commands can continue
to be extracted incrementally; numerical implementation and tolerances remain
separate from this structural work.

Atomic publication stages unique files, fsyncs and replaces within one volume.
Multi-file exports stage together and roll back a failed publication. Active
checkpoint/save owners reject a second writer with a destination-busy error.
User recovery and catalog state remain outside the installation directory.
Analysis records use validated version 2, with a preserving reader for version
1; the document schema remains 4.

## Reproduce development checks

Create the environment using `requirements.lock`, then install
`requirements-dev.txt` for Ruff and gradual Mypy checking. Numerical fixtures and
meaningful behavior regressions use the existing test suite. Every source
identity covers native binaries/PTX, Python, tools, build configuration, tests,
documentation and bundled examples. Evidence from a different identity is stale.

```powershell
./.venv/Scripts/python.exe -m pytest tests -q
./.venv/Scripts/python.exe -m ruff check studio/contracts.py studio/session.py studio/fingerprints.py studio/validation.py studio/services studio/ui
./.venv/Scripts/python.exe -m mypy
./.venv/Scripts/python.exe -m studio.cli --doctor
./.venv/Scripts/python.exe scripts/qualify.py tests --output .build-tmp/qualification/tests
./.venv/Scripts/python.exe scripts/qualify.py desktop --output .build-tmp/qualification/desktop
./.venv/Scripts/python.exe scripts/qualify.py workflow --output .build-tmp/qualification/workflow
./.venv/Scripts/python.exe scripts/qualify_performance.py --output .build-tmp/qualification/performance.json
./.venv/Scripts/python.exe scripts/qualify.py layouts --platform windows --output .build-tmp/qualification/layouts
./.venv/Scripts/python.exe scripts/qualify.py editing_stress --operations 2500 --output .build-tmp/qualification/editing
./.venv/Scripts/python.exe scripts/qualify.py endurance --backend cpu --seconds 1800 --output .build-tmp/qualification/endurance-cpu
./.venv/Scripts/python.exe scripts/qualify.py endurance --backend cuda --seconds 1800 --output .build-tmp/qualification/endurance-cuda
```

Each command owns its subprocesses, isolated settings/state, log and evidence
directory. Layout captures exercise 100%, 150% and 200% Qt scaling, compact
windows and modeless tools. Native physical interactions and assistive
technology still require human acceptance. Endurance records memory, handles,
GPU allocations, cancellations and shutdown. A short preflight is not an
endurance pass. Hardware-specific gates must run on the named hardware.

## Build and release policy

The alpha source contains CUDA and GLSL inputs. The build scripts compile
them locally. Source packaging excludes generated PTX, Qt shader bundles,
native binaries and internal review plans. A locally built Windows ZIP is
for internal testing. Before distributing binaries, review the
[third-party terms](../NOTICE.md), including NVIDIA's requirements for
recipient agreements, and provide the corresponding sources.

`build.ps1` and `build-gpu.ps1` discover the configured toolchains rather than
embedding workstation paths. `package.ps1 -Candidate <fresh-name>` produces a
new candidate and refuses an existing destination. It includes the GUI, console
CLI, offline assets, docs, examples, licenses, companion ZIP and release
manifest. The package includes a history-free source ZIP. Track new release
files before packaging. The packager rejects unexpected source files in a
Git checkout and checks each archived file against its build input.
Set `BLENDER_EXE` and, for an isolated Blender profile,
`LENSSTUDIO_BLENDER_EXTENSIONS` to the executable and the directory containing
the installed Lens Sim extension when running the optional Blender checks.
`scripts/verify_packaged_source.py --executable <candidate-exe>
--output <proof.json>` compares frozen bytecode with current source. Repeat
runtime/UI probes, dimensional interchange and linear image readback in the
candidate, and verify archive entries against the package manifest.

Supply source-bound gate evidence to `scripts/release.py --proofs <proofs.json>`
to build the qualification ledger. Pending, failed and stale gates remain
explicit; `--require-qualified` rejects an incomplete release. The qualified
0.6.4 package was retired on 2026-10-14; its checksum
(`dist/LensStudio-0.6.4-Windows-x64.zip.sha256`), release manifest and source
commit remain. Keep the current package and the latest rollback package.

Clean Windows installation, CPU-only hardware, lower-memory NVIDIA hardware,
additional drivers and production-representative Blender scenes remain separate
acceptance gates. Controlled Blender fixtures are useful local evidence and do
not replace production-scene qualification. User-held credentials and installed
Lens Sim source remain untouched. The historical scientific corpus stays
private, with a ledger of qualified, blocked, invalid and unresolved conditions;
solver promotion requires independent physical path and first-intersection
evidence at existing tolerances. CUDA graphs, broader scattering/nonsequential
models, and technology migration require a measured bottleneck or a separate
research proposal.
