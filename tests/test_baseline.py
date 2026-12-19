"""Metrics against the person's resting baseline."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest

from nodes.metrics.baseline import BaselineNormalize, normal_cdf

NOT_READY = SimpleNamespace(ready=lambda: False)


def _port(df):
    return SimpleNamespace(ready=lambda: True, data=df)


def _events(*labels):
    return _port(pd.DataFrame({"label": list(labels), "data": [None] * len(labels)}))


def _step(node, values=None, events=None, column="eeg_stress"):
    node.i = _port(pd.DataFrame({column: values})) if values is not None else NOT_READY
    node.i_events = events or NOT_READY
    node.o = SimpleNamespace(data=None)
    node.update()
    return node.o.data


@pytest.fixture
def node():
    n = BaselineNormalize(min_values=10)
    n.logger = MagicMock()
    return n


def test_passes_through_before_any_baseline(node):
    out = _step(node, ["0.3", "0.7"])  # EventToSignal sends numbers as JSON strings
    assert out["eeg_stress"].tolist() == [0.3, 0.7]


def test_values_against_the_baseline(node):
    rng = np.random.default_rng(0)
    rest = rng.normal(0.4, 0.05, 60)
    _step(node, events=_events("baseline_begins"))
    for chunk in np.split(rest, 6):
        _step(node, list(chunk))
    _step(node, events=_events("baseline_ends"))
    mean, std = rest.mean(), rest.std(ddof=1)
    out = _step(node, [mean, mean + std, mean - 2 * std])["eeg_stress"]
    assert out.tolist() == pytest.approx([0.5, normal_cdf(1), normal_cdf(-2)])


def test_short_baseline_is_ignored(node):
    _step(node, [0.4, 0.5], events=_events("baseline_begins"))
    _step(node, events=_events("baseline_ends"))
    assert _step(node, [0.9])["eeg_stress"].tolist() == [0.9]
    node.logger.warning.assert_called_once()


def test_flat_baseline_is_ignored(node):
    _step(node, [0.4] * 20, events=_events("baseline_begins"))
    _step(node, events=_events("baseline_ends"))
    assert _step(node, [0.9])["eeg_stress"].tolist() == [0.9]


def test_only_listed_columns(node):
    node.columns = ["stress"]
    data = {"stress": list(np.linspace(0, 1, 20)), "head_speed": list(np.linspace(0, 5, 20))}
    node.i = _port(pd.DataFrame(data))
    node.i_events = _events("baseline_begins")
    node.o = SimpleNamespace(data=None)
    node.update()
    _step(node, events=_events("baseline_ends"))
    node.i = _port(pd.DataFrame({"stress": [0.5], "head_speed": [9.0]}))
    node.i_events = NOT_READY
    node.update()
    assert node.o.data["stress"].iloc[0] == pytest.approx(0.5)
    assert node.o.data["head_speed"].iloc[0] == 9.0


def test_a_new_baseline_replaces_the_previous(node):
    for level in (0.2, 0.8):
        _step(node, events=_events("baseline_begins"))
        _step(node, list(np.random.default_rng(1).normal(level, 0.05, 20)))
        _step(node, events=_events("baseline_ends"))
    assert _step(node, [0.8])["eeg_stress"].iloc[0] == pytest.approx(0.5, abs=0.1)


def test_without_passthrough_nothing_comes_out_before_a_baseline():
    n = BaselineNormalize(passthrough=False)
    n.logger = MagicMock()
    assert _step(n, [0.3, 0.7]) is None
