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


# 触发一次 controller import，让 patch path 的 attribute lookup 能解析。
import core.pipeline.controller  # noqa: E402, F401

import io  # noqa: E402
import time  # noqa: E402
from unittest.mock import patch  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from core.pipeline.exceptions import L0EmptyError  # noqa: E402


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "out"))
    monkeypatch.setenv("DCU_PNG_DIR", str(tmp_path / "png"))

    import fakeredis
    fake = fakeredis.FakeRedis(decode_responses=True)

    with patch("backend.main.redis_pkg.Redis.from_url",
               return_value=fake):
        from backend.main import create_app
        app = create_app()
        with TestClient(app) as c:
            yield c


def _wait_terminal(client, job_id, deadline=10.0):
    end = time.time() + deadline
    while time.time() < end:
        j = client.get(f"/jobs/{job_id}").json()
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} not terminal in {deadline}s")


def _post_pdf(client):
    files = {"file": ("Foo.pdf", io.BytesIO(b"%PDF-1.4\n%mini\n"),
                       "application/pdf")}
    r = client.post("/extract", files=files)
    return r.json()["job_id"]


def test_l0_empty_maps_to_l0_failed(app_client, monkeypatch):
    with patch("core.pipeline.controller.run_pipeline",
               side_effect=L0EmptyError("no pins")), \
         patch("fitz.open", side_effect=_fake_fitz_open):
        job_id = _post_pdf(app_client)
        j = _wait_terminal(app_client, job_id)
        assert j["status"] == "failed"
        assert j["error"]["code"] == "L0_FAILED"
        assert j["error"]["retriable"] is False


def test_render_fail_maps_to_render_failed(app_client, monkeypatch):
    import fitz

    def boom(*a, **kw):
        raise fitz.FileDataError("corrupt")

    with patch("fitz.open", side_effect=boom):
        job_id = _post_pdf(app_client)
        j = _wait_terminal(app_client, job_id)
        assert j["status"] == "failed"
        assert j["error"]["code"] in ("RENDER_FAILED", "INTERNAL_ERROR")


def test_internal_error_when_unknown_exc(app_client):
    with patch("core.pipeline.controller.run_pipeline",
               side_effect=RuntimeError("weird")), \
         patch("fitz.open", side_effect=_fake_fitz_open):
        job_id = _post_pdf(app_client)
        j = _wait_terminal(app_client, job_id)
        assert j["status"] == "failed"
        assert j["error"]["code"] == "INTERNAL_ERROR"
        assert j["error"]["retriable"] is True
