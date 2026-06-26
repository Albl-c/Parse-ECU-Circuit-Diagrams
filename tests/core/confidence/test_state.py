"""ConfidenceState save/load round-trip + 字段语义。"""
import json
from pathlib import Path
from core.confidence.state import (
    ConfidenceState,
    EcuConfidence,
)


def _sample_state() -> ConfidenceState:
    return ConfidenceState(
        schema_version="1",
        baseline_run_id="20260622_080453_reliab32",
        n_pdfs=2,
        pdf_stems=["1_a", "2_b"],
        generated_at="2026-06-24T00:00:00",
        ecu_confidence=[
            EcuConfidence(ecu="DCU", match=10, diff=2, missed=1,
                          precision=0.833, strict=0.769, n_samples=13),
            EcuConfidence(ecu="HEU/FC", match=5, diff=0, missed=0,
                          precision=1.0, strict=1.0, n_samples=5),
        ],
    )


def test_save_load_roundtrip(tmp_path: Path):
    src = _sample_state()
    out = tmp_path / "baseline.json"
    src.save(out)
    loaded = ConfidenceState.load(out)
    assert loaded == src


def test_save_writes_valid_json(tmp_path: Path):
    src = _sample_state()
    out = tmp_path / "baseline.json"
    src.save(out)
    raw = json.loads(out.read_text())
    assert raw["schema_version"] == "1"
    assert raw["n_pdfs"] == 2
    assert raw["baseline_run_id"] == "20260622_080453_reliab32"
    assert len(raw["ecu_confidence"]) == 2
    dcu = next(e for e in raw["ecu_confidence"] if e["ecu"] == "DCU")
    assert dcu["match"] == 10 and dcu["n_samples"] == 13


def test_load_missing_file_raises(tmp_path: Path):
    import pytest
    with pytest.raises(FileNotFoundError):
        ConfidenceState.load(tmp_path / "nope.json")
