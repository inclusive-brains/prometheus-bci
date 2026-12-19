# Roadmap: next features and improvements

## Refactoring

### Factor the PPG calculators (`nodes/physio/ppg.py`)

`StressCalculator`, `CognitiveLoadCalculator`, `AwakenessCalculator` and `AttentionCalculator` are nearly identical: only `min_rate`, `max_rate` and the output column name change. The same goes for the HRV metrics (`ArousalMetric`, `AttentionMetric`, `CognitiveLoadMetric`, `StressMetric`), which share the same weighted min-max normalization. A configurable base class would remove this duplication.

### Unify `bandpower()`

`bandpower()` exists twice, in `nodes/eeg/metrics.py` and `nodes/eeg/ratio.py`. A non-regression test checks that they are identical, but a single shared utility module would remove the risk of them drifting apart.

### Shorten `app.yaml` with Jinja2 loops

The gates section (~300 lines) repeats the same block for each data type. A `{% for topic in topics %}` pattern would shrink the file and make it harder to forget a step when adding a new stream.

## Tests

### Widen test coverage

`nodes/vision/`, `nodes/output/` and the custom estimators have no unit tests. Add at least tests for `camera.py`, `multimodal_metric.py` and `osc.py`.

### Add pipeline integration tests

The current tests cover individual units. An integration test that runs a small graph (dummy source → filter → metric) would check the ZMQ wiring and the data passed between nodes.

## Devices

### Graphs for Unicorn and Crown

The setup UI lists g.tec Unicorn and Neurosity Crown, but `graphs/sources/eeg/` has no graph for them yet, so the setup UI refuses to save them. Add `brainflow_unicorn.yaml` and `brainflow_crown.yaml`, then remove them from `test_headset_ids_name_their_graph`.

## UI

### Centralize third-party JS/CSS dependencies

Bootstrap, FontAwesome, Smoothie and Chart.js are copied by hand into each UI folder. Only `shared.css` and `nav-sidebar.js` are synchronized by `make sync-ui`. Extend the sync to third-party libraries, or keep them in `ui/common/`, so that routes don't drift apart.

### Deduplicate large assets

The MediaPipe model `face_landmarker.task` (3.6 MB) is committed four times, the brain `.glb` meshes twice, and `brain3d.js` exists in two copies that have already diverged (`data_monitoring` and `brain_metrics`). Keep one source in `ui/common/` and let `make sync-ui` copy it, as for the sidebar.

## Code quality

### Add Python type hints

No Python module has type hints. Annotate the public methods of `nodes/`, `estimators/` and `scripts/` to make review, refactoring and static analysis (mypy) easier.

### Create a `pyproject.toml` with pinned dependencies

`requirements.txt` uses `>=` (except for OpenCV). Move to a `pyproject.toml` with exact pinned versions and a lock file (`pip-compile` or `poetry.lock`) so that every machine installs the same thing.

### Set up a linter and formatter (ruff + pre-commit)

No linter or formatter is configured. Add a minimal `ruff.toml` and a `.pre-commit-config.yaml` running ruff (lint + format), to keep a consistent style and catch common mistakes (shadowed builtins, unused imports, etc.).

## Documentation

### Document the PPG heuristics

The metrics based on respiratory rate (stress, cognitive load, attention, arousal) use hardcoded thresholds and a linear relationship. Document these choices as research approximations, with the references that justify them and their known limits.

### Create a CONTRIBUTING.md

The README invites contributions but doesn't say how. A `CONTRIBUTING.md` should cover setting up the dev environment, code conventions, how to add a new classifier or device, and the PR and review workflow.
