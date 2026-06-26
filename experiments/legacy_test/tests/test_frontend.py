"""Frontend Flask app tests —— 全部用 tmp_path 注入隔离 result/archived 目录。"""
import json
import struct
import zlib
from pathlib import Path

import pytest

from frontend.app import create_app


FIXTURE = Path(__file__).parent.parent / "frontend" / "fixtures" / "eval_sample.json"


def _make_png(path: Path) -> None:
    """生成一个最小可解析的 1x1 PNG（避免引入 Pillow 依赖）。"""
    sig = b"\x89PNG\r\n\x1a\n"

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)  # 1x1 RGB
    raw = b"\x00\xff\x00\x00"  # filter byte + 1 red pixel
    idat = zlib.compress(raw)
    path.write_bytes(sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b""))


@pytest.fixture
def app(tmp_path):
    result_dir = tmp_path / "result"
    archived_dir = tmp_path / "archived"
    result_dir.mkdir()
    archived_dir.mkdir()
    app = create_app(result_dir=result_dir, archived_dir=archived_dir)
    app.config["TESTING"] = True
    return app


@pytest.fixture
def client(app):
    return app.test_client()


def test_index_returns_200(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"<html" in resp.data


def test_api_runs_empty_when_no_result(tmp_path):
    # result_dir 空 → []
    result_dir = tmp_path / "empty_result"
    result_dir.mkdir()
    app = create_app(result_dir=result_dir, archived_dir=tmp_path)
    client = app.test_client()
    resp = client.get("/api/runs")
    assert resp.status_code == 200
    assert resp.get_json() == []


def test_api_runs_lists_versions(tmp_path):
    result_dir = tmp_path / "result"
    run_dir = result_dir / "v1" / "20260101_000000"
    run_dir.mkdir(parents=True)
    (run_dir / "eval.json").write_text(FIXTURE.read_text(), encoding="utf-8")

    app = create_app(result_dir=result_dir, archived_dir=tmp_path)
    client = app.test_client()
    resp = client.get("/api/runs")
    assert resp.status_code == 200
    assert resp.get_json() == [{"version": "v1", "runs": ["20260101_000000"]}]


def test_api_eval_returns_json(tmp_path):
    result_dir = tmp_path / "result"
    run_dir = result_dir / "v1" / "20260101_000000"
    run_dir.mkdir(parents=True)
    fixture_data = json.loads(FIXTURE.read_text())
    (run_dir / "eval.json").write_text(json.dumps(fixture_data), encoding="utf-8")

    app = create_app(result_dir=result_dir, archived_dir=tmp_path)
    client = app.test_client()
    resp = client.get("/api/eval/v1/20260101_000000")
    assert resp.status_code == 200
    body = resp.get_json()
    assert body["prompt_version"] == fixture_data["prompt_version"]
    assert body["overall"]["f1"] == fixture_data["overall"]["f1"]
    assert len(body["images"]) == len(fixture_data["images"])


def test_api_eval_404_missing(client):
    resp = client.get("/api/eval/v9/xxx")
    assert resp.status_code == 404


def test_img_serves_file(tmp_path):
    archived_dir = tmp_path / "archived"
    archived_dir.mkdir()
    _make_png(archived_dir / "test.png")

    app = create_app(result_dir=tmp_path / "result", archived_dir=archived_dir)
    (tmp_path / "result").mkdir()
    client = app.test_client()

    resp = client.get("/img/test.png")
    assert resp.status_code == 200
    assert resp.content_type.startswith("image/png")


# ============ /crops 裁块预览（含遮挡链路） ============

def _make_crops_app(tmp_path):
    """造一份带 image/ image_masked/ output/ mask_specs/ 的 crops 子环境。"""
    crops_root = tmp_path / "crops"
    img = crops_root / "image"; img.mkdir(parents=True)
    masked = crops_root / "image_masked"; masked.mkdir()
    out = crops_root / "output"; out.mkdir()
    spec = crops_root / "mask_specs"; spec.mkdir()
    app = create_app(
        result_dir=tmp_path / "result",
        archived_dir=tmp_path / "archived",
        crops_image_dir=img,
        crops_masked_image_dir=masked,
        crops_result_dir=out,
        crops_spec_dir=spec,
    )
    (tmp_path / "result").mkdir(exist_ok=True)
    (tmp_path / "archived").mkdir(exist_ok=True)
    return app, img, masked, out, spec


def test_api_crops_no_masked_returns_null_url(tmp_path):
    app, img, _, _, _ = _make_crops_app(tmp_path)
    _make_png(img / "a.png")
    client = app.test_client()
    resp = client.get("/api/crops")
    assert resp.status_code == 200
    items = resp.get_json()
    assert len(items) == 1
    assert items[0]["name"] == "a"
    assert items[0]["image_url"] == "/crops/image/a.png"
    assert items[0]["masked_image_url"] is None
    assert items[0]["mask_rect_count"] == 0


def test_api_crops_with_masked_and_spec(tmp_path):
    app, img, masked, _, spec = _make_crops_app(tmp_path)
    _make_png(img / "a.png")
    _make_png(masked / "a.png")
    (spec / "a.json").write_text(json.dumps({
        "image": "a.png",
        "rects": [{"x1": 0, "y1": 0, "x2": 10, "y2": 10},
                  {"x1": 20, "y1": 20, "x2": 30, "y2": 30}],
    }), encoding="utf-8")
    client = app.test_client()
    items = client.get("/api/crops").get_json()
    assert items[0]["masked_image_url"] == "/crops/image_masked/a.png"
    assert items[0]["mask_rect_count"] == 2


def test_crops_image_masked_route_200(tmp_path):
    app, _, masked, _, _ = _make_crops_app(tmp_path)
    _make_png(masked / "a.png")
    client = app.test_client()
    resp = client.get("/crops/image_masked/a.png")
    assert resp.status_code == 200
    assert resp.content_type.startswith("image/png")


def test_crops_image_masked_route_404(tmp_path):
    app, _, _, _, _ = _make_crops_app(tmp_path)
    client = app.test_client()
    resp = client.get("/crops/image_masked/nope.png")
    assert resp.status_code == 404


def test_crops_image_masked_rejects_traversal(tmp_path):
    app, _, _, _, _ = _make_crops_app(tmp_path)
    client = app.test_client()
    # 含 ".." 应被 400 挡住（与 /crops/image 一致）
    resp = client.get("/crops/image_masked/..%2Fetc%2Fpasswd")
    assert resp.status_code == 400


# ============ _read_sidecar_for_stem helper ============

from frontend.app import _read_sidecar_for_stem  # noqa: E402


def test_read_sidecar_none_when_no_dirs(tmp_path):
    assert _read_sidecar_for_stem("a", []) is None


def test_read_sidecar_none_when_not_found(tmp_path):
    d1 = tmp_path / "d1"; d1.mkdir()
    assert _read_sidecar_for_stem("a", [d1]) is None


def test_read_sidecar_finds_single_dir(tmp_path):
    d1 = tmp_path / "d1"; d1.mkdir()
    (d1 / "a.result.json").write_text(json.dumps({"x": 1}), encoding="utf-8")
    assert _read_sidecar_for_stem("a", [d1]) == {"x": 1}


def test_read_sidecar_mtime_newest_wins(tmp_path):
    import os
    d1 = tmp_path / "d1"; d1.mkdir()
    d2 = tmp_path / "d2"; d2.mkdir()
    (d1 / "a.result.json").write_text(json.dumps({"src": "d1"}), encoding="utf-8")
    (d2 / "a.result.json").write_text(json.dumps({"src": "d2"}), encoding="utf-8")
    os.utime(d1 / "a.result.json", (1000, 1000))
    os.utime(d2 / "a.result.json", (2000, 2000))
    assert _read_sidecar_for_stem("a", [d1, d2]) == {"src": "d2"}
    os.utime(d1 / "a.result.json", (3000, 3000))
    assert _read_sidecar_for_stem("a", [d1, d2]) == {"src": "d1"}


def test_read_sidecar_parse_error_returns_dict(tmp_path):
    d1 = tmp_path / "d1"; d1.mkdir()
    (d1 / "a.result.json").write_text("not json{{{", encoding="utf-8")
    result = _read_sidecar_for_stem("a", [d1])
    assert isinstance(result, dict)
    assert "_parse_error" in result


# ============ Qwen endpoints 双源读取 ============

def _make_crops_app_with_qwen(tmp_path):
    crops_root = tmp_path / "crops"
    img = crops_root / "image"; img.mkdir(parents=True)
    masked = crops_root / "image_masked"; masked.mkdir()
    out = crops_root / "output"; out.mkdir()
    out_qwen = out / "qwen"; out_qwen.mkdir()
    spec = crops_root / "mask_specs"; spec.mkdir()
    app = create_app(
        result_dir=tmp_path / "result",
        archived_dir=tmp_path / "archived",
        crops_image_dir=img,
        crops_masked_image_dir=masked,
        crops_result_dir=out,
        crops_qwen_result_dir=out_qwen,
        crops_spec_dir=spec,
    )
    (tmp_path / "result").mkdir(exist_ok=True)
    (tmp_path / "archived").mkdir(exist_ok=True)
    return app, img, masked, out, out_qwen, spec


def test_api_crops_reads_both_flat_and_qwen_dir(tmp_path):
    app, img, _, out, out_qwen, _ = _make_crops_app_with_qwen(tmp_path)
    _make_png(img / "a.png")
    (out / "a.result.json").write_text(json.dumps({"parsed_data": {"src": "flat"}}), encoding="utf-8")
    _make_png(img / "b.png")
    (out_qwen / "b.result.json").write_text(json.dumps({"parsed_data": {"src": "qwen"}}), encoding="utf-8")

    client = app.test_client()
    items = client.get("/api/crops").get_json()
    by_name = {i["name"]: i for i in items}
    assert "a" in by_name and "b" in by_name
    assert by_name["a"]["result"]["parsed_data"]["src"] == "flat"
    assert by_name["b"]["result"]["parsed_data"]["src"] == "qwen"


def test_api_crops_qwen_dir_wins_on_collision_when_newer(tmp_path):
    import os
    app, img, _, out, out_qwen, _ = _make_crops_app_with_qwen(tmp_path)
    _make_png(img / "a.png")
    (out / "a.result.json").write_text(json.dumps({"parsed_data": {"src": "flat"}}), encoding="utf-8")
    (out_qwen / "a.result.json").write_text(json.dumps({"parsed_data": {"src": "qwen"}}), encoding="utf-8")
    os.utime(out / "a.result.json", (1000, 1000))
    os.utime(out_qwen / "a.result.json", (2000, 2000))

    client = app.test_client()
    items = client.get("/api/crops").get_json()
    by_name = {i["name"]: i for i in items}
    assert by_name["a"]["result"]["parsed_data"]["src"] == "qwen"


def test_api_sheets_reads_both_dirs(tmp_path):
    app, img, _, out, out_qwen, _ = _make_crops_app_with_qwen(tmp_path)
    _make_png(img / "1_a.png")
    _make_png(img / "1_b.png")
    (out / "1_a.result.json").write_text(json.dumps({"parsed_data": {"interfaces": []}}), encoding="utf-8")
    (out_qwen / "1_b.result.json").write_text(json.dumps({"parsed_data": {"interfaces": []}}), encoding="utf-8")

    client = app.test_client()
    sheets = client.get("/api/sheets").get_json()
    by_sid = {s["sheet_id"]: s for s in sheets}
    assert "1" in by_sid
    crops_by_name = {c["name"]: c for c in by_sid["1"]["crops"]}
    assert crops_by_name["1_a"]["result"] is not None
    assert crops_by_name["1_b"]["result"] is not None


def test_api_masked_reads_both_dirs(tmp_path):
    app, _, masked, out, out_qwen, _ = _make_crops_app_with_qwen(tmp_path)
    _make_png(masked / "a.png")
    _make_png(masked / "b.png")
    (out / "a.result.json").write_text(json.dumps({"parsed_data": {}}), encoding="utf-8")
    (out_qwen / "b.result.json").write_text(json.dumps({"parsed_data": {}}), encoding="utf-8")

    client = app.test_client()
    items = client.get("/api/masked").get_json()
    by_name = {i["name"]: i for i in items}
    assert by_name["a"]["result"] is not None
    assert by_name["b"]["result"] is not None


# ============ Claude API endpoints ============

def _make_crops_app_with_claude(tmp_path):
    """构造带 output/claude/ 的环境。"""
    crops_root = tmp_path / "crops"
    img = crops_root / "image"; img.mkdir(parents=True)
    masked = crops_root / "image_masked"; masked.mkdir()
    out = crops_root / "output"; out.mkdir()
    out_claude = out / "claude"; out_claude.mkdir()
    spec = crops_root / "mask_specs"; spec.mkdir()
    app = create_app(
        result_dir=tmp_path / "result",
        archived_dir=tmp_path / "archived",
        crops_image_dir=img,
        crops_masked_image_dir=masked,
        crops_result_dir=out,
        crops_claude_result_dir=out_claude,
        crops_spec_dir=spec,
    )
    (tmp_path / "result").mkdir(exist_ok=True)
    (tmp_path / "archived").mkdir(exist_ok=True)
    return app, img, masked, out, out_claude, spec


def test_api_crops_claude_reads_only_claude_dir(tmp_path):
    app, img, _, out, out_claude, _ = _make_crops_app_with_claude(tmp_path)
    _make_png(img / "a.png")
    # 老扁平有 a，不应被 claude endpoint 看到
    (out / "a.result.json").write_text(json.dumps({"parsed_data": {"src": "flat"}}), encoding="utf-8")
    # claude 桶里有自己的 a
    (out_claude / "a.result.json").write_text(json.dumps({"parsed_data": {"src": "claude"}}), encoding="utf-8")

    client = app.test_client()
    items = client.get("/api/crops_claude").get_json()
    by_name = {i["name"]: i for i in items}
    assert by_name["a"]["result"]["parsed_data"]["src"] == "claude"


def test_api_crops_claude_empty_when_no_claude_sidecar(tmp_path):
    app, img, _, out, _, _ = _make_crops_app_with_claude(tmp_path)
    _make_png(img / "a.png")
    (out / "a.result.json").write_text(json.dumps({"parsed_data": {}}), encoding="utf-8")

    client = app.test_client()
    items = client.get("/api/crops_claude").get_json()
    by_name = {i["name"]: i for i in items}
    # 图存在，但 claude 桶没 sidecar → result 字段是 None
    assert "a" in by_name
    assert by_name["a"]["result"] is None


def test_api_sheets_claude_reads_only_claude_dir(tmp_path):
    app, img, _, out, out_claude, _ = _make_crops_app_with_claude(tmp_path)
    _make_png(img / "1_a.png")
    (out / "1_a.result.json").write_text(json.dumps({"parsed_data": {"interfaces": [{"a": 1}]}}), encoding="utf-8")
    (out_claude / "1_a.result.json").write_text(json.dumps({"parsed_data": {"interfaces": [{"c": 1}]}}), encoding="utf-8")

    client = app.test_client()
    sheets = client.get("/api/sheets_claude").get_json()
    by_sid = {s["sheet_id"]: s for s in sheets}
    assert "1" in by_sid
    # predicted_rows 来自 claude 而非 flat
    assert by_sid["1"]["predicted_rows"][0].get("c") == 1


def test_api_masked_claude_reads_only_claude_dir(tmp_path):
    app, _, masked, out, out_claude, _ = _make_crops_app_with_claude(tmp_path)
    _make_png(masked / "a.png")
    (out / "a.result.json").write_text(json.dumps({"src": "flat"}), encoding="utf-8")
    (out_claude / "a.result.json").write_text(json.dumps({"src": "claude"}), encoding="utf-8")

    client = app.test_client()
    items = client.get("/api/masked_claude").get_json()
    by_name = {i["name"]: i for i in items}
    assert by_name["a"]["result"]["src"] == "claude"


# ============ 模板 context 注入回归 ============

def test_crops_page_uses_default_qwen_api_url(client):
    """回归：/crops 默认行为 = 调 /api/sheets + Qwen badge。"""
    resp = client.get("/crops")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "/api/sheets" in html
    assert "/api/sheets_claude" not in html  # 不应串包到 claude endpoint
    assert "Qwen" in html


def test_crops_claude_page_uses_claude_api_url(client):
    resp = client.get("/crops_claude")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "/api/sheets_claude" in html
    assert "Claude" in html


def test_masked_page_uses_default_qwen_api_url(client):
    resp = client.get("/masked")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "/api/masked" in html
    assert "/api/masked_claude" not in html
    assert "Qwen" in html


def test_masked_claude_page_uses_claude_api_url(client):
    resp = client.get("/masked_claude")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "/api/masked_claude" in html
    assert "Claude" in html
