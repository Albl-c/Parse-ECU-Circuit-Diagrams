from __future__ import annotations

import logging
import shutil
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Optional

from backend.errors import (
    ErrorCode, classify_exception, hint_for, is_retriable,
)
from backend.progress import RedisProgressReporter
from backend.storage import JobStore

log = logging.getLogger("backend.job_runner")


def _now_iso() -> str:
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(s: str) -> datetime:
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%SZ")


def _mark_failed(store: JobStore, job_id: str, code: ErrorCode,
                 message: str, *, stage: Optional[str] = None) -> None:
    store.update_job(job_id, {
        "status": "failed",
        "stage": stage,
        "finished_at": _now_iso(),
        "error": {
            "code": code.value,
            "message": message,
            "retriable": is_retriable(code),
            "hint": hint_for(code),
            "trace_id": job_id,
            "occurred_at": _now_iso(),
        },
    })
    store.unregister_active(job_id)


def reap_orphan_jobs(store: JobStore) -> int:
    """启动钩子：把所有 queued/running 标 failed/WORKER_DIED。
    返回被标记的数量。"""
    n = 0
    for status in ("queued", "running"):
        for job_id in list(store.scan_by_status(status)):
            _mark_failed(store, job_id, ErrorCode.WORKER_DIED,
                         "服务进程异常中断，任务未完成；请重新上传该 PDF。",
                         stage=None)
            log.warning("reaped orphan job %s (was %s)", job_id, status)
            n += 1
    return n


def sweep_stuck_jobs(store: JobStore, stuck_timeout_s: int) -> int:
    """watchdog：心跳超时标 STUCK_TIMEOUT。无 heartbeat 视为刚启动，不动。"""
    n = 0
    now = datetime.utcnow()
    for job_id in list(store.scan_by_status("running")):
        j = store.get_job(job_id) or {}
        hb = j.get("last_heartbeat_at")
        if not hb:
            continue
        try:
            age = (now - _parse_iso(hb)).total_seconds()
        except Exception:
            continue
        if age > stuck_timeout_s:
            _mark_failed(store, job_id, ErrorCode.STUCK_TIMEOUT,
                         f"任务心跳超时（{int(age)}s 未更新）",
                         stage=j.get("stage"))
            n += 1
    return n


def cleanup_disk(roots: list[Path], ttl_days: int) -> int:
    """每天扫一次，删除 mtime > ttl_days 的 slug 目录。"""
    cutoff = time.time() - ttl_days * 86400
    n = 0
    for root in roots:
        if not root.exists():
            continue
        for child in root.iterdir():
            if child.is_dir() and child.stat().st_mtime < cutoff:
                shutil.rmtree(child, ignore_errors=True)
                n += 1
    return n


def make_executor(max_workers: int) -> ThreadPoolExecutor:
    return ThreadPoolExecutor(max_workers=max_workers,
                              thread_name_prefix="dcu-api")


def run_job(job_id: str, store: JobStore, client_factory,
            pin_concurrency: int) -> None:
    """ThreadPool 里跑的任务体。pipeline 调用 + Redis 状态更新。"""
    import os
    from core.pipeline.controller import run_pipeline
    from core.pipeline.exceptions import L0EmptyError

    j = store.get_job(job_id) or {}
    pdf_path = Path(j["pdf_path"])
    out_dir = Path(j["out_dir"])
    png_dir = Path(j.get("png_dir") or pdf_path.parent.parent.parent / "png")
    png_path = png_dir / f"{pdf_path.stem}.png"

    reporter = RedisProgressReporter(job_id, store)
    from core.pipeline.controller import PIN_CONCURRENCY
    PIN_CONCURRENCY.set(pin_concurrency)

    t0 = time.time()
    try:
        if not png_path.exists():
            import fitz
            png_dir.mkdir(parents=True, exist_ok=True)
            doc = fitz.open(str(pdf_path))
            pix = doc[0].get_pixmap(matrix=fitz.Matrix(3.0, 3.0),
                                    alpha=False)
            pix.save(str(png_path))
            doc.close()

        store.update_job(job_id, {
            "status": "running",
            "started_at": _now_iso(),
            "stage": "L0_probe",
            "last_heartbeat_at": _now_iso(),
        })

        client = client_factory()
        result = run_pipeline(pdf_path, png_path, out_dir, client,
                              reporter=reporter)
    except L0EmptyError as e:
        _mark_failed(store, job_id, ErrorCode.L0_FAILED, str(e),
                     stage="L0_probe")
        return
    except Exception as e:
        log.exception("job %s crashed", job_id)
        code, msg, _ = classify_exception(e)
        _mark_failed(store, job_id, code, msg)
        return

    elapsed = time.time() - t0

    # 读 pipeline 写盘的 JSON，注入 _meta，塞 Redis
    import json
    out_json = out_dir / f"{pdf_path.stem}.json"
    if out_json.exists():
        data = json.loads(out_json.read_text())
    else:
        data = {"interfaces": [], "pdf_stem": pdf_path.stem}
    j_after = store.get_job(job_id) or {}
    data["_meta"] = {
        "job_id": job_id,
        "elapsed_s": elapsed,
        "warnings": j_after.get("warnings") or [],
    }
    store.set_result(job_id, data)

    store.update_job(job_id, {
        "status": "done",
        "stage": None,
        "finished_at": _now_iso(),
        "elapsed_s": elapsed,
        "result_url": f"/jobs/{job_id}/result",
    })
    store.unregister_active(job_id)
