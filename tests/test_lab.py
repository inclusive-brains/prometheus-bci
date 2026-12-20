"""The offline lab on a recording whose content is known (skipped without MNE, matplotlib or pyRiemann)."""

import numpy as np
import pandas as pd
import pytest

mne = pytest.importorskip("mne")
pytest.importorskip("matplotlib")
pytest.importorskip("pyriemann")

from lab import analyses, io, report  # noqa: E402

RATE = 200
CHANNELS = ["Fp1", "Fp2", "F3", "Fz", "F4", "C3", "Cz", "C4", "P3", "Pz", "P4", "O1", "O2"]


def _recording(seconds=150, trials=16, seed=0):
    """Resting EEG-like noise with posterior alpha, and LEFT / RIGHT trials whose mu drops over C4 / C3."""
    rng = np.random.default_rng(seed)
    n = seconds * RATE
    t = np.arange(n) / RATE
    data = rng.normal(0, 4, (len(CHANNELS), n))
    for name in ("P3", "Pz", "P4", "O1", "O2"):
        data[CHANNELS.index(name)] += 8 * np.sin(2 * np.pi * 10 * t + rng.uniform(0, 6))
    mu = {name: 6 * np.sin(2 * np.pi * 11 * t + rng.uniform(0, 6)) for name in ("C3", "C4")}
    gain = {name: np.ones(n) for name in ("C3", "C4")}
    onsets, labels = [], []
    for k in range(2 * trials):
        onset, label = 4 + 4.4 * k, ("LEFT", "RIGHT")[k % 2]
        gain["C4" if label == "LEFT" else "C3"][int(onset * RATE):int((onset + 3) * RATE)] = 0.2
        onsets.append(onset); labels.append(label)
    for name in ("C3", "C4"):
        data[CHANNELS.index(name)] += gain[name] * mu[name]
    raw = mne.io.RawArray(data * 1e-6, mne.create_info(CHANNELS, RATE, "eeg"), verbose="error")
    raw.set_annotations(mne.Annotations(onsets, [0.0] * len(onsets), labels))
    return io.prepare(raw)


def test_report_runs_every_analysis(tmp_path):
    raw = _recording()
    results = report.build(raw, tmp_path / "out" / "report.html")
    html = results["report"].read_text()
    for section in ("Signal quality", "EEG indices over time", "Band power on the scalp", "Classification"):
        assert section in html
    assert results["epochs"] == {"LEFT": 16, "RIGHT": 16}
    accuracy = results["classification"]["accuracy"]
    assert (accuracy > 0.8).all(), accuracy
    indices = results["indices"]
    assert indices["alpha_peak_frequency"].mean() == pytest.approx(10, abs=0.7)
    assert indices["posterior_alpha"].mean() > 0.4


def test_quality_flags_flat_and_noisy_channels():
    raw = _recording(seconds=30, trials=2)
    data = raw.get_data()
    data[CHANNELS.index("F3")] = 0
    data[CHANNELS.index("Fz")] *= 60
    bad = mne.io.RawArray(data, raw.info, verbose="error")
    table, _ = analyses.quality(bad)
    assert table.loc["F3", "status"] == "flat"
    assert table.loc["Fz", "status"] == "noisy"
    assert (table["status"] == "ok").sum() == len(CHANNELS) - 2


def test_recording_without_events_still_gives_a_report(tmp_path):
    raw = _recording(seconds=40, trials=2)
    raw.set_annotations(None)
    results = report.build(raw, tmp_path / "report.html")
    assert "classification" not in results and "indices" in results


def test_names_and_positions_are_recognized():
    info = mne.create_info(["EEG Fp1-REF", "EEG CZ-REF", "O1.", "EMG1"], RATE, "eeg")
    raw = io.prepare(mne.io.RawArray(np.random.default_rng(0).normal(size=(4, RATE * 2)) * 1e-6, info, verbose="error"))
    assert raw.ch_names == ["Fp1", "Cz", "O1"]
    assert all(ch["loc"][:3].any() for ch in raw.info["chs"])


def test_prometheus_session_roundtrip(tmp_path):
    pytest.importorskip("tables")
    index = pd.date_range("2026-01-01 10:00:00", periods=RATE * 20, freq=pd.Timedelta(seconds=1 / RATE))
    eeg = pd.DataFrame(np.random.default_rng(0).normal(0, 10, (len(index), 3)), index=index, columns=["C3", "Cz", "C4"])
    events = pd.DataFrame({"label": ["trial_begins", "trial_ends", "ssvep_trial", "baseline_begins"],
                           "data": ['{"id": "LEFT", "message": ""}', None, '{"target": "up", "phase": "test"}', None]},
                          index=[index[0] + pd.Timedelta(seconds=s) for s in (5, 6, 12, 15)])
    path = tmp_path / "session.hdf5"
    with pd.HDFStore(str(path)) as store:
        store.append("/eeg/raw", eeg)
        store.append("/events", events, min_itemsize=64)
    raw = io.load(path)
    assert raw.ch_names == ["C3", "Cz", "C4"] and raw.info["sfreq"] == RATE
    assert np.allclose(raw.get_data() * 1e6, eeg.to_numpy().T)
    # a trial is named by its class or its target, so that the lab can tell LEFT from RIGHT
    assert list(raw.annotations.description) == ["LEFT", "trial_ends", "ssvep:up", "baseline_begins"]
    assert raw.annotations.onset == pytest.approx([5.0, 6.0, 12.0, 15.0], abs=0.01)


def test_command_line(tmp_path, capsys):
    from lab.__main__ import main
    path = tmp_path / "rec_raw.fif"
    _recording(seconds=60, trials=6).save(path, verbose="error")
    assert main([str(path), "--out", str(tmp_path / "r.html"), "--classes", "LEFT,RIGHT"]) == 0
    assert (tmp_path / "r.html").exists()
    assert "accuracy" in capsys.readouterr().out


class TestMotorModel:
    """python -m lab train: the application's pipeline, fitted offline and saved."""

    def test_settings_come_from_the_graph(self):
        from lab import motor
        config = motor.settings()
        assert config["regions"] == ["central"] and config["band"] == (8, 30)
        assert (config["offset"], config["length"]) == (0.5, 2.0)
        assert [step["class"] for step in config["steps"]] == ["Transpose", "Covariances", "Recenter", "TangentSpace", "LogisticRegression"]

    def test_epochs_are_what_the_online_pipeline_receives(self):
        from lab import motor
        X, y, channels = motor.epochs(_recording(seconds=80, trials=8))
        assert channels == ["C3", "Cz", "C4"]
        assert X.shape == (16, 2 * RATE, 3)  # trials, times, channels: before the graph's Transpose
        assert set(y) == {"LEFT", "RIGHT"}

    def test_a_saved_model_predicts_another_session(self, tmp_path):
        import joblib
        from lab import motor
        out = tmp_path / "models" / "motor.joblib"
        _, summary = motor.train([_recording(seed=0), _recording(seed=1)], out)
        assert summary["sessions"] == 2 and summary["trials"] == 64 and summary["classes"] == ["LEFT", "RIGHT"]
        model = joblib.load(out)
        X, y, _ = motor.epochs(_recording(seed=7))
        assert model.predict_proba(X).shape == (32, 2)
        assert (model.predict(X) == y).mean() >= 0.85

    def test_one_class_is_refused(self):
        from lab import motor
        raw = _recording(seconds=60, trials=6)
        with pytest.raises(ValueError, match="two classes"):
            motor.epochs(raw, classes=["LEFT"])

    def test_command_line(self, tmp_path, capsys):
        from lab.__main__ import main
        path = tmp_path / "s_raw.fif"
        _recording(seconds=80, trials=8).save(path, verbose="error")
        assert main(["train", str(path), "--out", str(tmp_path / "m.joblib")]) == 0
        assert (tmp_path / "m.joblib").exists() and "MODEL_MOTOR" in capsys.readouterr().out
