"""The mains filter: 50 and 60 Hz out, at every headset's sampling rate."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest

from nodes.eeg.mains import Notch, notch_filters


def _amplitudes(values, rate, frequencies):
    spectrum = np.abs(np.fft.rfft(values * np.hanning(len(values)))) / (len(values) / 4)
    freqs = np.fft.rfftfreq(len(values), 1 / rate)
    return [spectrum[np.argmin(np.abs(freqs - f))] for f in frequencies]


def _run(rate, seconds=6, chunk=0.1, node=None, frequencies=(10.0, 50.0, 60.0), meta=True):
    t = np.arange(int(seconds * rate)) / rate
    signal = sum(np.sin(2 * np.pi * f * t) for f in frequencies if f < 0.5 * rate) + 100.0   # on an offset
    index = pd.date_range("2026-01-01", periods=len(t), freq=pd.Timedelta(seconds=1 / rate))
    data = pd.DataFrame({"C3": signal, "C4": -signal}, index=index)
    node = node or Notch()
    node.logger = MagicMock()
    out, size = [], max(1, int(chunk * rate))
    for k in range(0, len(data), size):
        node.i = SimpleNamespace(ready=lambda: True, data=data.iloc[k:k + size], meta={"rate": rate} if meta else {})
        node.o = SimpleNamespace(data=None, meta=None)
        node.update()
        out.append(node.o.data)
    return data, pd.concat(out), node


@pytest.mark.parametrize("rate", [128, 200, 250, 256, 500])
def test_removes_the_mains_and_keeps_the_eeg(rate):
    data, out, node = _run(rate)
    assert out.index.equals(data.index) and list(out.columns) == ["C3", "C4"] and node.o.meta == {"rate": rate}
    settled = out["C3"].to_numpy()[2 * rate:]
    ten, fifty, sixty = _amplitudes(settled - settled.mean(), rate, (10.0, 50.0, 60.0))
    assert ten == pytest.approx(1.0, abs=0.05) and fifty < 0.02 and sixty < 0.02
    assert out["C3"].iloc[0] == pytest.approx(data["C3"].iloc[0], abs=1.5)      # no start-up jump from the offset


def test_a_band_the_rate_cannot_carry_is_skipped():
    # 200 Hz (OpenBCI Ganglion): a 100 Hz band sits on the Nyquist frequency and cannot be designed
    assert len(notch_filters(200, (50, 60, 100))) == 2
    assert len(notch_filters(100)) == 0 and len(notch_filters(120)) == 1
    data, out, _ = _run(100)
    assert np.allclose(out.to_numpy(), data.to_numpy())


def test_chunks_give_the_same_signal_as_one_piece():
    _, chunked, _ = _run(250, chunk=0.1)
    _, whole, _ = _run(250, chunk=10)
    assert np.allclose(chunked.to_numpy(), whole.to_numpy())


def test_a_stream_without_a_rate_is_passed_on():
    data, out, node = _run(250, meta=False)
    assert np.allclose(out.to_numpy(), data.to_numpy())
    node.logger.warning.assert_called_once()
    _, out, _ = _run(250, meta=False, node=Notch(rate=250))
    assert _amplitudes(out["C3"].to_numpy()[500:] - 100.0, 250, (50.0,))[0] < 0.02


def test_one_frequency_only():
    _, out, _ = _run(250, node=Notch(frequencies=[50]))
    fifty, sixty = _amplitudes(out["C3"].to_numpy()[500:] - 100.0, 250, (50.0, 60.0))
    assert fifty < 0.02 and sixty > 0.9
