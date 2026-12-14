# October 21 follow-up: CPU sampling and renderer admission

The later [aiming and model follow-up](aiming21-results.md) adds native CPU
interval acceleration, reusable scientific aiming maps and complete exclusion
of the 243 historical aiming conditions. The measurements below retain their
original scope and baseline.

The existing CPU Reference sampler now searches sensor fields in bounded vector
blocks. Its sequence, directions, PDF weights and pixels are unchanged. The
conditional-mapping experiment passed targeted CPU/CUDA/OptiX checks but was
rejected as a default because it slows real renders. Production native sources
and binaries match the verified hardening build. Pretrained Jitter guidance
remains experimental and off by default.

## CPU Reference improvement

The old mapper made a full-frame mask for each of 117 fields and invoked small
NumPy operations separately. The replacement searches each field's original FP64
CDF in blocks of at most 16,384 samples. Adding floating field offsets instead
would erase distinctions near probability boundaries. No persistent cache was
added.

Thirty-two alternating pairs per scene and size measured complete, warmed CPU
Reference frames at sample 384. Proposals and native transport were identical.
Every compared direction, PDF weight and float32 pixel is bit-identical.
Calibration is outside these warm timings.

| Scene | Image size | Before | After | Before / after |
| --- | --- | --- | --- | --- |
| Singlet chart | 80 x 53 | 4.255 ms | 2.636 ms | 1.61 |
| Double Gauss chart | 80 x 53 | 7.022 ms | 5.345 ms | 1.31 |
| Double Gauss bokeh | 80 x 53 | 6.336 ms | 4.739 ms | 1.34 |
| Singlet chart | 320 x 214 | 45.634 ms | 42.351 ms | 1.08 |
| Double Gauss chart | 320 x 214 | 83.806 ms | 79.670 ms | 1.05 |
| Double Gauss bokeh | 320 x 214 | 68.503 ms | 63.964 ms | 1.07 |

These are shared-workstation observations, not universal latency guarantees or
GPU speed claims. [Fast cache measurements](companion-cache21-results.md) are a
separate improvement. Fourteen focused regressions cover field/CDF endpoints,
adjacent FP64 values, several grid widths, block boundaries and seven sample
indices. `scripts/benchmark_field_sampling21.py --output <workspace-output.json>`
reproduces the comparison; its default baseline is the method in Git HEAD.
The recorded baseline file hash is
`cac4f044088f8b7ce848b618757cde97956dd3751a91c38124bed0424694877a`;
the complete hash and raw results are in `validation/finish21/field-benchmark.json`.

## Conditional mapping disposition

The research integration preserves samples 0 through 95 and the complete 5
percent uniform mixture. GPU coordinates/PDFs, CPU/CUDA images, textured OptiX
cylinder scenes, physical scene rendering, cross-prefix batches, cancellation,
reset and allocation bounds passed targeted checks. Three million device samples
and 9,654 adversarial endpoint cases passed. A further rounding defect on
non-power-of-two grids was repaired in the research preparer and checked on the
host.

Complete 640 x 427 images reproduce final-RMSE reductions of 6.3, 11.2 and 7.2
percent for singlet, Gauss and bokeh. Fresh randomized Halton references, with two
independently shifted replicas of 2,048 samples per band, favor the guarded
mapping on all seven analytical scenes: reductions range from 6.6 to 12.7 percent.
These compare integration error within the same transport model, not absolute
optical accuracy.

The earlier timing comparison used flat and conditional modes inside one
experimental DLL. Both inherited the larger prototype kernel, concealing its
cost relative to the actual application. The preserved runtime completes the
paired singlet refinement in 2.249 seconds; the guarded integration takes 2.915
seconds. Small CPU frames also slow substantially. Avoiding unnecessary endpoint
operations did not remove the regression.

The conditional default is rejected. Its patch, source and base identity remain
in `experiments/render_speed21/integration21`. The revised
`benchmark_pupil_warp21.py` uses a distinct original runtime, verifies its
factory-seed pixels against prototype flat mode, and reports original-runtime
timings separately. Full release testing of the rejected default stopped at its
failed performance criterion. Ordinary R2 mapping remains in production.

## Remaining qualification

A new bounded physical-cap search traced 2,195,456 valid directions over the
unchanged 243 frozen historical aiming targets and recovered none. Every original
source hash was preserved. Those targets remain unresolved; search exhaustion
does not prove impossibility, uniqueness or complete coverage.

Final source/package acceptance is recorded in `validation/finish21`. Scientific
accuracy, model admission, dedicated performance/original-simulator comparisons,
clean-machine and additional hardware/driver checks, and production Blender
scenes retain their separate qualification requirements.
