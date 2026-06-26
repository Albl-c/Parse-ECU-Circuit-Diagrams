"""device_class disambiguation tests.

DCU X304 LED is the canonical case: the polarion section splits same-pin
candidates by power class ("350 mA" vs "700 mA"), so the pipeline's
device_type string (e.g. "RC Top light (700mA/6W)") needs to drive the
pick. Without the device_class filter, X304_5 and X304_6 collapse to
idx=3 (the 350 mA Top light) instead of idx=13.
"""
import os
from pathlib import Path

import pytest

from core.mapping import query as lookup_mod
from core.mapping.query import (
    _device_class_tokens,
    _normalize_class,
)

FIXTURE = str(
    Path(__file__).resolve().parents[3]
    / "core" / "cache"
    / "CPM_DeviceIndexAssignment" / "CPM_DeviceIndexAssignment.md"
)


@pytest.fixture(autouse=True)
def _seed_table(monkeypatch):
    if not os.path.isfile(FIXTURE):
        pytest.skip("polarion markdown fixture missing: %s" % FIXTURE)
    from core.mapping import parser as _parser
    with open(FIXTURE, encoding="utf-8") as f:
        table = _parser.parse_index_table(f.read())
    monkeypatch.setattr(lookup_mod, "_TABLE", table)
    yield


# -- pure helpers ----------------------------------------------------------


def test_normalize_class_strips_whitespace():
    assert _normalize_class("350 mA") == "350ma"
    assert _normalize_class(" 12 V ") == "12v"
    assert _normalize_class(None) == ""


def test_device_class_tokens_extracts_units():
    assert _device_class_tokens("RC Top light (700mA/6W)") == {"700ma", "6w"}
    assert _device_class_tokens("Anchor light (350mA/1W)") == {"350ma", "1w"}
    assert _device_class_tokens("Compressor 230V/200W") == {"230v", "200w"}
    assert _device_class_tokens("LED") == set()
    assert _device_class_tokens("") == set()


# -- parser-side: device_class shows up on the right candidates ------------


def test_parser_attaches_device_class_to_x304_b1():
    table = lookup_mod._TABLE
    cands = table[("DCU", "X304", 1)]
    # Order matches parse order: 350 mA row first, then 700 mA row.
    assert [(c[1], c[2]) for c in cands] == [("1", "350 mA"), ("11", "700 mA")]


def test_parser_attaches_device_class_to_x304_b7():
    # X304 B7 & B8 only appears under the 350 mA sub-table.
    table = lookup_mod._TABLE
    cands = table[("DCU", "X304", 7)]
    assert [(c[1], c[2]) for c in cands] == [("4", "350 mA")]


# -- lookup integration: the four mandated cases --------------------------


def test_lookup_x304_5_picks_700ma_top_light():
    got = lookup_mod.lookup(
        "DCU", "X304_5", "Illumination", "RC Top light (700mA/6W)")
    assert got == "13"


def test_lookup_x304_6_picks_700ma_top_light():
    got = lookup_mod.lookup(
        "DCU", "X304_6", "Illumination", "RC Top light (700mA/6W)")
    assert got == "13"


def test_lookup_x304_1_picks_350ma_anchor_light():
    got = lookup_mod.lookup(
        "DCU", "X304_1", "Illumination", "Anchor light (350mA/1W)")
    assert got == "1"


def test_lookup_x304_3_with_175ma_does_not_crash():
    # 175mA matches neither 350mA nor 700mA — current behaviour is to fall
    # back to the first candidate ("1") rather than crash. We accept any of
    # the available 350 mA / 700 mA indices for X304_3 ("2" or "12") since
    # both are documented; the spec just forbids a crash.
    got = lookup_mod.lookup(
        "DCU", "X304_3", "Illumination", "RC handle light L (175mA/1.5W)")
    assert got in {"2", "12"}


def test_lookup_x304_7_single_candidate_unchanged():
    # Single candidate path: device_type is irrelevant, must still resolve.
    got = lookup_mod.lookup(
        "DCU", "X304_7", "Illumination", "RC up drawer light (350mA/1W)")
    assert got == "4"


def test_lookup_x304_5_no_device_type_falls_back():
    # No device_type supplied -> falls back through interface fuzzy (which
    # cannot disambiguate two 'LED' candidates) -> first candidate ("3").
    assert lookup_mod.lookup("DCU", "X304_5", "Illumination") == "3"


def test_lookup_x304_5_700ma_only_in_device_type():
    # device_type carries the class token even without nice prose around it.
    assert lookup_mod.lookup("DCU", "X304_5", None, "blah (700mA)") == "13"


# -- regression: X310 disambiguation still flows through interface --------


def test_lookup_x310_heater_still_works_via_interface():
    # X310 B1 has 2 candidates with NO device_class set. device_class
    # filter must be a no-op and let interface fuzzy match win.
    assert lookup_mod.lookup("DCU", "X310_1", "Heater", "Heater Unit") == "3"


# -- device_type -> polarion_iface last-chance fuzzy ----------------------
# X307 case: pipeline interface 'Step motor control' has zero token overlap
# with polarion sub-section titles 'Flap' / 'Valve'. The fallback must use
# device_type ('Rotary valve (12V/3W)') as a pseudo-iface and pick Valve.

def test_pick_x307_uses_device_type_to_pick_valve():
    from core.mapping.query import _pick
    # Mock candidates so the two sections have DIFFERENT idx to prove
    # disambiguation actually fires (real polarion has both = '1').
    cands = [("Flap", "11", None), ("Valve", "22", None)]
    got = _pick(cands, "Step motor control",
                "Rotary valve (12V/3W)", "DCU", "X307", 1)
    assert got == "22"


def test_pick_x307_no_device_type_falls_back_first():
    from core.mapping.query import _pick
    cands = [("Flap", "11", None), ("Valve", "22", None)]
    # No device_type and pipeline_iface doesn't match -> fallback first.
    got = _pick(cands, "Step motor control", None, "DCU", "X307", 1)
    assert got == "11"


def test_pick_x307_device_type_unrelated_falls_back_first():
    from core.mapping.query import _pick
    cands = [("Flap", "11", None), ("Valve", "22", None)]
    got = _pick(cands, "Step motor control",
                "Some unrelated text", "DCU", "X307", 1)
    assert got == "11"


def test_lookup_real_x307_resolves_to_valve():
    # Real polarion data has Flap=1 and Valve=1 so the index value can't
    # distinguish, but the call should at least succeed and return "1".
    got = lookup_mod.lookup(
        "DCU", "X307_1", "Step motor control", "Rotary valve (12V/3W)")
    assert got == "1"
