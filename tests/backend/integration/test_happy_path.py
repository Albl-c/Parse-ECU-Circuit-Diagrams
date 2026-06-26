import io
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("REDIS_URL", "redis://fake")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "out"))

    import fakeredis
    fake = fakeredis.FakeRedis(decode_responses=True)

    with patch("backend.main.redis_pkg.Redis.from_url",
               return_value=fake):
        from backend.main import create_app
        app = create_app()
        with TestClient(app) as c:
            yield c


def test_post_extract_then_get_job(app_client, tmp_path):
    pdf_bytes = b"%PDF-1.4\n%minimal\n"
    files = {"file": ("Foo.pdf", io.BytesIO(pdf_bytes), "application/pdf")}

    r = app_client.post("/extract", files=files)
    assert r.status_code == 202, r.text
    body = r.json()
    assert "job_id" in body
    assert body["status"] == "queued"
    assert body["poll_url"].startswith("/jobs/")
    job_id = body["job_id"]

    r2 = app_client.get(f"/jobs/{job_id}")
    assert r2.status_code == 200
    assert r2.json()["job_id"] == job_id


def test_get_job_not_found(app_client):
    r = app_client.get("/jobs/no-such-id")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "JOB_NOT_FOUND"


def test_post_extract_rejects_non_pdf(app_client):
    files = {"file": ("Foo.pdf", io.BytesIO(b"not pdf"),
                      "application/pdf")}
    r = app_client.post("/extract", files=files)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "INVALID_PDF"


def test_post_extract_rejects_oversize(monkeypatch, tmp_path):
    """oversize 测试自建 client，因为 DCU_MAX_PDF_MB 必须在 create_app 之前设。"""
    import fakeredis

    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("REDIS_URL", "redis://fake")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "out"))
    monkeypatch.setenv("DCU_MAX_PDF_MB", "1")

    fake = fakeredis.FakeRedis(decode_responses=True)
    with patch("backend.main.redis_pkg.Redis.from_url",
               return_value=fake):
        from backend.main import create_app
        app = create_app()
        with TestClient(app) as client:
            big = b"%PDF-1.4\n" + (b"A" * 2 * 1024 * 1024)
            files = {"file": ("big.pdf", io.BytesIO(big), "application/pdf")}
            r = client.post("/extract", files=files)
            assert r.status_code in (413, 400)
