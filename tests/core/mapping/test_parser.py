"""Parser tests against the real CPM_DeviceIndexAssignment markdown."""
import os
from pathlib import Path

import pytest

from core.mapping.parser import (
    parse_connector_tokens,
    parse_index_table,
)
from core.mapping.query import _CACHE_DIR

FIXTURE = str(
    Path(_CACHE_DIR)
    / "CPM_DeviceIndexAssignment" / "CPM_DeviceIndexAssignment.md"
)


@pytest.fixture(scope="module")
def table():
    if not os.path.isfile(FIXTURE):
        pytest.skip("polarion markdown fixture missing: %s" % FIXTURE)
    with open(FIXTURE, encoding="utf-8") as f:
        return parse_index_table(f.read())


def _indexes(cands):
    return [c[1] for c in cands]


def _ifaces_idxs(cands):
    """Project candidates to (iface, index) pairs, dropping device_class."""
    return [(c[0], c[1]) for c in cands]


# -- HEU 6.1.x -------------------------------------------------------------


def test_heu_temperature_x205(table):
    assert _indexes(table[("HEU", "X205", None)]) == ["1"]


def test_heu_temperature_x212(table):
    assert _indexes(table[("HEU", "X212", None)]) == ["4"]


def test_heu_heater_x209(table):
    # Section 6.1.3: 2 | X209,X210
    assert _indexes(table[("HEU", "X209", None)]) == ["2"]


def test_heu_heater_x210(table):
    assert _indexes(table[("HEU", "X210", None)]) == ["2"]


# -- DCU 7.1.x -------------------------------------------------------------


def test_dcu_led_x304_b1(table):
    # 7.1.2 LED has two sub-tables under the same section heading:
    #   350 mA -> "1 | X304 B1 & B2"
    #   700 mA -> "11 | X304 B1 & B2"
    # Both rows live under 'LED' so both candidates carry that label.
    assert _ifaces_idxs(table[("DCU", "X304", 1)]) == [("LED", "1"), ("LED", "11")]


def test_dcu_led_x304_b2(table):
    assert _ifaces_idxs(table[("DCU", "X304", 2)]) == [("LED", "1"), ("LED", "11")]


def test_dcu_led_x304_b7(table):
    # 7.1.2 LED: "4 | X304 B7 & B8"
    assert _ifaces_idxs(table[("DCU", "X304", 7)]) == [("LED", "4")]


def test_dcu_door_sensor_x309_b3(table):
    # 7.1.4 Door Sensor: "2 | X309 B3"
    assert _ifaces_idxs(table[("DCU", "X309", 3)]) == [("Door Sensor", "2")]


def test_dcu_door_sensor_x306(table):
    # 7.1.4 Door Sensor: "1 | X306"
    assert _ifaces_idxs(table[("DCU", "X306", None)]) == [("Door Sensor", "1")]


def test_dcu_heater_unit_x305_b1(table):
    # 7.1.6 Heater Unit: "1 | X305 B1 B2"
    assert _ifaces_idxs(table[("DCU", "X305", 1)]) == [("Heater Unit", "1")]


def test_dcu_heater_unit_x305_b2(table):
    assert _ifaces_idxs(table[("DCU", "X305", 2)]) == [("Heater Unit", "1")]


def test_dcu_heater_unit_x305_b3(table):
    # 7.1.6 Heater Unit: "2 | X305 B3 B4"
    assert _ifaces_idxs(table[("DCU", "X305", 3)]) == [("Heater Unit", "2")]


def test_dcu_x310_b1_two_candidates(table):
    # X310 B1 B2 appears in BOTH 7.1.5 Vacuum Pump (index=1) and 7.1.6
    # Heater Unit (index=3). Both candidates are preserved in parse order.
    assert _ifaces_idxs(table[("DCU", "X310", 1)]) == [
        ("Vacuum Pump", "1"),
        ("Heater Unit", "3"),
    ]


def test_dcu_x310_b3_two_candidates(table):
    # X310 B3 B4: only Heater Unit (index=4) lists it. (Vacuum Pump has no
    # B3 row.)
    assert _ifaces_idxs(table[("DCU", "X310", 3)]) == [("Heater Unit", "4")]


# -- connector tokenizer ---------------------------------------------------


def test_tokenize_single():
    assert parse_connector_tokens("X205") == [("X205", None)]


def test_tokenize_comma():
    assert parse_connector_tokens("X209,X210") == [
        ("X209", None), ("X210", None),
    ]


def test_tokenize_comma_with_space():
    assert parse_connector_tokens("X214, X208") == [
        ("X214", None), ("X208", None),
    ]


def test_tokenize_b_pin_ampersand():
    assert parse_connector_tokens("X304 B1 & B2") == [
        ("X304", 1), ("X304", 2),
    ]


def test_tokenize_b_pin_space():
    assert parse_connector_tokens("X305 B1 B2") == [
        ("X305", 1), ("X305", 2),
    ]


def test_tokenize_b_single():
    assert parse_connector_tokens("X309 B3") == [("X309", 3)]


def test_tokenize_trailing_space():
    assert parse_connector_tokens("X310 B1 B2 ") == [
        ("X310", 1), ("X310", 2),
    ]


def test_tokenize_reserved():
    assert parse_connector_tokens("reserved") == []
    assert parse_connector_tokens(" reserved ") == []
    assert parse_connector_tokens("") == []
    assert parse_connector_tokens("On board") == []
    assert parse_connector_tokens("On Board(BUZ390)") == []


def test_tokenize_underscore_pin():
    # CPM-style explicit pin notation.
    assert parse_connector_tokens("X19_7") == [("X19", 7)]


def test_tokenize_starred_underscore():
    assert parse_connector_tokens("*X22_2") == [("X22", 2)]
