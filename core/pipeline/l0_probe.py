"""L0/probe: per-X-code local crop -> Opus 4.7 -> interface + pin membership.

Replaces legacy L0 group/interface assignment for ECUs listed in
PROBE_ECU_HUNDREDS. Pin numbering (physical position), pin rect, BFS anchor
and vector-graph empty-pin filtering all reuse legacy l0_discovery helpers,
so the produced PinTask schema is byte-identical with discover(). L1/L2/L3/L4
see no difference.
"""
from __future__ import annotations

import concurrent.futures
import json
import logging
import os
import re
import time
from pathlib import Path
from typing import Any, Optional

import fitz
from PIL import Image, ImageDraw, ImageFont

from core.pipeline.core.ask_llm import ask_llm
from core.pipeline.core.vector_trace import build_pins_and_graph
from core.pipeline.l0_discovery import (
    DBUS_RE,
    PinNumberingError,
    XCODE_LIKE_RE,
    _build_pin_label_map,
    _extract_ecu_display_text,
    _merge_coedge_neighbors,
    _pin_center,
    filter_has_external_wire,
    locate_ecu_frame,
    number_pins,
)
from core.pipeline.types import PinTask


logger = logging.getLogger(__name__)


# probe handles these ECUs only. Anything else falls through to legacy in the
# controller. Tuple = (locate_phrase, ecu_keyword_for_task, hundreds).
#   locate_phrase: text used to find the ECU frame on the page; falls back
#     to multi-word matcher when it contains a space (legacy locate_ecu_frame
#     is word-by-word so "UP CM" alone misses).
#   ecu_keyword_for_task: keyword written onto PinTask.ecu_keyword — must
#     match what legacy discover() picks for the same frame, so the
#     controller's `t.ecu_keyword not in replaced` dedup actually fires
#     (legacy ECU_KEYWORDS tries "UP" before "UP CM" word-by-word, so legacy
#     tags the UP-CM frame as "UP" — probe must agree).
#   hundreds: X-code segment for this ECU; filters out reference X-codes
#     drawn inside the frame that belong to a different ECU (e.g. a stray
#     "X204" annotation inside the DCU frame). Use None to accept every
#     X-code inside the frame (no segment filter) — set this when the
#     ECU's X-code band hasn't been confirmed against real schematics.
PROBE_ECUS: list[tuple[str, str, int | None]] = [
    ("DCU",      "DCU",   3),
    ("HEU",      "HEU",   2),
    ("PuMu",     "PuMu",  1),
    ("UP CM",    "UP",    5),
    ("IWS CM",   "IWS",   None),
    ("CPM",      "CPM",   None),
    ("ALHTS",    "ALHTS", None),
    ("HTSu",     "HTSu",  None),
]

PAD_PT = 150.0
ZOOM = 3.0
PINS_IN_CROP_MAX = 15

# Per-ECU overlay label OFFSET in PNG pixels (push the P-label past the pin
# into the wire area). Top/bottom-stacked ECUs (HEU/PuMu) want labels close
# to the ECU edge so they don't visually merge with neighbouring connectors;
# side-stacked ECUs (DCU/IWS/UP/CPM/ALHTS/HTSu) need more room to keep the
# label out of the dense pin-and-xcode column. Defaults to 90 for any ECU
# not listed.
ECU_LABEL_OFFSET_PX: dict[str, int] = {
    "HEU": 50,
    "PuMu": 50,
}
# Side-stacked ECUs (DCU/IWS/UP/CPM/ALHTS/HTSu) want labels glued to the
# pin — verified from batch6 PNGs: with OFFSET=90 the X304 label sits
# inside X305's row and the LLM mis-assigns pins to the wrong xcode.
ECU_LABEL_OFFSET_DEFAULT = 5

# Per-ECU label placement mode. "4dir" picks the nearest of the ECU rect's 4
# edges (top/bottom/left/right) to decide which way to push the label —
# correct for ECUs whose pins can sit on any side. "ud" forces up/down only
# — correct for side-stacked ECUs (DCU/IWS/UP/CPM/ALHTS/HTSu) where pins
# only protrude horizontally and the left/right side of the 4dir logic was
# observed to cover key features. Default "ud".
ECU_LABEL_SIDE_MODE: dict[str, str] = {
    "HEU": "4dir",
    "PuMu": "4dir",
}
ECU_LABEL_SIDE_MODE_DEFAULT = "ud"
XCODE_RE = re.compile(r"^X\d{3}$")

SYSTEM_PROMPT = (
    "You are reading a wiring schematic crop centered on one connector group "
    "(a connector X-code like 'X304'). Red circles mark candidate pin anchors, "
    "each labeled with an ID like 'P1', 'P2'.\n"
    "Return STRICT JSON only with keys:\n"
    "  xcode (e.g. \"X304\"),\n"
    "  interface_name (group-level label visible near the X-code or its box, "
    "e.g. \"Illumination\", \"D-Bus\", \"HEU/MDO2\"; null if none),\n"
    "  pin_ids (list of ID strings for ALL physical pins of this xcode "
    "connector, INCLUDING pins without visible wires).\n"
    "\n"
    "## Pin attribution algorithm (follow EXACTLY)\n"
    "\n"
    "The HINT lists every visible X-code label with PDF (x,y) and every "
    "red-circle pin candidate with PDF (x,y). Run the following procedure "
    "for the TARGET xcode T:\n"
    "\n"
    "STEP 1 — Find the seed pin:\n"
    "  seed = the pin with the smallest Euclidean distance to T's label.\n"
    "  If seed is closer to ANOTHER X-code label than to T, T has NO pins. "
    "Return [].\n"
    "  side = direction of seed relative to T's label "
    "(LEFT / RIGHT / UP / DOWN — pick the dominant axis).\n"
    "  belong = [seed].\n"
    "\n"
    "STEP 2 — Relay extension (THIS IS CRITICAL):\n"
    "  Let last = the most recently added pin in `belong`.\n"
    "  Among all REMAINING pins that lie on `side` of T's label, find the "
    "one with smallest distance to `last` (NOT to T's label — to `last`).\n"
    "  Call it cand. Compare:\n"
    "    d_to_last  = dist(cand, last)\n"
    "    d_to_other = min over X-codes X != T of dist(cand, X's label)\n"
    "  If d_to_last < d_to_other  →  cand belongs to T, append to `belong`, "
    "repeat STEP 2.\n"
    "  Else  →  stop. `belong` is final.\n"
    "\n"
    "## Rules (invariants the algorithm enforces)\n"
    "- Rule A (direction consistency): every pin in `belong` lies on the "
    "SAME side of T's label as the seed. Pins on the opposite side are "
    "NEVER included, even if they happen to be numerically nearest to T.\n"
    "- Rule B (relay reference point): after the seed is fixed, the "
    "reference point for finding the NEXT pin is the LAST appended pin, "
    "NOT T's label. This is how a physical connector with 2+ pins spaced "
    "tightly (e.g. P11 then P8 with only 8 units gap) gets correctly "
    "grouped even when one of its pins is numerically closer to a "
    "neighboring X-code label than to T.\n"
    "- Wire presence is IRRELEVANT — unwired pins still occupy positions.\n"
    "- Use ONLY P-IDs shown in the HINT. Do not invent IDs.\n"
    "\n"
    "## Worked example (study this carefully)\n"
    "\n"
    "Suppose:\n"
    "  X-codes (same row, y=834): X205 at x=454.5, X206 at x=489.7\n"
    "  Pins (y=840): P11 at x=466.7, P8 at x=474.8, P12 at x=501.3\n"
    "  Target T = X205.\n"
    "\n"
    "STEP 1: distances to X205 → P11=13.7, P8=21.2, P12=47.2.\n"
    "  seed = P11 (smallest). seed is closer to X205 than X206 (22.9). "
    "side = RIGHT. belong = [P11].\n"
    "\n"
    "STEP 2 iter 1: last = P11. Remaining pins on RIGHT of X205: P8, P12.\n"
    "  Nearest to P11: P8 (dist 8.1).\n"
    "  d_to_last = 8.1; d_to_other = dist(P8, X206) = 16.1.\n"
    "  8.1 < 16.1  →  P8 ∈ X205. belong = [P11, P8].\n"
    "\n"
    "STEP 2 iter 2: last = P8. Remaining: P12.\n"
    "  d_to_last = dist(P12, P8) = 26.5; d_to_other = dist(P12, X206) = 13.2.\n"
    "  13.2 < 26.5  →  STOP. Final belong = [P11, P8].\n"
    "\n"
    "Notice: by naive nearest-X-code rule, P8 would go to X206 (16.1 < 21.2). "
    "The relay rule fixes this because P8 is physically part of the X205 "
    "connector even though X206's label is geometrically slightly closer.\n"
    "\n"
    "## Output\n"
    "\n"
    "Apply the algorithm. FIRST emit a step-by-step trace, ONE pin per "
    "line, in the format:\n"
    "  \"P11→T (seed, d=13.7)\"\n"
    "  \"P8→T (relay from P11, d=8.1 < 16.1 to X206)\"\n"
    "  \"P12→stop (13.2 to X206 < 26.5 to P8)\"\n"
    "The trace MUST list every decision the algorithm makes (seed, each "
    "relay step, the stop). THEN on a NEW line emit the JSON object only "
    "(no markdown fences). The trace MUST come BEFORE the JSON."
)


def _smallest_enclosing_for_text(
    text_rect: fitz.Rect, drawings: list, page_area: float,
) -> Optional[tuple[float, fitz.Rect]]:
    """(area, rect) of the smallest stroked rect that fully contains text_rect
    and isn't the page frame; None if none found."""
    best: Optional[tuple[float, fitz.Rect]] = None
    for d in drawings:
        r = d.get("rect")
        if r is None:
            continue
        if d.get("color") is None and d.get("stroke") is None:
            continue
        if (r.x0 <= text_rect.x0 and r.y0 <= text_rect.y0
                and r.x1 >= text_rect.x1 and r.y1 >= text_rect.y1):
            area = (r.x1 - r.x0) * (r.y1 - r.y0)
            if area > 0.5 * page_area:
                continue
            if best is None or area < best[0]:
                best = (area, r)
    return best


def _dedup_rects(rects: list[fitz.Rect], tol: float = 4.0) -> list[fitz.Rect]:
    """Keep one rect per physical frame: corners within `tol` pt collapse."""
    out: list[fitz.Rect] = []
    for r in rects:
        dup = False
        for kept in out:
            if (abs(r.x0 - kept.x0) <= tol and abs(r.y0 - kept.y0) <= tol
                    and abs(r.x1 - kept.x1) <= tol and abs(r.y1 - kept.y1) <= tol):
                dup = True
                break
        if not dup:
            out.append(r)
    return out


def _locate_ecu_all(page: fitz.Page, phrase: str) -> list[fitz.Rect]:
    """Return ALL distinct ECU frames whose header text matches `phrase`.

    Mirrors locate_ecu_frame (single word) / _locate_ecu_frame_multiword
    (multi-word) per-text-occurrence enclosure search, but skips their
    'pick the smallest' best-of-all step so FC/RC twin frames both survive.
    """
    parts = phrase.split()
    words = page.get_text("words")
    page_area = page.rect.width * page.rect.height
    drawings = page.get_drawings()

    text_rects: list[fitz.Rect] = []
    if len(parts) == 1:
        kw = parts[0].lower()
        for w in words:
            if w[4].strip().lower() == kw:
                text_rects.append(fitz.Rect(w[0], w[1], w[2], w[3]))
    else:
        lower_parts = [p.lower() for p in parts]
        for i in range(len(words) - len(parts) + 1):
            if not all(words[i + k][4].strip().lower() == lower_parts[k]
                       for k in range(len(parts))):
                continue
            ws = [words[i + k] for k in range(len(parts))]
            # horizontal: same baseline (y aligned)
            y_ref = ws[0][1]
            horiz = all(abs(w[1] - y_ref) < 5 for w in ws)
            # vertical stacking: x aligned (e.g. PDF 5 "IWS / CM"), y in
            # sequence with gap ≤ 1.5× line height
            x_ref = ws[0][0]
            line_h = max((w[3] - w[1]) for w in ws)
            vert = (all(abs(w[0] - x_ref) < 5 for w in ws)
                    and all(ws[k][1] > ws[k - 1][1]
                            and (ws[k][1] - ws[k - 1][3]) < line_h * 1.5
                            for k in range(1, len(ws))))
            if not (horiz or vert):
                continue
            x0 = min(w[0] for w in ws)
            y0 = min(w[1] for w in ws)
            x1 = max(w[2] for w in ws)
            y1 = max(w[3] for w in ws)
            text_rects.append(fitz.Rect(x0, y0, x1, y1))

    if not text_rects:
        return []

    frames: list[fitz.Rect] = []
    for tr in text_rects:
        best = _smallest_enclosing_for_text(tr, drawings, page_area)
        if best is None:
            continue
        frames.append(_merge_coedge_neighbors(best[1], drawings, page_area))

    return _dedup_rects(frames)


def _locate_ecu(page: fitz.Page, keyword: str) -> list[fitz.Rect]:
    """Return all distinct ECU frames for `keyword`. Empty list = not found.

    _locate_ecu_all dispatches single-vs-multi-word on `keyword.split()`,
    so no extra fallback is needed here."""
    return _locate_ecu_all(page, keyword)


def _find_xcodes_in_ecu(
    page: fitz.Page, ecu_rect: fitz.Rect, hundreds: int | None,
) -> dict[str, tuple[float, float, fitz.Rect]]:
    """{xcode: (cx, cy, rect)} for X-codes whose number falls in the hundreds
    range AND whose centre lies inside ecu_rect. Same xcode appearing multiple
    times -> pick the topmost (smallest y). When hundreds is None, accept
    every X-code inside ecu_rect regardless of segment."""
    if hundreds is None:
        lo, hi = 0, 9999
    else:
        lo, hi = hundreds * 100, hundreds * 100 + 99
    seen: dict[str, tuple[float, float, fitz.Rect]] = {}
    d = page.get_text("dict")
    for blk in d["blocks"]:
        for line in blk.get("lines", []):
            for sp in line.get("spans", []):
                t = sp.get("text", "").strip()
                if not XCODE_RE.match(t):
                    continue
                try:
                    n = int(t[1:])
                except ValueError:
                    continue
                if not (lo <= n <= hi):
                    continue
                x0, y0, x1, y1 = sp["bbox"]
                cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                if not (ecu_rect.x0 <= cx <= ecu_rect.x1
                        and ecu_rect.y0 <= cy <= ecu_rect.y1):
                    continue
                cand = (cx, cy, fitz.Rect(x0, y0, x1, y1))
                if t not in seen or cand[1] < seen[t][1]:
                    seen[t] = cand
    return seen


def _enumerate_pins_in_crop(
    page: fitz.Page, cx: float, cy: float,
    ecu_pins: list[dict], pin_labels: dict[int, str],
) -> list[dict]:
    """Same enumeration order as _render_crop, returns {id, pin_obj, pdf_xy,
    label_text} — used both for rendering and for cache hits (no PNG)."""
    clip = fitz.Rect(cx - PAD_PT, cy - PAD_PT, cx + PAD_PT, cy + PAD_PT) & page.rect
    in_clip: list[tuple[float, dict, tuple[float, float]]] = []
    for p in ecu_pins:
        pcx, pcy = _pin_center(p)
        if not (clip.x0 <= pcx <= clip.x1 and clip.y0 <= pcy <= clip.y1):
            continue
        d2 = (pcx - cx) ** 2 + (pcy - cy) ** 2
        in_clip.append((d2, p, (pcx, pcy)))
    in_clip.sort(key=lambda x: x[0])
    chosen = in_clip[:PINS_IN_CROP_MAX]
    # render order = stable by (y, x) so red label P1..Pn reads naturally
    chosen.sort(key=lambda x: (x[2][1], x[2][0]))
    out: list[dict] = []
    for seq, (_d2, p, (pcx, pcy)) in enumerate(chosen, start=1):
        out.append({
            "id": f"P{seq}",
            "pin_obj": p,
            "pdf_xy": (round(pcx, 2), round(pcy, 2)),
            "label_text": pin_labels.get(p["id"]),
        })
    return out


def _enumerate_xcodes_in_crop(
    page: fitz.Page, cx: float, cy: float,
) -> list[dict]:
    """All X-code-shaped words whose centre lies in the crop rect.

    Used as a HINT input so the LLM can do nearest-neighbour pin attribution
    against neighbouring connectors (e.g. X310 vs X311 sitting back-to-back).
    """
    clip = fitz.Rect(cx - PAD_PT, cy - PAD_PT, cx + PAD_PT, cy + PAD_PT) & page.rect
    out: list[dict] = []
    for w in page.get_text("words"):
        wx0, wy0, wx1, wy1, txt = w[0], w[1], w[2], w[3], w[4].strip()
        if not XCODE_LIKE_RE.match(txt):
            continue
        wcx, wcy = (wx0 + wx1) / 2, (wy0 + wy1) / 2
        if not (clip.x0 <= wcx <= clip.x1 and clip.y0 <= wcy <= clip.y1):
            continue
        out.append({"text": txt, "pdf_xy": (round(wcx, 2), round(wcy, 2))})
    return out


def _render_crop_png(
    page: fitz.Page, cx: float, cy: float,
    pins_in_crop: list[dict], out_png: Path,
    ecu_rect: Optional[fitz.Rect] = None,
    ecu_keyword: Optional[str] = None,
) -> None:
    clip = fitz.Rect(cx - PAD_PT, cy - PAD_PT, cx + PAD_PT, cy + PAD_PT) & page.rect
    pix = page.get_pixmap(matrix=fitz.Matrix(ZOOM, ZOOM), clip=clip)
    img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    draw = ImageDraw.Draw(img)
    try:
        font = ImageFont.load_default()
    except Exception:
        font = None
    ox, oy = clip.x0, clip.y0
    OFFSET = ECU_LABEL_OFFSET_PX.get(ecu_keyword or "", ECU_LABEL_OFFSET_DEFAULT)
    for c in pins_in_crop:
        pcx, pcy = c["pdf_xy"]
        px = (pcx - ox) * ZOOM
        py = (pcy - oy) * ZOOM
        draw.ellipse([px - 12, py - 12, px + 12, py + 12],
                     outline=(255, 0, 0), width=3)
        text = c["id"]
        try:
            tb = draw.textbbox((0, 0), text, font=font)
            tw, th = tb[2] - tb[0], tb[3] - tb[1]
        except Exception:
            tw, th = len(text) * 6, 11
        # Wire exits the pin AWAY from the ECU body, so place the label
        # past the pin into the white wire area. With an ecu_rect we pick
        # whichever of its 4 edges the pin sits closest to (top/bottom for
        # horizontally-stacked ECUs like HEU/PuMu; left/right for vertically
        # stacked side ECUs like DCU/IWS). Without one, fall back to up/down
        # by image half.
        text_x = px - tw / 2
        mode = ECU_LABEL_SIDE_MODE.get(ecu_keyword or "",
                                       ECU_LABEL_SIDE_MODE_DEFAULT)
        if ecu_rect is not None and mode == "4dir":
            d_top   = abs(pcy - ecu_rect.y0)
            d_bot   = abs(pcy - ecu_rect.y1)
            d_left  = abs(pcx - ecu_rect.x0)
            d_right = abs(pcx - ecu_rect.x1)
            dmin = min(d_top, d_bot, d_left, d_right)
            if dmin == d_top:
                side = "up"
            elif dmin == d_bot:
                side = "down"
            elif dmin == d_left:
                side = "left"
            else:
                side = "right"
        else:
            # mode == "ud" OR no ecu_rect: legacy "image half" heuristic from
            # b6 — replicate exactly so side-ECUs (DCU/IWS/UP/CPM/...) stay
            # at baseline behaviour.
            side = "up" if py >= img.height / 2 else "down"
        if side == "up":
            text_y = py - 12 - OFFSET - th
            if text_y < 0:
                text_y = min(img.height - th, py + 12 + 40)
        elif side == "down":
            text_y = py + 12 + OFFSET
            if text_y + th > img.height:
                text_y = max(0, py - 12 - 40 - th)
        elif side == "left":
            text_y = py - th / 2
            text_x = px - 12 - OFFSET - tw
            if text_x < 0:
                text_x = min(img.width - tw, px + 12 + 40)
        else:  # right
            text_y = py - th / 2
            text_x = px + 12 + OFFSET
            if text_x + tw > img.width:
                text_x = max(0, px - 12 - 40 - tw)
        draw.text((text_x, text_y), text,
                  fill=(255, 0, 0), font=font)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png)


def _ask_xcode(
    client: Any, page: fitz.Page, xcode: str,
    cx: float, cy: float,
    ecu_pins: list[dict], pin_labels: dict[int, str],
    cache_dir: Path, ecu_rect: Optional[fitz.Rect] = None,
    ecu_keyword: Optional[str] = None,
) -> Optional[dict]:
    """Ask Opus for {interface_name, pin_ids} for one X-code.
    Returns {pins_in_crop, llm_result} or None on LLM failure."""
    pins_in_crop = _enumerate_pins_in_crop(page, cx, cy, ecu_pins, pin_labels)
    xcodes_in_crop = _enumerate_xcodes_in_crop(page, cx, cy)
    out_json = cache_dir / f"{xcode}.json"
    if out_json.exists():
        try:
            rec = json.loads(out_json.read_text())
            llm = rec.get("llm_result")
            if isinstance(llm, dict) and "pin_ids" in llm:
                logger.info("[L0/probe] xcode=%s (cached) iface=%r pins=%d",
                            xcode, llm.get("interface_name"),
                            len(llm.get("pin_ids") or []))
                return {"pins_in_crop": pins_in_crop, "llm_result": llm}
        except Exception:
            pass

    png_path = cache_dir / f"{xcode}.png"
    _render_crop_png(page, cx, cy, pins_in_crop, png_path, ecu_rect,
                     ecu_keyword=ecu_keyword)
    xcodes_str = "\n".join(
        f"  - {x['text']} at ({x['pdf_xy'][0]:.1f}, {x['pdf_xy'][1]:.1f})"
        for x in xcodes_in_crop
    ) or "  (none detected)"
    pins_str = "\n".join(
        f"  - {p['id']} at ({p['pdf_xy'][0]:.1f}, {p['pdf_xy'][1]:.1f})"
        for p in pins_in_crop
    ) or "  (none)"
    hint = (
        f"Target xcode: {xcode}.\n"
        f"X-code text positions in this crop (use these for nearest-neighbor "
        f"grouping):\n{xcodes_str}\n"
        f"Pin candidates (red circles):\n{pins_str}\n"
        f"List which Pn IDs belong to {xcode}, and read its group-level "
        f"interface name."
    )
    t0 = time.time()
    llm = ask_llm(client, png_path, hint, SYSTEM_PROMPT)
    dt = time.time() - t0
    if not isinstance(llm, dict) or "pin_ids" not in llm:
        logger.warning("[L0/probe] xcode=%s LLM_ERR llm=%r (%.1fs)",
                       xcode, llm, dt)
        return None
    rec = {
        "xcode": xcode,
        "pins_in_crop": [
            {"id": p["id"], "pdf_xy": list(p["pdf_xy"]),
             "label_text": p["label_text"]} for p in pins_in_crop
        ],
        "xcodes_in_crop": [
            {"text": x["text"], "pdf_xy": list(x["pdf_xy"])}
            for x in xcodes_in_crop
        ],
        "llm_result": llm,
        "elapsed_s": round(dt, 2),
    }
    try:
        out_json.write_text(json.dumps(rec, indent=2, ensure_ascii=False))
    except Exception:
        pass
    logger.info("[L0/probe] xcode=%s iface=%r pins=%d (%.1fs)",
                xcode, llm.get("interface_name"),
                len(llm.get("pin_ids") or []), dt)
    return {"pins_in_crop": pins_in_crop, "llm_result": llm}


def _probe_one_ecu(
    page: fitz.Page, pdf_stem: str,
    ecu_keyword: str, ecu_display: str, ecu_rect: fitz.Rect,
    hundreds: int | None,
    pins_all: list[dict], graph: dict, pin_wire_nodes: dict,
    client: Any, cache_dir: Path, concurrency: int,
) -> list[PinTask]:
    """End-to-end probe for one ECU; raises on unrecoverable LLM failure so
    the controller can fall back to legacy."""
    ecu_pins = [p for p in pins_all
                if ecu_rect.x0 <= _pin_center(p)[0] <= ecu_rect.x1
                and ecu_rect.y0 <= _pin_center(p)[1] <= ecu_rect.y1]
    pin_labels = _build_pin_label_map(page, ecu_pins)
    xcodes = _find_xcodes_in_ecu(page, ecu_rect, hundreds)
    if not xcodes:
        seg = "any" if hundreds is None else f"X{hundreds}xx"
        logger.info("[L0/probe] ecu=%s no xcodes in segment %s",
                    ecu_keyword, seg)
        return []
    xc_list = sorted(xcodes.keys())
    logger.info("[L0/probe] ecu=%s xcodes(%d)=%s pins=%d",
                ecu_keyword, len(xc_list), xc_list, len(ecu_pins))

    def _one(xc: str) -> tuple[str, Optional[dict]]:
        cx, cy, _ = xcodes[xc]
        return xc, _ask_xcode(
            client, page, xc, cx, cy, ecu_pins, pin_labels, cache_dir,
            ecu_rect=ecu_rect, ecu_keyword=ecu_keyword,
        )

    failed_xcodes: list[str] = []
    results: dict[str, dict] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as ex:
        for xc, res in ex.map(_one, xc_list):
            if res is None:
                failed_xcodes.append(xc)
                continue
            results[xc] = res

    if failed_xcodes:
        logger.warning(
            "[L0/probe] ecu=%s skipped_xcodes=%s "
            "(LLM 失败，这些 X-code 的 pin 将缺失)",
            ecu_display, failed_xcodes,
        )

    # 整个 ECU 一个 X-code 都没成功 → 抛给 controller 让它走 legacy
    if not results:
        raise RuntimeError(
            f"all xcodes failed for ECU {ecu_keyword} ({ecu_display})"
        )

    out: list[PinTask] = []
    for xc in sorted(results):
        rec = results[xc]
        llm = rec["llm_result"]
        chosen_ids = list(dict.fromkeys(llm.get("pin_ids") or []))
        by_id = {p["id"]: p for p in rec["pins_in_crop"]}
        chosen_pins: list[dict] = []
        for pid in chosen_ids:
            p = by_id.get(pid)
            if p is None:
                logger.warning("[L0/probe] %s LLM returned unknown id %r, skip",
                               xc, pid)
                continue
            chosen_pins.append(p["pin_obj"])
        if not chosen_pins:
            logger.info("[L0/probe] %s no valid pins after id-mapping, skip", xc)
            continue
        group = {"connector_xcode": xc, "pins": chosen_pins}
        try:
            numbered = number_pins(page, group)
        except PinNumberingError as e:
            logger.warning("[L0/probe] %s number_pins failed: %s", xc, e)
            continue
        clean_iface = re.sub(r"\s*\*\d+\s*$",
                             "", (llm.get("interface_name") or "")).strip()
        if clean_iface and DBUS_RE.search(clean_iface):
            logger.info("[L0/probe] %s SKIP D-Bus interface=%r pins=%d",
                        xc, clean_iface, len(numbered))
            continue
        if not clean_iface and numbered:
            clean_iface = f"{xc}_{numbered[0]['pin_number']}"
        tasks = filter_has_external_wire(
            numbered, graph, pin_wire_nodes,
            interface_name=clean_iface,
            connector_xcode=xc,
            ecu_rect=ecu_rect,
            pdf_stem=pdf_stem,
        )
        for t in tasks:
            t.ecu_keyword = ecu_keyword
            t.ecu_display = ecu_display
        out.extend(tasks)
    return out


def discover_probe(
    page: fitz.Page, pdf_stem: str, *, client: Any, out_dir: Path,
) -> list[PinTask]:
    """probe-only L0 for ECUs listed in PROBE_ECU_HUNDREDS.
    Raises on any unrecoverable failure; controller is responsible for falling
    back to legacy discover(). PinTask schema matches legacy 1:1."""
    if client is None:
        raise RuntimeError("probe requires a LLM client")
    pins_all, graph, pin_wire_nodes, _ = build_pins_and_graph(page)
    from core.pipeline.controller import PIN_CONCURRENCY
    concurrency = max(1, PIN_CONCURRENCY.get())
    out: list[PinTask] = []
    handled: list[str] = []
    for locate_phrase, ecu_kw, hundreds in PROBE_ECUS:
        rects = _locate_ecu(page, locate_phrase)
        if not rects:
            logger.info("[L0/probe] locate=%r MISS (page has no ECU frame)",
                        locate_phrase)
            continue
        phrase_slug = locate_phrase.replace(" ", "_")
        for rect in rects:
            # _extract_ecu_display_text takes a single-word keyword; use ecu_kw
            # so the display text matches what legacy resolves for the same
            # frame (per-rect filter picks up "(FC)"/"(RC)" twin distinguishers).
            display = _extract_ecu_display_text(page, ecu_kw, rect)
            handled.append(ecu_kw)
            # Encode rect origin in cache path so twin frames (FC vs RC) under
            # the same locate phrase don't clobber each other's per-X crops.
            cache_dir = (Path(out_dir) / "probe_cache" / pdf_stem
                         / f"{phrase_slug}__r{int(rect.x0)}_{int(rect.y0)}")
            cache_dir.mkdir(parents=True, exist_ok=True)
            tasks = _probe_one_ecu(
                page, pdf_stem, ecu_kw, display, rect, hundreds,
                pins_all, graph, pin_wire_nodes, client, cache_dir, concurrency,
            )
            out.extend(tasks)
    logger.info("[L0/probe] handled ECUs=%s -> %d PinTask(s)",
                handled, len(out))
    return out


def probe_ecu_keywords() -> set[str]:
    """ECU keywords (as written onto PinTask.ecu_keyword) that probe covers.
    Controller uses this to strip duplicates from legacy's full task set
    before merging — values must match what legacy discover() picks for the
    same frame, not the locate phrase."""
    return {ecu_kw for _, ecu_kw, _ in PROBE_ECUS}
