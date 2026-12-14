# Jitter pilot v1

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
NumPy Adam, seeds 882–884, masked regression plus feasibility head. Prediction
errors and the normalized feature envelope are recorded in metadata.

Search qualification: 12 held-out families × three seeds, paired Quick-budget
conventional and experimental-guided runs. Median provisional time to the same
search merit was 2.04× faster; median independently verified merit improvement
was 0%. Verified feasibility was 100% for both. The 15% quality target failed;
time to a verified threshold was not established by the provisional history metric.
`performance_admitted` is false. Experimental guidance is off by default.

Coverage: aligned spherical/planar 2–8 surfaces, fields ≤6°, 486–656 nm,
1,200–6,000 mm subject distance, familiar normalized descriptors. Other goals,
structures, physical models and design regions continue conventional/local search.
The 100,000-record expansion and wave/bokeh/flare-specific heads are not this model.

Source-only tools: `scripts/train_jitter9.py`, `audit_jitter9_corpus.py`,
`qualify_jitter9.py`. Training dependencies are not required by the tester.
No private GPUFlareSimulator code or datasets are included.
