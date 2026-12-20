"""Headsets: the two settings pages agree, each BrainFlow graph reads channels its board has."""

import re
from pathlib import Path

import pytest
import yaml

from nodes.eeg.brainflow_source import BOARD_MAP, CHANNEL_NAMES, _BOARDS
from scripts.setup_ui import HEADSETS, SCHEMA, TEXT_FORBIDDEN, validate_values

ROOT = Path(__file__).parent.parent
EEG_GRAPHS = ROOT / "graphs" / "sources" / "eeg"
SETTINGS_JS = (ROOT / "ui" / "settings" / "assets" / "js" / "app.js").read_text()


def _graph(path):
    """A graph file as Timeflux loads it with an empty .env (Jinja renders unset values empty)."""
    text = re.sub(r"\{\{\s*(\w+)\s*\|\s*default\('([^']*)', true\)\s*\}\}", r"\2", path.read_text())
    text = re.sub(r"\{\{\s*\w+\s*\}\}", "", text)
    return yaml.safe_load(text)


def _nodes(path):
    return {node["id"]: node for graph in _graph(path)["graphs"] for node in graph["nodes"]}


class TestSettingsPagesAgree:
    """The setup page (Python) and the Timeflux settings page (JS) keep their own copies."""

    def test_same_headsets(self):
        block = SETTINGS_JS[SETTINGS_JS.index("const HEADSETS = ["):SETTINGS_JS.index("const HEADSET_SVGS")]
        assert re.findall(r"\bid: '([^']+)'", block) == [h["id"] for h in HEADSETS]

    def test_same_fields_and_options(self):
        block = SETTINGS_JS[SETTINGS_JS.index("const SCHEMA = ["):SETTINGS_JS.index("const HEADSETS = [")]
        js_keys = re.findall(r"\bkey: '([A-Z_]+)'", block)
        assert js_keys == [f["key"] for section in SCHEMA for f in section["fields"]]
        for section in SCHEMA:
            for field in section["fields"]:
                if "options" in field:
                    js = re.search(r"key: '%s'.*?options: \[([^\]]*)\]" % field["key"], block, re.S).group(1)
                    assert re.findall(r"'([^']+)'", js) == field["options"], field["key"]


class TestBrainFlowGraphs:

    graphs = sorted(EEG_GRAPHS.glob("brainflow_*.yaml"))

    def test_there_are_graphs(self):
        assert len(self.graphs) >= 12

    @pytest.mark.parametrize("path", graphs, ids=lambda p: p.stem)
    def test_device_and_channels(self, path):
        nodes = _nodes(path)
        device = nodes["eeg"]["params"]["device"]
        assert device in _BOARDS
        assert path.stem == f"brainflow_{device}"
        selected = nodes["select"]["params"]["key"]
        assert set(selected) <= set(CHANNEL_NAMES[device]), "the graph selects channels the board does not name"

    @pytest.mark.parametrize("path", graphs, ids=lambda p: p.stem)
    def test_connection_settings_come_from_env(self, path):
        params = _nodes(path)["eeg"]["params"]
        assert params["serial_port"] == params["mac_address"] == params["ip_address"] == ""


class TestLSLGraph:

    def test_receives_any_stream_by_type_by_default(self):
        eeg = _nodes(EEG_GRAPHS / "lsl.yaml")["eeg"]
        assert (eeg["module"], eeg["class"]) == ("nodes.eeg.lsl_source", "Receive")
        assert eeg["params"] == {"prop": "type", "value": "EEG"}


class TestBoards:

    def test_board_names_known_to_brainflow_are_mapped(self):
        # conftest's fake BoardIds holds every board of _BOARDS
        assert set(_BOARDS) == set(BOARD_MAP)

    def test_names_cover_every_channel_of_boards_described(self):
        # from BoardShim.get_board_descr (BrainFlow 5.24): EEG channel count per board
        counts = {"unicorn": 8, "crown": 8, "notion1": 8, "notion2": 8, "muse_s_athena": 4,
                  "brainbit": 4, "galea": 16, "pieeg": 8, "muse2": 4, "muse_s": 4}
        for device, count in counts.items():
            assert len(CHANNEL_NAMES[device]) == count, device


class TestSettingsValues:

    def _values(self, **changes):
        values = {f["key"]: f["default"] for section in SCHEMA for f in section["fields"]}
        values["EEG_DEVICE"] = "dummy"
        values.update(changes)
        return values

    @pytest.mark.parametrize("headset", [h["id"] for h in HEADSETS])
    def test_every_headset_can_be_saved(self, headset):
        assert validate_values(self._values(EEG_DEVICE=headset)) == []

    def test_polar_and_lsl_settings(self):
        values = self._values(PPG_DEVICE="polar_h10", POLAR_ADDRESS="A0:9E:1A:12:34:56",
                              LSL_PROP="name", LSL_VALUE="LiveAmpSN-054207-0128")
        assert validate_values(values) == []

    @pytest.mark.parametrize("char", list(TEXT_FORBIDDEN))
    def test_text_cannot_break_out_of_its_yaml_string(self, char):
        errors = validate_values(self._values(LSL_VALUE=f'EEG{char}\nprop: name'.replace("\n", "")))
        assert any("LSL_VALUE" in e for e in errors)

    def test_no_graph_uses_timeflux_lsl(self):
        # timeflux.nodes.lsl cannot be imported with pylsl >= 1.17
        for path in (ROOT / "graphs").rglob("*.yaml"):
            assert "timeflux.nodes.lsl" not in path.read_text(), path


class TestEveryEEGGraphFiltersTheMains:
    """The decoders and metrics read `eeg_filtered`: no headset may publish it with the power line in."""

    graphs = sorted(EEG_GRAPHS.glob("*.yaml"))

    @pytest.mark.parametrize("path", graphs, ids=lambda p: p.stem)
    def test_notch_before_the_band_pass(self, path):
        graph = _graph(path)["graphs"][0]
        notch = [node for node in graph["nodes"] if node["id"] == "notch"]
        # timeflux_dsp's IIRLineFilter cannot be built at 200 Hz (its 100 Hz band is at Nyquist) and ignores the stream's rate
        assert len(notch) == 1 and (notch[0]["module"], notch[0]["class"]) == ("nodes.eeg.mains", "Notch")
        edges = [(edge["source"], edge["target"]) for edge in graph["edges"]]
        assert ("notch", "bandpass") in edges and sum(target == "notch" for _, target in edges) == 1
        assert not any(target == "bandpass" and source != "notch" for source, target in edges)
