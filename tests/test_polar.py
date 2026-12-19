"""The Polar H10 node: notification parsing and beat times (no Bluetooth)."""

from types import SimpleNamespace

import pytest

from nodes.physio.polar import BeatClock, PolarH10, parse_heart_rate_measurement


def _rr_bytes(*rr_1024):
    return b"".join(v.to_bytes(2, "little") for v in rr_1024)


class TestParse:

    def test_uint8_heart_rate_with_rr(self):
        hr, rr = parse_heart_rate_measurement(bytes([0x10, 70]) + _rr_bytes(878, 900))
        assert hr == 70
        assert rr == pytest.approx([878 * 1000 / 1024, 900 * 1000 / 1024])

    def test_uint16_heart_rate_and_energy_before_rr(self):
        data = bytes([0x19]) + (72).to_bytes(2, "little") + (500).to_bytes(2, "little") + _rr_bytes(1024)
        hr, rr = parse_heart_rate_measurement(data)
        assert hr == 72
        assert rr == pytest.approx([1000.0])

    def test_no_rr(self):
        assert parse_heart_rate_measurement(bytes([0x00, 65])) == (65, [])


class TestBeatClock:

    def test_first_beats_end_at_arrival(self):
        assert BeatClock().beats(10_000, [800, 850]) == [9_150, 10_000]

    def test_chains_intervals_despite_bluetooth_latency(self):
        clock = BeatClock()
        clock.beats(10_000, [850])
        # arrives 30 ms late: the beat keeps the strap's interval
        assert clock.beats(10_880, [850]) == [10_850]

    def test_resyncs_after_lost_notifications(self):
        clock = BeatClock(resync_ms=1000)
        clock.beats(10_000, [850])
        assert clock.beats(20_000, [850]) == [20_000]


def test_update_emits_one_row_per_beat():
    node = PolarH10.__new__(PolarH10)
    from collections import deque
    node._rows = deque([(1_700_000_000_000.0, 850.0, 70), (1_700_000_000_850.0, 860.0, 70)])
    node.o = SimpleNamespace(data=None)
    node.update()
    assert list(node.o.data["rr"]) == [850.0, 860.0]
    assert node.o.data.index[1] - node.o.data.index[0] == __import__("pandas").Timedelta(milliseconds=850)


def test_needs_bleak(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "bleak", None)
    with pytest.raises(ImportError, match="pip install bleak"):
        PolarH10()
