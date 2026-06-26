"""ask_opus_again: re-run LLM vision on a stored crop_id with a fresh hint."""
from __future__ import annotations

from pathlib import Path

from core.pipeline.core.ask_llm import ask_llm
from core.pipeline.l1_baseline import L1_SYSTEM_PROMPT
from core.pipeline.registry import register_tool


_SCHEMA = {
    "type": "object",
    "properties": {
        "crop_id": {"type": "string",
                    "description": "'l1_anchor' or any crop_id produced by recrop earlier."},
        "hint": {"type": "string",
                 "description": "Free-form text guiding LLM on what to focus on."},
    },
    "required": ["crop_id", "hint"],
}


@register_tool(name="ask_opus_again",
               description="Ask LLM to re-read a stored crop. "
                           "Returns {device, terminal, confidence, notes}.",
               input_schema=_SCHEMA)
def execute(args: dict, ctx) -> dict:
    crop_id = args["crop_id"]
    crop_dir = ctx.out_dir / "artifacts" / ctx.pdf_stem / ctx._current_pin_slug
    if crop_id == "l1_anchor":
        crop_path = crop_dir / "l1_anchor.png"
    else:
        crop_path = crop_dir / f"l3_{crop_id}.png"
    if not crop_path.exists():
        return {"error": f"crop_not_found: {crop_id}",
                "available_crops": [p.name for p in crop_dir.glob("*.png")]}
    res = ask_llm(ctx.client, crop_path, hint=args["hint"],
                   system_prompt=L1_SYSTEM_PROMPT)
    return res
