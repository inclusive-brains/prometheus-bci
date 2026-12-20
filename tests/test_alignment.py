"""Riemannian recentering between sessions (skipped without pyRiemann)."""

import pickle

import numpy as np
import pytest

pytest.importorskip("pyriemann")

from pyriemann.estimation import Covariances  # noqa: E402
from pyriemann.tangentspace import TangentSpace  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.pipeline import make_pipeline  # noqa: E402

from estimators.alignment import Recenter, recenter_by_group, whiten  # noqa: E402


def _session(seed, mixing, trials=40, channels=6, samples=200):
    """Two classes differing by the variance of a source, seen through a session-specific mixing."""
    rng = np.random.default_rng(seed)
    X, y = [], []
    for k in range(trials):
        sources = rng.normal(size=(channels, samples))
        sources[0 if k % 2 == 0 else 1] *= 3.0
        X.append(mixing @ sources)
        y.append(k % 2)
    return np.array(X), np.array(y)


def _mixing(seed, channels=6, strength=0.6):
    rng = np.random.default_rng(seed)
    return np.eye(channels) + strength * rng.normal(size=(channels, channels))


def _order(X, y, seed=0):
    order = np.random.default_rng(seed).permutation(len(y))
    return X[order], y[order]


def test_recentered_matrices_have_identity_as_mean():
    from estimators.alignment import _pyriemann
    mean_riemann = _pyriemann("mean", "mean_riemann")
    covs = Covariances("oas").transform(_session(0, _mixing(1))[0])
    out = Recenter().fit_transform(covs)
    assert np.allclose(mean_riemann(out), np.eye(6), atol=1e-5)
    assert np.allclose(whiten(covs[:1], covs[0])[0], np.eye(6), atol=1e-8)


def test_a_model_from_one_session_works_on_another_once_recentered():
    train, test = _session(0, _mixing(1)), _order(*_session(5, _mixing(2), trials=80))
    plain = make_pipeline(Covariances("oas"), TangentSpace(), LogisticRegression()).fit(*train)
    recentered = make_pipeline(Covariances("oas"), Recenter(), TangentSpace(), LogisticRegression()).fit(*train)
    recentered = pickle.loads(pickle.dumps(recentered))  # as a saved model loaded for a new session
    plain_score = plain.score(*test)
    # the running mean needs a few matrices: judge the second half of the session
    predictions = recentered.predict(test[0])
    score = (predictions[40:] == test[1][40:]).mean()
    assert score >= 0.9
    assert score > plain_score + 0.1


def test_a_loaded_model_starts_a_new_session():
    covs = Covariances("oas").transform(_session(0, _mixing(1))[0])
    recenter = Recenter().fit(covs)
    assert recenter.count_ == len(covs)
    loaded = pickle.loads(pickle.dumps(recenter))
    assert loaded.count_ == 0
    other = Covariances("oas").transform(_session(3, _mixing(4))[0])
    loaded.transform(other)
    assert loaded.count_ == len(other)
    assert not np.allclose(loaded.reference_, recenter.reference_)


def test_not_adaptive_keeps_the_calibration_mean():
    covs = Covariances("oas").transform(_session(0, _mixing(1))[0])
    recenter = Recenter(adaptive=False).fit(covs)
    reference = recenter.reference_.copy()
    recenter.transform(covs[:5])
    assert np.array_equal(recenter.reference_, reference)


def test_recenter_by_group():
    from estimators.alignment import _pyriemann
    mean_riemann = _pyriemann("mean", "mean_riemann")
    a = Covariances("oas").transform(_session(0, _mixing(1))[0])
    b = Covariances("oas").transform(_session(1, _mixing(2))[0])
    out = recenter_by_group(np.concatenate([a, b]), [0] * len(a) + [1] * len(b))
    assert np.allclose(mean_riemann(out[:len(a)]), np.eye(6), atol=1e-5)
    assert np.allclose(mean_riemann(out[len(a):]), np.eye(6), atol=1e-5)
