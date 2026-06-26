"""refiner.refine 的单元测试。

约束：100% mock anthropic SDK，不真打 API。
"""
from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from refiner import refine as refine_mod
from refiner.refine import (
    build_messages,
    call_claude,
    next_version,
    refine,
    summarize_failures,
)


# ---------------- next_version ----------------

def test_next_version_simple():
    assert next_version("v1") == "v2"
    assert next_version("v12") == "v13"
    assert next_version("v9") == "v10"


def test_next_version_invalid():
    with pytest.raises(ValueError):
        next_version("foo")


# ---------------- summarize_failures ----------------

def _make_eval_with_fps(n_fp: int):
    """造一份只含 FP 的 eval.json 结构。"""
    return {
        "overall": {"f1": 0.5},
        "images": [
            {
                "image": "1_xxx.png",
                "scores": {"f1": 0.5},
                "diff": {
                    "tp": [],
                    "fp": [
                        {"row": {"ECU_Type": f"ECU{i}", "Interface": "Heater"},
                         "reason": "no GT match"}
                        for i in range(n_fp)
                    ],
                    "fn": [],
                },
            }
        ],
    }


def test_summarize_failures_caps():
    data = _make_eval_with_fps(10)
    out = summarize_failures(data, max_per_image=5)
    # 应只列 5 条 FP（不是 10）
    assert out.count("ECU0") == 1
    assert out.count("ECU4") == 1
    assert "ECU5" not in out
    assert "ECU9" not in out
    # 头部计数显示 5 条
    assert "FP（模型多报，5 条）" in out


def test_summarize_failures_empty():
    """全 TP（无 FP / FN）应给出无失败案例标记。"""
    data = {
        "overall": {"f1": 1.0},
        "images": [
            {
                "image": "1_xxx.png",
                "scores": {"f1": 1.0},
                "diff": {"tp": [{"row": {}, "matched_gt_idx": 0}], "fp": [], "fn": []},
            }
        ],
    }
    out = summarize_failures(data)
    assert "无失败案例" in out


def test_summarize_failures_no_images():
    out = summarize_failures({"images": []})
    assert "无失败案例" in out


def test_summarize_failures_mixed_fp_fn():
    data = {
        "overall": {"f1": 0.6},
        "images": [
            {
                "image": "2.png",
                "scores": {"f1": 0.6},
                "diff": {
                    "tp": [],
                    "fp": [{"row": {"x": "extra"}, "reason": "no GT match"}],
                    "fn": [{"row": {"y": "missed"}, "missed_by_model": True}],
                },
            }
        ],
    }
    out = summarize_failures(data)
    assert "FP（模型多报，1 条）" in out
    assert "FN（GT 漏报，1 条）" in out
    assert "extra" in out
    assert "missed" in out


# ---------------- build_messages ----------------

def test_build_messages_includes_prompt():
    prompt_text = "这是 v1 prompt 全文片段：ECU 接线图"
    eval_data = {
        "overall": {"f1": 0.7, "precision": 0.8, "recall": 0.6},
        "images": [],
    }
    msgs = build_messages(prompt_text, eval_data, "v1")
    assert isinstance(msgs, list) and len(msgs) == 1
    assert msgs[0]["role"] == "user"
    content = msgs[0]["content"]
    # 必须把 prompt 全文嵌进去
    assert "ECU 接线图" in content
    # overall 应被序列化进去
    assert "0.7" in content or "0.6" in content
    # 应该体现 next/current 版本号
    assert "v2" in content
    assert "v1" in content


# ---------------- call_claude ----------------

def test_call_claude_mocked():
    """patch anthropic.Anthropic 使其返回固定文本块。"""
    fake_text_block = MagicMock()
    fake_text_block.text = "MOCK_DRAFT_TEXT"

    fake_response = MagicMock()
    fake_response.content = [fake_text_block]

    fake_client = MagicMock()
    fake_client.messages.create.return_value = fake_response

    fake_anthropic_mod = types.ModuleType("anthropic")
    fake_anthropic_mod.Anthropic = MagicMock(return_value=fake_client)

    with patch.dict(sys.modules, {"anthropic": fake_anthropic_mod}):
        out = call_claude(
            messages=[{"role": "user", "content": "hi"}],
            model="claude-sonnet-4-6",
            api_key="sk-test",
        )
    assert out == "MOCK_DRAFT_TEXT"
    fake_anthropic_mod.Anthropic.assert_called_once_with(api_key="sk-test")
    fake_client.messages.create.assert_called_once()
    kwargs = fake_client.messages.create.call_args.kwargs
    assert kwargs["model"] == "claude-sonnet-4-6"
    assert kwargs["messages"] == [{"role": "user", "content": "hi"}]


# ---------------- refine end-to-end (mocked) ----------------

def test_refine_end_to_end_mocked(tmp_path, monkeypatch):
    """造完整目录树 + mock anthropic，验证草稿被写出且内容来自 mock。"""
    # 1. 造 prompts/v1/prompt.md
    prompts_dir = tmp_path / "prompts"
    (prompts_dir / "v1").mkdir(parents=True)
    (prompts_dir / "v1" / "prompt.md").write_text("FAKE V1 PROMPT", encoding="utf-8")

    # 2. 造 result/v1/{ts}/eval.json
    result_dir = tmp_path / "result"
    run_id = "20260522_120000"
    eval_dir = result_dir / "v1" / run_id
    eval_dir.mkdir(parents=True)
    eval_json = {
        "prompt_version": "v1",
        "run_id": run_id,
        "overall": {"f1": 0.5, "precision": 0.6, "recall": 0.45},
        "images": [
            {
                "image": "1_a.png",
                "scores": {"f1": 0.5},
                "diff": {
                    "tp": [],
                    "fp": [{"row": {"k": "vfp"}, "reason": "no GT match"}],
                    "fn": [{"row": {"k": "vfn"}}],
                },
            }
        ],
    }
    (eval_dir / "eval.json").write_text(json.dumps(eval_json), encoding="utf-8")

    # 3. monkeypatch RESULT_DIR + load_prompt + 环境变量
    monkeypatch.setattr(refine_mod, "RESULT_DIR", result_dir)
    monkeypatch.setattr(
        refine_mod, "load_prompt", lambda v: (prompts_dir / v / "prompt.md").read_text(encoding="utf-8")
    )
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")

    # 4. mock anthropic
    fake_text_block = MagicMock()
    fake_text_block.text = "GENERATED V2 PROMPT BODY"
    fake_response = MagicMock()
    fake_response.content = [fake_text_block]
    fake_client = MagicMock()
    fake_client.messages.create.return_value = fake_response
    fake_anthropic_mod = types.ModuleType("anthropic")
    fake_anthropic_mod.Anthropic = MagicMock(return_value=fake_client)

    out_dir = tmp_path / "drafts"
    with patch.dict(sys.modules, {"anthropic": fake_anthropic_mod}):
        out_path = refine(version="v1", run_id=None, model="sonnet", out_dir=out_dir)

    # 5. 断言
    assert out_path == out_dir / "v2.prompt.md"
    assert out_path.exists()
    assert out_path.read_text(encoding="utf-8") == "GENERATED V2 PROMPT BODY"

    # 模型 alias 应被映射成 claude-sonnet-4-6
    kwargs = fake_client.messages.create.call_args.kwargs
    assert kwargs["model"] == "claude-sonnet-4-6"
    # messages 里应嵌入 FAKE V1 PROMPT 全文
    user_content = kwargs["messages"][0]["content"]
    assert "FAKE V1 PROMPT" in user_content
    # 也应出现 FP / FN 的标识
    assert "vfp" in user_content
    assert "vfn" in user_content


def test_refine_unknown_model_alias(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    with pytest.raises(ValueError):
        refine(version="v1", model="haiku")


def test_refine_missing_api_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(RuntimeError):
        refine(version="v1", model="sonnet")
