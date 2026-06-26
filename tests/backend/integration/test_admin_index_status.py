import json
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("POLARION_USERNAME", "u")
    monkeypatch.setenv("POLARION_TOKEN", "t")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "u"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "o"))
    monkeypatch.setenv("DCU_PNG_DIR", str(tmp_path / "png"))

    import fakeredis
    fake = fakeredis.FakeRedis(decode_responses=True)
    with patch("backend.main.redis_pkg.Redis.from_url",
               return_value=fake):
        from backend.main import create_app
        app = create_app()
        with TestClient(app) as c:
            yield c


def test_index_status_when_cache_missing(app_client, monkeypatch, tmp_path):
    """cache_dir 指向空目录：md/parsed 都不存在"""
    from core.mapping import query as mq
    empty_dir = tmp_path / "empty_cache"
    empty_dir.mkdir()
    monkeypatch.setattr(mq, "_CACHE_DIR", str(empty_dir))
    monkeypatch.setattr(mq, "_TABLE", None)

    r = app_client.get("/admin/index-status")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["is_fresh"] is False
    assert body["md_mtime"] is None
    assert body["md_age_s"] is None
    assert body["rows"] is None
    assert body["format_version"] is None
    assert body["cache_dir"] == str(empty_dir)
    assert body["in_memory_table_loaded"] is False


def test_index_status_when_cache_present(app_client, monkeypatch, tmp_path):
    """cache_dir 内有 md 与 parsed_index.json：返回 mtime 与 rows"""
    from core.mapping import query as mq
    cache_dir = tmp_path / "have_cache"
    md_dir = cache_dir / "CPM_DeviceIndexAssignment"
    md_dir.mkdir(parents=True)
    md_path = md_dir / "CPM_DeviceIndexAssignment.md"
    md_path.write_text("# fake md\n")

    parsed = {"version": 2, "rows": [{"a": 1}, {"a": 2}, {"a": 3}]}
    (cache_dir / "parsed_index.json").write_text(json.dumps(parsed))

    monkeypatch.setattr(mq, "_CACHE_DIR", str(cache_dir))
    monkeypatch.setattr(mq, "_TABLE", None)

    r = app_client.get("/admin/index-status")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["md_mtime"] is not None
    assert body["md_age_s"] is not None
    assert body["md_age_s"] >= 0
    assert body["rows"] == 3
    assert body["format_version"] == 2
    assert body["cache_dir"] == str(cache_dir)


def test_index_status_exposes_refresh_error(app_client, monkeypatch, tmp_path):
    """login 抛错 → refresh_cache 记录 _LAST_REFRESH_ERROR → index-status 暴露它"""
    from core.mapping import query as mq
    from core.mapping import polarion_client

    cache_dir = tmp_path / "err_cache"
    cache_dir.mkdir()
    monkeypatch.setattr(mq, "_CACHE_DIR", str(cache_dir))
    monkeypatch.setattr(mq, "_TABLE", None)
    monkeypatch.setattr(mq, "_LAST_REFRESH_ERROR", None)
    monkeypatch.setattr(mq, "_LAST_REFRESH_AT", None)
    # Force the login() path (ignore any cached session) and make it fail.
    monkeypatch.setattr(mq, "_session_is_valid", lambda: None)
    monkeypatch.setattr(
        polarion_client, "login",
        lambda: (_ for _ in ()).throw(
            polarion_client.PolarionError("token expired")))

    with pytest.raises(polarion_client.PolarionError):
        mq.refresh_cache()

    assert mq._LAST_REFRESH_ERROR is not None
    assert "token expired" in mq._LAST_REFRESH_ERROR

    r = app_client.get("/admin/index-status")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["last_refresh_error"] is not None
    assert "token expired" in body["last_refresh_error"]
