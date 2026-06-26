"""L3: Anthropic tool_use loop with hard budget."""
from __future__ import annotations

import json
import os
from typing import Any

from core.pipeline.prompts import (
    L3_SYSTEM_PROMPT, build_l3_initial_prompt,
)
from core.pipeline.registry import TOOLS_REGISTRY, load_all
from core.pipeline.types import Context, L1Result, PinTask, Verdict


MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-opus-4-7")
MAX_TURNS = 16
MAX_TOKENS_BUDGET = 80_000
PER_CALL_MAX_TOKENS = 4096


def _slug(conn: str) -> str:
    return conn.replace("/", "_").replace(" ", "_")


def run_l3(task: PinTask, l1: L1Result, triggered_rules: list[str],
           ctx: Context) -> Verdict:
    load_all()
    ctx._current_pin_slug = _slug(task.connector)
    ctx._l3_turns = []

    tools_schema = [t.anthropic_schema() for t in TOOLS_REGISTRY.values()]
    messages: list[dict[str, Any]] = [
        {"role": "user",
         "content": build_l3_initial_prompt(task, l1, triggered_rules)},
    ]
    total_tokens = 0

    for turn in range(MAX_TURNS):
        if total_tokens >= MAX_TOKENS_BUDGET:
            break
        resp = ctx.client.messages.create(
            model=MODEL,
            max_tokens=PER_CALL_MAX_TOKENS,
            system=L3_SYSTEM_PROMPT,
            tools=tools_schema,
            messages=messages,
        )
        total_tokens += resp.usage.input_tokens + resp.usage.output_tokens

        messages.append({"role": "assistant", "content": resp.content})

        tool_uses = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]
        if not tool_uses:
            ctx._l3_turns.append({"turn": turn, "no_tool_use": True})
            continue

        tool_results: list[dict[str, Any]] = []
        for block in tool_uses:
            name = block.name
            args = block.input
            tool = TOOLS_REGISTRY.get(name)
            if tool is None:
                result = {"error": f"unknown_tool: {name}"}
            else:
                try:
                    result = tool.execute(args, ctx)
                except Exception as e:
                    result = {"error": f"tool_exception: {e!r}"}
            if isinstance(result, str):
                result = {"text": result}
            ctx._l3_turns.append({
                "turn": turn, "tool": name, "args": args, "result": result,
            })
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": json.dumps(result),
            })
            if result.get("__terminate__"):
                v = result["verdict"]
                return Verdict(source=v["source"], connected=v["connected"],
                               device_type=v["device_type"], reason=v.get("reason"))

        messages.append({"role": "user", "content": tool_results})

    if l1.device_type:
        return Verdict(source="l1_on_budget_fallback", connected=True,
                       device_type=l1.device_type, reason="budget_exceeded")
    return Verdict(source="budget_fallback", connected=False,
                   device_type=None, reason="budget_exceeded")
