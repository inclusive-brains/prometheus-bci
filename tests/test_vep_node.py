"""The VEP node: trials marked by events, cut from a stream and decoded."""

import json
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

import nodes.classification.vep as vep
from nodes.classification.vep import VEPDecoder
from tests.test_vep import PATTERN, RATE, _cvep_trials, _pink

T0 = pd.Timestamp("2026-01-01 10:00:00")
CHANNELS = ["F3", "F4", "C3", "Cz", "P3", "Pz", "O1", "O2"]
NOT_READY = SimpleNamespace(ready=lambda: False)


@pytest.fixture(autouse=True)
def events_as_frames(monkeypatch):
    # conftest's make_event returns a dict; the node concatenates DataFrames as Timeflux gives them
    monkeypatch.setattr(vep, "make_event", lambda label, data, serialize=False: pd.DataFrame(
        [[label, data]], columns=["label", "data"], index=[pd.Timestamp("2026-01-01")]))


def _stream(node, signal, start, events=()):
    """Feed (channels, samples) to the node in 0.1 s chunks; returns the events it sent."""
    index = pd.date_range(start, periods=signal.shape[1], freq=pd.Timedelta(seconds=1 / RATE), tz="UTC")
    data = pd.DataFrame(signal.T, columns=CHANNELS, index=index)
    out, events = [], list(events)
    for i in range(0, len(data), 25):
        chunk = data.iloc[i:i + 25]
        due = [e for e in events if e[0] <= chunk.index[-1].tz_convert(None)]
        events = [e for e in events if e not in due]
        node.i = SimpleNamespace(ready=lambda: True, data=chunk, meta={"rate": RATE})
        node.i_events = SimpleNamespace(ready=lambda: True, data=pd.DataFrame(
            {"label": [e[1] for e in due], "data": [json.dumps(e[2]) if e[2] else None for e in due]},
            index=[e[0] for e in due])) if due else NOT_READY
        node.o = SimpleNamespace(data=None)
        node.update()
        if node.o.data is not None:
            out += [(r.label, r.data) for r in node.o.data.itertuples()]
    return out


def test_ssvep_trials_are_decoded_without_calibration():
    freqs = {"up": 9.0, "right": 10.5, "down": 12.5, "left": 14.5}
    rng = np.random.default_rng(0)
    t = np.arange(RATE * 12) / RATE
    signal = _pink(rng, (8, t.size))
    events, expected = [], ["down", "up", "left"]
    for k, label in enumerate(expected):
        onset = 1.0 + 3.5 * k
        on = (t >= onset + 0.14) & (t < onset + 2.2)
        signal[:, on] += 0.6 * PATTERN[:, None] * np.sin(2 * np.pi * freqs[label] * t[on])
        events.append((T0 + pd.Timedelta(seconds=onset), "ssvep_trial", {"target": label, "phase": "test"}))
    node = VEPDecoder("ssvep", freqs, length=2.0)
    out = [d for label, d in _stream(node, signal, T0, events) if label == "ssvep_prediction"]
    assert [d["target"] for d in out] == expected
    assert all(d["correct"] for d in out)
    assert set(out[0]["scores"]) == set(freqs)


def test_cvep_needs_calibration_then_decodes():
    lags = {"A": 0, "B": 15, "C": 30, "D": 45}
    cycle = int(round(63 / 60 * RATE))
    length = 2 * cycle / RATE
    node = VEPDecoder("cvep", lags, length=length, channels=CHANNELS)

    def session(labels, phase, seed, start):
        X, y = _cvep_trials({label: lags[label] for label in dict.fromkeys(labels)}, n_per_class=labels.count(labels[0]), snr=0.4, seed=seed)
        signal, events = [], []
        for k, (trial, label) in enumerate(zip(X, y)):
            gap = np.random.default_rng(k).normal(0, 1, (8, RATE // 2))
            events.append((start + pd.Timedelta(seconds=(sum(s.shape[1] for s in signal) + gap.shape[1]) / RATE), "cvep_trial", {"target": label, "phase": phase}))
            signal += [gap, trial]
        signal.append(np.zeros((8, RATE)))
        return np.concatenate(signal, axis=1), events

    signal, events = session(["A"] * 20, "test", 5, T0)
    out = _stream(node, signal[:, :RATE * 5], T0, events[:1])
    assert out[0][1]["error"] == "not calibrated"

    start = T0 + pd.Timedelta(minutes=5)
    signal, events = session(["A"] * 12 + ["B"] * 12 + ["C"] * 12 + ["D"] * 12, "calibration", 1, start)
    events.append((start + pd.Timedelta(seconds=signal.shape[1] / RATE - 0.2), "cvep_train", None))
    out = _stream(node, signal, start, events)
    assert out[-1] == ("cvep_model", {"trained": True, "trials": 48, "error": None})

    start = T0 + pd.Timedelta(minutes=10)
    signal, events = session(["A"] * 5 + ["B"] * 5 + ["C"] * 5 + ["D"] * 5, "test", 2, start)
    out = [d for label, d in _stream(node, signal, start, events) if label == "cvep_prediction"]
    assert len(out) == 20
    assert sum(d["correct"] for d in out) >= 18


def test_missing_samples_are_reported_not_guessed():
    node = VEPDecoder("ssvep", {"a": 10.0, "b": 12.0}, length=2.0)
    signal = np.random.default_rng(0).normal(size=(8, RATE * 4))
    events = [(T0 - pd.Timedelta(seconds=1.5), "ssvep_trial", {"target": "a"})]  # began before the stream
    out = _stream(node, signal, T0, events)
    assert out[0][1]["error"] == "EEG samples missing for this trial"


def test_bad_arguments():
    with pytest.raises(ValueError):
        VEPDecoder("p300", {"a": 1})
    with pytest.raises(ValueError):
        VEPDecoder("ssvep", {})


def test_a_source_slower_than_its_nominal_rate_keeps_its_frequencies():
    """The simulated EEG delivers about 6% fewer samples than announced: decode by time, not by count."""
    freqs = {"up": 9.0, "right": 10.5, "down": 12.5, "left": 14.5}
    true_rate = 0.94 * RATE
    n = int(12 * true_rate)
    t = np.arange(n) / true_rate
    signal = _pink(np.random.default_rng(0), (8, n))
    events, expected = [], ["down", "up", "left"]
    for k, label in enumerate(expected):
        onset = 1.0 + 3.5 * k
        on = (t >= onset + 0.14) & (t < onset + 2.3)
        signal[:, on] += 0.6 * PATTERN[:, None] * np.sin(2 * np.pi * freqs[label] * t[on])
        events.append((T0 + pd.Timedelta(seconds=onset), "ssvep_trial", {"target": label, "phase": "test"}))
    node = VEPDecoder("ssvep", freqs, length=2.0)
    index = T0 + pd.to_timedelta(t, unit="s")
    data = pd.DataFrame(signal.T, columns=CHANNELS, index=index)
    out, pending = [], list(events)
    for i in range(0, n, 24):
        chunk = data.iloc[i:i + 24]
        due = [e for e in pending if e[0] <= chunk.index[-1]]
        pending = [e for e in pending if e not in due]
        node.i = SimpleNamespace(ready=lambda: True, data=chunk, meta={"rate": RATE})  # announces 250 Hz
        node.i_events = SimpleNamespace(ready=lambda: True, data=pd.DataFrame(
            {"label": [e[1] for e in due], "data": [json.dumps(e[2]) for e in due]}, index=[e[0] for e in due])) if due else NOT_READY
        node.o = SimpleNamespace(data=None)
        node.update()
        if node.o.data is not None:
            out += [r.data for r in node.o.data.itertuples() if r.label == "ssvep_prediction"]
    assert [d["target"] for d in out] == expected


def test_a_hole_in_the_stream_is_reported():
    node = VEPDecoder("ssvep", {"a": 10.0, "b": 12.0}, length=2.0)
    signal = np.random.default_rng(0).normal(size=(8, RATE * 6))
    index = pd.date_range(T0, periods=signal.shape[1], freq=pd.Timedelta(seconds=1 / RATE))
    data = pd.DataFrame(signal.T, columns=CHANNELS, index=index)
    data = pd.concat([data.iloc[:RATE * 2], data.iloc[RATE * 3:]])  # one second lost during the trial
    node.i = SimpleNamespace(ready=lambda: True, data=data, meta={"rate": RATE})
    node.i_events = SimpleNamespace(ready=lambda: True, data=pd.DataFrame(
        {"label": ["ssvep_trial"], "data": ['{"target": "a"}']}, index=[T0 + pd.Timedelta(seconds=1)]))
    node.o = SimpleNamespace(data=None)
    node.update()
    assert node.o.data.iloc[0]["data"]["error"] == "EEG samples missing for this trial"
