"""Channel selection by scalp region."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import numpy as np
import pandas as pd

from nodes.eeg.select import SelectSites, channels_over


def test_central_sites():
    columns = ["Fp1", "F3", "FC5", "C3", "Cz", "C4", "CP6", "P3", "O1", "T7"]
    assert channels_over(columns, ["central"]) == (["FC5", "C3", "Cz", "C4", "CP6"], True)


def test_a_headset_without_enough_such_sites_keeps_everything():
    columns = ["TP9", "AF7", "AF8", "TP10"]
    assert channels_over(columns, ["central"]) == (columns, False)


def test_node_passes_selected_columns_and_meta():
    node = SelectSites(regions=["central"])
    node.logger = MagicMock()
    data = pd.DataFrame(np.zeros((3, 4)), columns=["Fp1", "C3", "C4", "O1"])
    node.i = SimpleNamespace(ready=lambda: True, data=data, meta={"rate": 250})
    node.o = SimpleNamespace(data=None, meta=None)
    node.update()
    assert list(node.o.data.columns) == ["C3", "C4"] and node.o.meta == {"rate": 250}
    node.logger.warning.assert_not_called()
