from __future__ import annotations

from enum import Enum


def _fitz_errors() -> tuple:
    try:
        import fitz
    except Exception:
        return ()
    return (fitz.FileDataError, fitz.EmptyFileError)


def _pipeline_l0_empty_cls():
    try:
        from core.pipeline.exceptions import L0EmptyError
        return L0EmptyError
    except Exception:
        return None


class ErrorCode(str, Enum):
    INVALID_PDF = "INVALID_PDF"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    UNSUPPORTED_MEDIA_TYPE = "UNSUPPORTED_MEDIA_TYPE"
    QUEUE_FULL = "QUEUE_FULL"
    JOB_NOT_FOUND = "JOB_NOT_FOUND"
    JOB_NOT_DONE = "JOB_NOT_DONE"
    JOB_FAILED = "JOB_FAILED"
    RENDER_FAILED = "RENDER_FAILED"
    L0_FAILED = "L0_FAILED"
    UPSTREAM_DOWN = "UPSTREAM_DOWN"
    WORKER_DIED = "WORKER_DIED"
    STUCK_TIMEOUT = "STUCK_TIMEOUT"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    POLARION_DOWN = "POLARION_DOWN"
    MISSING_ENV = "MISSING_ENV"
    BATCH_TOO_LARGE = "BATCH_TOO_LARGE"


class InvalidPDFError(Exception):
    pass


class RenderFailedError(Exception):
    pass


class L0EmptyJobError(Exception):
    """API 层用，包一下 pipeline 抛出来的 L0 空异常."""


class UpstreamError(Exception):
    pass


_HINTS = {
    ErrorCode.INVALID_PDF: "请确认文件未损坏后重传",
    ErrorCode.FILE_TOO_LARGE: "上传文件不能超过 50MB",
    ErrorCode.RENDER_FAILED: "PDF 文件损坏或加密，检查后重传",
    ErrorCode.L0_FAILED: "确认上传的是 DCU 接线图纸；非 DCU 图纸或扫描 PDF 不支持",
    ErrorCode.UPSTREAM_DOWN: "AI 服务暂时不可用，稍后重试",
    ErrorCode.WORKER_DIED: "服务异常中断，请重新上传该 PDF",
    ErrorCode.STUCK_TIMEOUT: "任务超时，请重新上传",
    ErrorCode.INTERNAL_ERROR: "内部错误，请联系管理员（附上 trace_id）",
    ErrorCode.QUEUE_FULL: "服务端任务队列已满，请稍后再试",
    ErrorCode.POLARION_DOWN: "Polarion 服务暂时不可用，稍后重试",
    ErrorCode.MISSING_ENV: "服务端未配置必要凭证，请联系管理员",
    ErrorCode.JOB_NOT_FOUND: "job_id 不存在或已过期（默认保留 7 天）",
    ErrorCode.JOB_NOT_DONE: "任务尚未完成，请继续轮询 GET /jobs/{id}",
    ErrorCode.JOB_FAILED: "任务已失败，无可拉取结果",
    ErrorCode.UNSUPPORTED_MEDIA_TYPE: "Content-Type 必须是 application/pdf",
    ErrorCode.BATCH_TOO_LARGE: "单次批量上传文件数超过上限，请拆分",
}

_RETRIABLE = {
    ErrorCode.QUEUE_FULL,
    ErrorCode.UPSTREAM_DOWN,
    ErrorCode.WORKER_DIED,
    ErrorCode.STUCK_TIMEOUT,
    ErrorCode.INTERNAL_ERROR,
    ErrorCode.POLARION_DOWN,
    ErrorCode.JOB_NOT_DONE,
}


def hint_for(code: ErrorCode) -> str:
    return _HINTS.get(code, "")


def is_retriable(code: ErrorCode) -> bool:
    return code in _RETRIABLE


def classify_exception(exc: BaseException) -> tuple[ErrorCode, str, bool]:
    """把 run_pipeline 抛出的异常映射成 (code, message, retriable)."""
    fitz_errs = _fitz_errors()
    if fitz_errs and isinstance(exc, fitz_errs):
        c = ErrorCode.RENDER_FAILED
        return c, str(exc), is_retriable(c)
    if isinstance(exc, (InvalidPDFError, FileNotFoundError)):
        c = ErrorCode.INVALID_PDF
    elif isinstance(exc, RenderFailedError):
        c = ErrorCode.RENDER_FAILED
    elif isinstance(exc, L0EmptyJobError):
        c = ErrorCode.L0_FAILED
    elif (_PipelineL0 := _pipeline_l0_empty_cls()) is not None and isinstance(exc, _PipelineL0):
        c = ErrorCode.L0_FAILED
    elif isinstance(exc, UpstreamError):
        c = ErrorCode.UPSTREAM_DOWN
    else:
        c = ErrorCode.INTERNAL_ERROR

    if c == ErrorCode.INTERNAL_ERROR:
        msg = f"{type(exc).__name__}: {exc}"
    else:
        msg = str(exc)
    return c, msg, is_retriable(c)
