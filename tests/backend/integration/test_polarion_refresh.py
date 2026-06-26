import threading
import time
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


def test_refresh_index_calls_underlying(app_client, monkeypatch):
    called = []

    def fake_refresh():
        called.append(1)
        return 999

    monkeypatch.setattr("core.run.refresh_polarion_index",
                        fake_refresh)
    r = app_client.post("/admin/refresh-index")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert body["rows"] == 999
    assert called == [1]


def test_refresh_lock_blocks_concurrent(app_client, monkeypatch):
    block = threading.Event()
    calls = []

    def slow_refresh():
        calls.append(1)
        block.wait(5)
        return 1

    monkeypatch.setattr("core.run.refresh_polarion_index",
                        slow_refresh)

    result = {}

    def first():
        result["r1"] = app_client.post("/admin/refresh-index")

    def second():
        time.sleep(0.1)
        result["r2"] = app_client.post("/admin/refresh-index")

    t1 = threading.Thread(target=first)
    t2 = threading.Thread(target=second)
    t1.start(); t2.start()
    time.sleep(0.3)
    # 此刻 r2 应已收到 503 (锁占用)
    block.set()
    t1.join(timeout=5); t2.join(timeout=5)
    assert result["r1"].status_code == 200
    assert result["r2"].status_code == 503
    assert result["r2"].json()["error"]["code"] == "POLARION_DOWN"
    assert calls == [1]


def test_release_polarion_lock_owner_mismatch():
    """owner B 不能释放 owner A 的锁"""
    import fakeredis
    from backend.storage import JobStore
    fake = fakeredis.FakeRedis(decode_responses=True)
    store = JobStore(fake, ttl_seconds=60)

    assert store.try_acquire_polarion_lock("A", ttl_s=60) is True
    assert store.release_polarion_lock("B") is False
    # 锁应该还在
    assert store.try_acquire_polarion_lock("A2", ttl_s=60) is False
    assert store.release_polarion_lock("A") is True
    # 真 owner 删了，新 owner 可拿
    assert store.try_acquire_polarion_lock("C", ttl_s=60) is True
