"""Tests for the HRV nodes themselves (not copies of their formulas)."""

from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest

import nodes.physio.ppg as ppg
from nodes.physio.ppg import ArousalMetric, HRVTimeDomainCalculator, rr_intervals_ms

RR_MS = 60000 / 70  # 70 bpm


def _peaks(seconds, rr_ms=RR_MS):
    start = pd.Timestamp("2026-01-01")
    return pd.date_range(start, start + pd.Timedelta(seconds=seconds), freq=pd.Timedelta(milliseconds=rr_ms))


def _port(index, columns=None):
    data = pd.DataFrame(columns or {"peak": np.ones(len(index))}, index=index)
    return SimpleNamespace(ready=lambda: True, data=data)


class TestRRIntervals:

    def test_regular_beats(self):
        rr = rr_intervals_ms(_peaks(10))
        assert len(rr) > 0
        assert np.allclose(rr, RR_MS)

    def test_unsorted_and_duplicated_times(self):
        times = _peaks(5)
        rr = rr_intervals_ms(list(reversed(times)) + [times[2]])
        assert np.allclose(rr, RR_MS)

    def test_missed_and_extra_peaks_are_dropped(self):
        t0 = pd.Timestamp("2026-01-01")
        times = [t0 + pd.Timedelta(milliseconds=ms) for ms in (0, 857, 1714, 1800, 4285)]
        # 857, 857 kept; 86 ms (extra peak) and 2485 ms (missed peak) dropped
        assert np.allclose(rr_intervals_ms(times), [857, 857])


class TestHRVTimeDomainCalculator:
    """The graph feeds 10 s windows every second: they overlap."""

    @pytest.fixture(autouse=True)
    def fake_neurokit(self, monkeypatch):
        # hrv_time stand-in: reports the mean of the intervals it was given.
        fake = SimpleNamespace(
            intervals_to_peaks=lambda rr, sampling_rate: np.asarray(rr),
            hrv_time=lambda peaks, sampling_rate, show: pd.DataFrame({"HRV_MeanNN": [np.mean(peaks)]}),
        )
        monkeypatch.setattr(ppg, "nk", fake)

    def test_overlapping_windows_give_the_true_interval(self):
        node = HRVTimeDomainCalculator()
        peaks = _peaks(60)
        outputs = []
        for start in pd.date_range(peaks[0], periods=50, freq="1s"):
            window = peaks[(peaks >= start) & (peaks < start + pd.Timedelta(seconds=10))]
            node.i = _port(window)
            node.o = SimpleNamespace(data=None)
            node.update()
            outputs.append(node.o.data)
        means = [o["HRV_MeanNN"].iloc[0] for o in outputs]
        assert np.allclose(means, RR_MS)

    def test_output_is_indexed_by_the_last_peak(self):
        node = HRVTimeDomainCalculator()
        window = _peaks(10)
        node.i = _port(window)
        node.o = SimpleNamespace(data=None)
        node.update()
        assert node.o.data.index[0] == window[-1]

    def test_too_few_intervals_give_no_output(self):
        node = HRVTimeDomainCalculator(min_intervals=3)
        node.i = _port(_peaks(2))
        node.o = SimpleNamespace(data=None)
        node.update()
        assert node.o.data is None


class TestArousalMetric:

    def _arousal(self, mean_nn, rmssd=60, sdsd=60):
        node = ArousalMetric()
        node.i = _port(pd.DatetimeIndex([pd.Timestamp("2026-01-01")]),
                       {"HRV_MeanNN": [mean_nn], "HRV_RMSSD": [rmssd], "HRV_SDSD": [sdsd]})
        node.o = SimpleNamespace(data=None)
        node.update()
        return node.o.data["PPG_Arousal_Metric"].iloc[0]

    def test_mean_nn_is_in_milliseconds(self):
        # A resting 857 ms (70 bpm) must not count as minimal arousal from MeanNN alone.
        fast, rest, slow = self._arousal(600), self._arousal(857), self._arousal(1200)
        assert fast > rest > slow

    def test_can_reach_full_range(self):
        assert self._arousal(600, rmssd=20, sdsd=20) == pytest.approx(1.0)
        assert self._arousal(1200, rmssd=100, sdsd=100) == pytest.approx(0.0)
