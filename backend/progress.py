from __future__ import annotations

import threading
from datetime import datetime

from backend.storage import JobStore


def _now_iso() -> str:
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


class RedisProgressReporter:
    """实现 core.pipeline.types.ProgressReporter，
    把进度写到 Redis 的 job:<id>。

    pipeline 内部并发跑 pin，所以这里所有 update 都得加锁防止
    update_job 的 read-modify-write 竞态。
    """

    def __init__(self, job_id: str, store: JobStore):
        self.job_id = job_id
        self.store = store
        self._lock = threading.Lock()

    def set_pins_total(self, n: int) -> None:
        with self._lock:
            self.store.update_job(self.job_id, {
                "progress": {"pins_total": n, "pins_done": 0,
                             "current_pins": []},
            })

    # ---- ProgressReporter Protocol ----
    def on_stage(self, stage: str) -> None:
        with self._lock:
            self.store.update_job(self.job_id, {
                "stage": stage, "last_heartbeat_at": _now_iso(),
            })

    def on_pin_start(self, pin_id: str) -> None:
        with self._lock:
            j = self.store.get_job(self.job_id) or {}
            prog = j.get("progress") or {"pins_total": 0,
                                          "pins_done": 0,
                                          "current_pins": []}
            cur = list(prog.get("current_pins") or [])
            if pin_id not in cur:
                cur.append(pin_id)
            prog["current_pins"] = cur
            self.store.update_job(self.job_id, {
                "progress": prog,
                "last_heartbeat_at": _now_iso(),
            })

    def on_pin_done(self, pin_id: str, ok: bool) -> None:
        with self._lock:
            j = self.store.get_job(self.job_id) or {}
            prog = j.get("progress") or {"pins_total": 0,
                                          "pins_done": 0,
                                          "current_pins": []}
            cur = [p for p in (prog.get("current_pins") or []) if p != pin_id]
            prog["current_pins"] = cur
            prog["pins_done"] = int(prog.get("pins_done", 0)) + 1
            self.store.update_job(self.job_id, {
                "progress": prog,
                "last_heartbeat_at": _now_iso(),
            })

    def on_warning(self, warning: dict) -> None:
        with self._lock:
            j = self.store.get_job(self.job_id) or {}
            warns = list(j.get("warnings") or [])
            warns.append(warning)
            self.store.update_job(self.job_id, {"warnings": warns})
