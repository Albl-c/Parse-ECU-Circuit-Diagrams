import pytest
from backend.errors import (
    ErrorCode,
    InvalidPDFError,
    L0EmptyJobError,
    classify_exception,
)


def test_error_code_membership():
    codes = {c.value for c in ErrorCode}
    assert "INVALID_PDF" in codes
    assert "L0_FAILED" in codes
    assert "WORKER_DIED" in codes
    assert "STUCK_TIMEOUT" in codes
    assert "INTERNAL_ERROR" in codes


def test_classify_invalid_pdf():
    code, msg, retriable = classify_exception(InvalidPDFError("bad header"))
    assert code == ErrorCode.INVALID_PDF
    assert msg == "bad header"
    assert retriable is False


def test_classify_l0_empty():
    code, _, retriable = classify_exception(L0EmptyJobError("no pins"))
    assert code == ErrorCode.L0_FAILED
    assert retriable is False


def test_classify_filenotfound():
    code, _, _ = classify_exception(FileNotFoundError("/tmp/x.pdf"))
    assert code == ErrorCode.INVALID_PDF


def test_classify_unknown_falls_back_to_internal():
    code, msg, retriable = classify_exception(ValueError("weird"))
    assert code == ErrorCode.INTERNAL_ERROR
    assert "ValueError" in msg
    assert retriable is True


def test_classify_render_failed():
    from backend.errors import RenderFailedError
    code, msg, retriable = classify_exception(RenderFailedError("png broken"))
    assert code == ErrorCode.RENDER_FAILED
    assert msg == "png broken"
    assert retriable is False


def test_classify_upstream_error_retriable():
    from backend.errors import UpstreamError
    code, msg, retriable = classify_exception(UpstreamError("anthropic 5xx"))
    assert code == ErrorCode.UPSTREAM_DOWN
    assert msg == "anthropic 5xx"
    assert retriable is True


def test_classify_pipeline_l0_empty_error_maps_to_l0_failed():
    """pipeline 的真 L0EmptyError 也要识别为 L0_FAILED，不退化到 INTERNAL_ERROR"""
    from core.pipeline.exceptions import L0EmptyError
    code, msg, retriable = classify_exception(L0EmptyError("no pins"))
    assert code == ErrorCode.L0_FAILED
    assert retriable is False


def test_batch_too_large_is_non_retriable():
    from backend.errors import ErrorCode, is_retriable, hint_for
    assert ErrorCode.BATCH_TOO_LARGE.value == "BATCH_TOO_LARGE"
    assert is_retriable(ErrorCode.BATCH_TOO_LARGE) is False
    assert "上限" in hint_for(ErrorCode.BATCH_TOO_LARGE)
