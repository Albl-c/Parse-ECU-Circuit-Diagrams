"""Multi-ECU L0: locate_ecu_frame + _extract_ecu_display_text on a PuMu fixture."""
import os
from pathlib import Path

import fitz
import pytest

from core.pipeline.l0_discovery import (
    DCU_KEYWORD,
    ECU_KEYWORDS,
    _extract_ecu_display_text,
    discover,
    locate_dcu,
    locate_ecu_frame,
)


MULTI_ECU_PDF = os.environ.get("WIRING_MULTI_ECU_PDF", "")

pytestmark = pytest.mark.skipif(
    not (MULTI_ECU_PDF and Path(MULTI_ECU_PDF).is_file()),
    reason="set WIRING_MULTI_ECU_PDF=/path/to/multi_ecu_wiring.pdf "
           "(must contain DCU + PuMu frames) to enable multi-ECU L0 tests",
)


@pytest.fixture(scope="module")
def md70_page():
    doc = fitz.open(MULTI_ECU_PDF)
    return doc[0]


def test_ecu_keywords_includes_dcu_and_pumu():
    assert "DCU" in ECU_KEYWORDS
    assert "PuMu" in ECU_KEYWORDS


def test_locate_dcu_shim_equivalent_to_locate_ecu_frame(md70_page):
    a = locate_dcu(md70_page)
    b = locate_ecu_frame(md70_page, DCU_KEYWORD)
    assert (a is None and b is None) or (a == b)


def test_locate_ecu_frame_pumu_returns_subpage_rect(md70_page):
    rect = locate_ecu_frame(md70_page, "PuMu")
    assert rect is not None, "PuMu frame not located in fixture"
    area = (rect.x1 - rect.x0) * (rect.y1 - rect.y0)
    page_area = md70_page.rect.width * md70_page.rect.height
    assert area < 0.5 * page_area, f"PuMu rect too large: {area} vs page {page_area}"


def test_extract_ecu_display_text_pumu_has_bracket(md70_page):
    rect = locate_ecu_frame(md70_page, "PuMu")
    txt = _extract_ecu_display_text(md70_page, "PuMu", rect)
    assert txt.startswith("PuMu"), f"got {txt!r}"
    assert "(" in txt and ")" in txt, f"PuMu display should include bracket: {txt!r}"


def test_extract_ecu_display_text_dcu_no_bracket(md70_page):
    rect = locate_ecu_frame(md70_page, "DCU")
    if rect is None:
        pytest.skip("DCU not present in this multi-ECU fixture")
    txt = _extract_ecu_display_text(md70_page, "DCU", rect)
    assert txt == "DCU", f"DCU should not pick up a spurious bracket: {txt!r}"


def test_discover_stamps_ecu_display_on_tasks(md70_page):
    tasks = discover(md70_page, pdf_stem="1_multi_ecu")
    assert tasks, "no tasks discovered"
    displays = {t.ecu_display for t in tasks}
    assert any(d.startswith("PuMu") for d in displays), \
        f"no PuMu task found, displays={displays}"
