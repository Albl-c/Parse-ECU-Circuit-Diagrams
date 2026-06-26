"""Refiner：读 eval.json + 当前 prompt → Claude API → 写下一版草稿。

约定（详见 docs/superpowers/specs/2026-05-22-prompt-refinement-loop-design.md §5.1 / §6.1）：

- 模型映射硬编码：sonnet → claude-sonnet-4-6；opus → claude-opus-4-7
- API key 从 config/.env 的 ANTHROPIC_API_KEY 读取（也支持环境变量）
- 不流式（一次性返回 prompt 草稿）
- 仅写 result/<version>/<run_id>/refiner_draft.md（与该 run 的 eval.json 同目录），绝不动 prompts/vN/meta.yaml 或 prompt.md
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Optional

# 导入 config.settings 触发 config/.env 加载（让 ANTHROPIC_API_KEY 等可走 .env）
from config import settings  # noqa: F401

# 仓库内 loader（spec §5 已就位）
from prompts.loader import load_prompt

# 目录布局（spec §3）
PROJECT_ROOT = Path(__file__).resolve().parent.parent
RESULT_DIR = PROJECT_ROOT / "result"
REFINER_DIR = Path(__file__).resolve().parent
INSTRUCTION_PATH = REFINER_DIR / "instruction.md"

# 模型映射（spec §6.1）
MODEL_MAP = {
    "sonnet": "claude-sonnet-4-6",
    "opus": "claude-opus-4-7",
}


# --------------------------------------------------------------------------- #
# 版本号 / 路径工具
# --------------------------------------------------------------------------- #

_VERSION_RE = re.compile(r"^v(\d+)(?:\.(\d+))?$")


def next_version(current: str) -> str:
    """主版本：v1 → v2，v12 → v13；带小版本时只 bump 小版本：v11.1 → v11.2。"""
    m = _VERSION_RE.match(current)
    if not m:
        raise ValueError(f"无法解析版本号：{current!r}（期望 'v<数字>' 或 'v<数字>.<数字>'）")
    major, minor = m.group(1), m.group(2)
    if minor is None:
        return f"v{int(major) + 1}"
    return f"v{major}.{int(minor) + 1}"


def _latest_run(version: str) -> str:
    """取 result/<version>/ 下最新 run_id（按字典序，run_id 格式 YYYYMMDD_HHMMSS）。"""
    vdir = RESULT_DIR / version
    if not vdir.exists():
        raise FileNotFoundError(f"未找到 result 目录：{vdir}")
    runs = sorted(d.name for d in vdir.iterdir() if d.is_dir())
    if not runs:
        raise FileNotFoundError(f"{vdir} 下没有任何 run 目录")
    return runs[-1]


def _resolve_eval_path(version: str, run_id: Optional[str]) -> Path:
    rid = run_id or _latest_run(version)
    p = RESULT_DIR / version / rid / "eval.json"
    if not p.exists():
        raise FileNotFoundError(f"eval.json 不存在：{p}")
    return p


# --------------------------------------------------------------------------- #
# 失败案例汇总
# --------------------------------------------------------------------------- #

def _format_row(row: dict) -> str:
    """把一行（dict）格式化成单行可读字符串。"""
    if not isinstance(row, dict):
        return repr(row)
    parts = [f"{k}={v!r}" for k, v in row.items()]
    return "{" + ", ".join(parts) + "}"


def summarize_failures(eval_data: dict, max_per_image: int = 5) -> str:
    """从 eval.json images[].diff 抽 FP / FN，每图各最多 max_per_image 条。

    输出是给 Claude 看的 plain-text 块，按图分段。
    """
    images = eval_data.get("images", []) or []
    if not images:
        return "无失败案例（eval.json 内 images 为空）。"

    blocks: list[str] = []
    any_failure = False

    for img in images:
        name = img.get("image", "<unknown>")
        diff = img.get("diff", {}) or {}
        fps = (diff.get("fp", []) or [])[:max_per_image]
        fns = (diff.get("fn", []) or [])[:max_per_image]
        scores = img.get("scores", {}) or {}
        f1 = scores.get("f1")

        if not fps and not fns:
            continue
        any_failure = True

        header = f"### 图 {name}"
        if f1 is not None:
            header += f"  (F1={f1})"
        lines = [header]

        if fps:
            lines.append(f"FP（模型多报，{len(fps)} 条）：")
            for item in fps:
                row = item.get("row", item) if isinstance(item, dict) else item
                reason = item.get("reason") if isinstance(item, dict) else None
                suffix = f"  // {reason}" if reason else ""
                lines.append(f"  - {_format_row(row)}{suffix}")
        if fns:
            lines.append(f"FN（GT 漏报，{len(fns)} 条）：")
            for item in fns:
                row = item.get("row", item) if isinstance(item, dict) else item
                lines.append(f"  - {_format_row(row)}")

        blocks.append("\n".join(lines))

    if not any_failure:
        return "无失败案例（所有行均匹配为 TP）。"

    return "\n\n".join(blocks)


# --------------------------------------------------------------------------- #
# messages 构造 & Claude 调用
# --------------------------------------------------------------------------- #

def _load_instruction_template() -> str:
    return INSTRUCTION_PATH.read_text(encoding="utf-8")


def build_messages(prompt_text: str, eval_data: dict, current_version: str) -> list[dict]:
    """组装 anthropic messages.create 的 messages 入参（user 单轮）。"""
    template = _load_instruction_template()
    overall = eval_data.get("overall", {}) or {}
    failure_cases = summarize_failures(eval_data)

    nv = next_version(current_version)
    next_num = nv[1:]      # "2"
    cur_num = current_version[1:]  # "1"

    user_content = template.format(
        prompt_text=prompt_text,
        overall=json.dumps(overall, ensure_ascii=False),
        failure_cases=failure_cases,
        next_version=next_num,
        current_version=cur_num,
    )

    return [{"role": "user", "content": user_content}]


def call_claude(messages: list[dict], model: str, api_key: str) -> str:
    """同步调 anthropic SDK，返回首条 text block 的文本。"""
    # 局部 import：测试默认 mock，未安装 SDK 时 import 模块本身仍能成功。
    import anthropic  # type: ignore

    client = anthropic.Anthropic(api_key=api_key)
    resp = client.messages.create(
        model=model,
        max_tokens=8192,
        messages=messages,
    )
    # 兼容 SDK 的 content blocks 结构
    content = resp.content
    if not content:
        return ""
    first = content[0]
    # SDK TextBlock 有 .text；mock 也常用 .text，否则退化到字符串化
    return getattr(first, "text", str(first))


# --------------------------------------------------------------------------- #
# 主入口
# --------------------------------------------------------------------------- #

def refine(
    version: str,
    run_id: Optional[str] = None,
    model: str = "sonnet",
    out_dir: Optional[Path] = None,
) -> Path:
    """主流程：load prompt → 读 eval.json → 调 Claude → 写草稿，返回草稿路径。"""
    if model not in MODEL_MAP:
        raise ValueError(f"未知 model 别名：{model!r}，可选：{list(MODEL_MAP)}")
    model_id = MODEL_MAP[model]

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        raise RuntimeError("环境变量 ANTHROPIC_API_KEY 未设置")

    prompt_text = load_prompt(version)

    rid = run_id or _latest_run(version)  # 一次性求出，eval 与 draft 共用同一 run_id
    eval_path = _resolve_eval_path(version, rid)
    with eval_path.open("r", encoding="utf-8") as f:
        eval_data = json.load(f)

    messages = build_messages(prompt_text, eval_data, version)
    draft_text = call_claude(messages, model=model_id, api_key=api_key)

    # 新落点：result/<v>/<run>/refiner_draft.md（与该 run 的 eval.json 同目录）
    if out_dir is not None:
        out_path = Path(out_dir) / "refiner_draft.md"
    else:
        out_path = RESULT_DIR / version / rid / "refiner_draft.md"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(draft_text, encoding="utf-8")
    return out_path
