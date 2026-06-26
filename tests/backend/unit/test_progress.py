import pytest
import fakeredis

from backend.storage import JobStore
from backend.progress import RedisProgressReporter


@pytest.fixture
def store():
    return JobStore(fakeredis.FakeRedis(decode_responses=True), 3600)


def test_on_stage_updates_redis(store):
    store.create_job("j1", {"status": "running"})
    r = RedisProgressReporter("j1", store)
    r.on_stage("L1_bfs")
    j = store.get_job("j1")
    assert j["stage"] == "L1_bfs"


def test_on_pin_start_adds_current(store):
    store.create_job("j1", {"status": "running",
                            "progress": {"pins_total": 5,
                                         "pins_done": 0,
                                         "current_pins": []}})
    r = RedisProgressReporter("j1", store)
    r.on_pin_start("X305_8")
    j = store.get_job("j1")
    assert "X305_8" in j["progress"]["current_pins"]


def test_on_pin_done_increments_and_removes(store):
    store.create_job("j1", {"status": "running",
                            "progress": {"pins_total": 5,
                                         "pins_done": 0,
                                         "current_pins": ["X305_8"]}})
    r = RedisProgressReporter("j1", store)
    r.on_pin_done("X305_8", ok=True)
    j = store.get_job("j1")
    assert j["progress"]["pins_done"] == 1
    assert "X305_8" not in j["progress"]["current_pins"]
    assert "last_heartbeat_at" in j


def test_on_warning_appends(store):
    store.create_job("j1", {"status": "running", "warnings": []})
    r = RedisProgressReporter("j1", store)
    r.on_warning({"pin_id": "X305_8", "stage": "L1_bfs", "error": "x"})
    j = store.get_job("j1")
    assert len(j["warnings"]) == 1
    assert j["warnings"][0]["pin_id"] == "X305_8"


def test_set_pins_total_initializes_progress(store):
    store.create_job("j1", {"status": "running"})
    r = RedisProgressReporter("j1", store)
    r.set_pins_total(42)
    j = store.get_job("j1")
    assert j["progress"]["pins_total"] == 42
    assert j["progress"]["pins_done"] == 0
    assert j["progress"]["current_pins"] == []
