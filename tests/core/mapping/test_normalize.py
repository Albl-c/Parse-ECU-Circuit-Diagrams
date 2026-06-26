from core.mapping.query import (
    _iface_fuzzy_match,
    normalize_ecu,
    parse_connector,
)


def test_normalize_heu_plain():
    assert normalize_ecu("HEU") == "HEU"


def test_normalize_heu_with_side():
    assert normalize_ecu("HEU CM (RC)") == "HEU"
    assert normalize_ecu("HEU FC") == "HEU"


def test_normalize_dcu():
    assert normalize_ecu("DCU") == "DCU"
    assert normalize_ecu("MCU") == "DCU"
    assert normalize_ecu("DCU MCU") == "DCU"


def test_normalize_pumu():
    assert normalize_ecu("PuMu") == "PuMu"
    assert normalize_ecu("PUMU") == "PuMu"


def test_normalize_iws_and_up():
    assert normalize_ecu("IWS CM") == "IWS"
    assert normalize_ecu("UP CM") == "UP"


def test_normalize_unknown_passthrough():
    assert normalize_ecu("CPM5") == "CPM5"
    assert normalize_ecu("Unknown") == "Unknown"


def test_normalize_empty():
    assert normalize_ecu("") == ""
    assert normalize_ecu(None) == ""


def test_parse_connector_pin():
    assert parse_connector("X205_3") == ("X205", 3)


def test_parse_connector_no_pin():
    assert parse_connector("X205") == ("X205", None)


def test_parse_connector_strip():
    assert parse_connector("  X306  ") == ("X306", None)


def test_parse_connector_non_x():
    # Non-X strings come back as-is with pin=None (caller decides).
    assert parse_connector("foo") == ("foo", None)


# -- _iface_fuzzy_match ----------------------------------------------------


def test_fuzzy_substring_either_direction():
    assert _iface_fuzzy_match("Heater", "Heater Unit") is True
    assert _iface_fuzzy_match("Heater Unit", "Heater") is True


def test_fuzzy_token_intersection():
    # Share token 'pump' after stop-word stripping.
    assert _iface_fuzzy_match("Vacuum Pump Motor", "Pump / Compressor") is True


def test_fuzzy_no_overlap():
    assert _iface_fuzzy_match("Compressor", "Heater Unit") is False
    assert _iface_fuzzy_match("Vacuum Pump", "Heater Unit") is False


def test_fuzzy_stop_words_ignored():
    # 'Unit' is a stop word; nothing else overlaps -> no match.
    assert _iface_fuzzy_match("Pressure Unit", "Heater Unit") is False


def test_fuzzy_empty_inputs():
    assert _iface_fuzzy_match("", "Heater Unit") is False
    assert _iface_fuzzy_match("Heater", "") is False
    assert _iface_fuzzy_match(None, None) is False
