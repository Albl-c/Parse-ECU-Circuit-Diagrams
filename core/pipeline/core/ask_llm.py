"""LLM call router: choose Claude (Anthropic) or Qwen based on environment.

This module provides a unified interface for LLM vision calls in the pipeline.
It routes to the appropriate backend based on ANTHROPIC_MODEL environment variable:

- If model starts with "claude" or "opus": use ask_opus → Anthropic SDK → litellm
- If model starts with "qwen" or "glm": use ask_qwen → Qwen native endpoint

Usage (replaces direct ask_opus calls in L0/L1/L3/tools):
    from core.pipeline.core.ask_llm import ask_llm

    result = ask_llm(client, crop_path, hint, system_prompt)

Environment variables:
    ANTHROPIC_MODEL: Model identifier (e.g., "claude-opus-4-7", "qwen3.6-plus")
    ANTHROPIC_BASE_URL: litellm proxy URL (for Claude path)
    ANTHROPIC_AUTH_TOKEN: API key for litellm
    QWEN_API_KEY: Qwen native API key
    QWEN_API_BASE: Qwen API base URL
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

from core.pipeline.core.ask_opus import ask_opus
from core.pipeline.core.ask_qwen import ask_qwen, QWEN_MODEL

logger = logging.getLogger(__name__)

# 从环境变量读取模型标识（与 ask_opus.py 一致）
MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-opus-4-7")


def _is_qwen_model(model: str) -> bool:
    """判断是否为 Qwen/GLM 系列（走直连路径）。"""
    model_lower = model.lower()
    # Qwen 系列：qwen3.6-plus, qwen-*, qwen2.5-*
    # GLM 系列：glm-5, glm-4-*
    return any(prefix in model_lower for prefix in ("qwen", "glm"))


def ask_llm(
    client: Any,
    crop_path: Path,
    hint: str,
    system_prompt: str,
    retries: int = 4,
) -> dict:
    """Unified LLM vision call: route to Claude or Qwen based on model.

    Args:
        client: Anthropic client instance（仅 Claude 路径需要，Qwen 路径忽略）
        crop_path: PNG 图像路径
        hint: 用户提示
        system_prompt: 系统提示
        retries: 重试次数

    Returns:
        dict: 解析后的 JSON 结果，失败时返回 {"error": "错误信息"}
    """
    model = MODEL

    if _is_qwen_model(model):
        logger.info("[ask_llm] routing to Qwen native endpoint (model=%s)", model)
        return ask_qwen(
            crop_path=crop_path,
            hint=hint,
            system_prompt=system_prompt,
            retries=retries,
        )
    else:
        logger.info("[ask_llm] routing to Claude via litellm (model=%s)", model)
        return ask_opus(
            client=client,
            crop_path=crop_path,
            hint=hint,
            system_prompt=system_prompt,
            retries=retries,
        )


def get_current_backend() -> str:
    """返回当前配置的后端类型："qwen" 或 "claude"."""
    return "qwen" if _is_qwen_model(MODEL) else "claude"


def get_current_model() -> str:
    """返回当前配置的模型名称."""
    return MODEL