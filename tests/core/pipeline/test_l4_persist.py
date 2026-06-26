"""L4 persistence — csv row format, trace json shape, v13 schema PDF json."""
import csv
import json
from pathlib import Path

import core.pipeline.l4_persist as l4_persist
from core.pipeline.l4_persist import (
    append_summary_row, write_trace, write_pdf_json,
)
from core.pipeline.types import Endpoint, L1Result, PinTask, Verdict


def _t(connector="X305_3"):
    return PinTask(pdf_stem="pdfA", interface="Heater",
                   connector=connector, pin_rect_pdf=(0, 0, 1, 1),
                   anchor_xy_pdf=(10, 20), pin_label_text="1")


def _l1():
    ep = Endpoint(kind="pin", pin_id=42, xy=(100, 200), path_length_pt=15)
    return L1Result(device_type="Double Flap Heater", terminal="+",
                    confidence="high", endpoint=ep, start_degree=1,
                    crop_path=Path("/tmp/x.png"))


def test_summary_row_header_and_format(tmp_path):
    csv_path = tmp_path / "summary.csv"
    v = Verdict(source="l1", connected=True, device_type="Double Flap Heater")
    append_summary_row(csv_path, _t(), v, status="connected")
    rows = list(csv.reader(csv_path.open()))
    assert rows[0] == ["pdf", "interface", "connector", "device_type", "source", "status"]
    assert rows[1] == ["pdfA", "Heater", "X305_3", "Double Flap Heater", "l1", "connected"]


def test_summary_row_appends_without_duplicate_header(tmp_path):
    csv_path = tmp_path / "summary.csv"
    v = Verdict(source="l1", connected=True, device_type="A")
    append_summary_row(csv_path, _t("X305_3"), v, status="connected")
    append_summary_row(csv_path, _t("X305_4"), v, status="connected")
    rows = list(csv.reader(csv_path.open()))
    assert len(rows) == 3
    assert rows[0][0] == "pdf"


def test_write_trace_creates_nested_dir_and_json(tmp_path):
    v = Verdict(source="l3", connected=True, device_type="X", reason="r")
    out = write_trace(
        out_dir=tmp_path, task=_t(), l1=_l1(),
        triggered_rules=["R2_endpoint_contains_xcode"],
        l3_turns=[{"turn": 0, "tool": "mark_connected"}],
        verdict=v,
    )
    assert out.exists()
    data = json.loads(out.read_text())
    assert data["pin_id"] == "X305_3"
    assert data["interface"] == "Heater"
    assert data["l1"]["metrics"]["endpoint_kind"] == "pin"
    assert data["l2"]["triggered_rules"] == ["R2_endpoint_contains_xcode"]
    assert data["l3"]["turns"] == [{"turn": 0, "tool": "mark_connected"}]
    assert data["final_verdict"]["device_type"] == "X"


def test_write_pdf_json_v13_schema(tmp_path, monkeypatch):
    # index 走 polarion 真表查询；本测试只验 schema 形状，隔离掉真实
    # mapping/.cache 命中（否则 X305_3/Heater 会返回机器上的真值如 "2"）。
    monkeypatch.setattr(l4_persist, "_polarion_lookup", lambda *a, **k: "")
    verdicts = [
        (_t("X305_3"), Verdict(source="l1", connected=True, device_type="Double Flap Heater")),
        (_t("X305_4"), Verdict(source="l3", connected=True, device_type="Double Flap Heater")),
        (_t("X310_5"), Verdict(source="l3", connected=False, device_type=None, reason="empty")),
    ]
    out = write_pdf_json(tmp_path, "pdfA", verdicts)
    data = json.loads(out.read_text())
    assert "interfaces" in data
    keys = [(r["interface"], r["connector"]) for r in data["interfaces"]]
    assert ("Heater", "X305_3") in keys
    assert ("Heater", "X310_5") not in keys
    for r in data["interfaces"]:
        assert set(r.keys()) == {"ecu_type", "interface", "device_type",
                                  "connector", "index"}
        assert r["ecu_type"] == "DCU"
        assert r["index"] == ""
