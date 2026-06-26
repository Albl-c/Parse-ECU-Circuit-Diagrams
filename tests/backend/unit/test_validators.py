import pytest
from backend.validators import (
    validate_pdf_header, validate_pdf_size,
)
from backend.errors import InvalidPDFError, ErrorCode


def test_pdf_header_ok():
    validate_pdf_header(b"%PDF-1.4\n...")  # 不抛


def test_pdf_header_bad():
    with pytest.raises(InvalidPDFError):
        validate_pdf_header(b"not a pdf")


def test_pdf_size_ok():
    validate_pdf_size(10 * 1024 * 1024, max_mb=50)


def test_pdf_size_too_large():
    from backend.errors import ErrorCode
    with pytest.raises(Exception) as ei:
        validate_pdf_size(100 * 1024 * 1024, max_mb=50)
    assert "50" in str(ei.value)
