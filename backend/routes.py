from __future__ import annotations

import json
import os
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse

from backend.errors import (
    ErrorCode, InvalidPDFError, hint_for, is_retriable,
)
from backend.schemas import (
    BatchExtractResponse, BatchItemRejected, BatchItemSubmitted, BatchSummary,
    ErrorEnvelope, ExtractResponse, HealthResponse,
    IndexStatusResponse, JobView, RefreshResponse,
)
from backend.validators import (
    FileTooLargeError, validate_pdf_header, validate_pdf_size,
)


router = APIRouter()

BASELINE_PATH = Path(__file__).resolve().parent.parent \
    / "core" / "confidence" / "baseline.json"


def _now_iso() -> str:
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


def _error_body(code: ErrorCode, message: str, **extra) -> dict:
    return {
        "error": {
            "code": code.value,
            "message": message,
            "retriable": is_retriable(code),
            "hint": hint_for(code),
            **extra,
        }
    }


def _error_response(code: ErrorCode, message: str,
                    status_code: int, **extra) -> JSONResponse:
    return JSONResponse(status_code=status_code,
                        content=_error_body(code, message, **extra))


async def _submit_one(file: UploadFile, request: Request) -> tuple[Any, int]:
    """
    单文件入队，返回 (response_body, http_status)。
    成功 → (ExtractResponse, 202)；任一校验失败 → (error_envelope_dict, 4xx)。
    队列上限检查由调用方负责（batch 端点要先按整批数量判断）。
    """
    settings = request.app.state.settings
    store = request.app.state.store
    executor = request.app.state.executor
    upload_root: Path = request.app.state.upload_root
    out_root: Path = request.app.state.out_root

    contents = await file.read()
    try:
        validate_pdf_size(len(contents), settings.max_pdf_mb)
    except FileTooLargeError as e:
        return _error_body(ErrorCode.FILE_TOO_LARGE, str(e)), 413
    try:
        validate_pdf_header(contents[:8])
    except InvalidPDFError as e:
        return _error_body(ErrorCode.INVALID_PDF, str(e)), 400

    slug = store.allocate_slug()
    pdf_dir = upload_root / slug
    pdf_dir.mkdir(parents=True, exist_ok=True)
    safe_name = os.path.basename(file.filename or "upload.pdf")
    if not safe_name or safe_name in (".", "..") or "/" in safe_name or "\\" in safe_name:
        safe_name = "upload.pdf"
    pdf_path = pdf_dir / safe_name
    pdf_path.write_bytes(contents)

    out_dir = out_root / slug
    out_dir.mkdir(parents=True, exist_ok=True)

    job_id = str(uuid.uuid4())
    store.create_job(job_id, {
        "job_id": job_id,
        "slug": slug,
        "pdf_filename": safe_name,
        "pdf_path": str(pdf_path),
        "out_dir": str(out_dir),
        "png_dir": str(request.app.state.png_dir),
        "status": "queued",
        "stage": None,
        "progress": {"pins_total": 0, "pins_done": 0, "current_pins": []},
        "warnings": [],
        "submitted_at": _now_iso(),
    })
    store.register_active(job_id)

    from backend.job_runner import run_job
    client_factory = request.app.state.client_factory
    executor.submit(run_job, job_id, store, client_factory,
                    settings.pin_concurrency)

    return ExtractResponse(
        job_id=job_id, slug=slug, status="queued",
        submitted_at=_now_iso(),
        poll_url=f"/jobs/{job_id}",
    ), 202


@router.post("/extract", status_code=202)
async def extract(request: Request, file: UploadFile = File(...),
                  force: bool = Form(False)) -> Any:
    settings = request.app.state.settings
    store = request.app.state.store

    if store.queue_size() >= settings.queue_max:
        return _error_response(ErrorCode.QUEUE_FULL,
                               f"队列已满（{store.queue_size()}/{settings.queue_max}）",
                               429, retry_after_s=60)

    body, status = await _submit_one(file, request)
    if status == 202:
        return body  # ExtractResponse
    return JSONResponse(status_code=status, content=body)


@router.post("/extract/batch")
async def extract_batch(
    request: Request,
    files: list[UploadFile] = File(...),
    force: bool = Form(False),
    partial_ok: bool = Form(False),
) -> Any:
    settings = request.app.state.settings
    store = request.app.state.store

    n = len(files)
    if n == 0:
        return _error_response(ErrorCode.BATCH_TOO_LARGE,
                               "至少需要 1 个文件", 400)
    if n > settings.batch_max:
        return _error_response(
            ErrorCode.BATCH_TOO_LARGE,
            f"单次批量最多 {settings.batch_max} 个文件（收到 {n}）",
            400,
        )

    remaining = settings.queue_max - store.queue_size()
    if remaining <= 0 or (remaining < n and not partial_ok):
        return _error_response(
            ErrorCode.QUEUE_FULL,
            f"队列剩余 {max(remaining, 0)} 槽位，本批 {n} 个文件",
            429, retry_after_s=60,
        )

    submitted: list[BatchItemSubmitted] = []
    rejected: list[BatchItemRejected] = []

    for i, file in enumerate(files):
        if i >= remaining:
            rejected.append(BatchItemRejected(
                filename=file.filename or "upload.pdf",
                code=ErrorCode.QUEUE_FULL.value,
                message=f"队列已满（已接受前 {remaining} 个）",
                hint=hint_for(ErrorCode.QUEUE_FULL),
            ))
            continue

        body, status = await _submit_one(file, request)
        if status == 202:
            submitted.append(BatchItemSubmitted(
                filename=file.filename or "upload.pdf",
                job_id=body.job_id,
                slug=body.slug,
                poll_url=body.poll_url,
            ))
        else:
            err = body["error"]
            rejected.append(BatchItemRejected(
                filename=file.filename or "upload.pdf",
                code=err["code"],
                message=err["message"],
                hint=err.get("hint", ""),
            ))

    summary = BatchSummary(total=n, submitted=len(submitted),
                           rejected=len(rejected))
    response = BatchExtractResponse(
        submitted=submitted, rejected=rejected, summary=summary,
    )

    if len(submitted) == 0:
        status_code = 400
    elif len(rejected) == 0:
        status_code = 202
    else:
        status_code = 207

    return JSONResponse(status_code=status_code,
                        content=response.model_dump())


@router.get("/jobs/{job_id}")
def get_job(request: Request, job_id: str) -> Any:
    store = request.app.state.store
    j = store.get_job(job_id)
    if j is None:
        return _error_response(ErrorCode.JOB_NOT_FOUND,
                               "job_id 不存在或已过期", 404)
    return j


@router.get("/jobs/{job_id}/result")
def get_result(request: Request, job_id: str) -> Any:
    store = request.app.state.store
    j = store.get_job(job_id)
    if j is None:
        return _error_response(ErrorCode.JOB_NOT_FOUND,
                               "job_id 不存在或已过期", 404)
    if j["status"] == "failed":
        return _error_response(ErrorCode.JOB_FAILED,
                               "任务已失败，无可拉取结果", 410)
    if j["status"] != "done":
        return _error_response(ErrorCode.JOB_NOT_DONE,
                               f"任务尚未完成（当前 status={j['status']}）",
                               409)
    result = store.get_result(job_id)
    if result is None:
        return _error_response(ErrorCode.JOB_NOT_FOUND,
                               "结果已过期或丢失", 404)
    return result


@router.post("/admin/refresh-index")
def refresh_index(request: Request) -> Any:
    import time
    store = request.app.state.store
    settings = request.app.state.settings
    if not settings.polarion_username or not settings.polarion_token:
        return _error_response(ErrorCode.MISSING_ENV,
                               "POLARION_USERNAME / POLARION_TOKEN 未配置",
                               500)
    owner = str(os.getpid())
    if not store.try_acquire_polarion_lock(owner=owner):
        return _error_response(ErrorCode.POLARION_DOWN,
                               "已有另一刷新在进行中，请稍后再试", 503,
                               retry_after_s=10)
    t0 = time.time()
    try:
        from core.run import refresh_polarion_index
        rows = refresh_polarion_index()
    except Exception as e:
        store.release_polarion_lock(owner)
        return _error_response(ErrorCode.POLARION_DOWN, str(e), 503)
    finally:
        store.release_polarion_lock(owner)
    from core.mapping import query as mq
    return RefreshResponse(
        status="ok", rows=rows, elapsed_s=time.time() - t0,
        cache_dir=str(mq._CACHE_DIR), refreshed_at=_now_iso(),
    )


@router.get("/admin/index-status")
def index_status(request: Request) -> Any:
    from core.mapping import query as mq
    cache_dir = Path(mq._CACHE_DIR)
    md = cache_dir / "CPM_DeviceIndexAssignment" / "CPM_DeviceIndexAssignment.md"
    parsed = cache_dir / "parsed_index.json"
    if md.exists():
        mtime = datetime.utcfromtimestamp(md.stat().st_mtime).strftime(
            "%Y-%m-%dT%H:%M:%SZ")
        age = datetime.utcnow().timestamp() - md.stat().st_mtime
        is_fresh = age < mq._CACHE_MAX_AGE_S
    else:
        mtime, age, is_fresh = None, None, False
    rows = None
    version = None
    if parsed.exists():
        import json
        try:
            d = json.loads(parsed.read_text())
            # parsed_index.json 由 mapping.query._persist_parsed 写出，
            # 行数在 "rows" 键下（旧代码误读 "entries" → 永远 0）。
            rows = len(d.get("rows", []))
            version = d.get("version")
        except Exception:
            pass
    from core.mapping import polarion_client
    last_err, _ = mq.last_refresh_error()
    tok = polarion_client.token_expiry_info()
    return IndexStatusResponse(
        cache_dir=str(cache_dir),
        md_mtime=mtime, md_age_s=age, is_fresh=is_fresh,
        rows=rows, format_version=version,
        in_memory_table_loaded=bool(mq._TABLE),
        last_refresh_error=last_err,
        token_expires_in_days=tok["days_remaining"] if tok else None,
        token_expired=tok["expired"] if tok else None,
    )


@router.get("/confidence", response_model=None)
def get_confidence():
    """Return module-level confidence baseline as JSON.

    503 if baseline.json not yet generated (run aggregate CLI first).
    """
    if not BASELINE_PATH.exists():
        raise HTTPException(
            status_code=503,
            detail="confidence baseline not yet built",
        )
    return json.loads(BASELINE_PATH.read_text())


@router.get("/healthz")
def healthz(request: Request) -> Any:
    import time
    settings = request.app.state.settings
    store = request.app.state.store
    started_at = request.app.state.started_at
    try:
        store.r.ping()
        redis_status = "ok"
    except Exception:
        redis_status = "ng"
    env_status = "ok" if settings.anthropic_auth_token else "ng"
    overall = "ok" if redis_status == "ok" and env_status == "ok" else "degraded"

    from core.mapping import query as mq
    from core.mapping import polarion_client
    last_err, _ = mq.last_refresh_error()
    tok = polarion_client.token_expiry_info()
    if last_err:
        polarion_status = "refresh_failed"
    elif tok and tok["expired"]:
        polarion_status = "token_expired"
    else:
        polarion_status = "ok"
    if polarion_status != "ok" and overall == "ok":
        overall = "degraded"

    queued = sum(1 for _ in store.scan_by_status("queued"))
    running = sum(1 for _ in store.scan_by_status("running"))
    return HealthResponse(
        status=overall, redis=redis_status, anthropic_env=env_status,
        uptime_s=time.time() - started_at,
        jobs={"queued": queued, "running": running,
              "total_alive": queued + running},
        polarion=polarion_status,
    )
