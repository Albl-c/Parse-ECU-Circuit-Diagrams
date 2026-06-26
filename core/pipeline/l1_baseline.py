"""L1: deterministic vector BFS + anchor crop + single Opus call."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from core.pipeline.core.ask_llm import ask_llm
from core.pipeline.core.pdf_png_crop import crop_with_anchor
from core.pipeline.core.vector_trace import (
    _snap, build_pins_and_graph, trace_pin,
)
from core.pipeline.types import Context, Endpoint, L1Result, PinTask


L1_SYSTEM_PROMPT = (
    "You are reading a wiring schematic crop. A red circle + crosshair marks "
    "one terminal on a device. Identify the device and the specific terminal "
    "the marker is on. Return STRICT JSON only with keys: device, terminal, "
    "confidence (high|medium|low), notes. "
    "device = labeled device name above/beside the symbol (verbatim, include "
    "spec in parentheses if present). "
    "terminal = label printed on/next to the marked pin (e.g. '+', '-', "
    "'LED+'); positional descriptor if no label. "
    "Lower confidence if marker lands between pins."
)


def _safe_conn(conn: str) -> str:
    return conn.replace("/", "_").replace(" ", "_")


def _start_degree(graph: dict, anchor_xy_pdf: tuple[float, float]) -> int:
    return len(graph.get(_snap(anchor_xy_pdf), ()))


def run_l1(task: PinTask, ctx: Context) -> L1Result:
    """Run vector trace + crop + opus for a single pin."""
    pins, graph, pin_wire_nodes, non_wire_nodes = build_pins_and_graph(ctx.page)
    src_pin = next(
        (p for p in pins
         if abs(p["rect"].x0 - task.pin_rect_pdf[0]) < 0.5
            and abs(p["rect"].y0 - task.pin_rect_pdf[1]) < 0.5),
        None,
    )
    if src_pin is None:
        endpoint = Endpoint(kind="none", pin_id=None, xy=None, path_length_pt=0.0)
        return L1Result(device_type=None, terminal=None, confidence=None,
                        endpoint=endpoint, start_degree=0,
                        crop_path=None,
                        opus_error="src_pin_not_found_in_rebuilt_graph")

    # L0's edge-width scan may have landed on a snap key that is offset by
    # ~0.5pt from the pin polygon centre (real pin/wire float jitter). Seed
    # BFS with that anchor too so trace_pin sees the same starting node L0
    # used to decide the pin is wired.
    anchor_snap = _snap(task.anchor_xy_pdf)
    if anchor_snap not in {_snap(we) for we in src_pin["wire_entries"]}:
        src_pin = {**src_pin, "wire_entries": list(src_pin["wire_entries"]) + [task.anchor_xy_pdf]}

    endpoint = trace_pin(src_pin, graph, pin_wire_nodes, non_wire_nodes)
    start_degree = _start_degree(graph, task.anchor_xy_pdf)

    if endpoint.kind == "none" or endpoint.xy is None or ctx.png_img is None:
        return L1Result(device_type=None, terminal=None, confidence=None,
                        endpoint=endpoint, start_degree=start_degree,
                        crop_path=None)

    crop_dir = ctx.out_dir / "artifacts" / task.pdf_stem / _safe_conn(task.connector)
    crop_path = crop_dir / "l1_anchor.png"
    crop_with_anchor(
        ctx.png_img, ctx.scale_png_per_pt,
        center_xy_pdf=endpoint.xy, out_path=crop_path,
    )

    hint = (f"Interface '{task.interface}' source pin '{task.connector}'. "
            f"Marker is on the device-side endpoint.")
    res = ask_llm(ctx.client, crop_path, hint, system_prompt=L1_SYSTEM_PROMPT)
    if "error" in res:
        return L1Result(device_type=None, terminal=None, confidence=None,
                        endpoint=endpoint, start_degree=start_degree,
                        crop_path=crop_path, opus_error=res["error"])

    return L1Result(
        device_type=res.get("device"),
        terminal=res.get("terminal"),
        confidence=res.get("confidence"),
        endpoint=endpoint,
        start_degree=start_degree,
        crop_path=crop_path,
    )
