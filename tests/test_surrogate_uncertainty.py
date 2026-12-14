"""Proposal uncertainty agrees with an independent dense covariance solve."""
import numpy as np
import pytest

from studio.surrogate import Surrogate


@pytest.mark.parametrize('duplicates', [False, True])
def test_posterior_mean_and_uncertainty_match_dense_covariance(duplicates):
    rng = np.random.default_rng(7)
    training = rng.uniform(0., 1., (48, 3))
    if duplicates:
        training[24:] = training[:24]
    labels = training[:, 0]**2 + .2*training[:, 1]
    model = Surrogate()
    for point, value in zip(training, labels):
        model.add(point, value)
    assert model.fit()
    queries = np.concatenate([training[:4], rng.uniform(0., 1., (16, 3))])
    # Build the published RBF covariance independently of Surrogate.kernel and
    # use a general dense solve rather than its Cholesky prediction path.
    covariance = np.exp(-np.sum((training[:, None] - training[None, :])**2, axis=2)/(6*.15**2))
    covariance += np.eye(len(training))*1e-5
    cross = np.exp(-np.sum((queries[:, None] - training[None, :])**2, axis=2)/(6*.15**2))
    mean = cross @ np.linalg.solve(covariance, (labels - labels.mean())/labels.std())
    variance = np.maximum(0., 1. - np.sum(cross*np.linalg.solve(covariance, cross.T).T, axis=1))
    predicted, uncertainty = model.predict(queries)
    np.testing.assert_allclose(predicted, mean*labels.std() + labels.mean(), atol=1e-11, rtol=1e-11)
    np.testing.assert_allclose(uncertainty, np.sqrt(variance)*labels.std(), atol=1e-10, rtol=1e-8)
    assert np.isfinite(uncertainty).all()
    assert np.all(uncertainty >= 0.)
