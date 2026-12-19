"""Literature indices on signals whose answer is known."""

import numpy as np
import pandas as pd
import pytest

from nodes.eeg.indices import eeg_indices, site
from nodes.physio.ppg import hrv_indices
from nodes.vision.eyes import EyeClosure

RATE = 250
T = np.arange(RATE * 10) / RATE


def _eeg(components, noise=1.0, seed=0):
    """components: {channel: [(frequency, amplitude), ...]} over white noise."""
    rng = np.random.default_rng(seed)
    return pd.DataFrame({ch: sum(a * np.sin(2 * np.pi * f * T) for f, a in parts) + rng.normal(0, noise, T.size)
                         for ch, parts in components.items()})


class TestSite:

    @pytest.mark.parametrize("name,expected", [
        ("F3", ("frontal", "left")), ("Fp2", ("frontal", "right")), ("AF7", ("frontal", "left")),
        ("Fz", ("frontal", "midline")), ("Cz", ("central", "midline")), ("CP3", ("central", "left")),
        ("Pz", ("parietal", "midline")), ("PO8", ("parietal", "right")), ("O1", ("occipital", "left")),
        ("TP10", ("temporal", "right")), ("T3", ("temporal", "left")),
    ])
    def test_known_sites(self, name, expected):
        assert site(name) == expected

    @pytest.mark.parametrize("name", ["Ch1", "X3", "ACCX", "Q0", ""])
    def test_not_a_site(self, name):
        assert site(name) is None


class TestEEGIndices:

    def test_alpha_at_the_back(self):
        out = eeg_indices(_eeg({"Fz": [], "Cz": [], "Pz": [(10, 10)], "O1": [(10, 10)], "O2": [(10, 10)]}), RATE)
        assert out["posterior_alpha"] > 0.9
        assert out["alpha_peak_frequency"] == pytest.approx(10, abs=0.3)

    def test_workload_rises_with_frontal_theta(self):
        low = eeg_indices(_eeg({"Fz": [(6, 2)], "Pz": [(10, 10)]}), RATE)["workload"]
        high = eeg_indices(_eeg({"Fz": [(6, 10)], "Pz": [(10, 2)]}), RATE)["workload"]
        assert high > 10 * low

    def test_engagement_and_fatigue_move_in_opposite_directions(self):
        engaged = eeg_indices(_eeg({"Cz": [(20, 10)], "Pz": [(20, 10), (10, 2)]}), RATE)
        drowsy = eeg_indices(_eeg({"Cz": [(6, 10)], "Pz": [(10, 10), (20, 2)]}), RATE)
        assert engaged["engagement"] > drowsy["engagement"]
        assert engaged["fatigue"] < drowsy["fatigue"]

    def test_asymmetry_sign(self):
        more_right = eeg_indices(_eeg({"F3": [(10, 2)], "F4": [(10, 8)]}), RATE)["frontal_alpha_asymmetry"]
        more_left = eeg_indices(_eeg({"F3": [(10, 8)], "F4": [(10, 2)]}), RATE)["frontal_alpha_asymmetry"]
        assert more_right > 1 and more_left < -1

    def test_missing_sites_give_nan_not_an_error(self):
        out = eeg_indices(_eeg({"TP9": [(10, 5)], "TP10": [(10, 5)]}), RATE)  # a Muse without its frontal channels
        assert np.isnan(out["workload"]) and np.isnan(out["frontal_alpha_asymmetry"])
        assert np.isfinite(out["fatigue"])

    def test_a_few_blinks_do_not_move_the_indices(self):
        clean = _eeg({"Fz": [(6, 5)], "Pz": [(10, 5)]})
        blinks = clean.copy()
        for start in (500, 1500):  # two 0.4 s deflections of 100 uV at the front
            blinks.loc[start:start + 100, "Fz"] += 100 * np.hanning(101)
        a, b = eeg_indices(clean, RATE)["workload"], eeg_indices(blinks, RATE)["workload"]
        assert b == pytest.approx(a, rel=0.25)

    def test_a_loose_electrode_is_left_out(self):
        data = _eeg({"Fz": [(6, 5)], "Pz": [(10, 5)], "P3": [(10, 5)]})
        data["P4"] = np.random.default_rng(1).normal(0, 500, T.size)
        out = eeg_indices(data, RATE)
        assert out["posterior_alpha"] > 0.8

    def test_no_usable_channel(self):
        out = eeg_indices(pd.DataFrame({"Fz": np.zeros(T.size)}), RATE)
        assert all(np.isnan(v) for v in out.values())


class TestHRVIndices:

    def test_known_series(self):
        rr = np.array([800, 850, 800, 850, 800, 850], dtype=float)
        out = hrv_indices(rr)
        assert out["heart_rate"] == pytest.approx(60000 / 825)
        assert out["rmssd"] == pytest.approx(50.0)
        assert out["ln_rmssd"] == pytest.approx(np.log(50.0))
        assert out["pnn50"] == 0.0  # differences of exactly 50 ms are not above 50

    def test_stress_index_rises_when_variability_falls(self):
        rng = np.random.default_rng(0)
        calm = hrv_indices(900 + rng.normal(0, 60, 70))
        tense = hrv_indices(650 + rng.normal(0, 10, 70))
        assert tense["stress_index"] > 5 * calm["stress_index"]
        assert tense["rmssd"] < calm["rmssd"]


class TestEyeClosure:

    def _run(self, ear_at, seconds=60, fps=10):
        eyes, out = EyeClosure(), (np.nan, np.nan)
        for i in range(seconds * fps):
            t = i / fps
            out = eyes.update(t, ear_at(t))
        return out

    def test_not_enough_video_yet(self):
        assert all(np.isnan(v) for v in EyeClosure().update(0.0, 0.3))

    def test_blinks_are_counted_and_perclos_stays_low(self):
        # a 0.2 s blink every 4 s: 15 a minute
        perclos, blink_rate = self._run(lambda t: 0.08 if (t % 4) < 0.2 else 0.30)
        assert blink_rate == pytest.approx(15, abs=1.5)
        assert perclos < 0.1

    def test_long_closures_raise_perclos_and_are_not_blinks(self):
        # eyes closed 2 s out of every 6: a third of the time
        perclos, blink_rate = self._run(lambda t: 0.08 if (t % 6) < 2 else 0.30)
        assert perclos == pytest.approx(1 / 3, abs=0.05)
        assert blink_rate == 0

    def test_eyes_open_all_along(self):
        assert self._run(lambda t: 0.30) == (0.0, 0.0)
