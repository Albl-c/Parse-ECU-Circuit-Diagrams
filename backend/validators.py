from __future__ import annotations

from backend.errors import InvalidPDFError


class FileTooLargeError(Exception):
    pass


def validate_pdf_header(first_bytes: bytes) -> None:
    if not first_bytes.startswith(b"%PDF-"):
        raise InvalidPDFError(
            "上传文件缺少 %PDF- 文件头，不是有效 PDF"
        )


def validate_pdf_size(size_bytes: int, max_mb: int) -> None:
    if size_bytes > max_mb * 1024 * 1024:
        raise FileTooLargeError(
            f"文件大小 {size_bytes/1024/1024:.1f}MB 超过上限 {max_mb}MB"
        )
