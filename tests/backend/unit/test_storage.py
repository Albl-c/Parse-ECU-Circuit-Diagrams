import json
import pytest
import fakeredis

from backend.storage import JobStore


@pytest.fixture
def store():
    r = fakeredis.FakeRedis(decode_responses=True)
    return JobStore(r, ttl_seconds=3600)


def test_create_and_get_job(store):
    store.create_job("abc", {"status": "queued", "slug": "1_x"})
    j = store.get_job("abc")
    assert j["status"] == "queued"
    assert j["slug"] == "1_x"


def test_update_job(store):
    store.create_job("abc", {"status": "queued"})
    store.update_job("abc", {"status": "running", "stage": "L0_probe"})
    j = store.get_job("abc")
    assert j["status"] == "running"
    assert j["stage"] == "L0_probe"


def test_get_missing_returns_none(store):
    assert store.get_job("no-such") is None


def test_set_and_get_result(store):
    store.create_job("abc", {"status": "running"})
    store.set_result("abc", {"interfaces": [{"connector": "X305", "pin": 8}]})
    r = store.get_result("abc")
    assert r["interfaces"][0]["connector"] == "X305"


def test_allocate_slug_atomic(store):
    s1 = store.allocate_slug()
    s2 = store.allocate_slug()
    assert s1.startswith("1_")
    assert s2.startswith("2_")


def test_queue_size_and_register(store):
    assert store.queue_size() == 0
    store.register_active("j1")
    store.register_active("j2")
    assert store.queue_size() == 2
    store.unregister_active("j1")
    assert store.queue_size() == 1


def test_scan_running_jobs(store):
    store.create_job("a", {"status": "running"})
    store.create_job("b", {"status": "done"})
    store.create_job("c", {"status": "running"})
    ids = sorted(store.scan_by_status("running"))
    assert ids == ["a", "c"]
