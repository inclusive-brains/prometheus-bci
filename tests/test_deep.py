"""The braindecode bridge (skipped where braindecode and PyTorch are not installed)."""

import numpy as np
import pytest

pytest.importorskip("torch")
pytest.importorskip("braindecode")

from estimators.deep import BraindecodeClassifier  # noqa: E402


def _epochs(n=60, seed=0):
    """Two classes told apart by 10 Hz power on channel 0 or 1."""
    rng = np.random.default_rng(seed)
    t = np.arange(200) / 250
    X = rng.normal(0, 1, (n, 4, 200))
    y = np.array(["LEFT", "RIGHT"] * (n // 2))
    for i in range(n):
        X[i, 0 if y[i] == "LEFT" else 1] += 4 * np.sin(2 * np.pi * 10 * t + rng.uniform(0, 6.28))
    return X, y


def test_learns_and_gives_probabilities():
    X, y = _epochs()
    clf = BraindecodeClassifier(model="ShallowFBCSPNet", sfreq=250, max_epochs=40).fit(X[:40], y[:40])
    proba = clf.predict_proba(X[40:])
    assert proba.shape == (20, 2)
    assert np.allclose(proba.sum(axis=1), 1, atol=1e-3)
    assert list(clf.classes_) == ["LEFT", "RIGHT"]
    assert (clf.predict(X[40:]) == y[40:]).mean() >= 0.8


def test_wrong_shape_and_unknown_model():
    X, y = _epochs(8)
    with pytest.raises(ValueError, match="trials, channels, times"):
        BraindecodeClassifier().fit(X.reshape(8, -1), y)
    with pytest.raises(ValueError, match="no model named"):
        BraindecodeClassifier(model="NotAModel").fit(X, y)
