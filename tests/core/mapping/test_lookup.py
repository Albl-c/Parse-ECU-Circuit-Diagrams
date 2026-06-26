"""End-to-end lookup tests. Skips if the markdown fixture is missing."""
import os
from pathlib import Path

import pytest

from core.mapping import query as lookup_mod
from core.mapping.query import _CACHE_DIR

FIXTURE = str(
    Path(_CACHE_DIR)
    / "CPM_DeviceIndexAssignment" / "CPM_DeviceIndexAssignment.md"
)


@pytest.fixture(autouse=True)
def _seed_table(monkeypatch):
    """Force lookup_mod._TABLE to be parsed from the local fixture so the
    test suite never hits the network."""
    if not os.path.isfile(FIXTURE):
        pytest.skip("polarion markdown fixture missing: %s" % FIXTURE)
    from core.mapping import parser as _parser
    with open(FIXTURE, encoding="utf-8") as f:
        table = _parser.parse_index_table(f.read())
    monkeypatch.setattr(lookup_mod, "_TABLE", table)
    yield


def test_lookup_heu_with_side():
    assert lookup_mod.lookup("HEU CM (RC)", "X205_3") == "1"
    # X205 has no pin-specific entry, so pin lookup falls back to (HEU,X205,None).


def test_lookup_dcu_exact_pin():
    assert lookup_mod.lookup("DCU", "X304_1") == "1"
    assert lookup_mod.lookup("DCU", "X304_7") == "4"


def test_lookup_mcu_maps_to_dcu():
    assert lookup_mod.lookup("MCU", "X304_1") == "1"


def test_lookup_dcu_pinless_fallback():
    # X306 in DCU has only a no-pin entry; even when caller asks X306_99
    # the lookup should fall back to the no-pin entry.
    assert lookup_mod.lookup("DCU", "X306") == "1"
    assert lookup_mod.lookup("DCU", "X306_99") == "1"


def test_lookup_unknown_returns_empty():
    assert lookup_mod.lookup("Unknown", "X999_1") == ""


def test_lookup_empty_inputs():
    assert lookup_mod.lookup("", "") == ""
    assert lookup_mod.lookup(None, None) == ""


# -- X310 disambiguation ---------------------------------------------------


def test_lookup_disambig_with_interface():
    # X310 B1 has two candidates: Vacuum Pump=1, Heater Unit=3.
    # 'Heater' fuzzy-matches 'Heater Unit' -> 3.
    assert lookup_mod.lookup("DCU", "X310_1", "Heater") == "3"


def test_lookup_disambig_no_iface_fallback():
    # No interface supplied -> fall back to first candidate (Vacuum Pump=1).
    assert lookup_mod.lookup("DCU", "X310_1") == "1"


def test_lookup_disambig_iface_miss_fallback():
    # 'Compressor' matches neither 'Vacuum Pump' nor 'Heater Unit' ->
    # fall back to first candidate.
    assert lookup_mod.lookup("DCU", "X310_1", "Compressor") == "1"


def test_lookup_single_candidate_ignores_interface():
    # X205 has only one candidate; the interface arg must NOT filter it out
    # even when it is total nonsense — per spec, interface is a hint, not a
    # hard filter.
    assert lookup_mod.lookup("HEU CM (RC)", "X205_1", "WrongInterface") == "1"
