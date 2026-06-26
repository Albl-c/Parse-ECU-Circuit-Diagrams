"""calculator.compute — 桶决策 + ECU 跨 PDF 累加 + 异常分支。"""
from core.confidence.calculator import (
    CompareResult,
    compute,
)


def _make(per_ecu: dict, stem: str = "x") -> CompareResult:
    full = {}
    for ecu, partial in per_ecu.items():
        full[ecu] = {"match": 0, "diff_value": 0, "test_missed": 0,
                     "test_extra": 0, "both_empty": 0}
        full[ecu].update(partial)
    return CompareResult(pdf_stem=stem, per_ecu=full)


def test_basic_precision_and_strict():
    crs = [_make({"DCU": {"match": 9, "diff_value": 1, "test_missed": 0}})]
    state = compute(crs, baseline_run_id="r1", pdf_stems=["x"], generated_at="t")
    dcu = next(e for e in state.ecu_confidence if e.ecu == "DCU")
    assert dcu.match == 9 and dcu.diff == 1 and dcu.missed == 0
    assert dcu.precision == 0.9 and dcu.strict == 0.9
    assert dcu.n_samples == 10


def test_strict_drops_with_missed():
    crs = [_make({"DCU": {"match": 9, "diff_value": 1, "test_missed": 5}})]
    state = compute(crs, baseline_run_id="r1", pdf_stems=["x"], generated_at="t")
    dcu = next(e for e in state.ecu_confidence if e.ecu == "DCU")
    assert dcu.precision == 0.9
    assert dcu.strict == 0.6  # 9 / (9+1+5)
    assert dcu.n_samples == 15


def test_extra_and_both_empty_excluded_from_denoms():
    crs = [_make({"DCU": {"match": 10, "diff_value": 0, "test_missed": 0,
                          "test_extra": 99, "both_empty": 77}})]
    state = compute(crs, baseline_run_id="r1", pdf_stems=["x"], generated_at="t")
    dcu = next(e for e in state.ecu_confidence if e.ecu == "DCU")
    assert dcu.precision == 1.0 and dcu.strict == 1.0
    assert dcu.n_samples == 10  # extra/both_empty 不进 denom


def test_empty_input_returns_empty_list():
    state = compute([], baseline_run_id="r1", pdf_stems=[], generated_at="t")
    assert state.ecu_confidence == []
    assert state.n_pdfs == 0


def test_ecu_with_zero_samples_is_dropped():
    """全 0 桶（GT 无样本）→ 不入 list（避免噪音）。"""
    crs = [_make({"DCU": {"match": 5, "diff_value": 1, "test_missed": 0},
                  "PuMu": {"match": 0, "diff_value": 0, "test_missed": 0,
                           "test_extra": 3, "both_empty": 2}})]
    state = compute(crs, baseline_run_id="r1", pdf_stems=["x"], generated_at="t")
    ecus = {e.ecu for e in state.ecu_confidence}
    assert "DCU" in ecus
    assert "PuMu" not in ecus


def test_all_missed_keeps_ecu_with_zero_scores():
    """全 missed: precision=0.0, strict=0.0, 仍入列表（让客户看到 strict=0 警示）。"""
    crs = [_make({"DCU": {"match": 0, "diff_value": 0, "test_missed": 7}})]
    state = compute(crs, baseline_run_id="r1", pdf_stems=["x"], generated_at="t")
    dcu = next(e for e in state.ecu_confidence if e.ecu == "DCU")
    assert dcu.precision == 0.0
    assert dcu.strict == 0.0
    assert dcu.n_samples == 7


def test_cross_pdf_accumulation():
    """同一 ECU 横跨多个 PDF 应累加。"""
    crs = [
        _make({"DCU": {"match": 5, "diff_value": 1, "test_missed": 0}}, stem="a"),
        _make({"DCU": {"match": 3, "diff_value": 1, "test_missed": 1}}, stem="b"),
    ]
    state = compute(crs, baseline_run_id="r1",
                    pdf_stems=["a", "b"], generated_at="t")
    dcu = next(e for e in state.ecu_confidence if e.ecu == "DCU")
    assert dcu.match == 8 and dcu.diff == 2 and dcu.missed == 1
    assert dcu.n_samples == 11


def test_state_metadata_passed_through():
    state = compute([], baseline_run_id="run-42",
                    pdf_stems=["a", "b", "c"], generated_at="2026-06-24T00:00:00")
    assert state.schema_version == "1"
    assert state.baseline_run_id == "run-42"
    assert state.n_pdfs == 3
    assert state.pdf_stems == ["a", "b", "c"]
    assert state.generated_at == "2026-06-24T00:00:00"
