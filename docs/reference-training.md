# Local reference training

The experimental reference learner uses reviewed optical prescriptions to learn distributions of focal-length-normalized surface radii and spacings. It groups compatible surface layouts, weights each design family equally, and fits a Gaussian shape prior with covariance shrinkage. This is a small statistical model, not a pretrained neural lens designer. Glass choices, apertures, asphere terms and focus motion are not learned.

Reference guidance and the online Gaussian-process proposal ranker are separate options. Both remain subject to exact ray tracing, geometry limits, asphere cost, and improvement checks. No general performance benefit has been demonstrated.

## Prepare references

Import each source into a native `.lens` project and review its complete prescription, units, glass model, stop, image plane, field angles, wavelengths, aperture, and subject distance. Use a static configuration. Record the original patent or design family so variants of the same design cannot enter both training and holdout sets. A product name or source quality flag does not establish prescription accuracy.

Create a JSON manifest beside the reviewed projects. Record review, alteration, family and source information explicitly:

```json
{
  "schema": 1,
  "limits": {
    "min_valid_fraction": 0.6,
    "max_rms_over_efl": 0.005,
    "max_abs_distortion_percent": 10
  },
  "records": [
    {
      "path": "reviewed-lens.lens",
      "family": "original-patent-family",
      "source": "Source citation and prescription example number",
      "verified_prescription": true,
      "altered": false
    }
  ]
}
```

These are editable screening thresholds. They do not define a good lens and do not certify manufacturing. The trainer measures every listed field and wavelength at the saved image plane and subject distance; it does not silently refocus poor references. A single reference cannot train a usable covariance prior. At least two distinct training families with compatible topology are needed in addition to held-out families.

## Train and use

This empirical prior belongs to the legacy randomized search API; the current Jitter workbench uses its separate measured local models and bundled guidance. From a source checkout, train a reviewed manifest with `studio.reference_library.train_library(manifest_path)` and save the returned dictionary as JSON. The report lists accepted conditions and metrics, rejected records and reasons, and the family split. The deterministic split reserves approximately 20% of families. Exact duplicates and near-identical normalized prescriptions are excluded. Manual family/source review remains necessary; a numerical similarity threshold cannot establish independent provenance.

The legacy search reads the model path from `project.jitter.reference_model`. Every third proposal can use a compatible learned shape prior within the current radius, glass-thickness and air-gap bounds. Active glass and apertures stay fixed. If no compatible prior exists, ordinary randomized search continues. Holdout prescriptions remain excluded from training starts.

Models contain the reference prescriptions and provenance. Keep private models local. The application does not upload them or bundle them into the release. A native project stores the model path; a portable .lenspack includes that dependency. Treat portable projects containing private models as private data. A missing model raises an error rather than silently changing the solver.

## Supplied archive

The supplied GPUFlareSim archive contains 1,342 lens JSON files. Some library records explicitly describe omitted aspheric terms and widened apertures. Its aperture-offset conventions and provenance have not been independently qualified. No model has been trained on that archive, and no claim is made that those entries are faithful production prescriptions. Review and conversion are required before admission.

Validation so far uses original synthetic fixtures for the training pipeline. Meaningful benefit still requires real reviewed references and equal-budget solver comparisons on unseen lens families, with focal length, f-number, field coverage and focus distance matched.
