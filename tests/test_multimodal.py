"""Multimodal fusion: the configured weights, whatever each source's rate."""

from types import SimpleNamespace

import pandas as pd
import pytest

import nodes.vision.multimodal_metric as mm
from nodes.vision.multimodal_metric import MultimodalMetric

WEIGHTS = {'PPG_Stress_Metric': 0.5, 'eeg_stress': 0.2, 'stress': 0.3}
T = pd.Timestamp("2026-01-01")


def _run(node, ports):
    node.iterate = lambda pattern: [(k, k[2:], SimpleNamespace(ready=lambda: True, data=v)) for k, v in ports.items()]
    node.o = SimpleNamespace(data=None)
    node.update()
    return node.o.data


def test_weights_hold_when_the_camera_sends_ten_times_more(monkeypatch):
    monkeypatch.setattr(mm.time, "time", lambda: 1000.0)
    node = MultimodalMetric(metrics_weights=WEIGHTS, multimodal_metric="multimodal_stress")
    out = _run(node, {
        "i_ppg": pd.DataFrame({"PPG_Stress_Metric": [0.9]}, index=[T]),
        "i_eeg": pd.DataFrame({"eeg_stress": ["0.9"]}, index=[T]),
        "i_facial": pd.DataFrame({"stress": [0.2] * 10}, index=pd.date_range(T, periods=10, freq="100ms")),
    })
    assert out["multimodal_stress"].iloc[0] == pytest.approx(0.5 * 0.9 + 0.2 * 0.9 + 0.3 * 0.2)


def test_a_slower_source_keeps_counting_until_it_goes_stale(monkeypatch):
    clock = {"now": 1000.0}
    monkeypatch.setattr(mm.time, "time", lambda: clock["now"])
    node = MultimodalMetric(metrics_weights=WEIGHTS, max_age=10)
    _run(node, {"i_ppg": pd.DataFrame({"PPG_Stress_Metric": [1.0]}, index=[T])})
    clock["now"] = 1005.0
    out = _run(node, {"i_facial": pd.DataFrame({"stress": [0.0]}, index=[T])})
    assert out.iloc[0, 0] == pytest.approx(0.5 / 0.8)  # PPG still fresh: 0.5*1 + 0.3*0, over 0.8
    clock["now"] = 1020.0
    out = _run(node, {"i_facial": pd.DataFrame({"stress": [0.0]}, index=[T])})
    assert out.iloc[0, 0] == pytest.approx(0.0)  # PPG silent for 20 s: left out


def test_nothing_new_gives_no_output():
    node = MultimodalMetric(metrics_weights=WEIGHTS)
    assert _run(node, {}) is None
