import threading
import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def make_client(monkeypatch, tmp_path):
    """返回一个 factory：caller 自行控制 TestClient 上下文，方便观察 shutdown"""
    def _factory(grace_s: str = "2"):
        monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
        monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
        monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "u"))
        monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "o"))
        monkeypatch.setenv("DCU_PNG_DIR", str(tmp_path / "png"))
        monkeypatch.setenv("DCU_STARTUP_GRACE_S", grace_s)
        import fakeredis
        fake = fakeredis.FakeRedis(decode_responses=True)
        with patch("backend.main.redis_pkg.Redis.from_url",
                   return_value=fake):
            from backend.main import create_app
            return create_app()
    return _factory


def test_shutdown_waits_for_inflight_job_within_grace(make_client):
    """grace=3s，job 耗时 1s → 应等到 job 跑完才退"""
    started = threading.Event()
    finished = threading.Event()

    def fake_run_job(*a, **kw):
        started.set()
        time.sleep(1.0)
        finished.set()

    with patch("backend.job_runner.run_job", side_effect=fake_run_job):
        app = make_client(grace_s="3")
        import io
        with TestClient(app) as c:
            r = c.post("/extract", files={
                "file": ("a.pdf", io.BytesIO(b"%PDF-1.4\n%x\n"),
                         "application/pdf"),
            })
            assert r.status_code == 202
            assert started.wait(2.0), "run_job 未启动"
        # TestClient 退出后 lifespan 已执行 shutdown
        assert finished.is_set(), "shutdown 应等到 in-flight job 完成"
