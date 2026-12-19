"""Tests for the setup UI (parse_env, write_env, schema validation)."""

import pytest
from pathlib import Path
from scripts.setup_ui import parse_env, write_env, validate_values, origin_allowed, SCHEMA, HEADSETS


# ── parse_env ───────────────────────────────────────────────────────────────

class TestParseEnv:

    def test_parses_simple_values(self, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("EEG_DEVICE=dummy\nPPG_DEVICE=fake\n")
        result = parse_env(env_file)
        assert result == {"EEG_DEVICE": "dummy", "PPG_DEVICE": "fake"}

    def test_ignores_comments(self, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("# This is a comment\nEEG_DEVICE=dummy\n")
        result = parse_env(env_file)
        assert result == {"EEG_DEVICE": "dummy"}

    def test_ignores_commented_out_vars(self, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("#MODEL_BLINK=                         # Pre-computed blink model\n")
        result = parse_env(env_file)
        assert "MODEL_BLINK" not in result

    def test_handles_inline_comments(self, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("OSC_PORT=5005                        # Target OSC server port\n")
        result = parse_env(env_file)
        assert result["OSC_PORT"] == "5005"

    def test_handles_values_with_spaces(self, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("EEG_DEVICE = emotiv_epoch_x   # headset\n")
        result = parse_env(env_file)
        assert result["EEG_DEVICE"] == "emotiv_epoch_x"

    def test_empty_file(self, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("")
        result = parse_env(env_file)
        assert result == {}

    def test_missing_file(self, tmp_path):
        env_file = tmp_path / ".env_nonexistent"
        result = parse_env(env_file)
        assert result == {}

    def test_empty_value(self, tmp_path):
        env_file = tmp_path / ".env"
        env_file.write_text("ECG=\n")
        result = parse_env(env_file)
        assert result["ECG"] == ""


# ── write_env ───────────────────────────────────────────────────────────────

class TestWriteEnv:

    def test_roundtrip(self, tmp_path):
        """Write then parse should preserve all non-empty values."""
        env_file = tmp_path / ".env"
        values = {"EEG_DEVICE": "dummy", "PPG_DEVICE": "fake", "CAMERA_ENABLE": "true", "OSC_PORT": "5005"}
        write_env(env_file, values)
        parsed = parse_env(env_file)
        for key, val in values.items():
            assert parsed[key] == val

    def test_empty_values_are_commented_out(self, tmp_path):
        """Empty values should be written as commented-out lines."""
        env_file = tmp_path / ".env"
        write_env(env_file, {"EEG_DEVICE": "dummy"})
        content = env_file.read_text()
        # MODEL_BLINK has default="" in schema, so should be commented
        assert "#MODEL_BLINK=" in content or "#MODEL_BLINK =" in content

    def test_default_eeg_device(self, tmp_path):
        """EEG_DEVICE defaults to 'dummy' if not specified."""
        env_file = tmp_path / ".env"
        write_env(env_file, {})
        parsed = parse_env(env_file)
        assert parsed["EEG_DEVICE"] == "dummy"

    def test_section_headers_present(self, tmp_path):
        """Output should contain section header comments."""
        env_file = tmp_path / ".env"
        write_env(env_file, {"EEG_DEVICE": "dummy"})
        content = env_file.read_text()
        assert "DEVICES" in content
        assert "OSC OUTPUT" in content

    def test_all_schema_keys_present(self, tmp_path):
        """All schema keys should appear in written file (active or commented)."""
        env_file = tmp_path / ".env"
        write_env(env_file, {})
        content = env_file.read_text()
        for section in SCHEMA:
            for field in section["fields"]:
                assert field["key"] in content, f"{field['key']} missing from .env output"


# ── Schema Validation ──────────────────────────────────────────────────────

class TestSchemaIntegrity:

    def test_all_fields_have_required_attributes(self):
        """Every field must have key, label, type, default."""
        for section in SCHEMA:
            assert "section" in section
            assert "fields" in section
            for field in section["fields"]:
                assert "key" in field, f"Missing 'key' in {section['section']}"
                assert "label" in field, f"Missing 'label' in {field.get('key', '?')}"
                assert "type" in field, f"Missing 'type' in {field['key']}"
                assert "default" in field, f"Missing 'default' in {field['key']}"

    def test_field_types_are_valid(self):
        """Field types must be one of the supported types."""
        valid_types = {"select", "text", "number", "bool", "path"}
        for section in SCHEMA:
            for field in section["fields"]:
                assert field["type"] in valid_types, f"{field['key']} has invalid type '{field['type']}'"

    def test_select_fields_have_options(self):
        """Select-type fields must provide options list."""
        for section in SCHEMA:
            for field in section["fields"]:
                if field["type"] == "select":
                    assert "options" in field, f"{field['key']} is select but has no options"
                    assert len(field["options"]) > 0, f"{field['key']} has empty options"

    def test_no_duplicate_keys(self):
        """Schema should not have duplicate keys."""
        keys = []
        for section in SCHEMA:
            for field in section["fields"]:
                keys.append(field["key"])
        assert len(keys) == len(set(keys)), f"Duplicate keys: {[k for k in keys if keys.count(k) > 1]}"

    def test_bool_defaults_are_valid(self):
        """Bool fields should have 'true' or 'false' as default."""
        for section in SCHEMA:
            for field in section["fields"]:
                if field["type"] == "bool":
                    assert field["default"] in ("true", "false"), \
                        f"{field['key']} bool default is '{field['default']}'"


# ── Headsets Validation ─────────────────────────────────────────────────────

class TestHeadsetsIntegrity:

    def test_all_headsets_have_required_fields(self):
        required = {"id", "name", "brand", "description", "channels", "rate", "color", "tag"}
        for headset in HEADSETS:
            for field in required:
                assert field in headset, f"Headset '{headset.get('name', '?')}' missing '{field}'"

    def test_no_duplicate_headset_ids(self):
        ids = [h["id"] for h in HEADSETS]
        assert len(ids) == len(set(ids)), f"Duplicate headset ids: {[i for i in ids if ids.count(i) > 1]}"

    def test_color_format(self):
        """Colors should be valid hex codes."""
        import re
        for headset in HEADSETS:
            assert re.match(r'^#[0-9a-fA-F]{6}$', headset["color"]), \
                f"Invalid color '{headset['color']}' for {headset['name']}"


# ── validate_values ─────────────────────────────────────────────────────────

def _defaults():
    values = {f["key"]: f["default"] for section in SCHEMA for f in section["fields"]}
    values["EEG_DEVICE"] = "dummy"
    return values


class TestValidateValues:

    def test_defaults_are_valid(self):
        assert validate_values(_defaults()) == []

    def test_rejects_non_object(self):
        assert validate_values(["EEG_DEVICE", "dummy"]) != []

    def test_rejects_line_breaks(self):
        values = _defaults()
        values["OSC_IP"] = "127.0.0.1\nEEG_DEVICE=dummy"
        assert any("OSC_IP" in e for e in validate_values(values))

    def test_rejects_unknown_select_option(self):
        values = _defaults()
        values["PPG_DEVICE"] = "../../graphs/output/osc"
        assert any("PPG_DEVICE" in e for e in validate_values(values))

    def test_rejects_bad_bool_and_number(self):
        values = _defaults()
        values["CAMERA_ENABLE"] = "yes"
        values["MOTOR_BLOCKS"] = "20; rm"
        errors = validate_values(values)
        assert any("CAMERA_ENABLE" in e for e in errors)
        assert any("MOTOR_BLOCKS" in e for e in errors)

    def test_rejects_unknown_headset(self):
        values = _defaults()
        values["EEG_DEVICE"] = "../../graphs/output/osc"
        assert any("EEG_DEVICE" in e for e in validate_values(values))

    def test_rejects_headset_without_graph(self, monkeypatch):
        import scripts.setup_ui as setup_ui
        monkeypatch.setattr(setup_ui, "HEADSETS", HEADSETS + [{"id": "brainflow_not_yet"}])
        values = _defaults()
        values["EEG_DEVICE"] = "brainflow_not_yet"
        assert any("no graph" in e for e in validate_values(values))

    def test_accepts_every_headset_with_a_graph(self):
        graphs = Path(__file__).parent.parent / "graphs" / "sources" / "eeg"
        for headset in HEADSETS:
            if (graphs / f"{headset['id']}.yaml").is_file():
                values = _defaults()
                values["EEG_DEVICE"] = headset["id"]
                assert validate_values(values) == [], headset["id"]

    def test_ignores_unknown_keys(self):
        values = _defaults()
        values["SOMETHING_ELSE"] = "anything\n"
        assert validate_values(values) == []

    def test_empty_optional_values_are_valid(self):
        values = _defaults()
        values["ECG"] = ""
        values["MODEL_BLINK"] = ""
        assert validate_values(values) == []


class TestOriginAllowed:

    def test_no_origin(self):
        assert origin_allowed(None)

    def test_timeflux_settings_page(self):
        assert origin_allowed("http://localhost:8002")
        assert origin_allowed("http://127.0.0.1:8002")

    def test_setup_page(self):
        assert origin_allowed("http://localhost:8888")

    def test_other_sites(self):
        assert not origin_allowed("https://example.com")
        assert not origin_allowed("http://localhost:8002.example.com")
        assert not origin_allowed("null")


class TestListenAddress:

    def _host(self, monkeypatch, value):
        import importlib
        import scripts.setup_ui as setup_ui
        if value is None:
            monkeypatch.delenv("SETUP_UI_HOST", raising=False)
        else:
            monkeypatch.setenv("SETUP_UI_HOST", value)
        host = importlib.reload(setup_ui).HOST
        monkeypatch.delenv("SETUP_UI_HOST", raising=False)
        importlib.reload(setup_ui)
        return host

    def test_loopback_by_default(self, monkeypatch):
        assert self._host(monkeypatch, None) == "127.0.0.1"

    def test_container_override(self, monkeypatch):
        assert self._host(monkeypatch, "0.0.0.0") == "0.0.0.0"


class TestCommentsStayComments:
    """python-dotenv only strips a comment that follows whitespace."""

    def test_written_env_has_a_space_before_each_comment(self, tmp_path):
        values = {f["key"]: f["default"] for section in SCHEMA for f in section["fields"]}
        values["EEG_DEVICE"] = "brainflow_muse_s_athena"
        values["TIMEFLUX_LOG_FILE"] = "./logs/a-rather-long-name-%Y%m%d-%H%M%S.log"
        path = tmp_path / ".env"
        write_env(path, values)
        for line in path.read_text().splitlines():
            if line and not line.startswith("#") and "#" in line:
                assert line[line.index("#") - 1] == " ", line

    def test_committed_env_too(self):
        env = Path(__file__).parent.parent / ".env"
        for line in env.read_text().splitlines():
            if line and not line.startswith("#") and "#" in line:
                assert line[line.index("#") - 1] == " ", line
