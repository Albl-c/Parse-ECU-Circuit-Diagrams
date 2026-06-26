"""ask_opus — JSON fence stripping, retry, error capture."""
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

from core.pipeline.core import ask_opus as ask_opus_mod
from core.pipeline.core.ask_opus import ask_opus


def _make_png(tmp_path) -> Path:
    p = tmp_path / "x.png"
    Image.new("RGB", (10, 10), (255, 255, 255)).save(p)
    return p


def _mock_response(text: str) -> MagicMock:
    resp = MagicMock()
    resp.content = [MagicMock(text=text)]
    resp.usage.input_tokens = 100
    resp.usage.output_tokens = 50
    return resp


def test_strips_json_fence(tmp_path):
    client = MagicMock()
    client.messages.create.return_value = _mock_response(
        '```json\n{"device": "Foo", "terminal": "+"}\n```'
    )
    out = ask_opus(client, _make_png(tmp_path), hint="h", system_prompt="s")
    assert out == {"device": "Foo", "terminal": "+"}


def test_no_temperature_in_call(tmp_path, monkeypatch):
    """Opus 4.7 via litellm rejects temperature; ask_opus must omit it."""
    # MODEL 在 import 时从 ANTHROPIC_MODEL 读取；显式 pin 住，测试不依赖运行环境。
    monkeypatch.setattr(ask_opus_mod, "MODEL", "claude-opus-4-7")
    client = MagicMock()
    client.messages.create.return_value = _mock_response('{"device":"X","terminal":""}')
    ask_opus(client, _make_png(tmp_path), hint="h", system_prompt="s")
    _, kwargs = client.messages.create.call_args
    assert "temperature" not in kwargs, f"temperature leaked: {kwargs}"
    assert kwargs["model"] == "claude-opus-4-7"


def test_retries_once_then_returns_error(tmp_path):
    client = MagicMock()
    client.messages.create.side_effect = RuntimeError("boom")
    out = ask_opus(client, _make_png(tmp_path), hint="h", system_prompt="s",
                   retries=1)
    assert "error" in out
    assert "boom" in out["error"]
    assert client.messages.create.call_count == 2


def test_returns_error_on_invalid_json(tmp_path):
    client = MagicMock()
    client.messages.create.return_value = _mock_response("not json at all")
    out = ask_opus(client, _make_png(tmp_path), hint="h", system_prompt="s",
                   retries=0)
    assert "error" in out
