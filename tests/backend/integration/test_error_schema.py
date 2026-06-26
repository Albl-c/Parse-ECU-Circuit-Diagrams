class _FakePix:
    def save(self, path):
        from pathlib import Path as _P
        _P(path).write_bytes(b"\x89PNG\r\n\x1a\n")


class _FakePage:
    def get_pixmap(self, *a, **kw):
        return _FakePix()


class _FakeDoc:
    def __getitem__(self, i):
        return _FakePage()

    def close(self):
        pass


def _fake_fitz_open(*a, **kw):
    return _FakeDoc()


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

    import fakeredis
    fake = fakeredis.FakeRedis(decode_responses=True)
    with patch("backend.main.redis_pkg.Redis.from_url",
               return_value=fake):
        from backend.main import create_app
        app = create_app()
        with TestClient(app) as c:
            yield c


def _assert_envelope(body):
    assert "error" in body
    e = body["error"]
    assert isinstance(e["code"], str)
    assert isinstance(e["message"], str)
    assert isinstance(e["retriable"], bool)
    assert isinstance(e.get("hint", ""), str)


def test_invalid_pdf_envelope(app_client):
    files = {"file": ("x.pdf", io.BytesIO(b"nope"), "application/pdf")}
    r = app_client.post("/extract", files=files)
    assert r.status_code == 400
    _assert_envelope(r.json())


def test_job_not_found_envelope(app_client):
    r = app_client.get("/jobs/no-such")
    assert r.status_code == 404
    _assert_envelope(r.json())


def test_result_not_done_envelope(app_client):
    files = {"file": ("x.pdf", io.BytesIO(b"%PDF-1.4\n%x\n"),
                       "application/pdf")}
    import threading
    block = threading.Event()
    with patch("core.pipeline.controller.run_pipeline",
               side_effect=lambda *a, **kw: block.wait(5)), \
         patch("fitz.open", side_effect=_fake_fitz_open):
        job_id = app_client.post("/extract", files=files).json()["job_id"]
        import time; time.sleep(0.05)
        r = app_client.get(f"/jobs/{job_id}/result")
        block.set()
    assert r.status_code == 409
    _assert_envelope(r.json())
    assert r.json()["error"]["code"] == "JOB_NOT_DONE"
