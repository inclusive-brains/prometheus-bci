# Changelog

## 0.2.0

The first release since the open-source one (0.1.0, July 2025).

### New

- **Paradigms**: SSVEP (filter bank CCA, no calibration) and c-VEP (shifted m-sequence, calibrated), with their stimulation page. Off by default (`VEP_ENABLE`); flickering targets, see the photosensitivity warning.
- **Headsets**: Muse S Athena, Neurosity Notion 1 and 2 and Crown, g.tec Unicorn, BrainBit, OpenBCI Galea, PiEEG through BrainFlow; any EEG stream on LSL (`EEG_DEVICE=lsl`); Polar H10 chest strap for heartbeats.
- **Metrics from the literature**: EEG engagement, workload, fatigue, theta/beta, frontal alpha asymmetry, posterior alpha and its peak frequency; one-minute HRV (RMSSD, SDNN, pNN50, Baevsky's stress index); PERCLOS and blink rate from the camera. Each with its formula, reference and limits in the documentation.
- **Motor imagery without calibration**: Riemannian recentering between sessions, and `python -m lab train` to save a model used with `MODEL_MOTOR` (documented before, but wired to nothing).
- **Artifacts**: the EEG spectra are read between the blinks; a window that is not brain signal (muscle, movement, a loose electrode) does not reach the motor imagery decoder (Riemannian potato); every headset graph removes the mains. New topics `eeg_blinks` and `eeg_artifacts`, recorded with the session.
- **Resting baseline**: once recorded, metrics are expressed against the person's own rest.
- **Offline lab** (`python -m lab`): import a recording, get a report of visualizations and experiments, built on MNE-Python; Meta's Universal Brain Model as an optional linear probe.
- **braindecode bridge**: any braindecode model as a step of the classification pipeline (optional).
- **Documentation**: a Mintlify site in `doc/`.
- **Python 3.12** supported and the default; tests run on 3.10 and 3.12 in CI.
- `LICENSE`, `CITATION.cff`, `AGENTS.md`, `CODE_OF_CONDUCT.md` (built for people with disabilities, no other use), ethical use and citation rules.

### Fixed

- The application did not start with the committed `.env` (a comment glued to the log file path).
- HRV was computed from overlapping windows counted several times, with negative intervals; arousal normalized heart period with heart rate bounds.
- Multimodal metrics ignored their weights: each source counted by its rate, so the camera made about 83% of every value.
- EEG ratio metrics used 4 Hz spectral bins; at 250 Hz the alpha band integrated to zero. EEG arousal was inverted.
- A headset without the sites of one metric stopped every EEG metric.
- The three camera nodes each opened the webcam; the quit key raised a `NameError`.
- Emotiv graphs could not load with current pylsl; the motor imagery graph could not load with scikit-learn 1.8 and later.
- EPOCH X and EPOCH+ wrote headset ids that named no graph.
- The simulated EEG and every BrainFlow headset stamped their samples with a time zone, which the UI's events do not have: the application stopped at the first motor imagery calibration trial.
- TRIBE export attributed cortical regions from vertex index ranges, which do not follow anatomy.
- Motor imagery trained on the first 0.9 s after the cue, on every channel: it mostly decoded the reaction to the cue. It now reads the sensorimotor rhythms: central sites, 8-30 Hz, from 0.5 s after the cue.
- The EEG indices built on frontal theta (workload, fatigue, theta/beta, the cognitive load ratio) followed the person's blink rate.
- The SSVEP decoder had a reference at 50 Hz (the fourth harmonic of 12.5 Hz): near a power line that target won every trial.
- The OpenBCI Ganglion graph could not start (its line filter had a band at the board's Nyquist frequency), and only two headset graphs removed the mains at all.
- The SSVEP and c-VEP node counted samples to cut a trial; a source delivering fewer samples than its nominal rate lost its trials. It now places samples by their timestamps.

### Security

- The setup server listened on every interface, accepted requests from any origin and wrote unchecked values to `.env`. It now listens on the loopback interface, checks the origin and validates every value.
- Docker published the interfaces on every host interface; they are published on the loopback only.

### Changed

- `timeflux_bitalino` is optional (`requirements-bitalino.txt`).
- Dependencies are locked: `requirements.lock` holds the exact versions, and CI starts the real application on them (`scripts/smoke_test.py`), on Python 3.10 and 3.12.
- NumPy 2. Timeflux and `timeflux_dsp` are installed from tags of our forks until their fixes are released upstream (NumPy 2, current pylsl, the interpreter of the training worker). pandas stays below 3, with which Timeflux's own tests regress.
- `next-developpements.md` is now `ROADMAP.md`.

### Known limits

Everything added in this release was validated on simulated signals, with the simulated sensors and, for motor imagery and artifacts, on one public recording (PhysioNet EEG Motor Movement/Imagery, 64 channels). No new headset, the Polar H10, the new metrics, SSVEP or c-VEP has been run on real hardware yet, and no Prometheus session was used.

- Motor imagery decodes another signal than in 0.1.0 (central sites, 8-30 Hz, 2 s windows): a model or a habit from before does not carry over, and the accumulator's settings were not tuned again for the longer windows.
- EEG metric values shift slightly (1 Hz spectral bins, blinks left out): record the resting baseline again.
- Blink rate from the EEG and the artifact gate's rejections are published and recorded, but no page shows them.
- The Docker images are still on Python 3.10 and were not built again with the locked dependencies.
