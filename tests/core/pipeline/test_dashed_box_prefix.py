"""Unit tests for the dashed_box_prefix verdict decorator."""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import fitz
import pytest

from core.pipeline.core.decorators.dashed_box_prefix import (
    CACHE_KEY, DashedBoxPrefix,
)
from core.pipeline.types import (
    Context, Endpoint, L1Result, PinTask, Verdict,
)


def _mk_ctx(page) -> Context:
    return Context(
        pdf_path=Path("/dev/null"), png_path=None, out_dir=Path("/tmp"),
        pdf_stem="t", page=page,
    )


def _mk_task() -> PinTask:
    return PinTask(
        pdf_stem="t", interface="LIN_1", connector="X304_5",
        pin_rect_pdf=(0, 0, 1, 1), anchor_xy_pdf=(0.5, 0.5),
        pin_label_text="5",
    )


def _mk_l1(xy, device_type="primary light") -> L1Result:
    return L1Result(
        device_type=device_type, terminal="+", confidence="high",
        endpoint=Endpoint(kind="pin", pin_id=None, xy=xy, path_length_pt=10.0),
        start_degree=1, crop_path=None,
    )


def _mk_verdict(connected=True, device_type="primary light") -> Verdict:
    return Verdict(source="l1", connected=connected,
                   device_type=device_type, reason=None)


def _fake_page(drawings, text_blocks):
    page = MagicMock()
    page.get_drawings.return_value = drawings
    page.get_text.return_value = {"blocks": text_blocks}
    return page


def _drawing(rect, dashes="[ 2.16 2.16 ] 0", items=None, closePath=True):
    r = fitz.Rect(*rect)
    if items is None:
        items = [
            ("l", fitz.Point(r.x0, r.y0), fitz.Point(r.x1, r.y0)),
            ("l", fitz.Point(r.x1, r.y0), fitz.Point(r.x1, r.y1)),
            ("l", fitz.Point(r.x1, r.y1), fitz.Point(r.x0, r.y1)),
            ("l", fitz.Point(r.x0, r.y1), fitz.Point(r.x0, r.y0)),
        ]
    return {"dashes": dashes, "rect": r, "items": items,
            "closePath": closePath}


def _span(bbox, size, text):
    return {"bbox": bbox, "size": size, "text": text}


def _block(spans):
    return {"lines": [{"spans": spans}]}


# --------------------------------------------------------------------------


def test_happy_path_prepends_title():
    rect = (829.1, 186.5, 956.7, 281.5)
    page = _fake_page(
        drawings=[_drawing(rect)],
        text_blocks=[_block([
            _span((833.2, 190.5, 900.0, 200.5), 10.0, "RC top light"),
            _span((835.0, 210.0, 880.0, 216.0), 6.0, "primary light"),
            _span((835.0, 230.0, 890.0, 236.0), 6.0, "secondary light"),
        ])],
    )
    ctx = _mk_ctx(page)
    task = _mk_task()
    l1 = _mk_l1(xy=(890.0, 220.0))
    v = _mk_verdict()

    out = DashedBoxPrefix().apply(v, ctx, task, l1)

    assert out.device_type == "RC top light primary light"
    assert "dashed_box_prefix" in (out.reason or "")
    assert ctx.cache[CACHE_KEY], "page index should be cached"


def test_endpoint_outside_box_no_change():
    rect = (829.1, 186.5, 956.7, 281.5)
    page = _fake_page(
        drawings=[_drawing(rect)],
        text_blocks=[_block([
            _span((833.2, 190.5, 900.0, 200.5), 10.0, "RC top light"),
            _span((835.0, 210.0, 880.0, 216.0), 6.0, "primary light"),
        ])],
    )
    ctx = _mk_ctx(page)
    l1 = _mk_l1(xy=(100.0, 100.0))
    v = _mk_verdict()

    out = DashedBoxPrefix().apply(v, ctx, _mk_task(), l1)

    assert out.device_type == "primary light"
    assert out is v or out.reason == v.reason


def test_no_dashed_boxes_no_change():
    page = _fake_page(
        drawings=[{"dashes": "", "rect": fitz.Rect(0, 0, 100, 100)}],
        text_blocks=[],
    )
    ctx = _mk_ctx(page)
    l1 = _mk_l1(xy=(50.0, 50.0))
    v = _mk_verdict()

    out = DashedBoxPrefix().apply(v, ctx, _mk_task(), l1)

    assert out.device_type == "primary light"


def test_not_connected_or_empty_device_short_circuit():
    page = _fake_page(drawings=[], text_blocks=[])
    ctx = _mk_ctx(page)
    l1 = _mk_l1(xy=(50.0, 50.0))

    v_disconnected = _mk_verdict(connected=False)
    out1 = DashedBoxPrefix().apply(v_disconnected, ctx, _mk_task(), l1)
    assert out1 is v_disconnected

    v_no_device = Verdict(source="l1", connected=True,
                          device_type=None, reason=None)
    out2 = DashedBoxPrefix().apply(v_no_device, ctx, _mk_task(), l1)
    assert out2 is v_no_device

    # also verify we never even built the cache for these short-circuits
    assert CACHE_KEY not in ctx.cache


def test_box_without_inner_label_skipped():
    """Titled dashed box with no smaller labels inside is not a module cluster."""
    rect = (200.0, 200.0, 400.0, 400.0)
    page = _fake_page(
        drawings=[_drawing(rect)],
        text_blocks=[_block([
            _span((210.0, 205.0, 350.0, 215.0), 10.0, "Page Title"),
        ])],
    )
    ctx = _mk_ctx(page)
    l1 = _mk_l1(xy=(300.0, 300.0))
    v = _mk_verdict()

    out = DashedBoxPrefix().apply(v, ctx, _mk_task(), l1)

    assert out.device_type == "primary light"


def test_open_polyline_phantom_rect_skipped():
    """PDF 11's 'condenser fan' annotation is an open L-shape polyline whose
    AABB happens to span 40% of the page. Decorator must NOT prefix from it."""
    items = [
        ("l", fitz.Point(232.2, 137.4), fitz.Point(1452.6, 137.4)),
        ("l", fitz.Point(1452.6, 137.4), fitz.Point(1452.6, 1076.7)),
        ("l", fitz.Point(1452.6, 1076.7), fitz.Point(1827.6, 1076.7)),
        ("l", fitz.Point(1827.6, 1076.7), fitz.Point(1827.6, 1465.3)),
        ("l", fitz.Point(1827.6, 1465.3), fitz.Point(2118.9, 1465.3)),
    ]
    rect = (232.2, 137.4, 2118.9, 1465.3)
    page = _fake_page(
        drawings=[_drawing(rect, items=items, closePath=False)],
        text_blocks=[_block([
            _span((250.0, 145.0, 400.0, 155.0), 10.0, "condenser fan"),
            _span((260.0, 170.0, 320.0, 176.0), 6.0, "label-a"),
        ])],
    )
    ctx = _mk_ctx(page)
    l1 = _mk_l1(xy=(1879.5, 378.5))  # the real DCU X304_1 endpoint
    v = _mk_verdict()

    out = DashedBoxPrefix().apply(v, ctx, _mk_task(), l1)

    assert out.device_type == "primary light"
    assert "dashed_box_prefix" not in (out.reason or "")


def test_path_with_bezier_skipped():
    """Curved or rounded paths are decorations, not module containers."""
    items = [
        ("l", fitz.Point(100, 100), fitz.Point(200, 100)),
        ("c", fitz.Point(200, 100), fitz.Point(210, 100),
              fitz.Point(220, 110), fitz.Point(220, 120)),
        ("l", fitz.Point(220, 120), fitz.Point(100, 120)),
        ("l", fitz.Point(100, 120), fitz.Point(100, 100)),
    ]
    rect = (100, 100, 220, 120)
    page = _fake_page(
        drawings=[_drawing(rect, items=items, closePath=True)],
        text_blocks=[_block([
            _span((105, 102, 150, 110), 10.0, "Module"),
            _span((105, 113, 140, 118), 6.0, "inner"),
        ])],
    )
    ctx = _mk_ctx(page)
    l1 = _mk_l1(xy=(160, 110))
    v = _mk_verdict()

    out = DashedBoxPrefix().apply(v, ctx, _mk_task(), l1)

    assert out.device_type == "primary light"


def test_re_op_single_rectangle_kept():
    """Single 're' op (PDF native rectangle operator) is a real box."""
    rect = (300, 300, 500, 500)
    items = [("re", fitz.Rect(*rect), 1)]
    page = _fake_page(
        drawings=[_drawing(rect, items=items, closePath=True)],
        text_blocks=[_block([
            _span((305, 305, 400, 315), 10.0, "RC top light"),
            _span((310, 330, 380, 336), 6.0, "primary light"),
        ])],
    )
    ctx = _mk_ctx(page)
    l1 = _mk_l1(xy=(400, 400))
    v = _mk_verdict()

    out = DashedBoxPrefix().apply(v, ctx, _mk_task(), l1)

    assert out.device_type == "RC top light primary light"


def test_idempotent_when_prefix_already_present():
    rect = (829.1, 186.5, 956.7, 281.5)
    page = _fake_page(
        drawings=[_drawing(rect)],
        text_blocks=[_block([
            _span((833.2, 190.5, 900.0, 200.5), 10.0, "RC top light"),
            _span((835.0, 210.0, 880.0, 216.0), 6.0, "primary light"),
        ])],
    )
    ctx = _mk_ctx(page)
    l1 = _mk_l1(xy=(890.0, 220.0), device_type="RC top light primary light")
    v = _mk_verdict(device_type="RC top light primary light")

    out = DashedBoxPrefix().apply(v, ctx, _mk_task(), l1)

    assert out.device_type == "RC top light primary light"
