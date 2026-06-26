import sys
import types

import pytest
import fakeredis

from backend.storage import JobStore


def _stub_fitz():
    fitz_stub = types.ModuleType("fitz")
    fitz_stub.FileDataError = type("FileDataError", (Exception,), {})
    fitz_stub.EmptyFileError = type("EmptyFileError", (Exception,), {})

    class _FakePix:
        def save(self, path):
            from pathlib import Path as _P
            _P(path).write_bytes(b"\x89PNG\r\n\x1a\n")

    class _FakePage:
        def get_pixmap(self, *a, **kw):
            return _FakePix()

    class _FakeDoc:
        def __getitem__(self, i):
            return _FakePage()

        def close(self):
            pass

    fitz_stub.open = lambda *a, **kw: _FakeDoc()
    fitz_stub.Matrix = lambda *a, **kw: None
    sys.modules["fitz"] = fitz_stub


def _stub_anthropic():
    anth = types.ModuleType("anthropic")
    anth.Anthropic = lambda *a, **kw: object()
    sys.modules["anthropic"] = anth


def _stub_pil():
    pil = types.ModuleType("PIL")
    sys.modules["PIL"] = pil
    for sub in ("Image", "ImageDraw", "ImageFont"):
        m = types.ModuleType(f"PIL.{sub}")
        sys.modules[f"PIL.{sub}"] = m
        setattr(pil, sub, m)


def _ensure(name, build_stub):
    """优先用真实模块；仅当真正 import 失败时才装空 stub。

    这里在 conftest 模块级运行，先于同目录测试模块被收集，避免某个测试
    无脑往 sys.modules 塞空 stub 把真模块顶掉、污染后续依赖真模块的测试。
    """
    try:
        __import__(name)
    except Exception:
        build_stub()


_ensure("fitz", _stub_fitz)
_ensure("anthropic", _stub_anthropic)
_ensure("PIL", _stub_pil)


@pytest.fixture
def store():
    return JobStore(fakeredis.FakeRedis(decode_responses=True), 3600)
