import io
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "u"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "o"))
    monkeypatch.setenv("DCU_PNG_DIR", str(tmp_path / "png"))
    monkeypatch.setenv("DCU_BATCH_MAX", "3")
    monkeypatch.setenv("DCU_QUEUE_MAX", "10")

    monkeypatch.setattr("backend.job_runner.run_job",
                        lambda *a, **kw: None)

    import fakeredis
    fake = fakeredis.FakeRedis(decode_responses=True)
    with patch("backend.main.redis_pkg.Redis.from_url",
               return_value=fake):
        from backend.main import create_app
        app = create_app()
        with TestClient(app) as c:
            yield c


def _pdf(name="a.pdf"):
    return (name, io.BytesIO(b"%PDF-1.4\n%minimal\n"), "application/pdf")


def test_batch_all_success_returns_202(app_client):
    files = [("files", _pdf("a.pdf")), ("files", _pdf("b.pdf"))]
    r = app_client.post("/extract/batch", files=files)
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["summary"] == {"total": 2, "submitted": 2, "rejected": 0}
    assert len(body["submitted"]) == 2
    assert body["rejected"] == []
    assert body["submitted"][0]["filename"] == "a.pdf"
    assert body["submitted"][0]["poll_url"].startswith("/jobs/")


def test_batch_mixed_returns_207(app_client):
    bad = ("bad.pdf", io.BytesIO(b"not a pdf"), "application/pdf")
    files = [("files", _pdf("good.pdf")), ("files", bad)]
    r = app_client.post("/extract/batch", files=files)
    assert r.status_code == 207, r.text
    body = r.json()
    assert body["summary"] == {"total": 2, "submitted": 1, "rejected": 1}
    assert body["submitted"][0]["filename"] == "good.pdf"
    assert body["rejected"][0]["filename"] == "bad.pdf"
    assert body["rejected"][0]["code"] == "INVALID_PDF"


def test_batch_all_fail_returns_400(app_client):
    bad1 = ("a.pdf", io.BytesIO(b"nope"), "application/pdf")
    bad2 = ("b.pdf", io.BytesIO(b"nope"), "application/pdf")
    files = [("files", bad1), ("files", bad2)]
    r = app_client.post("/extract/batch", files=files)
    assert r.status_code == 400, r.text
    body = r.json()
    assert body["summary"] == {"total": 2, "submitted": 0, "rejected": 2}


def test_batch_exceeds_batch_max_returns_400(app_client):
    files = [("files", _pdf(f"f{i}.pdf")) for i in range(4)]  # batch_max=3
    r = app_client.post("/extract/batch", files=files)
    assert r.status_code == 400, r.text
    body = r.json()
    assert body["error"]["code"] == "BATCH_TOO_LARGE"
    assert body["error"]["retriable"] is False


def test_batch_empty_returns_422(app_client):
    """没有 files 参数：FastAPI 自带的 422 校验失败"""
    r = app_client.post("/extract/batch")
    assert r.status_code == 422


def test_batch_partial_ok_accepts_what_fits(monkeypatch, tmp_path):
    """队列容量=2，提交 3 个文件，partial_ok=true 应接受前 2 拒掉第 3"""
    import fakeredis
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "u"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "o"))
    monkeypatch.setenv("DCU_PNG_DIR", str(tmp_path / "png"))
    monkeypatch.setenv("DCU_BATCH_MAX", "5")
    monkeypatch.setenv("DCU_QUEUE_MAX", "2")
    monkeypatch.setattr("backend.job_runner.run_job",
                        lambda *a, **kw: None)

    fake = fakeredis.FakeRedis(decode_responses=True)
    with patch("backend.main.redis_pkg.Redis.from_url",
               return_value=fake):
        from backend.main import create_app
        app = create_app()
        with TestClient(app) as c:
            files = [("files", _pdf(f"f{i}.pdf")) for i in range(3)]
            r = c.post("/extract/batch", files=files,
                       data={"partial_ok": "true"})
            assert r.status_code == 207, r.text
            body = r.json()
            assert body["summary"]["submitted"] == 2
            assert body["summary"]["rejected"] == 1
            assert body["rejected"][0]["code"] == "QUEUE_FULL"


def test_batch_queue_full_atomic_rejects_when_partial_ok_false(
        monkeypatch, tmp_path):
    """队列容量=2，提交 3 个文件，partial_ok 缺省 → 整批 429"""
    import fakeredis
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "u"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "o"))
    monkeypatch.setenv("DCU_PNG_DIR", str(tmp_path / "png"))
    monkeypatch.setenv("DCU_BATCH_MAX", "5")
    monkeypatch.setenv("DCU_QUEUE_MAX", "2")
    monkeypatch.setattr("backend.job_runner.run_job",
                        lambda *a, **kw: None)

    fake = fakeredis.FakeRedis(decode_responses=True)
    with patch("backend.main.redis_pkg.Redis.from_url",
               return_value=fake):
        from backend.main import create_app
        app = create_app()
        with TestClient(app) as c:
            files = [("files", _pdf(f"f{i}.pdf")) for i in range(3)]
            r = c.post("/extract/batch", files=files)
            assert r.status_code == 429, r.text
            assert r.json()["error"]["code"] == "QUEUE_FULL"
