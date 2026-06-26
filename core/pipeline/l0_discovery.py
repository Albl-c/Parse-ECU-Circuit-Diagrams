"""L0: discover DCU pins worth processing.

Stage layout (Task 5 writes the first three; Task 6 appends the rest):

    locate_dcu(page) -> fitz.Rect | None
    find_interface_labels(page, ecu_rect) -> list[{text, xy, rect}]
    filter_non_dbus(labels) -> list[...]
    resolve_pin_groups(page, ecu_rect, labels, all_pins) -> list[{interface, connector_xcode, pins:[pin_obj]}]
    number_pins(page, group) -> list[{label_text, pin_obj}]
    filter_has_external_wire(group_numbered, graph, pin_wire_nodes) -> list[PinTask]
    discover(page, pdf_stem) -> list[PinTask]
"""
from __future__ import annotations

import logging
import math
import re
from typing import Optional

import fitz

from core.pipeline.core.vector_trace import (
    WIRE_SEARCH_IN_PT, WIRE_SEARCH_OUT_PT, YELLOW, _snap, build_pins_and_graph,
)
from core.pipeline.types import PinTask


logger = logging.getLogger(__name__)


DBUS_RE = re.compile(r"d[_\-]?bus", re.IGNORECASE)
PIN_NUMBER_RE = re.compile(r"^\d{1,3}$")
# X-code-shaped tokens like "X310", "Y201", "P104" are connector-name
# annotations, not pin labels. Excluded so they don't pollute label_map via
# the nearest-neighbour bind in _build_pin_label_map.
XCODE_LIKE_RE = re.compile(r"^[A-Z]\d{2,4}$")
FUNCTION_LABELS = {
    "GND", "12V", "24V", "5V", "3V3",
    "CAN_H", "CAN_L", "LIN", "Out", "In",
    "+", "-", "VCC", "VBAT", "IGN", "ACC",
}


def _is_real_pin_label(text: str) -> bool:
    """Whitelist for words eligible to be attached as a pin label.

    Only numeric pin numbers (1..999) and a small set of known function
    labels qualify. X-code-shaped tokens (X310 etc.) are connector names
    and are rejected so nearest-neighbour binding can't paste them onto a
    nearby physical pin.
    """
    t = (text or "").strip()
    if not t:
        return False
    if XCODE_LIKE_RE.match(t):
        return False
    if PIN_NUMBER_RE.match(t):
        return True
    if t in FUNCTION_LABELS:
        return True
    return False
DCU_KEYWORD = "DCU"  # back-compat for callers still using this constant
ECU_KEYWORDS: tuple[str, ...] = (
    "DCU", "PuMu", "CPM", "ALHTS",
    "IWS", "IWS CM",
    "HEU",
    "UP", "UP CM",
    "HTSu",
)
DISPLAY_TEXT_RADIUS_PT = 100.0  # search radius for ECU display text near keyword
LABEL_MARGIN_PT = 8.0
X_CODE_RE = re.compile(r"^X\d{3}$")
LABEL_TO_BAND_MAX_PT = 120.0  # label-to-anchor must be within this radius
COLUMN_GROUP_TOL_PT = 4.0      # pins are "same column/row" within this delta
PIN_LABEL_NEAREST_PT = 20.0    # max distance for a text word to attach to a pin
BOX_OUTSIDE_ORTHO_PT = 120.0   # outside-box group label search radius
BOX_OUTSIDE_PARALLEL_SLACK = 2.0  # label centre must lie within box span ±slack
SNAP_GRID = 0.5                # must match vector_trace._snap grid resolution


def locate_ecu_frame(page: fitz.Page, ecu_keyword: str) -> Optional[fitz.Rect]:
    """Find the rectangle stroke that surrounds the given ECU keyword text.

    Heuristic:
      1. Find every text occurrence of `ecu_keyword` (case-sensitive — schematic uses caps).
      2. For each, find the smallest stroked rectangle in page.get_drawings()
         that contains the text's bbox.
      3. Return the largest such rect (the ECU frame, not nested badges).
    """
    matches = [w for w in page.get_text("words") if w[4].strip() == ecu_keyword]
    if not matches:
        return None
    page_area = page.rect.width * page.rect.height
    candidates = []
    drawings = page.get_drawings()
    for w in matches:
        wx0, wy0, wx1, wy1 = w[:4]
        text_rect = fitz.Rect(wx0, wy0, wx1, wy1)
        containing = []
        for d in drawings:
            r = d.get("rect")
            if r is None:
                continue
            if d.get("color") is None and d.get("stroke") is None:
                continue
            if (r.x0 <= text_rect.x0 and r.y0 <= text_rect.y0
                    and r.x1 >= text_rect.x1 and r.y1 >= text_rect.y1):
                area = (r.x1 - r.x0) * (r.y1 - r.y0)
                # Skip rects that are essentially the page frame.
                if area > 0.5 * page_area:
                    continue
                containing.append((area, r))
        if containing:
            # Smallest enclosing rect that isn't the page frame is the ECU box.
            containing.sort(key=lambda t: t[0])
            candidates.append(containing[0])
    if not candidates:
        return None
    candidates.sort(key=lambda t: t[0])
    winner_rect = candidates[0][1]
    return _merge_coedge_neighbors(winner_rect, drawings, page_area)


def _merge_coedge_neighbors(r: fitz.Rect, drawings, page_area: float,
                              tol: float = 2.0, max_iter: int = 4) -> fitz.Rect:
    """Expand `r` by absorbing stroked-rect neighbours that share a full edge."""
    stroked_rects: list[fitz.Rect] = []
    for d in drawings:
        rr = d.get("rect")
        if rr is None:
            continue
        if d.get("color") is None and d.get("stroke") is None:
            continue
        stroked_rects.append(rr)

    for _ in range(max_iter):
        grew = False
        for other in stroked_rects:
            if (abs(other.x0 - r.x0) <= tol and abs(other.y0 - r.y0) <= tol
                    and abs(other.x1 - r.x1) <= tol and abs(other.y1 - r.y1) <= tol):
                continue  # same rect as r
            shares = False
            # right neighbour
            if (abs(other.x0 - r.x1) <= tol
                    and abs(other.y0 - r.y0) <= tol
                    and abs(other.y1 - r.y1) <= tol):
                shares = True
            # left neighbour
            elif (abs(other.x1 - r.x0) <= tol
                    and abs(other.y0 - r.y0) <= tol
                    and abs(other.y1 - r.y1) <= tol):
                shares = True
            # bottom neighbour
            elif (abs(other.y0 - r.y1) <= tol
                    and abs(other.x0 - r.x0) <= tol
                    and abs(other.x1 - r.x1) <= tol):
                shares = True
            # top neighbour
            elif (abs(other.y1 - r.y0) <= tol
                    and abs(other.x0 - r.x0) <= tol
                    and abs(other.x1 - r.x1) <= tol):
                shares = True
            if not shares:
                continue
            merged = fitz.Rect(
                min(r.x0, other.x0), min(r.y0, other.y0),
                max(r.x1, other.x1), max(r.y1, other.y1),
            )
            if (merged.x1 - merged.x0) * (merged.y1 - merged.y0) > 0.5 * page_area:
                continue
            r = merged
            grew = True
        if not grew:
            break
    return r


def locate_dcu(page: fitz.Page) -> Optional[fitz.Rect]:
    """Back-compat: equivalent to locate_ecu_frame(page, 'DCU')."""
    return locate_ecu_frame(page, DCU_KEYWORD)


def find_interface_labels(page: fitz.Page,
                          ecu_rect: fitz.Rect,
                          ecu_keyword: str = DCU_KEYWORD) -> list[dict]:
    """Return interface-label spans inside the ECU frame.

    Discriminator: interface labels are typeset in a Bold font face
    (Calibri-Bold size~6 in observed PDFs); signal names and pin-internal
    numbers use the regular Calibri face. We therefore keep only spans whose
    `font` attribute contains "Bold", then drop the literal 'DCU' header and
    bare X-code connector tokens. We also drop spans matching the ECU
    keyword's own (font,size) to exclude the header suffix like '(36W)' next
    to 'PuMu'. Adjacent bold spans on the same row are merged so multi-word
    labels ("Ext. door sensor") stay intact even if the PDF emits them as
    separate spans.
    """
    x_code_re = re.compile(r"^X\d{3}(_\d+)?$")
    text_dict = page.get_text("dict")

    header_font: Optional[str] = None
    header_size: float = 0.0
    for block in text_dict.get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                if span.get("text", "").strip() != ecu_keyword:
                    continue
                bbox = span.get("bbox")
                if bbox is None:
                    continue
                sx0, sy0, sx1, sy1 = bbox
                if not (ecu_rect.x0 <= sx0 and sx1 <= ecu_rect.x1
                        and ecu_rect.y0 <= sy0 and sy1 <= ecu_rect.y1):
                    continue
                header_font = span.get("font", "")
                header_size = float(span.get("size", 0.0))
                break
            if header_font is not None:
                break
        if header_font is not None:
            break

    labels = []
    for block in text_dict.get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                font = span.get("font", "")
                if "Bold" not in font:
                    continue
                text = span.get("text", "").strip()
                if not text or text == ecu_keyword or x_code_re.match(text):
                    continue
                if (header_font is not None
                        and font == header_font
                        and abs(span.get("size", 0.0) - header_size) < 0.1):
                    continue
                bbox = span.get("bbox")
                if bbox is None:
                    continue
                sx0, sy0, sx1, sy1 = bbox
                if not (ecu_rect.x0 <= sx0 and sx1 <= ecu_rect.x1
                        and ecu_rect.y0 <= sy0 and sy1 <= ecu_rect.y1):
                    continue
                labels.append({
                    "text": text,
                    "xy": ((sx0 + sx1) / 2, (sy0 + sy1) / 2),
                    "rect": fitz.Rect(sx0, sy0, sx1, sy1),
                })

    labels.sort(key=lambda lb: (round(lb["xy"][1], 1), lb["xy"][0]))
    merged: list[dict] = []
    for lb in labels:
        if merged:
            prev = merged[-1]
            same_row = abs(lb["xy"][1] - prev["xy"][1]) < 3
            x_gap = lb["rect"].x0 - prev["rect"].x1
            close_x = 0 <= x_gap < 6
            if same_row and close_x:
                prev["text"] = prev["text"] + " " + lb["text"]
                prev["rect"] = fitz.Rect(prev["rect"].x0, prev["rect"].y0,
                                          lb["rect"].x1, lb["rect"].y1)
                prev["xy"] = ((prev["rect"].x0 + prev["rect"].x1) / 2,
                              (prev["rect"].y0 + prev["rect"].y1) / 2)
                continue
        merged.append(dict(lb))
    return merged


def _extract_ecu_display_text(page: fitz.Page, keyword: str,
                              frame_rect: fitz.Rect) -> str:
    """Return the full ECU display name as it appears on the page.

    The ECU_KEYWORDS list only provides anchors to locate the ECU frame; the
    actual display name should come from the rendered text. Strategy:
      1. In `frame_rect`, find spans whose stripped text starts with `keyword`
         followed by whitespace or end-of-string. Pick the LONGEST match —
         this captures multi-word names like 'HEU CM 1', 'UP CM', 'HEU CM (FC)'.
      2. With the chosen span's (font, size) as anchor, look for a nearby
         '(...)' bracket span (within DISPLAY_TEXT_RADIUS_PT) of the same style
         and append it — yields e.g. 'PuMu (36W)' when the bracket renders as
         a separate span.
      3. Fallback to `keyword` if nothing in-frame starts with it.
    """
    text_dict = page.get_text("dict")
    kw_re = re.compile(rf"^{re.escape(keyword)}(?:\s.*)?$")
    bracket_re = re.compile(r"^\(.*\)$")

    candidate: Optional[dict] = None
    all_spans: list[dict] = []
    for block in text_dict.get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                txt = span.get("text", "").strip()
                if not txt:
                    continue
                bbox = span.get("bbox")
                if bbox is None:
                    continue
                font = span.get("font", "")
                size = span.get("size", 0.0)
                cx = (bbox[0] + bbox[2]) / 2
                cy = (bbox[1] + bbox[3]) / 2
                in_frame = (frame_rect.x0 <= bbox[0] and bbox[2] <= frame_rect.x1
                            and frame_rect.y0 <= bbox[1] and bbox[3] <= frame_rect.y1)
                rec = {"text": txt, "font": font, "size": size,
                       "cx": cx, "cy": cy, "in_frame": in_frame}
                all_spans.append(rec)
                if in_frame and kw_re.match(txt):
                    if candidate is None or len(txt) > len(candidate["text"]):
                        candidate = rec
    if candidate is None:
        return keyword

    # Already contains a '(...)' suffix? Don't double-append.
    if bracket_re.search(candidate["text"]):
        return candidate["text"]

    cands = []
    for s in all_spans:
        if s is candidate:
            continue
        if s["font"] != candidate["font"] or abs(s["size"] - candidate["size"]) >= 0.1:
            continue
        if not bracket_re.match(s["text"]):
            continue
        d = ((s["cx"] - candidate["cx"]) ** 2
             + (s["cy"] - candidate["cy"]) ** 2) ** 0.5
        if d > DISPLAY_TEXT_RADIUS_PT:
            continue
        cands.append((d, s["text"]))
    if cands:
        cands.sort()
        return f"{candidate['text']} {cands[0][1]}"
    return candidate["text"]


def filter_non_dbus(labels: list[dict]) -> list[dict]:
    """Drop any label whose text contains 'd_bus' / 'd-bus' / 'dbus' (case-insens)."""
    return [lb for lb in labels if not DBUS_RE.search(lb["text"])]


def _pin_center(pin: dict) -> tuple[float, float]:
    r = pin["rect"]
    return ((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)


def _pin_text_label(page: fitz.Page, pin: dict) -> Optional[str]:
    """Return the text that sits *inside* the pin polygon (e.g. '1').

    Legacy strict-containment helper. Newer callers prefer
    _build_pin_label_map (nearest-neighbour, PIN_LABEL_NEAREST_PT cap)
    because pin numbers are frequently drawn just *outside* the polygon.
    """
    r = pin["rect"]
    for w in page.get_text("words"):
        wx0, wy0, wx1, wy1, text = w[:5]
        if (r.x0 <= wx0 and wx1 <= r.x1
                and r.y0 <= wy0 and wy1 <= r.y1):
            t = text.strip()
            if t:
                return t
    return None


def _build_pin_label_map(page: fitz.Page,
                          pins: list[dict]) -> dict[int, str]:
    """Map pin_id -> nearest text label (within PIN_LABEL_NEAREST_PT).

    Strategy B: for each text word on the page, find its nearest pin by
    centre-to-centre distance; if within PIN_LABEL_NEAREST_PT, attach the
    word to that pin. When multiple words land on the same pin, keep the
    closest one. One-to-one — prevents a single '1' label from activating
    several adjacent pins as anchors.
    """
    if not pins:
        return {}
    pin_centers = [(p["id"], _pin_center(p)) for p in pins]
    best: dict[int, tuple[float, str]] = {}  # pin_id -> (distance, text)
    for w in page.get_text("words"):
        wx0, wy0, wx1, wy1, text = w[:5]
        t = text.strip()
        if not _is_real_pin_label(t):
            continue
        wcx = (wx0 + wx1) / 2
        wcy = (wy0 + wy1) / 2
        nearest_pid: Optional[int] = None
        nearest_d = float("inf")
        for pid, (pcx, pcy) in pin_centers:
            d = math.hypot(pcx - wcx, pcy - wcy)
            if d < nearest_d:
                nearest_d = d
                nearest_pid = pid
        if nearest_pid is None or nearest_d > PIN_LABEL_NEAREST_PT:
            continue
        prev = best.get(nearest_pid)
        if prev is None or nearest_d < prev[0]:
            best[nearest_pid] = (nearest_d, t)
    return {pid: text for pid, (_, text) in best.items()}


def _build_connector_bands(page: fitz.Page,
                            ecu_rect: fitz.Rect,
                            all_pins: list[dict]) -> list[dict]:
    """Find each connector band anchored by the pin labeled '1'.

    Geometry assumptions (verified across 11 DCU PDFs):
      - Side connectors live in a vertical column (pins are H-oriented bars
        stacked by y). Pin '1' sits at the lowest y; numbering increases
        downward toward the X-code text.
      - Bottom connectors live in a horizontal row (pins are V-oriented bars
        in increasing x). Pin '1' sits at the lowest x; numbering increases
        rightward.

    For each pin '1', cluster all pins that share its column (H-orient) or
    row (V-orient) and lie between this anchor and the next anchor in the
    same column/row. The associated X-code text is the closest X-code along
    the away-from-pin-#1 direction (below for H-orient, above for V-orient).
    """
    pins_in_dcu = [p for p in all_pins
                   if ecu_rect.x0 <= _pin_center(p)[0] <= ecu_rect.x1
                   and ecu_rect.y0 <= _pin_center(p)[1] <= ecu_rect.y1]

    words = page.get_text("words")
    x_code_locs = []
    for w in words:
        m = X_CODE_RE.match(w[4].strip())
        if not m:
            continue
        cx = (w[0] + w[2]) / 2
        cy = (w[1] + w[3]) / 2
        if ecu_rect.x0 <= cx <= ecu_rect.x1 and ecu_rect.y0 <= cy <= ecu_rect.y1:
            x_code_locs.append((m.group(0), cx, cy))
    logger.info("[L0/find_xlabel] ecu_rect=(%.1f,%.1f,%.1f,%.1f) -> %d X-codes: %s",
                ecu_rect.x0, ecu_rect.y0, ecu_rect.x1, ecu_rect.y1,
                len(x_code_locs),
                [(c, round(x,1), round(y,1)) for (c,x,y) in x_code_locs])

    label_map = _build_pin_label_map(page, pins_in_dcu)
    anchors: list[dict] = []
    for p in pins_in_dcu:
        if label_map.get(p["id"]) == "1":
            cx, cy = _pin_center(p)
            anchors.append({"pin": p, "cx": cx, "cy": cy, "orient": p["orient"]})

    bands: list[dict] = []
    for a in anchors:
        if a["orient"] == "H":
            # vertical column: same x, pins below the anchor until next anchor
            same_col_anchors = sorted(
                [b for b in anchors if b["orient"] == "H"
                 and abs(b["cx"] - a["cx"]) <= COLUMN_GROUP_TOL_PT],
                key=lambda b: b["cy"],
            )
            idx = same_col_anchors.index(a)
            y_lo = a["cy"]
            y_hi = (same_col_anchors[idx + 1]["cy"]
                    if idx + 1 < len(same_col_anchors) else float("inf"))
            band_pins = [p for p in pins_in_dcu
                         if p["orient"] == "H"
                         and abs(_pin_center(p)[0] - a["cx"]) <= COLUMN_GROUP_TOL_PT
                         and y_lo - 1.0 <= _pin_center(p)[1] < y_hi - 1.0]
            band_pins.sort(key=lambda p: _pin_center(p)[1])
            # X-code is BELOW the band (largest y, but < y_hi)
            xcode_cands = [(code, cx_t, cy_t) for (code, cx_t, cy_t) in x_code_locs
                           if abs(cx_t - a["cx"]) <= 30.0
                           and y_lo < cy_t < y_hi]
            xcode_cands.sort(key=lambda t: t[2])  # nearest below band
            xcode = xcode_cands[0] if xcode_cands else None
            orient = "H"
        else:
            # horizontal row: same y, pins to the right of anchor until next anchor
            same_row_anchors = sorted(
                [b for b in anchors if b["orient"] == "V"
                 and abs(b["cy"] - a["cy"]) <= COLUMN_GROUP_TOL_PT],
                key=lambda b: b["cx"],
            )
            idx = same_row_anchors.index(a)
            x_lo = a["cx"]
            x_hi = (same_row_anchors[idx + 1]["cx"]
                    if idx + 1 < len(same_row_anchors) else float("inf"))
            band_pins = [p for p in pins_in_dcu
                         if p["orient"] == "V"
                         and abs(_pin_center(p)[1] - a["cy"]) <= COLUMN_GROUP_TOL_PT
                         and x_lo - 1.0 <= _pin_center(p)[0] < x_hi - 1.0]
            band_pins.sort(key=lambda p: _pin_center(p)[0])
            # X-code is BELOW the bottom row (cy > pin cy)
            xcode_cands = [(code, cx_t, cy_t) for (code, cx_t, cy_t) in x_code_locs
                           if abs(cy_t - a["cy"]) <= 30.0
                           and x_lo - 5.0 <= cx_t < x_hi]
            xcode_cands.sort(key=lambda t: t[1])  # nearest right of anchor
            xcode = xcode_cands[0] if xcode_cands else None
            orient = "V"

        if xcode is None or not band_pins:
            continue
        bands.append({
            "anchor": a,
            "orient": orient,
            "pins": band_pins,
            "connector_xcode": xcode[0],
            "xcode_xy": (xcode[1], xcode[2]),
        })
    return bands


def resolve_pin_groups(
    page: fitz.Page,
    ecu_rect: fitz.Rect,
    labels: list[dict],
    all_pins: list[dict],
    dbus_labels: Optional[list[dict]] = None,
) -> list[dict]:
    """Map each interface label to its connector band.

    Algorithm:
      1. Build connector bands anchored by pin '1' (see _build_connector_bands).
      2. If dbus_labels given, first claim bands nearest to each D-Bus label
         (within LABEL_TO_BAND_MAX_PT) and BLACKLIST those bands — they will
         neither produce groups nor enter the marker fallback.
      3. For each non-D-Bus label, pick the closest unclaimed band within
         LABEL_TO_BAND_MAX_PT (greedy closest-pair).
      4. Remaining bands (no label, not blacklisted) become marker groups
         with interface="" so L1/L3 still runs on them.
    """
    bands = _build_connector_bands(page, ecu_rect, all_pins)

    # Step 1: claim D-Bus bands as a blacklist (skipped entirely).
    dbus_bands: set[int] = set()
    if dbus_labels:
        dpairs = []
        for li, lb in enumerate(dbus_labels):
            lx, ly = lb["xy"]
            for bi, band in enumerate(bands):
                ax = band["anchor"]["cx"]
                ay = band["anchor"]["cy"]
                d = ((ax - lx) ** 2 + (ay - ly) ** 2) ** 0.5
                if d > LABEL_TO_BAND_MAX_PT:
                    continue
                dpairs.append((d, li, bi))
        dpairs.sort()
        used_dlabels: set[int] = set()
        for d, li, bi in dpairs:
            if li in used_dlabels or bi in dbus_bands:
                continue
            used_dlabels.add(li)
            dbus_bands.add(bi)

    # Step 2: greedy closest-pair for non-D-Bus labels (skip dbus_bands).
    pairs = []
    for li, lb in enumerate(labels):
        lx, ly = lb["xy"]
        for bi, band in enumerate(bands):
            if bi in dbus_bands:
                continue
            ax = band["anchor"]["cx"]
            ay = band["anchor"]["cy"]
            d = ((ax - lx) ** 2 + (ay - ly) ** 2) ** 0.5
            if d > LABEL_TO_BAND_MAX_PT:
                continue
            pairs.append((d, li, bi))
    pairs.sort()
    used_labels: set[int] = set()
    used_bands: set[int] = set(dbus_bands)  # D-Bus bands are pre-claimed
    groups: list[dict] = []
    for d, li, bi in pairs:
        if li in used_labels or bi in used_bands:
            continue
        used_labels.add(li)
        used_bands.add(bi)
        lb = labels[li]
        band = bands[bi]
        groups.append({
            "interface": lb["text"],
            "connector_xcode": band["connector_xcode"],
            "label_xy": lb["xy"],
            "xcode_xy": band["xcode_xy"],
            "pins": band["pins"],
            "_anchor_pin": band["anchor"]["pin"],
            "_orient": band["orient"],
        })
    # Fallback: bands without any interface label become marker groups
    # (interface=""). L1/L3 still runs to resolve device_type; the interface
    # column stays blank in the output (analogous to the empty index column).
    # D-Bus is the only hard discard, applied earlier in filter_non_dbus.
    for bi, band in enumerate(bands):
        if bi in used_bands:
            continue
        groups.append({
            "interface": "",
            "connector_xcode": band["connector_xcode"],
            "label_xy": (band["anchor"]["cx"], band["anchor"]["cy"]),
            "xcode_xy": band["xcode_xy"],
            "pins": band["pins"],
            "_anchor_pin": band["anchor"]["pin"],
            "_orient": band["orient"],
        })
    logger.info("[L0/pin_group] %d band(s) -> %d group(s):", len(bands), len(groups))
    for g in groups:
        logger.info("[L0/pin_group]   xcode=%s orient=%s interface=%r pins=%d",
                    g["connector_xcode"], g["_orient"], g["interface"], len(g["pins"]))
    return groups


class PinNumberingError(RuntimeError):
    pass


def number_pins(page: fitz.Page, group: dict) -> list[dict]:
    """Apply v13 numbering rules with orientation awareness.

    Rule 1: If any pin has internal text '1', that pin is #1; numbering
            continues outward in the dominant geometric direction.
    Rule 2: Pin order is determined by orientation:
              - H-orient (side column): sort by y (top -> bottom)
              - V-orient (bottom row):  sort by x (left -> right)
            Float jitter is rounded to 0.5pt to avoid (588.3 vs 588.4) flips.
    Rule 3: If pin '1' lands at the END of the sorted list rather than the
            head, reverse the order. If it lands somewhere in the middle,
            raise PinNumberingError so the caller can skip the group.

    Returns list of dicts {pin_number, pin_obj, pin_label_text}.
    """
    pins = list(group["pins"])
    orient = group.get("_orient")
    if orient is None:
        # Infer from group pin geometry
        xs = [_pin_center(p)[0] for p in pins]
        ys = [_pin_center(p)[1] for p in pins]
        x_spread = max(xs) - min(xs) if xs else 0
        y_spread = max(ys) - min(ys) if ys else 0
        orient = "H" if y_spread >= x_spread else "V"

    if orient == "H":
        key = lambda p: round(_pin_center(p)[1] * 2) / 2
    else:
        key = lambda p: round(_pin_center(p)[0] * 2) / 2
    pins.sort(key=key)

    label_map = _build_pin_label_map(page, pins)
    labels_inner = [(p, label_map.get(p["id"])) for p in pins]
    pin1_idx: Optional[int] = None
    for i, (p, t) in enumerate(labels_inner):
        if t == "1":
            pin1_idx = i
            break

    if pin1_idx is None:
        pin1_idx = 0  # fallback: first pin by sort
    elif pin1_idx == len(pins) - 1:
        labels_inner.reverse()
        pin1_idx = 0
    elif pin1_idx != 0:
        raise PinNumberingError(
            f"group {group['connector_xcode']}: pin '1' at index {pin1_idx} "
            f"of {len(pins)} — neither head nor tail of sorted column."
        )

    numbered = []
    for i, (p, t) in enumerate(labels_inner):
        numbered.append({
            "pin_number": i + 1,
            "pin_obj": p,
            "pin_label_text": t,
        })
    return numbered


def _pin_external_anchor(pin: dict, ecu_rect: fitz.Rect) -> tuple[float, float]:
    """Wire entry point on the side facing AWAY from the DCU center."""
    cx_dcu = (ecu_rect.x0 + ecu_rect.x1) / 2
    cy_dcu = (ecu_rect.y0 + ecu_rect.y1) / 2
    px = (pin["rect"].x0 + pin["rect"].x1) / 2
    py = (pin["rect"].y0 + pin["rect"].y1) / 2
    best = max(pin["wire_entries"],
               key=lambda we: (we[0] - cx_dcu) ** 2 + (we[1] - cy_dcu) ** 2)
    return best


def _pin_external_search_rect(
    pin: dict, ecu_rect: fitz.Rect,
) -> tuple[float, float, float, float, tuple[float, float]]:
    """Search rectangle on the pin's outward-facing short edge.

    Returns (x_lo, x_hi, y_lo, y_hi, fallback_anchor):
      - The rect spans WIRE_SEARCH_OUT_PT outside the pin polygon along the
        edge normal and WIRE_SEARCH_IN_PT inside, clamped to the pin's short
        edge extent along the tangent so we don't pull in a neighbour pin's
        node. Matches the same tolerance vector_trace._snap_to_graph_node
        uses when picking BFS start nodes; the ±0.5pt symmetric band the old
        edge-keys logic used was too tight to absorb the 1-3pt visual gaps
        observed on sheet4 (X503_2, X208_2/3, X305_4, X513_1, X207_1/2).
      - fallback_anchor: midpoint of the outward edge, used to break ties
        when multiple graph nodes fall inside the rect.

    Orientation note:
      - orient='V' (vertical bar): outward edge is horizontal (top/bottom);
        normal = y, tangent = x.
      - orient='H' (horizontal bar): outward edge is vertical (left/right);
        normal = x, tangent = y.
    """
    r = pin["rect"]
    cx_dcu = (ecu_rect.x0 + ecu_rect.x1) / 2
    cy_dcu = (ecu_rect.y0 + ecu_rect.y1) / 2
    orient = pin.get("orient")
    if orient is None:
        orient = "V" if (r.x1 - r.x0) < (r.y1 - r.y0) else "H"

    if orient == "V":
        py_mid = (r.y0 + r.y1) / 2
        if py_mid >= cy_dcu:
            # Pin sits below DCU centre → outward edge is the bottom (r.y1).
            edge_y = r.y1
            y_lo, y_hi = edge_y - WIRE_SEARCH_IN_PT, edge_y + WIRE_SEARCH_OUT_PT
        else:
            edge_y = r.y0
            y_lo, y_hi = edge_y - WIRE_SEARCH_OUT_PT, edge_y + WIRE_SEARCH_IN_PT
        x_lo, x_hi = r.x0, r.x1
        fallback = ((r.x0 + r.x1) / 2, edge_y)
    else:
        px_mid = (r.x0 + r.x1) / 2
        if px_mid >= cx_dcu:
            edge_x = r.x1
            x_lo, x_hi = edge_x - WIRE_SEARCH_IN_PT, edge_x + WIRE_SEARCH_OUT_PT
        else:
            edge_x = r.x0
            x_lo, x_hi = edge_x - WIRE_SEARCH_OUT_PT, edge_x + WIRE_SEARCH_IN_PT
        y_lo, y_hi = r.y0, r.y1
        fallback = (edge_x, (r.y0 + r.y1) / 2)
    return x_lo, x_hi, y_lo, y_hi, fallback


def filter_has_external_wire(
    numbered: list[dict],
    graph: dict,
    pin_wire_nodes: dict,
    interface_name: str,
    connector_xcode: str,
    ecu_rect: fitz.Rect,
    pdf_stem: str,
) -> list[PinTask]:
    """Vector-layer pre-filter.

    For each pin, sweep a rectangle on its outward-facing edge that extends
    WIRE_SEARCH_OUT_PT outward / WIRE_SEARCH_IN_PT inward and is clamped to
    the pin's short-edge width along the tangent. If any graph node falls in
    that rect, keep the pin and use the node closest to the edge midpoint as
    the L1 anchor. The narrow ±0.5pt key-by-key match this used to do missed
    ~10 real pins on sheet4 (X503_2, X208_2/3, X305_4, X513_1, X207_1/2…)
    where the wire vertex sat 0.81-3.08pt outside the pin polygon.
    """
    out: list[PinTask] = []
    empty: list[str] = []
    kept: list[str] = []
    for n in numbered:
        p = n["pin_obj"]
        x_lo, x_hi, y_lo, y_hi, fallback = _pin_external_search_rect(p, ecu_rect)
        hit_key: Optional[tuple[float, float]] = None
        best_d2 = float("inf")
        fx, fy = fallback
        for (gx, gy) in graph:
            if x_lo <= gx <= x_hi and y_lo <= gy <= y_hi:
                d2 = (gx - fx) ** 2 + (gy - fy) ** 2
                if d2 < best_d2:
                    hit_key = (gx, gy)
                    best_d2 = d2
        pin_id = f"{connector_xcode}_{n['pin_number']}"
        if hit_key is None:
            empty.append(pin_id)
            continue
        kept.append(pin_id)
        anchor = (float(hit_key[0]), float(hit_key[1]))
        out.append(PinTask(
            pdf_stem=pdf_stem,
            interface=interface_name,
            connector=pin_id,
            pin_rect_pdf=(p["rect"].x0, p["rect"].y0, p["rect"].x1, p["rect"].y1),
            anchor_xy_pdf=anchor,
            pin_label_text=n["pin_label_text"],
            l0_warnings=[],
        ))
    logger.info("[L0/empty_pin] xcode=%s interface=%r total=%d  non_empty=%d %s  empty=%d %s",
                connector_xcode, interface_name, len(numbered),
                len(kept), kept, len(empty), empty)
    return out


def _find_connector_boxes(page: fitz.Page, ecu_rect: fitz.Rect) -> list[fitz.Rect]:
    """Stroked rectangles inside ecu_rect that look like connector boxes.

    Filter rule:
      - rectangle must be fully inside ecu_rect (±1pt slack)
      - width >= 20pt and height >= 15pt (skip pin glyphs / tiny strokes)
      - skip the rectangle if it is essentially the whole ECU frame
        (w >= 85% of ecu_rect.width AND h >= 85% of ecu_rect.height)
    """
    rects: list[fitz.Rect] = []
    for d in page.get_drawings():
        for item in d.get("items", []):
            if item[0] != "re":
                continue
            r = item[1]
            if not isinstance(r, fitz.Rect):
                r = fitz.Rect(r)
            if not (ecu_rect.x0 - 1 <= r.x0 and r.x1 <= ecu_rect.x1 + 1
                    and ecu_rect.y0 - 1 <= r.y0 and r.y1 <= ecu_rect.y1 + 1):
                continue
            w, h = r.width, r.height
            if w < 20 or h < 15:
                continue
            if (w >= ecu_rect.width * 0.85
                    and h >= ecu_rect.height * 0.85):
                continue
            rects.append(r)
    return rects


def _box_for_band(band: dict, boxes: list[fitz.Rect]) -> Optional[fitz.Rect]:
    """Return the smallest box (from `boxes`) that encloses every pin in band,
    or None if no such box exists."""
    pin_centres = [_pin_center(p) for p in band["pins"]]
    best: Optional[fitz.Rect] = None
    for box in boxes:
        if all(box.x0 - 1 <= cx <= box.x1 + 1
               and box.y0 - 1 <= cy <= box.y1 + 1
               for cx, cy in pin_centres):
            if best is None or (box.width * box.height
                                 < best.width * best.height):
                best = box
    return best


def _outside_group_label(box: fitz.Rect, ecu_rect: fitz.Rect,
                           labels: list[dict],
                           other_boxes: list[fitz.Rect]) -> Optional[dict]:
    """Pick the Bold interface label nearest to `box` that lies outside `box`
    (and outside every other connector box). Returns the label dict (from
    find_interface_labels) of the orthogonally-closest hit in any of 4
    directions, or None if nothing qualifies.

    Direction rule: a label on the right/left must have its centre within
    BOX_OUTSIDE_PARALLEL_SLACK of box's vertical span; a label above/below
    must lie within the slack of box's horizontal span. Ortho distance is
    capped at BOX_OUTSIDE_ORTHO_PT.
    """
    best = None
    best_ortho = float("inf")
    for lb in labels:
        r = lb["rect"]
        sx0, sy0, sx1, sy1 = r.x0, r.y0, r.x1, r.y1
        cx, cy = lb["xy"]
        # skip labels inside the band's own box
        if (box.x0 - 0.5 <= sx0 and sx1 <= box.x1 + 0.5
                and box.y0 - 0.5 <= sy0 and sy1 <= box.y1 + 0.5):
            continue
        # skip labels that belong to a sibling box (another connector's
        # internal sub-label)
        in_other = False
        for ob in other_boxes:
            if (ob.x0 - 0.5 <= sx0 and sx1 <= ob.x1 + 0.5
                    and ob.y0 - 0.5 <= sy0 and sy1 <= ob.y1 + 0.5):
                in_other = True
                break
        if in_other:
            continue
        slack = BOX_OUTSIDE_PARALLEL_SLACK
        radius = BOX_OUTSIDE_ORTHO_PT
        if cx > box.x1 and (cx - box.x1) <= radius \
                and box.y0 - slack <= cy <= box.y1 + slack:
            ortho = cx - box.x1
        elif cx < box.x0 and (box.x0 - cx) <= radius \
                and box.y0 - slack <= cy <= box.y1 + slack:
            ortho = box.x0 - cx
        elif cy < box.y0 and (box.y0 - cy) <= radius \
                and box.x0 - slack <= cx <= box.x1 + slack:
            ortho = box.y0 - cy
        elif cy > box.y1 and (cy - box.y1) <= radius \
                and box.x0 - slack <= cx <= box.x1 + slack:
            ortho = cy - box.y1
        else:
            continue
        if ortho < best_ortho:
            best_ortho = ortho
            best = lb
    return best


def _discover_one_ecu(
    page: fitz.Page,
    pdf_stem: str,
    ecu_keyword: str,
    ecu_display: str,
    ecu_rect: fitz.Rect,
    pins: list[dict],
    graph: dict,
    pin_wire_nodes: dict,
) -> list[PinTask]:
    raw_labels = find_interface_labels(page, ecu_rect, ecu_keyword=ecu_keyword)

    # NEW: for any connector whose pins are enclosed in a stroked box, the
    # group-level interface name typically sits OUTSIDE the box (e.g. X302's
    # "D-Bus *3" or X304's "Illumination *4"). Inject those as extra label
    # candidates anchored to the band's pin-1 so resolve_pin_groups claims
    # them at distance ~0 — outranking any sub-label trapped inside the box.
    # Original find_interface_labels output is kept unchanged so the existing
    # in-frame search continues to work for connectors without a box.
    boxes = _find_connector_boxes(page, ecu_rect)
    if boxes:
        # Snapshot of the original labels — keep _outside_group_label blind to
        # whatever we are about to inject below, otherwise an injected label
        # (anchored to band A's pin-1) can be picked as the "closest outside"
        # for band B too.
        labels_snapshot = list(raw_labels)
        to_inject: list[dict] = []
        to_remove_ids: set[int] = set()
        bands = _build_connector_bands(page, ecu_rect, pins)
        for band in bands:
            box = _box_for_band(band, boxes)
            if box is None:
                continue
            others = [b for b in boxes if b is not box]
            outside = _outside_group_label(box, ecu_rect, labels_snapshot, others)
            if outside is None:
                continue
            anchor_cx = band["anchor"]["cx"]
            anchor_cy = band["anchor"]["cy"]
            to_inject.append({
                "text": outside["text"],
                "xy": (anchor_cx, anchor_cy),
                "rect": outside["rect"],
            })
            # Mark the original far-away label for removal so resolve_pin_groups
            # cannot re-claim it for a sibling band (e.g. X308's outside "D-Bus
            # (iS)" was bleeding over to X309 at 88pt, wrongly blacklisting it).
            to_remove_ids.add(id(outside))
            logger.info("[L0/box_outside] band=%s box=(%.1f,%.1f,%.1f,%.1f) "
                        "-> group_label=%r",
                        band["connector_xcode"], box.x0, box.y0, box.x1, box.y1,
                        outside["text"])
        if to_remove_ids:
            raw_labels = [lb for lb in raw_labels if id(lb) not in to_remove_ids]
        raw_labels.extend(to_inject)
    dbus_labels = [lb for lb in raw_labels if DBUS_RE.search(lb["text"])]
    labels = filter_non_dbus(raw_labels)
    # No early-return when labels is empty: resolve_pin_groups produces
    # marker groups (interface="") for every band so L1/L3 still runs.
    # The interface column is left blank in the output (like the index column).
    # D-Bus is the only hard discard — its label is dropped here AND its
    # corresponding band is blacklisted inside resolve_pin_groups so L1/L3
    # never runs on a D-Bus connector either.
    groups = resolve_pin_groups(
        page, ecu_rect, labels, pins, dbus_labels=dbus_labels,
    )
    out: list[PinTask] = []
    for g in groups:
        try:
            numbered = number_pins(page, g)
        except PinNumberingError:
            continue
        clean_iface = re.sub(r"\s*\*\d+\s*$", "", g["interface"]).strip()
        if not clean_iface and numbered:
            clean_iface = f"{g['connector_xcode']}_{numbered[0]['pin_number']}"
        tasks = filter_has_external_wire(
            numbered, graph, pin_wire_nodes,
            interface_name=clean_iface,
            connector_xcode=g["connector_xcode"],
            ecu_rect=ecu_rect,
            pdf_stem=pdf_stem,
        )
        for t in tasks:
            t.ecu_keyword = ecu_keyword
            t.ecu_display = ecu_display
        out.extend(tasks)
    return out


def discover(page: fitz.Page, pdf_stem: str) -> list[PinTask]:
    """End-to-end L0: page -> list[PinTask] across all ECU_KEYWORDS."""
    pins, graph, pin_wire_nodes, _non_wire_nodes = build_pins_and_graph(page)
    logger.info("[L0/find_ecu] pdf=%s scanning %d keywords: %s",
                pdf_stem, len(ECU_KEYWORDS), list(ECU_KEYWORDS))
    out: list[PinTask] = []
    hit_kws: list[str] = []
    for kw in ECU_KEYWORDS:
        rect = locate_ecu_frame(page, kw)
        if rect is None:
            logger.info("[L0/find_ecu] keyword=%r -> MISS", kw)
            continue
        display = _extract_ecu_display_text(page, kw, rect)
        hit_kws.append(kw)
        logger.info("[L0/find_ecu] keyword=%r -> HIT  display=%r  rect=(%.1f,%.1f,%.1f,%.1f)",
                    kw, display, rect.x0, rect.y0, rect.x1, rect.y1)
        out.extend(_discover_one_ecu(
            page, pdf_stem, kw, display, rect,
            pins, graph, pin_wire_nodes,
        ))
    logger.info("[L0/find_ecu] summary pdf=%s hits=%s -> %d PinTask(s)",
                pdf_stem, hit_kws, len(out))
    return out
