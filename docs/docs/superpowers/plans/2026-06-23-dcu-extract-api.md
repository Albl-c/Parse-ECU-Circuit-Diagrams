# DCU Wiring Extract API Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把现有 `dcu_wiring_extract` 模块封装成一个 HTTP 服务（FastAPI），让总项目通过 multipart 上传 PDF + 异步 job + Redis 拿结果。

**Architecture:** 新增 `dcu_extract_api/` 子包，单 FastAPI 进程 + 进程内 `ThreadPoolExecutor(3)` 跑 pipeline；job 状态与最终 JSON 存 Redis（TTL 7d）；中间产物落本地盘。pipeline 业务代码不动，只新增可选 `ProgressReporter` 参数与 `L0EmptyError` 异常类。

**Tech Stack:** Python 3.11 / FastAPI / uvicorn / redis-py / pytest / fakeredis / 现有 `dcu_wiring_extract` pipeline

**Spec:** `docs/superpowers/specs/2026-06-23-dcu-extract-api-design.md`

---

## File Structure

新增/修改清单（路径相对 `/home/chenxinyu/cl/`）：

```
dcu_extract_api/                            ← 新子包
├── __init__.py
├── config.py                               # env 配置 → Settings dataclass
├── errors.py                               # ErrorCode 枚举、异常类、映射函数
├── schemas.py                              # Pydantic 请求/响应模型
├── storage.py                              # Redis 封装：job/result/slug/queue
├── progress.py                             # RedisProgressReporter
├── validators.py                           # PDF 文件头/大小校验
├── job_runner.py                           # ThreadPool、run_job、reap、watchdog、磁盘清理
├── routes.py                               # FastAPI 路由
├── main.py                                 # FastAPI app + lifespan
├── requirements.txt
└── tests/
    ├── __init__.py
    ├── conftest.py                         # 公共 fixture
    ├── unit/
    │   ├── test_errors.py
    │   ├── test_validators.py
    │   ├── test_storage.py
    │   ├── test_progress.py
    │   └── test_config.py
    ├── integration/
    │   ├── conftest.py                     # TestClient + fakeredis + mock run_pipeline
    │   ├── test_happy_path.py
    │   ├── test_pipeline_failures.py
    │   ├── test_reap_orphan.py
    │   ├── test_watchdog.py
    │   ├── test_queue_full.py
    │   ├── test_concurrent_slug.py
    │   ├── test_polarion_refresh.py
    │   └── test_error_schema.py
    └── e2e/
        └── test_real_pdf.py                # 真 PDF + 真 Anthropic（手动跑）

dcu_wiring_extract/pipeline/exceptions.py   ← 新文件，新增 L0EmptyError
dcu_wiring_extract/pipeline/types.py        ← 修改：加 ProgressReporter Protocol
dcu_wiring_extract/pipeline/controller.py   ← 修改：加 reporter 参数、raise L0EmptyError

deploy/dcu-extract-api.service              ← 新增 systemd unit 模板
deploy/README.md                            ← 部署文档
```

---

## 实施约定

- Python 3.11，所有命令工作目录 `/home/chenxinyu/cl/`
- 每个 Task 完成后提交一次 commit
- 测试运行：`cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/<path> -v`
- 不要 `cd` 进入子目录跑测试；保持 `dcu_wiring_extract` 与 `dcu_extract_api` 的 import 关系稳定
- 提交前不要跑 `pip install -e .` 之类全局副作用命令；依赖在 venv 里
- 所有新代码默认无 docstring/comment；只在 *why is non-obvious* 时加一行

---

## Task 1: 项目骨架与 requirements

**Files:**
- Create: `dcu_extract_api/__init__.py`
- Create: `dcu_extract_api/requirements.txt`
- Create: `dcu_extract_api/tests/__init__.py`
- Create: `dcu_extract_api/tests/conftest.py`

- [ ] **Step 1: 创建子包骨架**

```bash
mkdir -p /home/chenxinyu/cl/dcu_extract_api/tests/unit \
         /home/chenxinyu/cl/dcu_extract_api/tests/integration \
         /home/chenxinyu/cl/dcu_extract_api/tests/e2e
```

- [ ] **Step 2: 写 `dcu_extract_api/__init__.py`**

```python
__version__ = "0.1.0"
```

- [ ] **Step 3: 写 `dcu_extract_api/requirements.txt`**

```
fastapi>=0.110,<1
uvicorn[standard]>=0.27
python-multipart>=0.0.9
redis>=5.0
pydantic>=2
pytest>=8
fakeredis>=2.20
httpx>=0.27
```

- [ ] **Step 4: 写 `dcu_extract_api/tests/__init__.py`**

空文件即可。

- [ ] **Step 5: 写 `dcu_extract_api/tests/conftest.py`**

```python
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))
```

- [ ] **Step 6: 验证 import 路径可用**

```bash
cd /home/chenxinyu/cl
python -c "from dcu_extract_api import __version__; print(__version__)"
```

Expected: `0.1.0`

- [ ] **Step 7: Commit**

```bash
git add dcu_extract_api/
git commit -m "feat(api): 项目骨架与 requirements"
```

---

## Task 2: Config 模块

**Files:**
- Create: `dcu_extract_api/config.py`
- Create: `dcu_extract_api/tests/unit/test_config.py`
- Create: `dcu_extract_api/tests/unit/__init__.py`

- [ ] **Step 1: 写测试 `dcu_extract_api/tests/unit/test_config.py`**

```python
import os
import pytest
from dcu_extract_api.config import Settings, load_settings


def test_defaults(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    s = load_settings()
    assert s.pdf_concurrency == 3
    assert s.pin_concurrency == 4
    assert s.queue_max == 50
    assert s.job_ttl_days == 7
    assert s.stuck_timeout_s == 600
    assert s.max_pdf_mb == 50
    assert s.redis_url == "redis://localhost:6379/0"


def test_override_from_env(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("DCU_PDF_CONCURRENCY", "5")
    monkeypatch.setenv("DCU_QUEUE_MAX", "100")
    s = load_settings()
    assert s.pdf_concurrency == 5
    assert s.queue_max == 100


def test_missing_required_raises(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("ANTHROPIC_BASE_URL", raising=False)
    with pytest.raises(RuntimeError) as ei:
        load_settings()
    assert "ANTHROPIC_AUTH_TOKEN" in str(ei.value)
```

- [ ] **Step 2: 跑测试确认失败**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/unit/test_config.py -v
```

Expected: 全部 FAIL（模块不存在）

- [ ] **Step 3: 实现 `dcu_extract_api/config.py`**

```python
from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    anthropic_auth_token: str
    anthropic_base_url: str
    polarion_username: str | None
    polarion_token: str | None
    redis_url: str
    pdf_concurrency: int
    pin_concurrency: int
    queue_max: int
    job_ttl_days: int
    stuck_timeout_s: int
    max_pdf_mb: int
    log_level: str


def _required(name: str) -> str:
    v = os.environ.get(name)
    if not v:
        raise RuntimeError(f"环境变量 {name} 未设置")
    return v


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, str(default)))


def load_settings() -> Settings:
    return Settings(
        anthropic_auth_token=_required("ANTHROPIC_AUTH_TOKEN"),
        anthropic_base_url=_required("ANTHROPIC_BASE_URL"),
        polarion_username=os.environ.get("POLARION_USERNAME"),
        polarion_token=os.environ.get("POLARION_TOKEN"),
        redis_url=os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
        pdf_concurrency=_int("DCU_PDF_CONCURRENCY", 3),
        pin_concurrency=_int("DCU_PIN_CONCURRENCY", 4),
        queue_max=_int("DCU_QUEUE_MAX", 50),
        job_ttl_days=_int("DCU_JOB_TTL_DAYS", 7),
        stuck_timeout_s=_int("DCU_STUCK_TIMEOUT_S", 600),
        max_pdf_mb=_int("DCU_MAX_PDF_MB", 50),
        log_level=os.environ.get("DCU_LOG_LEVEL", "info"),
    )
```

- [ ] **Step 4: 写 `dcu_extract_api/tests/unit/__init__.py`**

空文件。

- [ ] **Step 5: 跑测试确认通过**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/unit/test_config.py -v
```

Expected: 3 passed

- [ ] **Step 6: Commit**

```bash
git add dcu_extract_api/config.py dcu_extract_api/tests/unit/
git commit -m "feat(api): config 模块（env 加载 + 校验）"
```

---

## Task 3: Errors 模块（错误码、异常、映射）

**Files:**
- Create: `dcu_extract_api/errors.py`
- Create: `dcu_extract_api/tests/unit/test_errors.py`

- [ ] **Step 1: 写测试 `dcu_extract_api/tests/unit/test_errors.py`**

```python
import pytest
from dcu_extract_api.errors import (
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
```

- [ ] **Step 2: 跑测试确认失败**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/unit/test_errors.py -v
```

Expected: FAIL（模块不存在）

- [ ] **Step 3: 实现 `dcu_extract_api/errors.py`**

```python
from __future__ import annotations

from enum import Enum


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
    if isinstance(exc, (InvalidPDFError, FileNotFoundError)):
        c = ErrorCode.INVALID_PDF
    elif isinstance(exc, RenderFailedError):
        c = ErrorCode.RENDER_FAILED
    elif isinstance(exc, L0EmptyJobError):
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
```

- [ ] **Step 4: 跑测试确认通过**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/unit/test_errors.py -v
```

Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add dcu_extract_api/errors.py dcu_extract_api/tests/unit/test_errors.py
git commit -m "feat(api): errors 模块（ErrorCode 枚举 + 异常映射）"
```

---

## Task 4: Pipeline 端 — 新增 L0EmptyError 与 ProgressReporter

**Files:**
- Create: `dcu_wiring_extract/pipeline/exceptions.py`
- Modify: `dcu_wiring_extract/pipeline/types.py`
- Modify: `dcu_wiring_extract/pipeline/controller.py`

### 4.1 新增 exceptions.py

- [ ] **Step 1: 写 `dcu_wiring_extract/pipeline/exceptions.py`**

```python
class L0EmptyError(Exception):
    """L0 probe 阶段未抽到任何 connector pin，整张 PDF 无法处理."""


class RenderError(Exception):
    """PDF 渲染失败（PyMuPDF 抛错或 PNG 路径不可读）."""
```

### 4.2 ProgressReporter Protocol

- [ ] **Step 2: 在 `dcu_wiring_extract/pipeline/types.py` 末尾添加**

先用 Read 看一下当前 types.py 顶部已经有什么 import，避免重复：

```bash
head -20 /home/chenxinyu/cl/dcu_wiring_extract/pipeline/types.py
```

然后在文件末尾追加：

```python
from typing import Protocol, runtime_checkable


@runtime_checkable
class ProgressReporter(Protocol):
    """run_pipeline 内部进度回调；API 层注入实现，CLI 路径传 None."""

    def on_stage(self, stage: str) -> None: ...
    def on_pin_start(self, pin_id: str) -> None: ...
    def on_pin_done(self, pin_id: str, ok: bool) -> None: ...
    def on_warning(self, warning: dict) -> None: ...
```

### 4.3 修改 controller.py：注入 reporter + raise L0EmptyError

- [ ] **Step 3: 修改 `dcu_wiring_extract/pipeline/controller.py`**

第一步：在 import 段加：

```python
from dcu_wiring_extract.pipeline.exceptions import L0EmptyError
from dcu_wiring_extract.pipeline.types import ProgressReporter
```

第二步：修改 `run_pipeline` 签名，加 `reporter: Optional[ProgressReporter] = None`：

```python
def run_pipeline(pdf_path: Path, png_path: Optional[Path], out_dir: Path,
                 client, reporter: Optional[ProgressReporter] = None) -> PipelineResult:
```

第三步：在合适位置（参考现状代码结构）插入 reporter 回调；找到现有 try/except L0 失败路径（grep `_l0_mode` 那一段），在 L0 完成且 `no_pin_tasks` 时改为抛 `L0EmptyError`：

原代码（参考行 ~110）：

```python
if not tasks:
    return PipelineResult(interfaces=[], pdf_stem=pdf_stem,
                          error="no_pin_tasks", l0_mode=_l0_mode)
```

改为：

```python
if not tasks:
    raise L0EmptyError(
        f"L0 probe 未抽到任何 connector pin（mode={_l0_mode}, pdf={pdf_path.name}）"
    )
```

第四步：在 stage 切换点调 `reporter.on_stage`：
- L0 开始前：`if reporter: reporter.on_stage("L0_probe")`
- 进入 pin loop 前：`if reporter: reporter.on_stage("L1_bfs")`
- 写 JSON 前：`if reporter: reporter.on_stage("L4_persist")`

第五步：在 pin loop（找到 `concurrent.futures.ThreadPoolExecutor` 那段）的每个 pin 完成回调里调 `reporter.on_pin_start` / `on_pin_done`。具体行号以现状代码为准；最小侵入：在 `_process_one_pin` 包一层 wrapper，wrapper 里报告。

如果现状代码不容易插入，可暂时只在 L1 crash 的 except 分支加 `reporter.on_warning(...)`：

```python
except Exception as e:
    logger.error("[L1] crash for pin %s: %r", task.pin_id, e)
    if reporter:
        reporter.on_warning({
            "pin_id": task.pin_id,
            "stage": "L1_bfs",
            "error": f"{type(e).__name__}: {e}",
        })
    l1 = L1Result(..., opus_error=f"l1_crash: {e!r}")
```

### 4.4 兼容性测试

- [ ] **Step 4: 写 pipeline 端的兼容测试 `dcu_wiring_extract/pipeline/tests/test_reporter_compat.py`**

```python
from dcu_wiring_extract.pipeline.types import ProgressReporter


class DummyReporter:
    def __init__(self):
        self.calls = []

    def on_stage(self, stage):
        self.calls.append(("stage", stage))

    def on_pin_start(self, pin_id):
        self.calls.append(("pin_start", pin_id))

    def on_pin_done(self, pin_id, ok):
        self.calls.append(("pin_done", pin_id, ok))

    def on_warning(self, warning):
        self.calls.append(("warning", warning))


def test_reporter_protocol_check():
    r = DummyReporter()
    assert isinstance(r, ProgressReporter)
```

- [ ] **Step 5: 跑兼容测试**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_wiring_extract/pipeline/tests/test_reporter_compat.py -v
```

Expected: 1 passed

- [ ] **Step 6: 跑现有 pipeline 测试确认无回归**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_wiring_extract/pipeline/tests/ -v
```

Expected: 全绿（reporter 默认 None 时行为不变）

- [ ] **Step 7: Commit**

```bash
git add dcu_wiring_extract/pipeline/exceptions.py \
        dcu_wiring_extract/pipeline/types.py \
        dcu_wiring_extract/pipeline/controller.py \
        dcu_wiring_extract/pipeline/tests/test_reporter_compat.py
git commit -m "feat(pipeline): 加 L0EmptyError + ProgressReporter Protocol"
```

---

## Task 5: Validators 模块（PDF 文件头/大小）

**Files:**
- Create: `dcu_extract_api/validators.py`
- Create: `dcu_extract_api/tests/unit/test_validators.py`

- [ ] **Step 1: 写测试**

```python
# dcu_extract_api/tests/unit/test_validators.py
import pytest
from dcu_extract_api.validators import (
    validate_pdf_header, validate_pdf_size,
)
from dcu_extract_api.errors import InvalidPDFError, ErrorCode


def test_pdf_header_ok():
    validate_pdf_header(b"%PDF-1.4\n...")  # 不抛


def test_pdf_header_bad():
    with pytest.raises(InvalidPDFError):
        validate_pdf_header(b"not a pdf")


def test_pdf_size_ok():
    validate_pdf_size(10 * 1024 * 1024, max_mb=50)


def test_pdf_size_too_large():
    from dcu_extract_api.errors import ErrorCode
    with pytest.raises(Exception) as ei:
        validate_pdf_size(100 * 1024 * 1024, max_mb=50)
    assert "50" in str(ei.value)
```

- [ ] **Step 2: 跑测试确认失败**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/unit/test_validators.py -v
```

- [ ] **Step 3: 实现 `dcu_extract_api/validators.py`**

```python
from __future__ import annotations

from dcu_extract_api.errors import InvalidPDFError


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
```

- [ ] **Step 4: 跑测试确认通过**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/unit/test_validators.py -v
```

Expected: 4 passed

- [ ] **Step 5: Commit**

```bash
git add dcu_extract_api/validators.py dcu_extract_api/tests/unit/test_validators.py
git commit -m "feat(api): validators 模块（PDF 头 + 大小）"
```

---

## Task 6: Storage 模块（Redis 封装）

**Files:**
- Create: `dcu_extract_api/storage.py`
- Create: `dcu_extract_api/tests/unit/test_storage.py`

- [ ] **Step 1: 写测试 `dcu_extract_api/tests/unit/test_storage.py`**

```python
import json
import pytest
import fakeredis

from dcu_extract_api.storage import JobStore


@pytest.fixture
def store():
    r = fakeredis.FakeRedis(decode_responses=True)
    return JobStore(r, ttl_seconds=3600)


def test_create_and_get_job(store):
    store.create_job("abc", {"status": "queued", "slug": "1_x"})
    j = store.get_job("abc")
    assert j["status"] == "queued"
    assert j["slug"] == "1_x"


def test_update_job(store):
    store.create_job("abc", {"status": "queued"})
    store.update_job("abc", {"status": "running", "stage": "L0_probe"})
    j = store.get_job("abc")
    assert j["status"] == "running"
    assert j["stage"] == "L0_probe"


def test_get_missing_returns_none(store):
    assert store.get_job("no-such") is None


def test_set_and_get_result(store):
    store.create_job("abc", {"status": "running"})
    store.set_result("abc", {"interfaces": [{"connector": "X305", "pin": 8}]})
    r = store.get_result("abc")
    assert r["interfaces"][0]["connector"] == "X305"


def test_allocate_slug_atomic(store):
    s1 = store.allocate_slug()
    s2 = store.allocate_slug()
    assert s1.startswith("1_")
    assert s2.startswith("2_")


def test_queue_size_and_register(store):
    assert store.queue_size() == 0
    store.register_active("j1")
    store.register_active("j2")
    assert store.queue_size() == 2
    store.unregister_active("j1")
    assert store.queue_size() == 1


def test_scan_running_jobs(store):
    store.create_job("a", {"status": "running"})
    store.create_job("b", {"status": "done"})
    store.create_job("c", {"status": "running"})
    ids = sorted(store.scan_by_status("running"))
    assert ids == ["a", "c"]
```

- [ ] **Step 2: 跑测试确认失败**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/unit/test_storage.py -v
```

- [ ] **Step 3: 实现 `dcu_extract_api/storage.py`**

```python
from __future__ import annotations

import json
from datetime import datetime
from typing import Any, Iterable, Optional

import redis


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

    def release_polarion_lock(self) -> None:
        self.r.delete("polarion_refresh_lock")
```

- [ ] **Step 4: 跑测试确认通过**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/unit/test_storage.py -v
```

Expected: 7 passed

- [ ] **Step 5: Commit**

```bash
git add dcu_extract_api/storage.py dcu_extract_api/tests/unit/test_storage.py
git commit -m "feat(api): storage 模块（Redis 封装 job/result/slug/queue）"
```

---

## Task 7: Progress Reporter

**Files:**
- Create: `dcu_extract_api/progress.py`
- Create: `dcu_extract_api/tests/unit/test_progress.py`

- [ ] **Step 1: 写测试 `dcu_extract_api/tests/unit/test_progress.py`**

```python
import pytest
import fakeredis

from dcu_extract_api.storage import JobStore
from dcu_extract_api.progress import RedisProgressReporter


@pytest.fixture
def store():
    return JobStore(fakeredis.FakeRedis(decode_responses=True), 3600)


def test_on_stage_updates_redis(store):
    store.create_job("j1", {"status": "running"})
    r = RedisProgressReporter("j1", store)
    r.on_stage("L1_bfs")
    j = store.get_job("j1")
    assert j["stage"] == "L1_bfs"


def test_on_pin_start_adds_current(store):
    store.create_job("j1", {"status": "running",
                            "progress": {"pins_total": 5,
                                         "pins_done": 0,
                                         "current_pins": []}})
    r = RedisProgressReporter("j1", store)
    r.on_pin_start("X305_8")
    j = store.get_job("j1")
    assert "X305_8" in j["progress"]["current_pins"]


def test_on_pin_done_increments_and_removes(store):
    store.create_job("j1", {"status": "running",
                            "progress": {"pins_total": 5,
                                         "pins_done": 0,
                                         "current_pins": ["X305_8"]}})
    r = RedisProgressReporter("j1", store)
    r.on_pin_done("X305_8", ok=True)
    j = store.get_job("j1")
    assert j["progress"]["pins_done"] == 1
    assert "X305_8" not in j["progress"]["current_pins"]
    assert "last_heartbeat_at" in j


def test_on_warning_appends(store):
    store.create_job("j1", {"status": "running", "warnings": []})
    r = RedisProgressReporter("j1", store)
    r.on_warning({"pin_id": "X305_8", "stage": "L1_bfs", "error": "x"})
    j = store.get_job("j1")
    assert len(j["warnings"]) == 1
    assert j["warnings"][0]["pin_id"] == "X305_8"


def test_set_pins_total_initializes_progress(store):
    store.create_job("j1", {"status": "running"})
    r = RedisProgressReporter("j1", store)
    r.set_pins_total(42)
    j = store.get_job("j1")
    assert j["progress"]["pins_total"] == 42
    assert j["progress"]["pins_done"] == 0
    assert j["progress"]["current_pins"] == []
```

- [ ] **Step 2: 跑测试确认失败**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/unit/test_progress.py -v
```

- [ ] **Step 3: 实现 `dcu_extract_api/progress.py`**

```python
from __future__ import annotations

import threading
from datetime import datetime

from dcu_extract_api.storage import JobStore


def _now_iso() -> str:
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


class RedisProgressReporter:
    """实现 dcu_wiring_extract.pipeline.types.ProgressReporter，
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
            self.store.update_job(self.job_id, {"stage": stage})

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
            self.store.update_job(self.job_id, {"progress": prog})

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
```

- [ ] **Step 4: 跑测试确认通过**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/unit/test_progress.py -v
```

Expected: 5 passed

- [ ] **Step 5: Commit**

```bash
git add dcu_extract_api/progress.py dcu_extract_api/tests/unit/test_progress.py
git commit -m "feat(api): RedisProgressReporter 实现"
```

---

## Task 8: Schemas（Pydantic 模型）

**Files:**
- Create: `dcu_extract_api/schemas.py`

- [ ] **Step 1: 写 `dcu_extract_api/schemas.py`**

```python
from __future__ import annotations

from typing import Any, Optional
from pydantic import BaseModel, Field


class ExtractResponse(BaseModel):
    job_id: str
    slug: str
    status: str
    submitted_at: str
    poll_url: str


class JobProgress(BaseModel):
    pins_total: int = 0
    pins_done: int = 0
    current_pins: list[str] = Field(default_factory=list)


class JobError(BaseModel):
    code: str
    message: str
    retriable: bool
    hint: str = ""
    trace_id: Optional[str] = None
    occurred_at: Optional[str] = None


class JobView(BaseModel):
    job_id: str
    slug: str
    pdf_filename: Optional[str] = None
    status: str
    stage: Optional[str] = None
    progress: JobProgress = Field(default_factory=JobProgress)
    submitted_at: Optional[str] = None
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    elapsed_s: Optional[float] = None
    eta_s: Optional[float] = None
    warnings: list[dict] = Field(default_factory=list)
    error: Optional[JobError] = None
    result_url: Optional[str] = None


class ErrorEnvelope(BaseModel):
    error: JobError


class HealthResponse(BaseModel):
    status: str
    redis: str
    anthropic_env: str
    uptime_s: float
    jobs: dict[str, int]


class IndexStatusResponse(BaseModel):
    cache_dir: str
    md_mtime: Optional[str] = None
    md_age_s: Optional[float] = None
    is_fresh: bool
    rows: Optional[int] = None
    format_version: Optional[int] = None
    in_memory_table_loaded: bool


class RefreshResponse(BaseModel):
    status: str
    rows: int
    elapsed_s: float
    cache_dir: str
    refreshed_at: str
```

- [ ] **Step 2: Smoke 验证 import 没问题**

```bash
cd /home/chenxinyu/cl && python -c "from dcu_extract_api.schemas import JobView, ErrorEnvelope; print('ok')"
```

Expected: `ok`

- [ ] **Step 3: Commit**

```bash
git add dcu_extract_api/schemas.py
git commit -m "feat(api): Pydantic schemas"
```

---

## Task 9: Job Runner（ThreadPool + run_job + reap + watchdog）

**Files:**
- Create: `dcu_extract_api/job_runner.py`
- Create: `dcu_extract_api/tests/integration/__init__.py`
- Create: `dcu_extract_api/tests/integration/conftest.py`
- Create: `dcu_extract_api/tests/integration/test_reap_orphan.py`
- Create: `dcu_extract_api/tests/integration/test_watchdog.py`

- [ ] **Step 1: 写 integration 公共 conftest `dcu_extract_api/tests/integration/conftest.py`**

```python
import pytest
import fakeredis

from dcu_extract_api.storage import JobStore


@pytest.fixture
def store():
    return JobStore(fakeredis.FakeRedis(decode_responses=True), 3600)
```

- [ ] **Step 2: 写 reap 测试 `dcu_extract_api/tests/integration/test_reap_orphan.py`**

```python
from dcu_extract_api.job_runner import reap_orphan_jobs
from dcu_extract_api.errors import ErrorCode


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
```

- [ ] **Step 3: 写 watchdog 测试 `dcu_extract_api/tests/integration/test_watchdog.py`**

```python
from datetime import datetime, timedelta

from dcu_extract_api.job_runner import sweep_stuck_jobs
from dcu_extract_api.errors import ErrorCode


def _ago_iso(seconds: int) -> str:
    return (datetime.utcnow() - timedelta(seconds=seconds)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )


def test_watchdog_marks_stuck_as_failed(store):
    store.create_job("a", {
        "status": "running",
        "last_heartbeat_at": _ago_iso(900),  # 15 分钟前
    })
    store.create_job("b", {
        "status": "running",
        "last_heartbeat_at": _ago_iso(30),  # 30 秒前
    })

    sweep_stuck_jobs(store, stuck_timeout_s=600)

    assert store.get_job("a")["status"] == "failed"
    assert store.get_job("a")["error"]["code"] == ErrorCode.STUCK_TIMEOUT.value
    assert store.get_job("b")["status"] == "running"


def test_watchdog_ignores_jobs_without_heartbeat(store):
    store.create_job("a", {"status": "running"})  # 没 heartbeat
    sweep_stuck_jobs(store, stuck_timeout_s=600)
    # 无 heartbeat 视为刚启动，不动
    assert store.get_job("a")["status"] == "running"
```

- [ ] **Step 4: 跑测试确认失败**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/integration/test_reap_orphan.py dcu_extract_api/tests/integration/test_watchdog.py -v
```

- [ ] **Step 5: 实现 `dcu_extract_api/job_runner.py`**

```python
from __future__ import annotations

import logging
import shutil
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Optional

from dcu_extract_api.errors import (
    ErrorCode, classify_exception, hint_for, is_retriable,
)
from dcu_extract_api.progress import RedisProgressReporter
from dcu_extract_api.storage import JobStore

log = logging.getLogger("dcu_extract_api.job_runner")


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
    from dcu_wiring_extract.pipeline.controller import run_pipeline
    from dcu_wiring_extract.pipeline.exceptions import L0EmptyError

    j = store.get_job(job_id) or {}
    pdf_path = Path(j["pdf_path"])
    out_dir = Path(j["out_dir"])
    png_dir = Path(j.get("png_dir") or pdf_path.parent.parent.parent / "png")
    png_path = png_dir / f"{pdf_path.stem}.png"
    if not png_path.exists():
        import fitz
        png_dir.mkdir(parents=True, exist_ok=True)
        doc = fitz.open(str(pdf_path))
        pix = doc[0].get_pixmap(matrix=fitz.Matrix(3.0, 3.0), alpha=False)
        pix.save(str(png_path))
        doc.close()

    store.update_job(job_id, {
        "status": "running",
        "started_at": _now_iso(),
        "stage": "L0_probe",
        "last_heartbeat_at": _now_iso(),
    })

    reporter = RedisProgressReporter(job_id, store)
    os.environ["DCU_PIN_CONCURRENCY"] = str(pin_concurrency)

    t0 = time.time()
    try:
        client = client_factory()
        result = run_pipeline(pdf_path, png_path, out_dir, client,
                              reporter=reporter)
    except L0EmptyError as e:
        _mark_failed(store, job_id, ErrorCode.L0_FAILED, str(e),
                     stage="L0_probe")
        return
    except FileNotFoundError as e:
        _mark_failed(store, job_id, ErrorCode.INVALID_PDF, str(e))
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
```

- [ ] **Step 6: 跑测试确认通过**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/integration/test_reap_orphan.py dcu_extract_api/tests/integration/test_watchdog.py -v
```

Expected: 5 passed

- [ ] **Step 7: Commit**

```bash
git add dcu_extract_api/job_runner.py dcu_extract_api/tests/integration/
git commit -m "feat(api): job_runner（ThreadPool/run_job/reap/watchdog/disk cleanup）"
```

---

## Task 10: Routes — POST /extract + GET /jobs/{id}

**Files:**
- Create: `dcu_extract_api/routes.py`
- Create: `dcu_extract_api/main.py`
- Create: `dcu_extract_api/tests/integration/test_happy_path.py`

- [ ] **Step 1: 写 happy path 测试 `dcu_extract_api/tests/integration/test_happy_path.py`**

```python
import io
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("REDIS_URL", "redis://fake")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "out"))

    import fakeredis
    fake = fakeredis.FakeRedis(decode_responses=True)

    with patch("dcu_extract_api.main.redis.Redis.from_url",
               return_value=fake):
        from dcu_extract_api.main import create_app
        app = create_app()
        with TestClient(app) as c:
            yield c


def test_post_extract_then_get_job(app_client, tmp_path):
    pdf_bytes = b"%PDF-1.4\n%minimal\n"
    files = {"file": ("Foo.pdf", io.BytesIO(pdf_bytes), "application/pdf")}

    r = app_client.post("/extract", files=files)
    assert r.status_code == 202, r.text
    body = r.json()
    assert "job_id" in body
    assert body["status"] == "queued"
    assert body["poll_url"].startswith("/jobs/")
    job_id = body["job_id"]

    r2 = app_client.get(f"/jobs/{job_id}")
    assert r2.status_code == 200
    assert r2.json()["job_id"] == job_id


def test_get_job_not_found(app_client):
    r = app_client.get("/jobs/no-such-id")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "JOB_NOT_FOUND"


def test_post_extract_rejects_non_pdf(app_client):
    files = {"file": ("Foo.pdf", io.BytesIO(b"not pdf"),
                      "application/pdf")}
    r = app_client.post("/extract", files=files)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "INVALID_PDF"


def test_post_extract_rejects_oversize(app_client, monkeypatch):
    monkeypatch.setenv("DCU_MAX_PDF_MB", "1")
    big = b"%PDF-1.4\n" + (b"A" * 2 * 1024 * 1024)
    files = {"file": ("big.pdf", io.BytesIO(big), "application/pdf")}
    r = app_client.post("/extract", files=files)
    assert r.status_code in (413, 400)
```

- [ ] **Step 2: 跑测试确认失败**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/integration/test_happy_path.py -v
```

- [ ] **Step 3: 实现 `dcu_extract_api/routes.py`**

```python
from __future__ import annotations

import os
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse

from dcu_extract_api.errors import (
    ErrorCode, FileTooLargeError, InvalidPDFError, hint_for, is_retriable,
)
from dcu_extract_api.schemas import (
    ErrorEnvelope, ExtractResponse, HealthResponse,
    IndexStatusResponse, JobView, RefreshResponse,
)
from dcu_extract_api.validators import validate_pdf_header, validate_pdf_size


router = APIRouter()


def _now_iso() -> str:
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


def _error_response(code: ErrorCode, message: str,
                    status_code: int, **extra) -> JSONResponse:
    body = {
        "error": {
            "code": code.value,
            "message": message,
            "retriable": is_retriable(code),
            "hint": hint_for(code),
            **extra,
        }
    }
    return JSONResponse(status_code=status_code, content=body)


@router.post("/extract", status_code=202)
async def extract(request: Request, file: UploadFile = File(...),
                  force: bool = Form(False)) -> Any:
    settings = request.app.state.settings
    store = request.app.state.store
    executor = request.app.state.executor
    upload_root: Path = request.app.state.upload_root
    out_root: Path = request.app.state.out_root

    # 队列上限
    if store.queue_size() >= settings.queue_max:
        return _error_response(ErrorCode.QUEUE_FULL,
                               f"队列已满（{store.queue_size()}/{settings.queue_max}）",
                               429, retry_after_s=60)

    # 读全部 bytes（FastAPI 已落临时盘，可控）
    contents = await file.read()
    try:
        validate_pdf_size(len(contents), settings.max_pdf_mb)
    except FileTooLargeError as e:
        return _error_response(ErrorCode.FILE_TOO_LARGE, str(e), 413)
    try:
        validate_pdf_header(contents[:8])
    except InvalidPDFError as e:
        return _error_response(ErrorCode.INVALID_PDF, str(e), 400)

    slug = store.allocate_slug()
    pdf_dir = upload_root / slug
    pdf_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = pdf_dir / (file.filename or "upload.pdf")
    pdf_path.write_bytes(contents)

    out_dir = out_root / slug
    out_dir.mkdir(parents=True, exist_ok=True)

    job_id = str(uuid.uuid4())
    store.create_job(job_id, {
        "job_id": job_id,
        "slug": slug,
        "pdf_filename": file.filename,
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

    from dcu_extract_api.job_runner import run_job
    client_factory = request.app.state.client_factory
    executor.submit(run_job, job_id, store, client_factory,
                    settings.pin_concurrency)

    return ExtractResponse(
        job_id=job_id, slug=slug, status="queued",
        submitted_at=_now_iso(),
        poll_url=f"/jobs/{job_id}",
    )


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
    if not store.try_acquire_polarion_lock(owner=os.getpid().__str__()):
        return _error_response(ErrorCode.POLARION_DOWN,
                               "已有另一刷新在进行中，请稍后再试", 503,
                               retry_after_s=10)
    t0 = time.time()
    try:
        from dcu_wiring_extract.run import refresh_polarion_index
        rows = refresh_polarion_index()
    except Exception as e:
        store.release_polarion_lock()
        return _error_response(ErrorCode.POLARION_DOWN, str(e), 503)
    finally:
        store.release_polarion_lock()
    from dcu_wiring_extract.mapping import query as mq
    return RefreshResponse(
        status="ok", rows=rows, elapsed_s=time.time() - t0,
        cache_dir=str(mq._CACHE_DIR), refreshed_at=_now_iso(),
    )


@router.get("/admin/index-status")
def index_status(request: Request) -> Any:
    from dcu_wiring_extract.mapping import query as mq
    md = mq._CACHE_DIR / "CPM_DeviceIndexAssignment" / "CPM_DeviceIndexAssignment.md"
    parsed = mq._CACHE_DIR / "parsed_index.json"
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
            rows = len(d.get("entries", []))
            version = d.get("version")
        except Exception:
            pass
    return IndexStatusResponse(
        cache_dir=str(mq._CACHE_DIR),
        md_mtime=mtime, md_age_s=age, is_fresh=is_fresh,
        rows=rows, format_version=version,
        in_memory_table_loaded=bool(mq._TABLE),
    )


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

    queued = sum(1 for _ in store.scan_by_status("queued"))
    running = sum(1 for _ in store.scan_by_status("running"))
    return HealthResponse(
        status=overall, redis=redis_status, anthropic_env=env_status,
        uptime_s=time.time() - started_at,
        jobs={"queued": queued, "running": running,
              "total_alive": queued + running},
    )
```

- [ ] **Step 4: 实现 `dcu_extract_api/main.py`**

```python
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

import redis as redis_pkg
from fastapi import FastAPI

from dcu_extract_api.config import load_settings
from dcu_extract_api.job_runner import (
    cleanup_disk, make_executor, reap_orphan_jobs, sweep_stuck_jobs,
)
from dcu_extract_api.routes import router
from dcu_extract_api.storage import JobStore


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_UPLOAD_ROOT = REPO_ROOT / "dcu_wiring_extract" / "pdf" / "uploads"
DEFAULT_OUT_ROOT = REPO_ROOT / "dcu_wiring_extract" / "out" / "uploads"
DEFAULT_PNG_DIR = REPO_ROOT / "dcu_wiring_extract" / "pdf" / "png"


def _client_factory(settings):
    from anthropic import Anthropic

    def make():
        return Anthropic(api_key=settings.anthropic_auth_token,
                          base_url=settings.anthropic_base_url)
    return make


def create_app() -> FastAPI:
    import os
    settings = load_settings()
    upload_root = Path(os.environ.get("DCU_UPLOAD_ROOT",
                                       str(DEFAULT_UPLOAD_ROOT)))
    out_root = Path(os.environ.get("DCU_OUT_ROOT", str(DEFAULT_OUT_ROOT)))
    png_dir = Path(os.environ.get("DCU_PNG_DIR", str(DEFAULT_PNG_DIR)))
    upload_root.mkdir(parents=True, exist_ok=True)
    out_root.mkdir(parents=True, exist_ok=True)
    png_dir.mkdir(parents=True, exist_ok=True)

    redis_client = redis_pkg.Redis.from_url(settings.redis_url,
                                             decode_responses=True)
    store = JobStore(redis_client,
                     ttl_seconds=settings.job_ttl_days * 86400)
    executor = make_executor(settings.pdf_concurrency)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        app.state.store = store
        app.state.executor = executor
        app.state.upload_root = upload_root
        app.state.out_root = out_root
        app.state.png_dir = png_dir
        app.state.client_factory = _client_factory(settings)
        app.state.started_at = time.time()

        n = reap_orphan_jobs(store)
        if n:
            logging.warning("reaped %d orphan jobs at startup", n)

        async def _watchdog():
            while True:
                await asyncio.sleep(60)
                try:
                    sweep_stuck_jobs(store, settings.stuck_timeout_s)
                except Exception:
                    logging.exception("watchdog sweep failed")

        async def _disk_cleanup():
            while True:
                await asyncio.sleep(3600)
                try:
                    cleanup_disk([upload_root, out_root],
                                 settings.job_ttl_days)
                except Exception:
                    logging.exception("disk cleanup failed")

        wd_task = asyncio.create_task(_watchdog())
        dc_task = asyncio.create_task(_disk_cleanup())
        try:
            yield
        finally:
            wd_task.cancel()
            dc_task.cancel()
            executor.shutdown(wait=False)

    app = FastAPI(title="DCU Wiring Extract API", lifespan=lifespan,
                  version="0.1.0")
    app.include_router(router)
    return app


app = create_app()
```

**注意**：上面 `create_app()` 在 module top-level 调用了一次（`app = create_app()`），uvicorn 启动会用这个。在测试 fixture 里 monkeypatch 完环境变量后会再次调 `create_app()`，**所以要避免 module 加载时缺环境变量挂掉**。修复办法：把 `app = create_app()` 改为延迟（uvicorn 命令行加 `--factory`，并用 `dcu_extract_api.main:create_app`）。修改 systemd unit ExecStart 末尾加 `--factory`。

- [ ] **Step 5: 改 `dcu_extract_api/main.py` 末尾去掉 module 级 `app = create_app()`，因为测试和生产都用 factory**

把 `app = create_app()` 删掉即可。

- [ ] **Step 6: 跑测试确认通过**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/integration/test_happy_path.py -v
```

Expected: 4 passed（job 还跑不动因为没真 Anthropic，但 happy path 只测 POST → GET，不等 done）

- [ ] **Step 7: Commit**

```bash
git add dcu_extract_api/routes.py dcu_extract_api/main.py \
        dcu_extract_api/tests/integration/test_happy_path.py
git commit -m "feat(api): routes（/extract /jobs/{id} /admin/* /healthz）+ FastAPI app factory"
```

---

## Task 11: Integration — pipeline 失败映射

**Files:**
- Create: `dcu_extract_api/tests/integration/test_pipeline_failures.py`

- [ ] **Step 1: 写测试**

```python
import io
import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from dcu_wiring_extract.pipeline.exceptions import L0EmptyError


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "uploads"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "out"))
    monkeypatch.setenv("DCU_PNG_DIR", str(tmp_path / "png"))

    import fakeredis
    fake = fakeredis.FakeRedis(decode_responses=True)

    with patch("dcu_extract_api.main.redis_pkg.Redis.from_url",
               return_value=fake):
        from dcu_extract_api.main import create_app
        app = create_app()
        with TestClient(app) as c:
            yield c


def _wait_terminal(client, job_id, deadline=10.0):
    end = time.time() + deadline
    while time.time() < end:
        j = client.get(f"/jobs/{job_id}").json()
        if j["status"] in ("done", "failed"):
            return j
        time.sleep(0.05)
    raise AssertionError(f"job {job_id} not terminal in {deadline}s")


def _post_pdf(client):
    files = {"file": ("Foo.pdf", io.BytesIO(b"%PDF-1.4\n%mini\n"),
                       "application/pdf")}
    r = client.post("/extract", files=files)
    return r.json()["job_id"]


def test_l0_empty_maps_to_l0_failed(app_client, monkeypatch):
    def fake_run_pipeline(*a, **kw):
        raise L0EmptyError("no pins")

    monkeypatch.setattr("dcu_extract_api.job_runner.__import__",
                        __import__)
    with patch("dcu_wiring_extract.pipeline.controller.run_pipeline",
               side_effect=L0EmptyError("no pins")):
        job_id = _post_pdf(app_client)
        j = _wait_terminal(app_client, job_id)
        assert j["status"] == "failed"
        assert j["error"]["code"] == "L0_FAILED"
        assert j["error"]["retriable"] is False


def test_render_fail_maps_to_render_failed(app_client, monkeypatch):
    import fitz

    def boom(*a, **kw):
        raise fitz.FileDataError("corrupt")

    with patch("fitz.open", side_effect=boom):
        job_id = _post_pdf(app_client)
        j = _wait_terminal(app_client, job_id)
        assert j["status"] == "failed"
        assert j["error"]["code"] in ("RENDER_FAILED", "INTERNAL_ERROR")


def test_internal_error_when_unknown_exc(app_client):
    with patch("dcu_wiring_extract.pipeline.controller.run_pipeline",
               side_effect=RuntimeError("weird")):
        job_id = _post_pdf(app_client)
        j = _wait_terminal(app_client, job_id)
        assert j["status"] == "failed"
        assert j["error"]["code"] == "INTERNAL_ERROR"
        assert j["error"]["retriable"] is True
```

注意：上面 `test_render_fail` 容忍 `RENDER_FAILED` 或 `INTERNAL_ERROR`，因为现在 `classify_exception` 还没把 `fitz.FileDataError` 映射到 `RENDER_FAILED`。要做到精确映射，需要修改 `dcu_extract_api/errors.py`：

- [ ] **Step 2: 增强 `dcu_extract_api/errors.py:classify_exception`**

在 import 段加：

```python
try:
    import fitz
    _FITZ_ERRORS = (fitz.FileDataError, fitz.EmptyFileError)
except Exception:
    _FITZ_ERRORS = ()
```

在 `classify_exception` 首段加：

```python
if _FITZ_ERRORS and isinstance(exc, _FITZ_ERRORS):
    c = ErrorCode.RENDER_FAILED
    return c, str(exc), is_retriable(c)
```

并把 `job_runner.run_job` 里的 except 顺序调整：

```python
try:
    result = run_pipeline(...)
except L0EmptyError as e:
    _mark_failed(store, job_id, ErrorCode.L0_FAILED, str(e), stage="L0_probe")
    return
except Exception as e:
    log.exception("job %s crashed", job_id)
    code, msg, _ = classify_exception(e)
    _mark_failed(store, job_id, code, msg)
    return
```

去掉单独的 `except FileNotFoundError`，统一让 `classify_exception` 决定。

- [ ] **Step 3: 跑测试确认通过**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/integration/test_pipeline_failures.py -v
```

Expected: 3 passed

- [ ] **Step 4: Commit**

```bash
git add dcu_extract_api/errors.py dcu_extract_api/job_runner.py \
        dcu_extract_api/tests/integration/test_pipeline_failures.py
git commit -m "feat(api): pipeline 异常 → 错误码映射完善（含 fitz）"
```

---

## Task 12: Integration — 队列满 429

**Files:**
- Create: `dcu_extract_api/tests/integration/test_queue_full.py`

- [ ] **Step 1: 写测试**

```python
import io
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("DCU_QUEUE_MAX", "2")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "u"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "o"))
    monkeypatch.setenv("DCU_PNG_DIR", str(tmp_path / "png"))

    import fakeredis
    fake = fakeredis.FakeRedis(decode_responses=True)
    # 让 run_job 永远不结束（mock 阻塞）
    import threading
    block = threading.Event()
    with patch("dcu_wiring_extract.pipeline.controller.run_pipeline",
               side_effect=lambda *a, **kw: block.wait(30)):
        with patch("dcu_extract_api.main.redis_pkg.Redis.from_url",
                   return_value=fake):
            from dcu_extract_api.main import create_app
            app = create_app()
            with TestClient(app) as c:
                yield c
    block.set()


def _post(c):
    files = {"file": ("Foo.pdf", io.BytesIO(b"%PDF-1.4\n%x\n"),
                       "application/pdf")}
    return c.post("/extract", files=files)


def test_queue_full_returns_429(app_client):
    assert _post(app_client).status_code == 202
    assert _post(app_client).status_code == 202
    r3 = _post(app_client)
    assert r3.status_code == 429
    assert r3.json()["error"]["code"] == "QUEUE_FULL"
    assert r3.json()["error"]["retriable"] is True
```

- [ ] **Step 2: 跑测试确认通过**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/integration/test_queue_full.py -v
```

Expected: 1 passed

- [ ] **Step 3: Commit**

```bash
git add dcu_extract_api/tests/integration/test_queue_full.py
git commit -m "test(api): 队列满 429 集成测试"
```

---

## Task 13: Integration — slug 并发

**Files:**
- Create: `dcu_extract_api/tests/integration/test_concurrent_slug.py`

- [ ] **Step 1: 写测试**

```python
import threading
import fakeredis

from dcu_extract_api.storage import JobStore


def test_concurrent_allocate_slug_unique():
    store = JobStore(fakeredis.FakeRedis(decode_responses=True), 3600)
    out = []

    def w():
        for _ in range(20):
            out.append(store.allocate_slug())

    threads = [threading.Thread(target=w) for _ in range(5)]
    for t in threads: t.start()
    for t in threads: t.join()

    idxs = [int(s.split("_", 1)[0]) for s in out]
    assert len(set(idxs)) == len(out), "slug idx 出现重复"
    assert min(idxs) == 1
    assert max(idxs) == 100
```

- [ ] **Step 2: 跑测试确认通过**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/integration/test_concurrent_slug.py -v
```

Expected: 1 passed

- [ ] **Step 3: Commit**

```bash
git add dcu_extract_api/tests/integration/test_concurrent_slug.py
git commit -m "test(api): slug 并发分配唯一性"
```

---

## Task 14: Integration — Polarion refresh 锁

**Files:**
- Create: `dcu_extract_api/tests/integration/test_polarion_refresh.py`

- [ ] **Step 1: 写测试**

```python
import threading
import time
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("POLARION_USERNAME", "u")
    monkeypatch.setenv("POLARION_TOKEN", "t")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "u"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "o"))
    monkeypatch.setenv("DCU_PNG_DIR", str(tmp_path / "png"))

    import fakeredis
    fake = fakeredis.FakeRedis(decode_responses=True)
    with patch("dcu_extract_api.main.redis_pkg.Redis.from_url",
               return_value=fake):
        from dcu_extract_api.main import create_app
        app = create_app()
        with TestClient(app) as c:
            yield c


def test_refresh_index_calls_underlying(app_client, monkeypatch):
    called = []

    def fake_refresh():
        called.append(1)
        return 999

    monkeypatch.setattr("dcu_wiring_extract.run.refresh_polarion_index",
                        fake_refresh)
    r = app_client.post("/admin/refresh-index")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok"
    assert body["rows"] == 999
    assert called == [1]


def test_refresh_lock_blocks_concurrent(app_client, monkeypatch):
    block = threading.Event()
    calls = []

    def slow_refresh():
        calls.append(1)
        block.wait(5)
        return 1

    monkeypatch.setattr("dcu_wiring_extract.run.refresh_polarion_index",
                        slow_refresh)

    result = {}

    def first():
        result["r1"] = app_client.post("/admin/refresh-index")

    def second():
        time.sleep(0.1)
        result["r2"] = app_client.post("/admin/refresh-index")

    t1 = threading.Thread(target=first)
    t2 = threading.Thread(target=second)
    t1.start(); t2.start()
    time.sleep(0.3)
    # 此刻 r2 应已收到 503 (锁占用)
    block.set()
    t1.join(timeout=5); t2.join(timeout=5)
    assert result["r1"].status_code == 200
    assert result["r2"].status_code == 503
    assert result["r2"].json()["error"]["code"] == "POLARION_DOWN"
    assert calls == [1]
```

- [ ] **Step 2: 跑测试确认通过**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/integration/test_polarion_refresh.py -v
```

Expected: 2 passed

- [ ] **Step 3: Commit**

```bash
git add dcu_extract_api/tests/integration/test_polarion_refresh.py
git commit -m "test(api): polarion refresh 锁互斥"
```

---

## Task 15: Integration — 错误响应 schema

**Files:**
- Create: `dcu_extract_api/tests/integration/test_error_schema.py`

- [ ] **Step 1: 写测试**

```python
import io
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "u"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "o"))
    monkeypatch.setenv("DCU_PNG_DIR", str(tmp_path / "png"))

    import fakeredis
    fake = fakeredis.FakeRedis(decode_responses=True)
    with patch("dcu_extract_api.main.redis_pkg.Redis.from_url",
               return_value=fake):
        from dcu_extract_api.main import create_app
        app = create_app()
        with TestClient(app) as c:
            yield c


def _assert_envelope(body):
    assert "error" in body
    e = body["error"]
    assert isinstance(e["code"], str)
    assert isinstance(e["message"], str)
    assert isinstance(e["retriable"], bool)
    assert isinstance(e.get("hint", ""), str)


def test_invalid_pdf_envelope(app_client):
    files = {"file": ("x.pdf", io.BytesIO(b"nope"), "application/pdf")}
    r = app_client.post("/extract", files=files)
    assert r.status_code == 400
    _assert_envelope(r.json())


def test_job_not_found_envelope(app_client):
    r = app_client.get("/jobs/no-such")
    assert r.status_code == 404
    _assert_envelope(r.json())


def test_result_not_done_envelope(app_client):
    files = {"file": ("x.pdf", io.BytesIO(b"%PDF-1.4\n%x\n"),
                       "application/pdf")}
    # mock 让 pipeline 卡住，job 一直 running
    import threading
    block = threading.Event()
    with patch("dcu_wiring_extract.pipeline.controller.run_pipeline",
               side_effect=lambda *a, **kw: block.wait(5)):
        job_id = app_client.post("/extract", files=files).json()["job_id"]
        import time; time.sleep(0.05)
        r = app_client.get(f"/jobs/{job_id}/result")
        block.set()
    assert r.status_code == 409
    _assert_envelope(r.json())
    assert r.json()["error"]["code"] == "JOB_NOT_DONE"
```

- [ ] **Step 2: 跑测试确认通过**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/integration/test_error_schema.py -v
```

Expected: 3 passed

- [ ] **Step 3: Commit**

```bash
git add dcu_extract_api/tests/integration/test_error_schema.py
git commit -m "test(api): 错误响应 envelope schema 校验"
```

---

## Task 16: E2E 测试（真 PDF + 真 Anthropic）— 手动跑

**Files:**
- Create: `dcu_extract_api/tests/e2e/__init__.py`
- Create: `dcu_extract_api/tests/e2e/test_real_pdf.py`

- [ ] **Step 1: 创建 e2e 目录与 __init__.py**

```bash
touch /home/chenxinyu/cl/dcu_extract_api/tests/e2e/__init__.py
```

- [ ] **Step 2: 写 `dcu_extract_api/tests/e2e/test_real_pdf.py`**

```python
"""E2E：需要真凭证，CI 不跑。手动：
  cd /home/chenxinyu/cl
  export ANTHROPIC_AUTH_TOKEN=...
  export ANTHROPIC_BASE_URL=...
  # 假设 Redis 已起在 localhost:6379
  python -m pytest dcu_extract_api/tests/e2e/ -v -s
"""
import os
import time
import pytest
from fastapi.testclient import TestClient


GT_PDF = "/home/chenxinyu/cl/dcu_wiring_extract/pdf/gt/1_03-90_slot_in_wiring_MD_AV1_FD_BO_A3.pdf"


@pytest.mark.skipif(
    not os.environ.get("ANTHROPIC_AUTH_TOKEN"),
    reason="需要真 ANTHROPIC 凭证",
)
def test_real_pdf_end_to_end():
    from dcu_extract_api.main import create_app
    app = create_app()
    with TestClient(app) as c:
        with open(GT_PDF, "rb") as f:
            r = c.post("/extract", files={"file": ("gt.pdf", f,
                                                    "application/pdf")})
        assert r.status_code == 202
        job_id = r.json()["job_id"]

        deadline = time.time() + 300
        while time.time() < deadline:
            j = c.get(f"/jobs/{job_id}").json()
            print(j["status"], j.get("stage"), j.get("progress"))
            if j["status"] in ("done", "failed"):
                break
            time.sleep(3)

        assert j["status"] == "done", j.get("error")
        result = c.get(f"/jobs/{job_id}/result").json()
        assert len(result["interfaces"]) > 0
        assert result["_meta"]["job_id"] == job_id
```

- [ ] **Step 3: 不在 CI 跑，但本地手动跑确认 happy path**

```bash
cd /home/chenxinyu/cl
export ANTHROPIC_AUTH_TOKEN=<litellm key>
export ANTHROPIC_BASE_URL=<litellm base url>
# 确保 redis 已起，或换 fakeredis 跑（结果不持久）
python -m pytest dcu_extract_api/tests/e2e/ -v -s
```

Expected: 1 passed，耗时 80~120s。

- [ ] **Step 4: Commit**

```bash
git add dcu_extract_api/tests/e2e/
git commit -m "test(api): E2E 真 PDF 跑通"
```

---

## Task 17: 部署文件（systemd unit + README）

**Files:**
- Create: `deploy/dcu-extract-api.service`
- Create: `deploy/README.md`

- [ ] **Step 1: 写 `deploy/dcu-extract-api.service`**

```ini
[Unit]
Description=DCU Wiring Extract API
After=network.target redis-server.service
Requires=redis-server.service

[Service]
Type=simple
User=dcu
WorkingDirectory=/opt/dcu-extract-api
EnvironmentFile=/etc/dcu-extract-api/env
ExecStart=/opt/dcu-extract-api/.venv/bin/uvicorn \
    dcu_extract_api.main:create_app --factory \
    --host 0.0.0.0 --port 8000 --workers 1
Restart=always
RestartSec=5
LimitNOFILE=8192
MemoryMax=8G

[Install]
WantedBy=multi-user.target
```

- [ ] **Step 2: 写 `/etc/dcu-extract-api/env` 模板，落 `deploy/env.example`**

```bash
ANTHROPIC_AUTH_TOKEN=changeme
ANTHROPIC_BASE_URL=https://litellm.example.com/v1
POLARION_USERNAME=cxh2nj2
POLARION_TOKEN=changeme
REDIS_URL=redis://localhost:6379/0
DCU_PDF_CONCURRENCY=3
DCU_PIN_CONCURRENCY=4
DCU_QUEUE_MAX=50
DCU_JOB_TTL_DAYS=7
DCU_STUCK_TIMEOUT_S=600
DCU_MAX_PDF_MB=50
DCU_LOG_LEVEL=info
```

- [ ] **Step 3: 写 `deploy/README.md`**

```markdown
# DCU Wiring Extract API 部署

## 前置
- Python 3.11
- Redis 6+（建议本机 systemd 起）
- 网络可达 litellm 代理

## 一次性安装

```bash
sudo useradd -r -s /bin/false dcu
sudo mkdir -p /opt/dcu-extract-api /etc/dcu-extract-api /var/log/dcu-extract-api
sudo chown -R dcu:dcu /opt/dcu-extract-api /var/log/dcu-extract-api
git clone <repo> /opt/dcu-extract-api
cd /opt/dcu-extract-api
python3.11 -m venv .venv
.venv/bin/pip install -r dcu_extract_api/requirements.txt
sudo cp deploy/env.example /etc/dcu-extract-api/env
sudo vi /etc/dcu-extract-api/env  # 填真值
sudo cp deploy/dcu-extract-api.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now dcu-extract-api
```

## 验证

```bash
curl http://localhost:8000/healthz
```

## 关键约束

**不要把 systemd 里的 `--workers 1` 改成更大的值**——会触发并发失控（详见 spec §1）。
要扩并发：编辑 /etc/dcu-extract-api/env 把 DCU_PDF_CONCURRENCY 调高。

## 升级
```bash
cd /opt/dcu-extract-api
git pull && .venv/bin/pip install -r dcu_extract_api/requirements.txt
sudo systemctl restart dcu-extract-api
# 启动钩子自动 reap 跑中 job，标 WORKER_DIED，总项目按 retriable=true 重传
```
```

- [ ] **Step 4: Commit**

```bash
git add deploy/
git commit -m "feat(deploy): systemd unit + env 模板 + 部署 README"
```

---

## Task 18: 全套回归

- [ ] **Step 1: 跑全部 unit 测试**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/unit/ -v
```

Expected: 全绿

- [ ] **Step 2: 跑全部 integration 测试**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_extract_api/tests/integration/ -v
```

Expected: 全绿

- [ ] **Step 3: 跑现有 pipeline 测试无回归**

```bash
cd /home/chenxinyu/cl && python -m pytest dcu_wiring_extract/pipeline/tests/ -v
```

Expected: 全绿（reporter 默认 None，行为不变）

- [ ] **Step 4: 手动启服务 smoke**

```bash
cd /home/chenxinyu/cl
export ANTHROPIC_AUTH_TOKEN=<...>
export ANTHROPIC_BASE_URL=<...>
# 起 redis（假设系统已有；或 docker run -d -p 6379:6379 redis）
python -m uvicorn dcu_extract_api.main:create_app --factory \
    --host 127.0.0.1 --port 8000 --workers 1 &
sleep 2
curl http://localhost:8000/healthz
# 上传一张 PDF
curl -X POST http://localhost:8000/extract \
     -F "file=@dcu_wiring_extract/pdf/gt/1_03-90_slot_in_wiring_MD_AV1_FD_BO_A3.pdf"
# 轮询 job
JOB_ID=<从上一步返回>
watch -n 2 "curl -s http://localhost:8000/jobs/$JOB_ID | jq ."
# 拉结果
curl http://localhost:8000/jobs/$JOB_ID/result | jq '.interfaces | length'
```

Expected: `interfaces` 数量 > 0，与现状 CLI `python -m dcu_wiring_extract.run single ...` 输出一致。

- [ ] **Step 5: 与 CLI 输出对照**

```bash
# 跑一遍 CLI 拿对照
python -m dcu_wiring_extract.run single \
    dcu_wiring_extract/pdf/gt/1_03-90_slot_in_wiring_MD_AV1_FD_BO_A3.pdf \
    --out /tmp/cli_out --force
# diff 业务字段（排除 _meta）
diff <(jq 'del(._meta)' /tmp/api_result.json) \
     <(cat /tmp/cli_out/1_03-90_slot_in_wiring_MD_AV1_FD_BO_A3.json)
```

Expected: 业务字段一致（可能 device_type 等极小数值差异因为 Anthropic 非确定性）。

- [ ] **Step 6: Commit（如果上面发现啥 fix）**

```bash
git add -p
git commit -m "fix(api): 回归发现的 ..."  # 如果需要
```

---

## Self-Review

Spec 覆盖检查：

| Spec 章节 | 实现 Task |
|---|---|
| §1 架构 | Task 1, 10 |
| §2.1 POST /extract | Task 10 |
| §2.2 GET /jobs/{id} | Task 10 |
| §2.3 GET /jobs/{id}/result | Task 10 |
| §2.4 POST /admin/refresh-index | Task 10, 14 |
| §2.5 GET /admin/index-status | Task 10 |
| §2.6 GET /healthz | Task 10 |
| §2 错误码表 | Task 3, 11, 15 |
| §3.1 状态机 | Task 9 |
| §3.2 PDF 数据流 | Task 9, 10 |
| §3.3 进度回调接口 | Task 4, 7 |
| §3.4 Polarion 数据流 | Task 10, 14 |
| §3.5 Redis Key | Task 6 |
| §3.6 本地盘结构 | Task 10 |
| §3.7 后台任务 watchdog/cleanup | Task 9, 10 |
| §4.1-2 三层兜底/异常映射 | Task 3, 9, 11 |
| §4.3 单 pin warning | Task 4, 7 |
| §4.4 重试矩阵 hint | Task 3 |
| §4.5 日志 | Task 9（log = logging.getLogger）|
| §5 部署 | Task 17 |
| §6 测试金字塔 | Task 2,3,5,6,7 (unit) + 9,10,11,12,13,14,15 (integ) + 16 (e2e) |

无缺项。

类型一致性：
- `ProgressReporter` 在 Task 4 定义，在 Task 7 实现，在 Task 9 注入 — 一致
- `ErrorCode` 枚举在 Task 3 定义，在 Task 9/10 用 `.value` — 一致
- `JobStore.allocate_slug()` 在 Task 6 定义返回 `"{idx}_{ts}"`，Task 10 直接用，Task 13 解析 idx — 一致
- `RedisProgressReporter` 在 Task 7 加了 `set_pins_total`，pipeline 端在哪里调？**待补**：见下方修正

修正：pipeline 端没明确何时知道 `pins_total`，需要在 Task 4 添加 reporter.on_stage 时把 task 数也传，或者增加 `reporter.on_pin_count(n)` 方法。简化：把 `set_pins_total` 也放进 Protocol，pipeline 在 L0 出完 PinTask 列表后调一次。

更新 Task 4 Step 2 把 Protocol 改为：

```python
@runtime_checkable
class ProgressReporter(Protocol):
    def on_stage(self, stage: str) -> None: ...
    def on_pins_total(self, n: int) -> None: ...
    def on_pin_start(self, pin_id: str) -> None: ...
    def on_pin_done(self, pin_id: str, ok: bool) -> None: ...
    def on_warning(self, warning: dict) -> None: ...
```

更新 Task 7 Step 3 把 `set_pins_total` 重命名为 `on_pins_total` 保持 Protocol 一致。

更新 Task 4 Step 3 在 pipeline pin loop 开始前加：
```python
if reporter: reporter.on_pins_total(len(tasks))
```

---

## 注意事项与已知限制

1. **`run_job` 里 `os.environ["DCU_PIN_CONCURRENCY"] = str(...)`**：依赖 controller 读这个 env。**全进程共享 env**，所以并发跑多个 job 时，最后一个 set 的值生效。短期可接受（所有 job 都用同一个 pin_concurrency）。长期要把 pin_concurrency 从 env 改为函数参数传给 `run_pipeline`，建议在 Task 4 改完 controller 时顺手干掉这个 env 依赖（spec 附录 B 第 7 项隐含）。
2. **pin reporter 集成的精度**：取决于现状 controller.py 是否方便插入 callback。如果代码结构复杂，Task 4 Step 3 可能要拆成两步：先只加 reporter 参数与 stage 回调（粗），再单开一个 task 把 pin_start/pin_done 接入（细）。**只要 stage 粒度的进度跑通，pin 级别可后续迭代**。
3. **`E2E` 测试不在 CI 跑**：需要 ANTHROPIC 凭证，且依赖真 PDF GT 文件 `dcu_wiring_extract/pdf/gt/1_03-90_*`。
4. **Reaping 把 queued 也标 failed**：spec §3.1 状态图只画了 running→failed，但 queued 任务在进程崩溃时也应该清掉（因为 ThreadPool 队列在内存里也丢了）。Task 9 reap 函数实现里覆盖了 queued。
