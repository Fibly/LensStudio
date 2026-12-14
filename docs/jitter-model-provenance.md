# Paired Jitter guidance v3

Model ID: `lens-studio-paired-v3-5000`, descriptor contract 2. Three histogram
boosted tree members exported to offline NumPy inference; training libraries are
excluded from the tester. No network or private reference presets are used.

The analysis reference is 0.5875618 µm throughout this corpus. Guidance now
checks this separate training contract; changing the reference selects measured
search. New model metadata records `analysis_reference_wavelength_um`, and mixed
reference labels are rejected because the existing descriptor cannot distinguish
them. Training and qualification use fresh staging output; installed bundles
remain immutable during these operations. See [current corrections](aiming21-results.md).

Weights SHA-256:
`b6d17d73822a90b0755322a7dc21513ac70a01d433d87c4d41fb91c8d0824e3a`.
Corpus SHA-256:
`9ce9cd024a11c1aa800d428847017b199104468110236bdd0cf78eb888827147`.
The corpus contains 5,000 records, 192 generated prescription families, 2,535
qualified objective labels and 3,393 feasible records. The physical CPU solver
measures grids 11/21/31, including failed transport and geometry findings.
Train/calibration/test splits group complete families and perturbations.
The metadata identifies exact families, source identities, coverage, per-head
errors and interval calibration. Generation includes manufacturing bounds;
expert optical review remains outside this synthetic pilot's qualification.

Trees beat three residual neural networks on mean calibration normalized MSE:
0.42647 versus 0.52759. Test families do not select architecture. The separate
signed paired-error trees beat their neural baseline, 0.6628 versus 0.7074.
Only transmission, clipping and spot-circle error heads pass their individual
held-out error/interval criteria. They schedule measured promotions; they never
decide candidate acceptance. Unsupported conditions and heads abstain.

Search admission uses nine held-out families, seeds 42 to 44 and conventional,
local-only, pretrained-only and hybrid methods with identical Quick budgets,
including initialization, ranking, promotions and independent CPU verification.
No family is admitted. Guidance remains experimental and off by default.
See [current measurements](performance11-results.md). The pilot is not expanded
to 100,000 records without demonstrated search benefit.

## Historical broad Jitter guidance v2

Model ID: `lens-studio-broad-v2-100000`, descriptor contract 2. Three
histogram-boosted tree members exported to offline NumPy inference. Predictions
rank proposals; physical evaluation and independent validation decide acceptance.

Weights SHA-256:
`8b5966575bb8f129126438f18e882bc59124db6e1dacc16fb284ecc67d7337a5`.
Corpus SHA-256:
`12ed060d5f899971f2e2bd0b8c6ed271c7a546085f87b0c374c4fc3a92b53fd8`.
Generator/trainer source identities and complete family IDs are in bundled
`studio/assets/jitter-model-v2/metadata.json`.

100,000 measured records in 192 independent generated families, ordinary,
aspheric and anamorphic, with 2 to 32 surfaces. The generator varies all twelve
asphere terms, cylinder rotations, element alignment, dispersion, configurations,
conjugates and both field axes. Each count/type has separate training,
calibration and test families. All perturbations/conditions stay together.
50,016 training, 25,008 calibration and 24,976 held-out records. Bundled study
prescriptions are acceptance-only and were not used for training.

37,244 objective records passed paired 15/31 pupil-grid convergence; 69,018
records were feasible under the generator's finite geometry/transport checks.
Other records contribute feasibility evidence without inventing objective
labels. A 64-family independent readback audit reproduced labels and 98.4375%
remained converged at grid 63. There were zero exact descriptor duplicates across
splits. This audit does not prove all near-optical equivalence or replace expert
review of prescription families.

Fourteen heads predict geometric spot RMS, X/Y focal length, transmission,
clipping, distortion, X/Y chromatic centroid, directional X/Y focus, RMS focus,
blur-circle radius, geometric coma proxy and feasibility. Each member is inverted
from signed nonlinear metric normalization before physical-unit uncertainty.
Calibration-family error floors and 90% interval multipliers are retained.

Compared three residual tanh neural networks (96 hidden units) with three
histogram-boosted tree members. Trees won on mean calibration normalized MSE,
0.38690 versus 0.66108. Test families were excluded from selection. NumPy tree
inference matched the training library at 1e-7. Training dependencies are
source-only and excluded from the tester runtime. See the official
[histogram gradient boosting documentation](https://scikit-learn.org/stable/modules/generated/sklearn.ensemble.HistGradientBoostingRegressor.html).

Search admission compares conventional, local-only, pretrained-only and hybrid
runs at the same Quick budget and seeds 42 to 44, including ranking and independent
31/47-grid CPU verification time. Unreached verified thresholds count as failure.
Both 2x median time-to-verified-merit and 15% better median verified merit must
pass separately for each family without lowering feasibility. Current results
admit no families. See [measured results](navigation10-results.md) and the shipped
qualification JSON. Experimental guidance is off by default.

Circle-criterion focal focus, wave/image/flare, physical weighting, barrel and
unfamiliar descriptors abstain. All six bundled studies currently abstain on
familiarity checks; conventional/local measured search continues. Wider coverage
is an experimental capability rather than a qualified universal accelerator.

Source tools: `train_jitter10.py`, `train_jitter10_models.py`, `audit_jitter10.py`
and `qualify_jitter10.py`. No private simulator code or datasets are included.

## Historical pilot v1 (0.9.0 evidence)

Model ID: `lens-studio-jitter-pilot-v1`. Descriptor contract 1; three NumPy tanh
networks, 64 hidden units each. Runtime inference is offline and ranks proposals.
Physical evaluation and independent validation decide candidate acceptance.

Weights SHA-256:
`939dc6a51add08626b737f7e9815aa24c669d330197b459b5b720411af369138`.
Corpus SHA-256:
`75a206c454ffb91045dc9d113f98ef9bd730668d33fd7917cdfe662e71e00d1e`.
Generator source SHA-256 and exact family split are in `metadata.json`.

5,000 generated prescriptions/condition records, 4,741 feasible by physical-solver
and sampled geometry checks. Complete family split: 36 training families/3,750
records; 12 held-out families/1,250 records. Three held-out families at each of
one, two, three and four elements. Perturbations and conditions never cross split.
A separate 2% complete-geometry/refractive-index near-duplicate audit found zero
cross-split matches. Expert review and all possible optical equivalence remain
outside that audit's proof.

Labels: independent FP64 CPU optical solver, seven-point pupil-grid setting;
actual measured RMS, X/Y focal length, transmission and feasibility. Training:
NumPy Adam, seeds 882 to 884, masked regression plus feasibility head. Prediction
errors and the normalized feature envelope are recorded in metadata.

Search qualification: 12 held-out families × three seeds, paired Quick-budget
conventional and experimental-guided runs. Median provisional time to the same
search merit was 2.04× faster; median independently verified merit improvement
was 0%. Verified feasibility was 100% for both. The 15% quality target failed;
time to a verified threshold was not established by the provisional history metric.
`performance_admitted` is false. Experimental guidance is off by default.

Coverage: aligned spherical/planar 2 to 8 surfaces, fields ≤6°, 486 to 656 nm,
1,200 to 6,000 mm subject distance, familiar normalized descriptors. Other goals,
structures, physical models and design regions continue conventional/local search.
The 100,000-record expansion and wave/bokeh/flare-specific heads are not this model.

Source-only tools: `scripts/train_jitter9.py`, `audit_jitter9_corpus.py`,
`qualify_jitter9.py`. Training dependencies are not required by the tester.
No private GPUFlareSimulator code or datasets are included.
