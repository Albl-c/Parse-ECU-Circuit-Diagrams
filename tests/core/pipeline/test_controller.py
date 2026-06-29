"""controller — end-to-end with mocked Opus, verifies all L4 outputs land."""
import json
import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from core.pipeline.controller import run_pipeline


_PDF_ENV = os.environ.get("WIRING_TEST_PDF", "")
_PNG_ENV = os.environ.get("WIRING_TEST_PNG", "")
PDF = _PDF_ENV
PNG = _PNG_ENV

pytestmark = pytest.mark.skipif(
    not (PDF and Path(PDF).is_file() and PNG and Path(PNG).is_file()),
    reason="set WIRING_TEST_PDF / WIRING_TEST_PNG to a DCU wiring fixture "
           "to enable controller end-to-end smoke test",
)


def _mock_resp(text):
    r = MagicMock()
    r.content = [MagicMock(text=text)]
    r.usage.input_tokens = 100
    r.usage.output_tokens = 50
    return r


def test_pipeline_smoke_on_pdf1(tmp_path, monkeypatch):
    """L1 returns a clean device every time → no escalation, all L1-source verdicts."""
    # ask_llm.MODEL 在 import 时从 ANTHROPIC_MODEL 读取，决定走 Claude 还是 Qwen 路径。
    # 这是 Claude 路径的端到端 smoke（注入 mock client），显式 pin 住 Claude 模型，
    # 否则运行 shell 设了 ANTHROPIC_MODEL=qwen/glm 时会绕过 mock 走真实网络。
    import core.pipeline.core.ask_llm as ask_llm_mod
    monkeypatch.setattr(ask_llm_mod, "MODEL", "claude-opus-4-7")
    client = MagicMock()
    client.messages.create.return_value = _mock_resp(
        '{"device": "Double Flap Heater (12V, 2W)", "terminal": "+", "confidence": "high"}'
    )
    result = run_pipeline(Path(PDF), Path(PNG), out_dir=tmp_path, client=client)

    assert result.error is None
    assert len(result.interfaces) > 0

    assert (tmp_path / "summary.csv").exists()
    assert (tmp_path / f"{Path(PDF).stem}.json").exists()
    pdf_json = json.loads((tmp_path / f"{Path(PDF).stem}.json").read_text())
    assert pdf_json["interfaces"]
    ecu_types = {r["ecu_type"] for r in pdf_json["interfaces"]}
    assert "DCU" in ecu_types, f"expected at least one DCU row, got {ecu_types}"
    # ecu_types is whatever passes L0 — exact set drifts with L0 tolerance.
    # Spec is "DCU is present", not a closed whitelist.

    trace_files = list((tmp_path / "trace").glob("*.json"))
    assert len(trace_files) >= len(pdf_json["interfaces"])
