"""Artifacts: blinks kept out of the spectra, artifacted windows kept from the decoder."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest
from scipy.signal import welch

from estimators.artifacts import Potato, blink_channels, blink_mask, clean_psd, covariance
from nodes.eeg.artifacts import Blinks, RejectArtifacts
from nodes.eeg.indices import eeg_indices
from nodes.eeg.ratio import bandpower

RATE = 250
CHANNELS = ["Fp1", "Fp2", "Fz", "C3", "C4", "Pz", "O1", "O2"]
BLINKS_AT = (1.5, 4.0, 6.5, 8.5)


def _eeg(seconds=10, seed=0, blinks=(), channels=CHANNELS):
    """Noise of about 10 uV with a 10 Hz rhythm at the back, and blinks of 150 uV at the front."""
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * RATE)) / RATE
    x = rng.normal(0, 10, (len(t), len(channels)))
    for k, name in enumerate(channels):
        if name[0] in "PO":
            x[:, k] += 15 * np.sin(2 * np.pi * 10 * t + k)
    for at in blinks:
        bump = np.exp(-0.5 * ((t - at) / 0.08) ** 2)   # about 0.3 s wide
        for k, name in enumerate(channels):
            x[:, k] += bump * {"Fp": 150.0, "Fz": 60.0}.get(name[:2], 10.0)
    index = pd.date_range("2026-01-01 10:00:00", periods=len(t), freq=pd.Timedelta(seconds=1 / RATE))
    return pd.DataFrame(x, columns=channels, index=index)


class TestBlinkMask:

    def test_frontal_polar_channels(self):
        assert blink_channels(["Fp1", "AF7", "F3", "Fz", "AFz", "C3", "FC5"]) == ["Fp1", "AF7", "AFz"]

    def test_finds_each_blink_and_nothing_else(self):
        mask = blink_mask(_eeg(blinks=BLINKS_AT), RATE)
        onsets = np.flatnonzero(np.diff(mask.astype(int)) == 1) / RATE
        assert len(onsets) == len(BLINKS_AT)
        for at, onset in zip(BLINKS_AT, onsets):
            assert at - 0.6 < onset < at          # starts before the peak, padding included
        assert 0.1 < mask.mean() < 0.3

    def test_marks_nothing_on_ordinary_eeg(self):
        assert not blink_mask(_eeg(), RATE).any()

    def test_no_frontal_channel_no_mask(self):
        data = _eeg(blinks=BLINKS_AT, channels=["C3", "C4", "Pz", "O1"])
        assert not blink_mask(data, RATE).any()

    def test_too_short_or_broken_signal(self):
        assert not blink_mask(_eeg(seconds=0.5), RATE).any()
        data = _eeg(blinks=BLINKS_AT)
        data.iloc[10, 0] = np.nan
        assert not blink_mask(data, RATE).any()


class TestCleanPsd:

    def test_bins_peak_and_power(self):
        rng = np.random.default_rng(0)
        t = np.arange(20 * RATE) / RATE
        freqs, psd, share = clean_psd((20 * np.sin(2 * np.pi * 10 * t) + rng.normal(0, 1, len(t)))[:, None], RATE)
        assert share == 1.0 and freqs[1] == pytest.approx(1.0) and freqs[psd[0].argmax()] == pytest.approx(10.0)
        freqs, psd, _ = clean_psd(rng.normal(0, 10, (60 * RATE, 1)), RATE)
        assert np.trapezoid(psd[0], freqs) == pytest.approx(100.0, rel=0.1)    # the variance of the noise

    def test_agrees_with_welch_on_noise(self):
        values = np.random.default_rng(1).normal(0, 10, (20 * RATE, 2))
        freqs, psd, _ = clean_psd(values, RATE)
        _, reference = welch(values.T, RATE, nperseg=RATE, noverlap=int(0.75 * RATE), average="median")
        band = (freqs >= 2) & (freqs <= 40)
        assert psd[:, band].mean() == pytest.approx(reference[:, band].mean(), rel=0.05)

    def test_masked_segments_are_left_out(self):
        clean, dirty = _eeg(seed=3), _eeg(seed=3, blinks=BLINKS_AT)
        fp1 = [0]
        theta = lambda f, p: p[0][(f >= 4) & (f <= 8)].mean()
        reference = theta(*clean_psd(clean.to_numpy()[:, fp1], RATE)[:2])
        unmasked = theta(*clean_psd(dirty.to_numpy()[:, fp1], RATE)[:2])
        f, p, share = clean_psd(dirty.to_numpy()[:, fp1], RATE, blink_mask(dirty, RATE))
        assert unmasked > 1.5 * reference
        assert theta(f, p) == pytest.approx(reference, rel=0.35)
        assert 0.3 < share < 0.9

    def test_blinks_every_second_leave_no_clean_segment(self):
        dense = tuple(np.arange(0.7, 10, 1.1))
        dirty = _eeg(seed=4, blinks=dense)
        values = dirty.to_numpy()[:, [0]]
        f, p, share = clean_psd(values, RATE, blink_mask(dirty, RATE))
        assert share < 0.1                                           # which is how a caller knows
        assert np.allclose(p, clean_psd(values, RATE)[1])            # every segment, as without a mask

    def test_everything_masked(self):
        values = _eeg().to_numpy()
        freqs, psd, share = clean_psd(values, RATE, np.ones(len(values), dtype=bool))
        assert share == 0.0 and np.all(np.isfinite(psd)) and psd.shape == (len(CHANNELS), len(freqs))


class TestIndicesDoNotFollowBlinks:

    def test_frontal_theta_indices(self):
        # Over 30 windows: one window's estimate is noisy, the blinks' share of it is not
        ratios = {"masked": [], "unmasked": []}
        for seed in range(30):
            clean, dirty = _eeg(seed=seed), _eeg(seed=seed, blinks=BLINKS_AT)
            reference = eeg_indices(clean, RATE)["workload"]
            ratios["masked"].append(eeg_indices(dirty, RATE)["workload"] / reference)
            ratios["unmasked"].append(eeg_indices(dirty, RATE, blinks=False)["workload"] / reference)
        assert np.median(ratios["unmasked"]) > 1.2                         # the blinks counted as theta
        assert np.median(ratios["masked"]) == pytest.approx(1.0, abs=0.1)

    def test_ratio_bandpower(self):
        bands = {"theta": (4, 8), "alpha": (8, 12)}
        masked, unmasked = [], []
        for seed in range(30):
            clean, dirty = _eeg(seed=seed), _eeg(seed=seed, blinks=BLINKS_AT)
            reference = bandpower(clean, RATE, bands)["theta"]["Fp1"]
            masked.append(bandpower(dirty, RATE, bands)["theta"]["Fp1"] / reference)
            unmasked.append(bandpower(dirty, RATE, bands, blinks=False)["theta"]["Fp1"] / reference)
        assert np.median(unmasked) > 1.5 and np.median(masked) == pytest.approx(1.0, abs=0.1)


def _window(seed, scale=None, seconds=2.0, channels=("C3", "Cz", "C4", "CP1", "CP2"), start=0.0):
    rng = np.random.default_rng(seed)
    n = int(seconds * RATE)
    mixing = np.eye(len(channels)) + 0.3
    x = rng.normal(0, 5, (n, len(channels))) @ mixing
    if scale is not None:
        x[:, 0] *= scale
    index = pd.date_range(pd.Timestamp("2026-01-01 10:00:00") + pd.Timedelta(seconds=start), periods=n,
                          freq=pd.Timedelta(seconds=1 / RATE))
    return pd.DataFrame(x, columns=list(channels), index=index)


class TestPotato:

    def test_covariance(self):
        matrix = covariance(_window(0))
        assert matrix.shape == (5, 5) and np.allclose(matrix, matrix.T) and np.all(np.linalg.eigvalsh(matrix) > 0)
        broken = _window(0); broken.iloc[3, 1] = np.nan
        assert covariance(broken) is None
        assert covariance(_window(0).iloc[:5]) is None       # fewer samples than twice the channels
        flat = _window(0); flat["C3"] = 0.0                    # one dead electrode: shrunk, still a matrix
        assert np.all(np.linalg.eigvalsh(covariance(flat)) > 0)
        assert covariance(_window(0) * 0.0) is None            # no signal at all

    def test_usual_windows_pass_and_an_artifact_does_not(self):
        potato = Potato(threshold=3.5).fit([covariance(_window(s)) for s in range(60)])
        usual = [potato.score(covariance(_window(s))) for s in range(100, 160)]
        assert np.mean(np.array(usual) > 3.5) < 0.1
        assert potato.score(covariance(_window(200, scale=4.0))) > 3.5

    def test_outliers_given_to_fit_do_not_move_the_centre(self):
        clean = [covariance(_window(s)) for s in range(60)]
        dirty = clean + [covariance(_window(s, scale=6.0)) for s in range(300, 306)]
        a, b = Potato(3.5).fit(clean), Potato(3.5).fit(dirty)
        assert np.allclose(a.centre_, b.centre_, rtol=0.05, atol=0.5)
        assert len(b.distances_) <= len(clean)

    def test_learning_moves_the_centre_and_forgets(self):
        potato = Potato(threshold=3.5, alpha=0.5, memory=5).fit([covariance(_window(s)) for s in range(20)])
        before = potato.centre_.copy()
        for s in range(400, 410):
            potato.learn(covariance(_window(s, scale=1.5)))
        assert not np.allclose(before, potato.centre_) and len(potato.distances_) == 5


class _Gate(RejectArtifacts):
    """The node with ports as Timeflux gives them: created when asked for, dynamic ones listed by iterate."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.logger = MagicMock()
        self.ports = {}

    def __getattr__(self, name):
        if name.startswith(("i_", "o_")):
            port = self.ports[name] = SimpleNamespace(data=None, meta=None)
            object.__setattr__(self, name, port)
            return port
        raise AttributeError(name)

    def iterate(self, pattern):
        prefix = pattern[:-1]
        return [(name, name[len(prefix):], port) for name, port in self.ports.items() if name.startswith(prefix)]

    def step(self, window=None, training=None, k=0):
        """One update with at most one window and one calibration epoch; returns what was passed on."""
        for name in list(self.ports):
            object.__delattr__(self, name)
        self.ports = {}
        for kind, data in (("window", window), ("training", training)):
            if data is not None:
                port = getattr(self, f"i_{kind}_{k}")
                port.data, port.meta = data, {"epoch": kind}
        self.update()
        passed = {kind: self.ports.get(f"o_{kind}_{k}") for kind in ("window", "training")}
        return {kind: port for kind, port in passed.items() if port is not None and port.data is not None}


def _warm(gate, seconds=16.0):
    k = 0
    for k, start in enumerate(np.arange(0.0, seconds, 0.1)):
        assert "window" in gate.step(_window(k, start=start), k=k)     # everything passes while learning
    return k + 1, seconds


class TestRejectArtifacts:

    def test_passes_everything_while_learning_then_rejects_artifacts(self):
        gate = _Gate(threshold=3.5, warmup=15.0)
        k, now = _warm(gate)
        assert gate._potato is not None
        passed = gate.step(_window(1000, start=now), k=k)
        assert passed["window"].meta == {"epoch": "window"}            # data and meta untouched
        assert gate.o_quality.data.rejected.iloc[0] == 0.0
        assert gate.step(_window(1001, scale=5.0, start=now + 0.1), k=k + 1) == {}
        quality = gate.o_quality.data
        assert quality.rejected.iloc[0] == 1.0 and quality.distance.iloc[0] > 3.5
        assert gate.rejected == 1

    def test_calibration_epochs_are_gated_without_moving_the_reference(self):
        gate = _Gate(threshold=3.5, warmup=15.0)
        k, now = _warm(gate)
        centre, known = gate._potato.centre_.copy(), len(gate._potato.distances_)
        assert "training" in gate.step(training=_window(2000, start=now), k=k)
        assert gate.step(training=_window(2001, scale=5.0, start=now), k=k) == {}
        assert np.array_equal(centre, gate._potato.centre_) and len(gate._potato.distances_) == known
        assert gate.o_quality.data is None                             # quality rows are for the sliding windows

    def test_calibration_epochs_pass_before_the_reference_exists(self):
        gate = _Gate()
        assert "training" in gate.step(training=_window(1, scale=5.0))

    def test_a_signal_that_changed_for_good_is_learnt_again(self):
        gate = _Gate(threshold=3.5, warmup=5.0, patience=3.0)
        k, now = _warm(gate, seconds=6.0)
        rejected = 0
        for j, start in enumerate(np.arange(now, now + 12.0, 0.1)):     # the headset moved: every window differs
            rejected += "window" not in gate.step(_window(3000 + j, scale=5.0, start=start), k=k + j)
        gate.logger.warning.assert_called_once()
        assert 25 <= rejected <= 40                                     # the patience, then the new reference
        assert "window" in gate.step(_window(4000, scale=5.0, start=now + 12.0), k=999)

    def test_a_window_without_a_covariance_is_rejected(self):
        gate = _Gate(warmup=15.0)
        k, now = _warm(gate)
        broken = _window(5, start=now); broken.iloc[0, 0] = np.nan
        assert gate.step(broken, k=k) == {}


class TestBlinksNode:

    def _run(self, data):
        node = Blinks()
        node.i = SimpleNamespace(ready=lambda: True, data=data, meta={"rate": RATE})
        node.o = SimpleNamespace(data=None)
        node.update()
        return node.o.data

    def test_rate_and_share(self):
        out = self._run(_eeg(blinks=BLINKS_AT))
        assert out.blinks_per_minute.iloc[0] == pytest.approx(24.0) and 0.1 < out.blink_share.iloc[0] < 0.3
        assert out.index[0] == _eeg().index[-1]

    def test_no_blink(self):
        out = self._run(_eeg())
        assert out.blinks_per_minute.iloc[0] == 0.0 and out.blink_share.iloc[0] == 0.0

    def test_silent_without_a_frontal_channel(self):
        assert self._run(_eeg(channels=["C3", "C4", "Pz", "O1"])) is None
