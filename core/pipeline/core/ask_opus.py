"""Wrap anthropic.messages.create for vision Q&A on a single PNG."""
from __future__ import annotations

import base64
import json
import logging
import os
import random
import threading
import time
from pathlib import Path
from typing import Any


# 模型名走环境变量 ANTHROPIC_MODEL，默认 claude-opus-4-7。
# 切换模型（如 Qwen3.6-plus）只需改环境变量，无需改代码。
MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-opus-4-7")
MAX_TOKENS = 1024

logger = logging.getLogger(__name__)

# 限制同时在飞的 LLM 调用数；批量并发 (run.py concurrency=N) × 单 PDF
# pin 并发 (DCU_PIN_CONCURRENCY=8) 容易把 litellm 顶到 429。所有调用方
# 共用一个进程级信号量，给上游 rate-limit 一个总闸门。
_MAX_INFLIGHT = int(os.environ.get("MAX_INFLIGHT_LLM", "32"))
_LLM_SEM = threading.Semaphore(_MAX_INFLIGHT)


def _strip_fence(txt: str) -> str:
    txt = txt.strip()
    if not txt.startswith("```"):
        return txt
    txt = txt.strip("`")
    if "\n" in txt:
        txt = txt.split("\n", 1)[1]
    if txt.endswith("```"):
        txt = txt[:-3]
    if txt.startswith("json"):
        txt = txt[4:]
    return txt.strip()


def _extract_json_object(txt: str) -> str:
    """从含 prose 的回答里抠出最后一个顶层 JSON 对象。

    新 SYSTEM_PROMPT 让 LLM 先输出 trace（P11→T ... / P8→T ...）再输出
    JSON——chain-of-thought 强制 LLM 真的执行算法。直接 json.loads 整段会炸。
    """
    txt = _strip_fence(txt)
    last_close = txt.rfind("}")
    if last_close < 0:
        return txt
    depth = 0
    for i in range(last_close, -1, -1):
        if txt[i] == "}":
            depth += 1
        elif txt[i] == "{":
            depth -= 1
            if depth == 0:
                return txt[i : last_close + 1]
    return txt


# 明确不可重试的客户端错误（4xx 业务错），见到这些立刻 break，避免
# 把一个 prompt bug 重试 5 次浪费 budget。其它异常一律默认重试——
# 网络抖动 / 429 / 5xx / 解析失败 / litellm proxy 偶发的 RuntimeError
# 都属于"再试一次可能就好"。
_NON_RETRYABLE_TOKENS = ("400", "401", "403", "404", "422")


def _is_retryable(e: Exception) -> bool:
    msg = str(e).lower()
    cls = type(e).__name__.lower()
    if "timeout" in msg or "timeout" in cls:
        return True
    if "connection" in msg or "connection" in cls:
        return True
    if any(tok in msg for tok in ("429", "500", "502", "503", "504",
                                   "overloaded")):
        return True
    # 命中明确的 4xx 业务错就放弃
    if any(tok in msg for tok in _NON_RETRYABLE_TOKENS):
        return False
    # 默认重试（保守）：未知错误大多是瞬时的
    return True


def ask_opus(
    client: Any,
    crop_path: Path,
    hint: str,
    system_prompt: str,
    retries: int = 4,
) -> dict:
    """Call Opus 4.7 with one PNG + a text hint, parse JSON reply.

    No temperature param — litellm proxy + Opus 4.7 rejects it
    (see memory project_cl_claude_api).
    """
    img_b64 = base64.b64encode(Path(crop_path).read_bytes()).decode()
    last_err: str = ""
    attempts = retries + 1
    for attempt in range(attempts):
        try:
            with _LLM_SEM:
                resp = client.messages.create(
                    model=MODEL,
                    max_tokens=MAX_TOKENS,
                    system=system_prompt,
                    messages=[{
                        "role": "user",
                        "content": [
                            {"type": "image",
                             "source": {"type": "base64",
                                        "media_type": "image/png",
                                        "data": img_b64}},
                            {"type": "text", "text": hint},
                        ],
                    }],
                )
            # 遍历 content block，跳过 thinking 类型的 block
            txt = ""
            for block in resp.content:
                # Anthropic SDK 的 ThinkingBlock 只有 thinking 属性，TextBlock 才有 text
                bt = getattr(block, "type", None)
                if bt == "thinking":
                    continue
                if hasattr(block, "text") and block.text:
                    txt = block.text
                    break
            # 兜底：如果没找到 text，尝试最后一个非 thinking block
            if not txt:
                for block in reversed(resp.content):
                    bt = getattr(block, "type", None)
                    if bt == "thinking":
                        continue
                    if hasattr(block, "text"):
                        txt = block.text or ""
                        break
            return json.loads(_extract_json_object(txt))
        except Exception as e:
            last_err = str(e)
            if not _is_retryable(e):
                logger.warning("[ask_opus] non-retryable err attempt=%d/%d: %s",
                               attempt + 1, attempts, e)
                break
            if attempt >= attempts - 1:
                break
            sleep = min(2 ** attempt + random.uniform(0, 1.0), 30.0)
            logger.warning("[ask_opus] attempt=%d/%d sleep=%.1fs err=%s",
                           attempt + 1, attempts, sleep, e)
            time.sleep(sleep)
    return {"error": last_err}
