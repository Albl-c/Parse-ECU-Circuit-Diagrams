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
    monkeypatch.setenv("DCU_QUEUE_MAX", "2")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "u"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "o"))
    monkeypatch.setenv("DCU_PNG_DIR", str(tmp_path / "png"))

    import fakeredis
    fake = fakeredis.FakeRedis(decode_responses=True)
    # 让 run_job 永远不结束（mock 阻塞）
    import threading
    block = threading.Event()
    with patch("core.pipeline.controller.run_pipeline",
               side_effect=lambda *a, **kw: block.wait(30)), \
         patch("fitz.open", side_effect=_fake_fitz_open):
        with patch("backend.main.redis_pkg.Redis.from_url",
                   return_value=fake):
            from backend.main import create_app
            app = create_app()
            with TestClient(app) as c:
                yield c
    block.set()


def _post(c):
    files = {"file": ("Foo.pdf", io.BytesIO(b"%PDF-1.4\n%x\n"),
                       "application/pdf")}
    return c.post("/extract", files=files)


def test_queue_full_returns_429(app_client):
    assert _post(app_client).status_code == 202
    assert _post(app_client).status_code == 202
    r3 = _post(app_client)
    assert r3.status_code == 429
    assert r3.json()["error"]["code"] == "QUEUE_FULL"
    assert r3.json()["error"]["retriable"] is True
