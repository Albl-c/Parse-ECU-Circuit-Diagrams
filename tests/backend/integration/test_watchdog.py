from datetime import datetime, timedelta

from backend.job_runner import sweep_stuck_jobs
from backend.errors import ErrorCode


def _ago_iso(seconds: int) -> str:
    return (datetime.utcnow() - timedelta(seconds=seconds)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def test_watchdog_marks_stuck_as_failed(store):
    store.create_job("a", {
        "status": "running",
        "last_heartbeat_at": _ago_iso(900),  # 15 分钟前
    })
    store.create_job("b", {
        "status": "running",
        "last_heartbeat_at": _ago_iso(30),  # 30 秒前
    })

    sweep_stuck_jobs(store, stuck_timeout_s=600)

    assert store.get_job("a")["status"] == "failed"
    assert store.get_job("a")["error"]["code"] == ErrorCode.STUCK_TIMEOUT.value
    assert store.get_job("b")["status"] == "running"


def test_watchdog_ignores_jobs_without_heartbeat(store):
    store.create_job("a", {"status": "running"})  # 没 heartbeat
    sweep_stuck_jobs(store, stuck_timeout_s=600)
    # 无 heartbeat 视为刚启动，不动
    assert store.get_job("a")["status"] == "running"
