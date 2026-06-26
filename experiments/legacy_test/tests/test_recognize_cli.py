"""test_recognize.py 的 CLI 与 client 工厂单测。

不调真实 API：
- 用 monkeypatch.setenv 注入假 key 绕过 QwenVisionAPI / ClaudeAPI 的 __init__ 校验
- 用 monkeypatch.setattr 拦截 anthropic.Anthropic 构造，避免依赖真实 SDK 状态
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

# 让 import 找到 test/ 下的包（与 test_recognize.py 顶部一致）
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pdf_processor.cropped_image import test_recognize as TR  # noqa: E402
from l2_tester.api_client import QwenVisionAPI, ClaudeAPI       # noqa: E402


@pytest.fixture
def fake_keys(monkeypatch):
    """注入假 API key + 拦截 anthropic.Anthropic 构造，让 __init__ 能跑通。"""
    monkeypatch.setenv("QWEN_API_KEY", "fake-qwen-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-anthropic-key")
    # settings 模块在 import 时已经读过 env，这里直接打补丁
    from config import settings
    monkeypatch.setattr(settings, "QWEN_API_KEY", "fake-qwen-key", raising=False)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "fake-anthropic-key", raising=False)
    # 拦截 Anthropic SDK 构造，避免触网
    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: object())


# ----- build_client -----

def test_build_client_qwen_returns_qwen_instance(fake_keys):
    client = TR.build_client("qwen", None)
    assert isinstance(client, QwenVisionAPI)


def test_build_client_claude_returns_claude_instance(fake_keys):
    client = TR.build_client("claude", None)
    assert isinstance(client, ClaudeAPI)


def test_build_client_qwen_passes_model(fake_keys):
    client = TR.build_client("qwen", "qwen-vl-max")
    assert client.model == "qwen-vl-max"


def test_build_client_claude_passes_model(fake_keys):
    client = TR.build_client("claude", "claude-opus-4-7")
    assert client.model == "claude-opus-4-7"


def test_build_client_qwen_default_model_from_settings(fake_keys):
    from config import settings
    client = TR.build_client("qwen", None)
    assert client.model == settings.QWEN_MODEL


def test_build_client_claude_default_model_from_settings(fake_keys):
    from config import settings
    client = TR.build_client("claude", None)
    assert client.model == settings.CLAUDE_MODEL


def test_build_client_unknown_backend_raises(fake_keys):
    with pytest.raises(ValueError, match="未知 backend"):
        TR.build_client("gpt", None)


# ----- argparse -----
# test_recognize.main() 内部构造 parser；为可测试性，我们改 main() 把 parser 构造抽到
# 模块级 _build_parser()，main() 只调一次 parse_args()。下方测试针对 _build_parser()。

def test_parser_defaults():
    parser = TR._build_parser()
    args = parser.parse_args([])
    assert args.image is None
    assert args.prompt is None
    assert args.masked is False
    assert args.backend == "qwen"
    assert args.model is None


def test_parser_backend_claude():
    parser = TR._build_parser()
    args = parser.parse_args(["--backend", "claude"])
    assert args.backend == "claude"


def test_parser_backend_choices_reject_invalid():
    parser = TR._build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["--backend", "gpt"])


def test_parser_model_passthrough():
    parser = TR._build_parser()
    args = parser.parse_args(["--backend", "claude", "--model", "claude-opus-4-7"])
    assert args.model == "claude-opus-4-7"


def test_parser_positional_image_still_works():
    parser = TR._build_parser()
    args = parser.parse_args(["1_Illumination.png", "--backend", "qwen"])
    assert args.image == "1_Illumination.png"
    assert args.backend == "qwen"


def test_parser_combines_with_existing_flags():
    parser = TR._build_parser()
    args = parser.parse_args(["--backend", "claude", "--prompt", "v10", "--masked"])
    assert args.backend == "claude"
    assert args.prompt == "v10"
    assert args.masked is True
