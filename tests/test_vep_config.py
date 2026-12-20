"""SSVEP and c-VEP: the page, its settings and the decoders' graph describe the same stimulation."""

import json
import re
from pathlib import Path

import yaml

from estimators.vep import m_sequence

ROOT = Path(__file__).parent.parent


def _render(path, **env):
    text = path.read_text()
    text = re.sub(r"\{%\s*if\s+(\w+)\s*==\s*\"(\w+)\"\s*%\}(.*?)\{%\s*endif\s*%\}",
                  lambda m: m.group(3) if env.get(m.group(1)) == m.group(2) else "", text, flags=re.S)
    text = re.sub(r"\{%.*?%\}", "", text, flags=re.S)
    text = re.sub(r"\{\{\s*(\w+)\s*\|\s*default\('([^']*)', true\)\s*\}\}", lambda m: env.get(m.group(1), m.group(2)), text)
    text = re.sub(r"\{\{\s*(\w+)\s*\}\}", lambda m: env.get(m.group(1), "0"), text)
    return yaml.safe_load(text)


def _ui_settings(app):
    for graph in app["graphs"]:
        for node in graph["nodes"]:
            if node["id"] == "ui":
                return node["params"]
    raise AssertionError("no ui node")


def test_page_and_decoders_share_their_targets():
    app = _render(ROOT / "app.yaml", EEG_DEVICE="dummy", PPG_DEVICE="fake", VEP_ENABLE="true")
    assert "graphs/classification/vep.yaml" in app["import"]
    page = _ui_settings(app)["settings"]["vep"]
    nodes = {n["id"]: n["params"] for n in _render(ROOT / "graphs/classification/vep.yaml")["graphs"][0]["nodes"]}
    assert page["ssvep"]["targets"] == nodes["ssvep"]["targets"]
    assert page["cvep"]["targets"] == nodes["cvep"]["targets"]
    assert page["cvep"]["bit_rate"] == nodes["cvep"]["bit_rate"]
    # the c-VEP epoch is the whole cycles the page shows
    assert nodes["cvep"]["length"] == page["cvep"]["cycles"] * 63 / page["cvep"]["bit_rate"]
    # the page flickers for at least what the SSVEP decoder reads after the visual latency
    assert page["ssvep"]["duration"] >= nodes["ssvep"]["length"] + 0.14


def test_graph_is_not_loaded_by_default():
    app = _render(ROOT / "app.yaml", EEG_DEVICE="dummy", PPG_DEVICE="fake")
    assert "graphs/classification/vep.yaml" not in app["import"]
    assert "vep" in _ui_settings(app)["routes"]


def test_page_shows_the_code_the_decoder_expects():
    js = (ROOT / "ui/experiments/vep/assets/app.js").read_text()
    code = json.loads(re.search(r"const CODE = (\[[^\]]*\]);", js).group(1))
    assert code == m_sequence().tolist()


def test_ssvep_targets_share_no_harmonic():
    targets = _render(ROOT / "graphs/classification/vep.yaml")["graphs"][0]["nodes"][1]["params"]["targets"]
    harmonics = [round(f * h, 3) for f in targets.values() for h in (1, 2, 3)]
    assert len(harmonics) == len(set(harmonics))


def test_page_warns_about_flicker_before_anything_flickers():
    html = (ROOT / "ui/experiments/vep/index.html").read_text()
    assert "photosensitive epilepsy" in html
    assert html.index('id="warning"') < html.index('id="stage"')
    assert 'id="setup" class="experiment-screen" hidden' in html and 'id="stage" hidden' in html


def test_page_script_keeps_out_of_timeflux_globals():
    # timeflux.js defines sleep(), key(), merge()... at top level: a second declaration stops the script
    js = (ROOT / "ui/experiments/vep/assets/app.js").read_text()
    code = [line for line in js.splitlines() if line.strip() and not line.strip().startswith("//")]
    assert code[0] == '"use strict";' and code[1] == "(() => {"
    assert code[-1] == "})();"
