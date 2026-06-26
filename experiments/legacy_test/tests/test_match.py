"""scorer.match 的单元测试：normalize 各开关 + compare 贪心匹配 + F1。"""
from __future__ import annotations

import math

from scorer.match import CANONICAL_FIELDS, compare, normalize_value


# ---------------- normalize_value ----------------

def test_normalize_trim():
    assert normalize_value("  x  ", {"trim": True}) == "x"


def test_normalize_collapse_ws():
    assert normalize_value("a   b", {"collapse_ws": True}) == "a b"


def test_normalize_strip_parens():
    assert normalize_value("Light(12V)", {"strip_parens": True}) == "Light"


def test_normalize_case_insensitive():
    assert normalize_value("HEATER", {"case_insensitive": True}) == "heater"


def test_normalize_combined():
    opts = {
        "trim": True,
        "collapse_ws": True,
        "strip_parens": True,
        "case_insensitive": True,
    }
    # 多策略叠加：去括号 + 去多空白 + 去两端空白 + 小写
    assert normalize_value("  Hygiene  Icon Light(12V) ", opts) == "hygiene icon light"


# ---------------- compare ----------------

def _row(ecu="A", iface="I", dev="D", conn="C", idx=""):
    return {
        "ECU_Type": ecu,
        "Interface": iface,
        "Device_Type": dev,
        "Connector": conn,
        "Index": idx,
    }


def test_compare_all_match():
    opts = {"trim": True}
    rows = [_row(ecu="DCU"), _row(ecu="BCM")]
    out = compare(rows, rows, opts)
    s = out["scores"]
    assert s["tp"] == 2
    assert s["fp"] == 0
    assert s["fn"] == 0
    assert s["f1"] == 1.0
    assert s["precision"] == 1.0
    assert s["recall"] == 1.0


def test_compare_all_miss():
    opts = {"trim": True}
    out = compare([], [_row()], opts)
    s = out["scores"]
    assert s["tp"] == 0
    assert s["fp"] == 0
    assert s["fn"] == 1
    assert s["f1"] == 0.0
    # recall = 0/1 = 0；precision = 0/0 → 0.0
    assert s["recall"] == 0.0
    assert s["precision"] == 0.0


def test_compare_partial():
    opts = {"trim": True}
    predicted = [_row(ecu="A"), _row(ecu="B"), _row(ecu="C")]
    gt = [_row(ecu="A"), _row(ecu="X"), _row(ecu="Y")]
    out = compare(predicted, gt, opts)
    s = out["scores"]
    assert s["tp"] == 1
    assert s["fp"] == 2
    assert s["fn"] == 2
    # P = 1/3, R = 1/3, F1 = 1/3
    assert math.isclose(s["f1"], 1 / 3, rel_tol=1e-9)


def test_compare_duplicate_gt():
    """gt 有两行相同 key、predicted 也有两行相同 → 都应配对，tp=2。"""
    opts = {"trim": True}
    predicted = [_row(ecu="A"), _row(ecu="A")]
    gt = [_row(ecu="A"), _row(ecu="A")]
    out = compare(predicted, gt, opts)
    s = out["scores"]
    assert s["tp"] == 2
    assert s["fp"] == 0
    assert s["fn"] == 0


def test_compare_normalize_brings_match():
    """开 strip_parens 让 'Light(12V)' 与 'Light' 命中。"""
    opts = {"trim": True, "strip_parens": True}
    predicted = [_row(dev="Light(12V)")]
    gt = [_row(dev="Light")]
    out = compare(predicted, gt, opts)
    s = out["scores"]
    assert s["tp"] == 1
    assert s["fp"] == 0
    assert s["fn"] == 0

    # 关掉 strip_parens 时应不命中
    opts2 = {"trim": True}
    out2 = compare(predicted, gt, opts2)
    assert out2["scores"]["tp"] == 0
    assert out2["scores"]["fp"] == 1
    assert out2["scores"]["fn"] == 1


def test_canonical_fields_order():
    """guard：canonical 字段顺序固定，scorer/score.py 依赖之。"""
    assert CANONICAL_FIELDS == [
        "ECU_Type",
        "Interface",
        "Device_Type",
        "Connector",
        "Index",
    ]
