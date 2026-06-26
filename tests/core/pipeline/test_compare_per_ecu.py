"""compare() 增量字段 per_ecu: ECU 维度的桶聚合（全局,跨所有 PDF）。"""
from pathlib import Path
import pytest
from core.pipeline.eval.compare_to_truth import compare


_PKG_ROOT = Path(__file__).resolve().parents[3]
RUN_DIR = _PKG_ROOT / "data" / "outputs" / "out" / "run_20260622_080453_reliab32"
GT_DIR = _PKG_ROOT / "data" / "inputs" / "pdf" / "gt"


@pytest.mark.skipif(not RUN_DIR.exists(), reason="baseline run not present")
def test_compare_returns_per_ecu_bucket_counts():
    raw = compare(pipeline_dir=RUN_DIR, truth_dir=GT_DIR)
    assert "per_ecu" in raw, f"missing per_ecu in compare return: {list(raw.keys())}"
    per_ecu = raw["per_ecu"]
    assert isinstance(per_ecu, dict) and len(per_ecu) > 0

    # DCU 必出现
    assert "DCU" in per_ecu, f"DCU missing from per_ecu: {list(per_ecu.keys())}"

    # HEU 必拆 FC/RC
    assert "HEU/FC" in per_ecu, f"HEU/FC missing: {list(per_ecu.keys())}"
    assert "HEU/RC" in per_ecu, f"HEU/RC missing: {list(per_ecu.keys())}"

    # 每个 ECU 必有完整 5 桶 key
    expected_buckets = {"match", "diff_value", "test_missed", "test_extra", "both_empty"}
    for ecu_id, buckets in per_ecu.items():
        assert set(buckets.keys()) == expected_buckets, \
            f"{ecu_id} buckets={list(buckets.keys())}"
        for bk, cnt in buckets.items():
            assert isinstance(cnt, int) and cnt >= 0, f"{ecu_id}/{bk}={cnt}"


@pytest.mark.skipif(not RUN_DIR.exists(), reason="baseline run not present")
def test_per_ecu_sum_matches_totals():
    """全 ECU 各桶求和 = 全局 totals 各桶 — 防止双计/漏计。"""
    raw = compare(pipeline_dir=RUN_DIR, truth_dir=GT_DIR)
    for bucket in ("match", "diff_value", "test_missed", "test_extra", "both_empty"):
        per_ecu_sum = sum(b[bucket] for b in raw["per_ecu"].values())
        # totals is dict(Counter) — missing buckets imply 0
        totals_val = raw["totals"].get(bucket, 0)
        assert per_ecu_sum == totals_val, \
            f"bucket={bucket} per_ecu_sum={per_ecu_sum} totals={totals_val}"
