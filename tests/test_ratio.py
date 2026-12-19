"""The EEG ratio metrics: a headset without the channels a metric needs."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pandas as pd

from nodes.eeg.ratio import Ratio


def _node(columns, a=("^O*P|T", (8, 12)), b=("^A*F|T", (4, 8))):
    node = Ratio(a=a, b=b, metric="test_metric")
    node.logger = MagicMock()
    rng = np.random.default_rng(0)
    data = pd.DataFrame(rng.normal(size=(2560, len(columns))), columns=columns)
    node.i = SimpleNamespace(ready=lambda: True, data=data, meta={"rate": 256})
    node.o = SimpleNamespace(data=None)
    return node


def test_missing_channels_turn_the_metric_off():
    node = _node(["Fp1", "Fp2", "C3", "C4"])  # no parietal, occipital or temporal site
    node.update()
    node.update()
    assert node.o.data is None
    assert node.logger.warning.call_count == 1


def test_matching_channels_give_a_value():
    node = _node(["AF7", "TP9", "TP10", "AF8"])
    node.update()
    assert node.o.data is not None


def test_alpha_band_has_power_at_250_hz():
    """2-cycle Welch segments left one 4 Hz bin in 8-12 Hz at 250 Hz, integrating to 0."""
    from nodes.eeg.ratio import bandpower
    rate = 250
    t = np.arange(rate * 10) / rate
    data = pd.DataFrame({"O1": np.sin(2 * np.pi * 10 * t) + np.random.default_rng(0).normal(0, 0.1, t.size)})
    bp = bandpower(data, rate, {"alpha": (8, 12), "beta": (13, 30)}, normalize=True)
    assert bp.loc["O1", "alpha"] > 0.9
    assert bp.loc["O1", "beta"] < 0.05
