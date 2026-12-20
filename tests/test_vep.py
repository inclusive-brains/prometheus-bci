"""SSVEP and c-VEP decoders on simulated responses."""

import numpy as np
import pytest

from estimators.vep import CVEPClassifier, SSVEPClassifier, cca, itr, m_sequence

RATE = 250
CHANNELS = 8
PATTERN = np.array([0.1, 0.2, 0.3, 0.5, 0.8, 1.0, 0.9, 0.7])  # stronger at the back of the head


def _pink(rng, shape):
    """1/f noise, like resting EEG: most of its power is at low frequencies."""
    spectrum = np.fft.rfft(rng.normal(size=shape), axis=-1)
    f = np.fft.rfftfreq(shape[-1])
    spectrum[..., 1:] /= np.sqrt(f[1:])
    out = np.fft.irfft(spectrum, n=shape[-1], axis=-1)
    return out / out.std()


def _ssvep_trials(frequencies, seconds, n_per_class, snr, seed=0):
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * RATE)) / RATE
    X, y = [], []
    for label, f in frequencies.items():
        for _ in range(n_per_class):
            phase = rng.uniform(0, 2 * np.pi)
            response = sum(np.sin(2 * np.pi * h * f * t + h * phase) / h for h in (1, 2, 3))
            X.append(snr * PATTERN[:, None] * response + _pink(rng, (CHANNELS, t.size)))
            y.append(label)
    return np.array(X), np.array(y)


def _cvep_trials(lags, n_per_class, snr, cycles=2, jitter=0, seed=0):
    rng = np.random.default_rng(seed)
    code = m_sequence()
    cycle = int(round(len(code) / 60 * RATE))
    # the response to the code: the bit stream at the sampling rate, through a VEP-like kernel
    bits = code[(np.arange(cycle) * 60 / RATE).astype(int) % len(code)].astype(float)
    k = np.arange(int(0.25 * RATE)) / RATE
    kernel = np.sin(2 * np.pi * 9 * k) * np.exp(-k / 0.06)
    reference = np.real(np.fft.ifft(np.fft.fft(bits - bits.mean()) * np.fft.fft(kernel, cycle)))
    reference /= reference.std()
    X, y = [], []
    for label, lag in lags.items():
        shift = int(round(lag / 60 * RATE))
        for _ in range(n_per_class):
            response = np.tile(np.roll(reference, -shift + rng.integers(-jitter, jitter + 1)), cycles)
            X.append(snr * PATTERN[:, None] * response + rng.normal(0, 1, (CHANNELS, response.size)))
            y.append(label)
    return np.array(X), np.array(y)


class TestCCA:

    def test_finds_a_shared_source(self):
        rng = np.random.default_rng(0)
        source = rng.normal(size=500)
        X = np.outer(source, [1.0, -0.5, 0.2]) + rng.normal(0, 0.1, (500, 3))
        Y = np.column_stack([source, rng.normal(size=500)])
        correlations, weights = cca(X, Y)
        assert correlations[0] > 0.98
        assert abs(np.corrcoef(X @ weights, source)[0, 1]) > 0.98


class TestSSVEP:

    FREQS = {"up": 8.0, "right": 10.0, "down": 12.0, "left": 15.0}

    def test_no_calibration_needed(self):
        X, y = _ssvep_trials(self.FREQS, seconds=2, n_per_class=20, snr=0.3)
        clf = SSVEPClassifier(self.FREQS, RATE)
        assert (clf.predict(X) == y).mean() >= 0.95

    def test_probabilities(self):
        X, _ = _ssvep_trials(self.FREQS, seconds=2, n_per_class=2, snr=0.3)
        proba = SSVEPClassifier(self.FREQS, RATE).fit().predict_proba(X)
        assert proba.shape == (8, 4)
        assert np.allclose(proba.sum(axis=1), 1)

    def test_filter_bank_helps_on_short_noisy_trials(self):
        X, y = _ssvep_trials(self.FREQS, seconds=1, n_per_class=60, snr=0.3, seed=3)
        plain = (SSVEPClassifier(self.FREQS, RATE, n_bands=1).predict(X) == y).mean()
        bank = (SSVEPClassifier(self.FREQS, RATE, n_bands=5).predict(X) == y).mean()
        assert bank >= plain - 0.02 and bank > 0.6

    def test_low_sampling_rate_keeps_fewer_bands(self):
        clf = SSVEPClassifier(self.FREQS, sfreq=64).fit()
        assert clf.bands_ == [(6.0, 28.8), (14.0, 28.8), (22.0, 28.8)]

    def test_filter_bank_resists_the_pull_of_low_frequency_noise(self):
        # In 1/f noise, plain CCA favours the lowest target; the higher sub-bands correct part of it
        X = _pink(np.random.default_rng(1), (300, CHANNELS, 500))
        lowest = lambda n_bands: (SSVEPClassifier(self.FREQS, RATE, n_bands=n_bands).predict(X) == "up").mean()
        assert lowest(5) < lowest(1)


class TestSSVEPAndTheMains:
    """A reference on the power line frequency wins every trial recorded near a socket."""

    APP = {"up": 9.0, "right": 10.5, "down": 12.5, "left": 14.5}     # 12.5 Hz x 4 = 50 Hz

    def _noise_with_mains(self, mains, n=120, seed=0):
        rng = np.random.default_rng(seed)
        t = np.arange(2 * RATE) / RATE
        hum = np.sin(2 * np.pi * mains * t + rng.uniform(0, 2 * np.pi, (n, 8, 1))) * rng.uniform(10, 30, (n, 8, 1))
        return _pink(rng, (n, 8, len(t))) + hum

    def test_same_number_of_harmonics_for_every_target_none_on_the_mains(self):
        clf = SSVEPClassifier(self.APP, RATE).fit()
        assert clf.harmonics_ == 3                                    # the fourth of 12.5 Hz is 50 Hz
        assert {ref.shape[1] for ref in clf._references(2 * RATE)} == {6}
        assert SSVEPClassifier({"a": 8.0, "b": 11.0}, RATE).fit().harmonics_ == 5
        assert SSVEPClassifier({"a": 8.0, "b": 11.0}, RATE, n_harmonics=2).fit().harmonics_ == 2
        assert SSVEPClassifier(self.APP, RATE, mains=()).fit().harmonics_ == 5

    @pytest.mark.parametrize("mains", [50.0, 60.0])
    def test_mains_alone_picks_no_target(self, mains):
        answers = SSVEPClassifier(self.APP, RATE).predict(self._noise_with_mains(mains))
        shares = [np.mean(answers == label) for label in self.APP]
        assert max(shares) < 0.5, dict(zip(self.APP, shares))
        if mains == 50.0:   # what the guard is for: without it, 'down' takes them all
            blind = SSVEPClassifier(self.APP, RATE, mains=()).predict(self._noise_with_mains(mains))
            assert np.mean(blind == "down") > 0.9

    def test_still_decodes_with_mains_in_the_signal(self):
        X, y = _ssvep_trials(self.APP, seconds=2, n_per_class=20, snr=0.5, seed=3)
        X = X + self._noise_with_mains(50.0, n=len(X), seed=4)
        assert np.mean(SSVEPClassifier(self.APP, RATE).predict(X) == y) > 0.85

    def test_a_target_on_the_mains_is_refused(self):
        with pytest.raises(ValueError, match="mains"):
            SSVEPClassifier({"a": 10.0, "b": 50.0}, RATE).fit()


class TestCVEP:

    LAGS = {"A": 0, "B": 15, "C": 30, "D": 45}

    def test_m_sequence(self):
        code = m_sequence()
        assert len(code) == 63 and code.sum() == 32
        signed = 2 * code - 1
        circular = [int(signed @ np.roll(signed, s)) for s in range(1, 63)]
        assert set(circular) == {-1}  # flat autocorrelation away from zero lag

    def test_learns_from_calibration_and_tells_shifts_apart(self):
        X, y = _cvep_trials(self.LAGS, n_per_class=15, snr=0.25)
        Xt, yt = _cvep_trials(self.LAGS, n_per_class=25, snr=0.25, seed=1)
        clf = CVEPClassifier(self.LAGS, RATE).fit(X, y)
        assert (clf.predict(Xt) == yt).mean() >= 0.95
        proba = clf.predict_proba(Xt)
        assert np.allclose(proba.sum(axis=1), 1)

    def test_calibration_on_one_target_serves_all(self):
        X, y = _cvep_trials({"A": 0}, n_per_class=40, snr=0.25)
        Xt, yt = _cvep_trials(self.LAGS, n_per_class=20, snr=0.25, seed=2)
        clf = CVEPClassifier(self.LAGS, RATE).fit(X, y)
        assert (clf.predict(Xt) == yt).mean() >= 0.95

    def test_tolerates_a_frame_of_timing_jitter(self):
        X, y = _cvep_trials(self.LAGS, n_per_class=15, snr=0.3, jitter=4)  # 4 samples: one frame at 60 Hz
        Xt, yt = _cvep_trials(self.LAGS, n_per_class=25, snr=0.3, jitter=4, seed=1)
        assert (CVEPClassifier(self.LAGS, RATE).fit(X, y).predict(Xt) == yt).mean() >= 0.9

    def test_epoch_shorter_than_a_cycle(self):
        X, y = _cvep_trials(self.LAGS, n_per_class=2, snr=0.3)
        with pytest.raises(ValueError, match="shorter than one code cycle"):
            CVEPClassifier(self.LAGS, RATE).fit(X[:, :, :100], y)

    def test_unknown_target(self):
        X, y = _cvep_trials({"A": 0}, n_per_class=2, snr=0.3)
        with pytest.raises(ValueError, match="without a lag"):
            CVEPClassifier({"B": 10}, RATE).fit(X, y)


class TestITR:

    def test_known_values(self):
        assert itr(4, 1.0, 2.0) == pytest.approx(60.0)  # 2 bits every 2 s
        assert itr(4, 0.25, 2.0) == 0.0  # chance
        assert itr(40, 0.9, 1.0) == pytest.approx(259.6, abs=0.5)
