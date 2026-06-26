from backend.job_runner import reap_orphan_jobs
from backend.errors import ErrorCode


def test_reap_marks_running_as_failed(store):
    store.create_job("a", {"status": "running"})
    store.create_job("b", {"status": "done"})
    store.create_job("c", {"status": "queued"})  # queued 同样要 reap

    reap_orphan_jobs(store)

    assert store.get_job("a")["status"] == "failed"
    assert store.get_job("a")["error"]["code"] == ErrorCode.WORKER_DIED.value
    assert store.get_job("a")["error"]["retriable"] is True
    assert store.get_job("b")["status"] == "done"  # 不动
    assert store.get_job("c")["status"] == "failed"
