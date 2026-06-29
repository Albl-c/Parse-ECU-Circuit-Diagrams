"""L0 discovery — DCU bbox, interface labels, non-DBus filter."""
import os
from pathlib import Path

import fitz
import pytest

from core.pipeline.core.vector_trace import build_pins_and_graph
from core.pipeline.l0_discovery import (
    PinNumberingError,
    discover,
    filter_has_external_wire,
    filter_non_dbus,
    find_interface_labels,
    locate_dcu,
    number_pins,
    resolve_pin_groups,
)


_PDF_ENV = os.environ.get("WIRING_TEST_PDF", "")
PDF_FIXTURE = Path(_PDF_ENV) if _PDF_ENV else None


@pytest.fixture(scope="module")
def page():
    if PDF_FIXTURE is None or not PDF_FIXTURE.is_file():
        pytest.skip(
            "set WIRING_TEST_PDF=/path/to/dcu_wiring.pdf to enable real-PDF L0 tests"
        )
    doc = fitz.open(str(PDF_FIXTURE))
    return doc[0]


def test_locate_dcu_returns_top_right_rect(page):
    rect = locate_dcu(page)
    assert rect is not None, "DCU not located in PDF 1"
    page_w, page_h = page.rect.width, page.rect.height
    cx = (rect.x0 + rect.x1) / 2
    cy = (rect.y0 + rect.y1) / 2
    assert cx > page_w / 2, f"DCU center x={cx} not on right half"
    assert cy < page_h / 2, f"DCU center y={cy} not on top half"


def test_find_interface_labels_includes_known_names(page):
    rect = locate_dcu(page)
    labels = find_interface_labels(page, rect)
    label_texts = {lb["text"] for lb in labels}
    assert any("Heater" in t for t in label_texts), f"missing Heater: {label_texts}"
    assert any("Illumination" in t for t in label_texts), f"missing Illumination: {label_texts}"


def test_filter_non_dbus_drops_dbus_variants():
    labels = [
        {"text": "Heater", "xy": (0, 0)},
        {"text": "D_Bus", "xy": (0, 0)},
        {"text": "d-bus rear", "xy": (0, 0)},
        {"text": "DBus_main", "xy": (0, 0)},
        {"text": "Illumination", "xy": (0, 0)},
    ]
    kept = filter_non_dbus(labels)
    texts = {lb["text"] for lb in kept}
    assert texts == {"Heater", "Illumination"}


def test_resolve_pin_groups_picks_closest_xcode_column(page):
    rect = locate_dcu(page)
    labels = filter_non_dbus(find_interface_labels(page, rect))
    pins, _, _, _ = build_pins_and_graph(page)
    groups = resolve_pin_groups(page, rect, labels, pins)
    assert len(groups) >= 3
    xcodes = {g["connector_xcode"] for g in groups}
    assert xcodes & {"X304", "X305", "X309", "X310"}, f"unexpected xcodes: {xcodes}"


def test_number_pins_with_explicit_one(page):
    """v13 rule 1: pin labeled '1' anchors numbering, others count outward (incl. empty)."""
    rect = locate_dcu(page)
    labels = filter_non_dbus(find_interface_labels(page, rect))
    pins, _, _, _ = build_pins_and_graph(page)
    groups = resolve_pin_groups(page, rect, labels, pins)
    x305 = next((g for g in groups if g["connector_xcode"] == "X305"), None)
    assert x305 is not None, f"X305 missing from groups: " \
        f"{[g['connector_xcode'] for g in groups]}"
    numbered = number_pins(page, x305)
    assert numbered[0]["pin_label_text"] == "1", \
        f"X305 head pin label_text={numbered[0]['pin_label_text']!r}"
    assert numbered[0]["pin_number"] == 1, \
        f"X305 head pin_number={numbered[0]['pin_number']}"
    assert len(numbered) == len(x305["pins"]), \
        f"X305 numbered={len(numbered)} pins={len(x305['pins'])} (must include empty pins)"
    nums = [n["pin_number"] for n in numbered]
    assert nums == list(range(1, len(nums) + 1)), \
        f"X305 numbering not contiguous from 1: {nums}"


def test_number_pins_raises_when_pin_one_in_middle(monkeypatch):
    """If pin '1' is neither head nor tail of the sorted column, raise (v13 rule 3)."""
    # Real fixtures never wedge pin '1' mid-column (every group in PDF 1 sorts
    # cleanly), so synthesize a 3-pin H-orient group with a stubbed label_map
    # that puts label '1' on the middle pin.
    def mk_pin(y, pid):
        return {"id": pid, "rect": fitz.Rect(100.0, y, 110.0, y + 5.0),
                "orient": "H"}
    top, mid, bot = mk_pin(10.0, 1), mk_pin(20.0, 2), mk_pin(30.0, 3)
    label_map = {1: None, 2: "1", 3: None}

    import core.pipeline.l0_discovery as l0
    monkeypatch.setattr(l0, "_build_pin_label_map",
                        lambda _page, _pins: label_map)
    faux = {"connector_xcode": "X_FAKE",
            "pins": [top, mid, bot], "_orient": "H"}
    with pytest.raises(PinNumberingError):
        l0.number_pins(None, faux)


def test_filter_external_wire_keeps_pin_with_subgrid_jitter():
    """Real bug: pin centre snaps to one grid cell, wire endpoint to the next.

    Pin polygon bbox (1233.12, 588.10, 1239.12, 612.08), orient=V, DCU centre
    is above the pin (DCU rect (1180, 200, 1420, 400)). Pin centre cx=1236.12
    snaps to 1236.0; the real wire endpoint sits at x=1236.47 which snaps to
    1236.5 — a different graph key. Old single-point lookup dropped this pin;
    edge-width sweep recovers it.
    """
    pin = {
        "rect": fitz.Rect(1233.12, 588.10, 1239.12, 612.08),
        "orient": "V",
        "wire_entries": [(1236.12, 612.08)],
    }
    numbered = [{
        "pin_number": 7,
        "pin_obj": pin,
        "pin_label_text": None,
    }]
    dcu_rect = fitz.Rect(1180.0, 200.0, 1420.0, 400.0)
    graph = {(1236.5, 612.0): {(1236.5, 699.5)}}

    tasks = filter_has_external_wire(
        numbered, graph, {}, interface_name="Heater",
        connector_xcode="X309", ecu_rect=dcu_rect, pdf_stem="fake",
    )
    assert len(tasks) == 1
    t = tasks[0]
    assert t.connector == "X309_7"
    ax, ay = t.anchor_xy_pdf
    assert ax == 1236.5 and ay == 612.0, f"anchor should snap to the hit key, got {t.anchor_xy_pdf}"


def test_filter_external_wire_drops_pin_with_empty_graph():
    """Same pin, but no graph node on or near the outward edge → dropped."""
    pin = {
        "rect": fitz.Rect(1233.12, 588.10, 1239.12, 612.08),
        "orient": "V",
        "wire_entries": [(1236.12, 612.08)],
    }
    numbered = [{"pin_number": 7, "pin_obj": pin, "pin_label_text": None}]
    dcu_rect = fitz.Rect(1180.0, 200.0, 1420.0, 400.0)
    # Neighbour pin's node sits well outside this pin's outward edge band.
    graph = {(1250.0, 612.0): {(1250.0, 699.5)}}

    tasks = filter_has_external_wire(
        numbered, graph, {}, interface_name="Heater",
        connector_xcode="X309", ecu_rect=dcu_rect, pdf_stem="fake",
    )
    assert tasks == []


def test_discover_returns_pin_tasks_with_v13_connector_format(page):
    """End-to-end L0: PinTasks with connector like 'X305_3' and an anchor xy."""
    tasks = discover(page, pdf_stem="1_test")
    assert len(tasks) > 0
    sample = tasks[0]
    assert sample.pdf_stem == "1_test"
    assert "_" in sample.connector
    assert sample.connector.split("_")[0].startswith("X")
    assert isinstance(sample.anchor_xy_pdf, tuple) and len(sample.anchor_xy_pdf) == 2
    assert sample.interface
