from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Iterable, Optional

import redis


_RELEASE_LOCK_LUA = (
    "if redis.call('get', KEYS[1]) == ARGV[1] then "
    "return redis.call('del', KEYS[1]) else return 0 end"
)


def _now_iso() -> str:
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


class JobStore:
    """Redis 封装，所有 job/result/slug/queue 操作走这里."""

    def __init__(self, client: redis.Redis, ttl_seconds: int):
        self.r = client
        self.ttl = ttl_seconds

    # ---- job ----
    def create_job(self, job_id: str, fields: dict[str, Any]) -> None:
        self.r.set(f"job:{job_id}", json.dumps(fields), ex=self.ttl)

    def get_job(self, job_id: str) -> Optional[dict]:
        raw = self.r.get(f"job:{job_id}")
        if raw is None:
            return None
        return json.loads(raw)

    def update_job(self, job_id: str, patch: dict[str, Any]) -> None:
        cur = self.get_job(job_id) or {}
        cur.update(patch)
        self.r.set(f"job:{job_id}", json.dumps(cur), ex=self.ttl)

    def scan_by_status(self, status: str) -> Iterable[str]:
        for key in self.r.scan_iter("job:*"):
            j = json.loads(self.r.get(key))
            if j.get("status") == status:
                yield key.split(":", 1)[1]

    # ---- result ----
    def set_result(self, job_id: str, result: dict) -> None:
        self.r.set(f"result:{job_id}", json.dumps(result), ex=self.ttl)

    def get_result(self, job_id: str) -> Optional[dict]:
        raw = self.r.get(f"result:{job_id}")
        if raw is None:
            return None
        return json.loads(raw)

    # ---- slug ----
    def allocate_slug(self) -> str:
        idx = self.r.incr("slug_counter")
        return f"{idx}_{datetime.now().strftime('%Y%m%d_%H%M%S')}"

    # ---- queue ----
    def queue_size(self) -> int:
        return self.r.scard("queue:active")

    def register_active(self, job_id: str) -> None:
        self.r.sadd("queue:active", job_id)

    def unregister_active(self, job_id: str) -> None:
        self.r.srem("queue:active", job_id)

    # ---- polarion refresh lock ----
    def try_acquire_polarion_lock(self, owner: str, ttl_s: int = 120) -> bool:
        return bool(self.r.set("polarion_refresh_lock", owner,
                                nx=True, ex=ttl_s))

    def release_polarion_lock(self, owner: str) -> bool:
        """只删自己持有的锁。返回 True=确实删了，False=未持有或已易主。"""
        try:
            ret = self.r.eval(_RELEASE_LOCK_LUA, 1,
                              "polarion_refresh_lock", owner)
            return bool(ret)
        except Exception:
            # fakeredis 老版本可能不支持 EVAL，回退到非原子 GET+DEL（仅供测试用）
            cur = self.r.get("polarion_refresh_lock")
            if cur == owner:
                self.r.delete("polarion_refresh_lock")
                return True
            return False
