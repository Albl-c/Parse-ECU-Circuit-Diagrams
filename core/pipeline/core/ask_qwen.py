"""Direct Qwen API call via OpenAI-compatible endpoint.

Uses Qwen's native /compatible-mode/v1/chat/completions endpoint,
bypassing litellm proxy to avoid Anthropic format incompatibility issues.

Environment variables (from test/config/.env):
    QWEN_API_KEY: Qwen API key
    QWEN_API_BASE: Qwen API base URL (e.g., https://llm-api001.bshg.com.cn/llm-gde-aiteam)
    QWEN_MODEL: Model name (default: qwen3.6-plus)
"""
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

import requests

# 加载 .env 配置文件（与 test/config/settings.py 一致）
from dotenv import load_dotenv
_ENV_FILE = Path(__file__).resolve().parents[3] / "test" / "config" / ".env"
if _ENV_FILE.exists():
    load_dotenv(_ENV_FILE)

# Qwen 配置从环境变量读取（与 test/l2_tester/api_client.py 共用）
QWEN_API_KEY = os.environ.get("QWEN_API_KEY", "")
QWEN_API_BASE = os.environ.get("QWEN_API_BASE", "https://llm-api001.bshg.com.cn/llm-gde-aiteam")
QWEN_MODEL = os.environ.get("QWEN_MODEL", "qwen3.6-plus")

# Qwen OpenAI 兼容端点：支持完整 URL 或自动拼接
# 如果 QWEN_API_BASE 已包含 /chat/completions，直接使用；否则拼接路径
if "/chat/completions" in QWEN_API_BASE:
    QWEN_ENDPOINT = QWEN_API_BASE
else:
    QWEN_ENDPOINT = QWEN_API_BASE.rstrip("/") + "/compatible-mode/v1/chat/completions"

# 超时和重试配置
QWEN_TIMEOUT = int(os.environ.get("QWEN_TIMEOUT", "240"))
QWEN_MAX_TOKENS = int(os.environ.get("QWEN_MAX_TOKENS", "8192"))

logger = logging.getLogger(__name__)

# 共用信号量（与 ask_opus.py 共用，限制总并发）
_MAX_INFLIGHT = int(os.environ.get("MAX_INFLIGHT_LLM", "32"))
_LLM_SEM = threading.Semaphore(_MAX_INFLIGHT)


def _strip_fence(txt: str) -> str:
    """Remove markdown code fence if present."""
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
    """Extract the last top-level JSON object from text containing prose."""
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


_NON_RETRYABLE_STATUS = (400, 401, 403, 404, 422)


def _is_retryable(status_code: int, response_text: str) -> bool:
    """判断是否需要重试。"""
    if status_code in _NON_RETRYABLE_STATUS:
        return False
    if status_code in (429, 500, 502, 503, 504):
        return True
    # 其他状态码默认不重试
    return False


def ask_qwen(
    crop_path: Path,
    hint: str,
    system_prompt: str,
    retries: int = 4,
    optimize: bool = True,
) -> dict:
    """Call Qwen Vision API with one PNG + a text hint, parse JSON reply.

    Args:
        crop_path: PNG 图像路径
        hint: 用户提示（识别任务描述）
        system_prompt: 系统提示（任务规范）
        retries: 重试次数
        optimize: 是否优化图像（默认 True，转为 JPEG 减小体积）

    Returns:
        dict: 解析后的 JSON 结果，失败时返回 {"error": "错误信息"}
    """
    if not QWEN_API_KEY:
        return {"error": "QWEN_API_KEY 未配置"}

    # 读取并编码图像
    try:
        if optimize:
            # 使用 PIL 压缩为 JPEG（与 test/l2_tester/api_client.py 一致）
            from PIL import Image
            from io import BytesIO

            img = Image.open(crop_path)
            if img.mode in ("RGBA", "LA", "P"):
                background = Image.new("RGB", img.size, (255, 255, 255))
                if img.mode == "P":
                    img = img.convert("RGBA")
                background.paste(img, mask=img.split()[-1] if img.mode == "RGBA" else None)
                img = background
            elif img.mode != "RGB":
                img = img.convert("RGB")

            buffer = BytesIO()
            img.save(buffer, format="JPEG", quality=95, optimize=True)
            image_data = buffer.getvalue()
            mime = "image/jpeg"
        else:
            image_data = Path(crop_path).read_bytes()
            mime = "image/png"

        image_base64 = base64.b64encode(image_data).decode("utf-8")
    except Exception as e:
        return {"error": f"图像编码失败: {e}"}

    # 构建 OpenAI 兼容格式请求
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {QWEN_API_KEY}",
    }

    payload = {
        "model": QWEN_MODEL,
        "messages": [
            {
                "role": "system",
                "content": system_prompt,
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:{mime};base64,{image_base64}",
                        },
                    },
                    {
                        "type": "text",
                        "text": hint,
                    },
                ],
            },
        ],
        "max_tokens": QWEN_MAX_TOKENS,
        # Qwen 不拒绝 temperature，但低温度更稳定
        "temperature": 0.1,
    }

    last_err: str = ""
    attempts = retries + 1

    for attempt in range(attempts):
        try:
            with _LLM_SEM:
                # 使用系统代理（如果设置了 https_proxy/http_proxy）
                proxies = {}
                if os.environ.get("https_proxy"):
                    proxies["https"] = os.environ["https_proxy"]
                if os.environ.get("http_proxy"):
                    proxies["http"] = os.environ["http_proxy"]

                resp = requests.post(
                    QWEN_ENDPOINT,
                    headers=headers,
                    json=payload,
                    timeout=QWEN_TIMEOUT,
                    proxies=proxies if proxies else None,
                )

            if resp.status_code != 200:
                last_err = f"HTTP {resp.status_code}: {resp.text[:200]}"
                if not _is_retryable(resp.status_code, resp.text):
                    logger.warning("[ask_qwen] non-retryable status=%d: %s",
                                   resp.status_code, resp.text[:100])
                    break
                if attempt >= attempts - 1:
                    break
                sleep = min(2 ** attempt + random.uniform(0, 1.0), 30.0)
                logger.warning("[ask_qwen] attempt=%d/%d sleep=%.1fs status=%d",
                               attempt + 1, attempts, sleep, resp.status_code)
                time.sleep(sleep)
                continue

            # 解析 OpenAI 格式响应
            result = resp.json()
            # OpenAI 格式: choices[0].message.content
            content = result.get("choices", [{}])[0].get("message", {}).get("content", "")

            # Qwen reasoning 模型可能在 reasoning_content 里输出思考链
            # 但我们要的是最终 JSON，在 content 里
            if not content:
                # 兜底：尝试 reasoning_content（某些模型可能只有这个）
                content = result.get("choices", [{}])[0].get("message", {}).get("reasoning_content", "")

            if not content:
                last_err = "响应无 content"
                break

            # 提取并解析 JSON
            return json.loads(_extract_json_object(content))

        except requests.Timeout:
            last_err = "请求超时"
            if attempt >= attempts - 1:
                break
            sleep = min(2 ** attempt + random.uniform(0, 1.0), 30.0)
            logger.warning("[ask_qwen] attempt=%d/%d sleep=%.1fs timeout",
                           attempt + 1, attempts, sleep)
            time.sleep(sleep)

        except json.JSONDecodeError as e:
            last_err = f"JSON 解析失败: {e}"
            logger.warning("[ask_qwen] JSON decode error: %s", e)
            break

        except Exception as e:
            last_err = str(e)
            if attempt >= attempts - 1:
                break
            sleep = min(2 ** attempt + random.uniform(0, 1.0), 30.0)
            logger.warning("[ask_qwen] attempt=%d/%d sleep=%.1fs err=%s",
                           attempt + 1, attempts, sleep, e)
            time.sleep(sleep)

    return {"error": last_err}