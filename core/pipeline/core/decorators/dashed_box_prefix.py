"""Decorator: prepend the dashed-box title to device_type for pins inside it.

Schematics group related symbols inside dashed rectangles whose top-left
carries the module title (e.g. "RC top light"). When a pin's wire endpoint
lands inside such a box, the device label alone ("primary light") is
ambiguous; the verdict reads better as "RC top light primary light".

Guard layers (cheap to expensive):
    1. verdict.connected and verdict.device_type non-empty
    2. l1 endpoint xy known
    3. page has at least one non-empty dashed rect (cached per page)
    4. endpoint contained in some dashed rect
    5. that rect has a title span (size >= TITLE_MIN_FONT_SIZE) AND
       at least MIN_INNER_LABELS smaller (< TITLE_MIN_FONT_SIZE) text spans
       inside it — i.e. it actually groups a module cluster, not just a
       lone titled box.
"""
from __future__ import annotations

from dataclasses import replace

import fitz

from core.pipeline.core.decorators import register
from core.pipeline.types import (
    Context, L1Result, PinTask, Verdict,
)


CACHE_KEY = "dashed_boxes_idx"
TITLE_MIN_FONT_SIZE = 8.0
MIN_INNER_LABELS = 1
MIN_BOX_SIDE_PT = 10.0


def _is_dashed(d) -> bool:
    dashes = (d.get("dashes") or "").strip()
    return dashes not in ("", "[] 0", "[]0")


def _is_axis_aligned_closed_rect(d) -> bool:
    """True only if the path's actual geometry is a closed axis-aligned
    rectangle. PyMuPDF's d['rect'] is the AABB of the entire path — a long
    open polyline (e.g. PDF 11's 'condenser fan' annotation line) produces
    a giant rect that visually doesn't exist. We need to read the items."""
    items = d.get("items") or []
    if not items:
        return False
    # PDF can emit a single 're' op for a rectangle.
    if len(items) == 1 and items[0][0] == "re":
        return True
    # Otherwise expect 4 (or 5, allowing an explicit closing segment) line
    # segments, no curves, every segment axis-aligned, path closed.
    if not (4 <= len(items) <= 5):
        return False
    if any(it[0] != "l" for it in items):
        return False
    for it in items:
        p0, p1 = it[1], it[2]
        if abs(p0.x - p1.x) > 0.5 and abs(p0.y - p1.y) > 0.5:
            return False
    start = items[0][1]
    end = items[-1][2]
    closed = bool(d.get("closePath")) or (
        abs(start.x - end.x) < 0.5 and abs(start.y - end.y) < 0.5
    )
    return closed


def _rect_of(d):
    if not _is_axis_aligned_closed_rect(d):
        return None
    r = d.get("rect")
    if r is None:
        return None
    if r.width < MIN_BOX_SIDE_PT or r.height < MIN_BOX_SIDE_PT:
        return None
    return r


def _build_dashed_index(page) -> list[dict]:
    """Return [{rect, title, inner_label_count}] for every qualifying box."""
    text_dict = page.get_text("dict")
    spans: list[tuple[fitz.Rect, float, str]] = []
    for block in text_dict.get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                txt = (span.get("text") or "").strip()
                if not txt:
                    continue
                spans.append((fitz.Rect(span["bbox"]), float(span["size"]), txt))

    boxes: list[dict] = []
    for d in page.get_drawings():
        if not _is_dashed(d):
            continue
        rect = _rect_of(d)
        if rect is None:
            continue
        titles: list[tuple[float, float, str]] = []
        inner_labels = 0
        for sb, size, txt in spans:
            if not rect.contains(sb):
                continue
            if size >= TITLE_MIN_FONT_SIZE:
                titles.append((sb.y0, -size, txt))
            else:
                inner_labels += 1
        if not titles:
            continue
        titles.sort()
        boxes.append({
            "rect": rect,
            "title": titles[0][2].rstrip(" -–—:|/\\"),
            "inner_label_count": inner_labels,
        })
    return boxes


class DashedBoxPrefix:
    name = "dashed_box_prefix"

    def apply(self, verdict: Verdict, ctx: Context,
              task: PinTask, l1: L1Result) -> Verdict:
        if not verdict.connected or not verdict.device_type:
            return verdict
        if l1 is None or l1.endpoint is None or l1.endpoint.xy is None:
            return verdict

        boxes = ctx.cache.get(CACHE_KEY)
        if boxes is None:
            boxes = _build_dashed_index(ctx.page)
            ctx.cache[CACHE_KEY] = boxes
        if not boxes:
            return verdict

        pt = fitz.Point(l1.endpoint.xy)
        containing = [b for b in boxes if b["rect"].contains(pt)]
        if not containing:
            return verdict
        containing.sort(key=lambda b: b["rect"].width * b["rect"].height)
        box = containing[0]

        if box["inner_label_count"] < MIN_INNER_LABELS:
            return verdict

        prefix = box["title"]
        if verdict.device_type.startswith(prefix):
            return verdict

        new_device = f"{prefix} {verdict.device_type}"
        suffix = f" |decorator:{self.name}(title={prefix!r})"
        new_reason = (verdict.reason or "") + suffix
        return replace(verdict, device_type=new_device, reason=new_reason)


register(DashedBoxPrefix)
