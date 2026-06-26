"""L3 prompt templates."""
from __future__ import annotations

from core.pipeline.types import L1Result, PinTask


L3_SYSTEM_PROMPT = """You are debugging one pin of a DCU wiring schematic.

A deterministic baseline (L1) already ran:
- It traced the pin's wire on the PDF vector layer with BFS.
- It cropped the PNG around the wire endpoint and asked Claude Opus once for
  the device + terminal label.
- One or more rules then flagged the result as suspicious.

Your job: figure out the correct device_type for this pin and end the loop
with either `mark_connected(device_type, reason)` or
`mark_empty(reason)`.

Hard rules:
- A pin is "connected" only if you can physically follow its wire on the
  schematic to the body of an external device. Label proximity is NOT enough.
- The wire crosses other wires via small bezier "bridges" — those count as
  one continuous wire.
- `device_type` must be the **verbatim** device name printed next to the
  symbol (include the spec in parentheses if shown, e.g.
  `RC top light primary light (TL17, 700mA, 6W)`).
- Do NOT echo the connector X-code in device_type (that is what flagged R2).

Budget: at most 8 tool turns and 30k tokens. If you cannot decide in time, the
loop force-terminates with `mark_empty(reason="budget_exceeded")` — call
`mark_empty` yourself before that if you genuinely cannot tell."""


def build_l3_initial_prompt(
    task: PinTask, l1: L1Result, triggered_rules: list[str],
) -> str:
    lines = [
        f"Pin: {task.connector}  (interface={task.interface})",
        f"L1 baseline says: device_type={l1.device_type!r}  terminal={l1.terminal!r}  "
        f"confidence={l1.confidence!r}",
        f"L1 metrics: {l1.metrics}",
        f"Triggered rules: {triggered_rules}",
        f"L1 crop is available at tool-arg crop_id='l1_anchor'.",
        "",
        "Available tools:",
        "  recrop(center_xy_pdf, pad, crop_id, purpose)",
        "  ask_opus_again(crop_id, hint)",
        "  mark_connected(device_type, reason)   # terminates",
        "  mark_empty(reason)                    # terminates",
        "",
        "Start by re-examining the L1 crop (call ask_opus_again on l1_anchor "
        "with a fresh hint), then recrop if needed.",
    ]
    return "\n".join(lines)
