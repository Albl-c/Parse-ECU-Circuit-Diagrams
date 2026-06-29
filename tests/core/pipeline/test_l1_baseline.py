"""L1 baseline — orchestrates vector_trace + crop + opus into an L1Result."""
import os
from pathlib import Path
from unittest.mock import patch

import fitz
import pytest
from PIL import Image

from core.pipeline.l0_discovery import discover
from core.pipeline.l1_baseline import run_l1
from core.pipeline.types import Context


PDF = os.environ.get("WIRING_TEST_PDF", "")
PNG = os.environ.get("WIRING_TEST_PNG", "")

pytestmark = pytest.mark.skipif(
    not (PDF and Path(PDF).is_file() and PNG and Path(PNG).is_file()),
    reason="set WIRING_TEST_PDF / WIRING_TEST_PNG to a DCU wiring fixture "
           "to enable L1 baseline real-PDF tests",
)


@pytest.fixture
def ctx(tmp_path):
    doc = fitz.open(PDF)
    page = doc[0]
    png_img = Image.open(PNG).convert("RGB")
    scale = png_img.size[0] / page.rect.width
    return Context(
        pdf_path=Path(PDF), png_path=Path(PNG), out_dir=tmp_path,
        pdf_stem="1_test", page=page,
        png_img=png_img, scale_png_per_pt=scale, client=None,
    )


def test_run_l1_fills_metrics_and_writes_crop(ctx):
    tasks = discover(ctx.page, ctx.pdf_stem)
    assert tasks, "L0 produced no tasks for PDF 1"
    t = tasks[0]
    with patch("core.pipeline.l1_baseline.ask_llm",
               return_value={"device": "Foo Device", "terminal": "+",
                             "confidence": "high"}):
        l1 = run_l1(t, ctx)
    assert l1.device_type == "Foo Device"
    assert l1.terminal == "+"
    assert l1.confidence == "high"
    assert l1.metrics["endpoint_kind"] in ("pin", "non_wire", "dead_end", "none")
    assert l1.metrics["start_degree"] >= 0
    assert l1.crop_path is not None and l1.crop_path.exists()


def test_run_l1_skips_opus_when_endpoint_is_none(ctx):
    from core.pipeline.types import PinTask
    fake_task = PinTask(
        pdf_stem=ctx.pdf_stem, interface="Fake", connector="X999_1",
        pin_rect_pdf=(0, 0, 1, 1), anchor_xy_pdf=(99999, 99999),
        pin_label_text=None,
    )
    with patch("core.pipeline.l1_baseline.ask_llm") as m:
        l1 = run_l1(fake_task, ctx)
        assert m.call_count == 0
    assert l1.metrics["endpoint_kind"] == "none"
    assert l1.device_type is None
