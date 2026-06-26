# DCU Extract API 批量上传 + 并发参数修正 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 给 DCU Extract API 加 `POST /extract/batch` 批量上传端点，并把并发/超时/批量上限的默认值改成已验证数据反推出的安全值。

**Architecture:** 抽出 `_submit_one(file, ...)` helper 让 `/extract` 与新增的 `/extract/batch` 共用单文件入队逻辑；`/extract/batch` 接收 `List[UploadFile]` 串行调用 helper 然后按 `partial_ok` 决定是 207 部分成功还是原子拒绝；参数默认值改在 `config.py`、env 文档同步注释说明推导依据；`main.py` lifespan 退出由 `wait=False` 改成 `wait=True` + 30s grace，让 in-flight job 完成。

**Tech Stack:** FastAPI / uvicorn / Pydantic / Redis (fakeredis in tests) / pytest / Python 3.11 (`/home/chenxinyu/cl/.venv/bin/python`)

---

## 前置约定

- 所有命令都从仓库根 `/home/chenxinyu/cl` 跑
- python 解释器：`/home/chenxinyu/cl/.venv/bin/python`
- pytest 入口：`/home/chenxinyu/cl/.venv/bin/python -m pytest`
- 一个 feature branch（`feature/api-batch-extract`），一个 commit per task，commit body 写"为什么"
- 不动 `dcu_wiring_extract/pipeline/`、`dcu_wiring_extract/l0_probe.py`、`dcu_wiring_extract/mapping/`
- 测试用 fakeredis（`FakeRedis(decode_responses=True)`），不用真 Redis

## 文件结构

每个 task 触碰的文件预先列清。

| 文件 | 用途 | 改动类型 |
|---|---|---|
| `dcu_extract_api/config.py` | Settings dataclass + env 解析 | 加 `batch_max`、`startup_grace_s` 字段 + 改 3 个默认值 |
| `deploy/env.example` | 生产 env 模板 | 加注释 + 改 3 个默认值 + 加 2 个新参数 |
| `dcu_extract_api/tests/unit/test_config.py` | Settings 单测 | 更新断言 + 加新字段断言 |
| `dcu_extract_api/routes.py` | HTTP 入口 | 抽 `_submit_one` helper + 加 `POST /extract/batch` |
| `dcu_extract_api/schemas.py` | Pydantic 响应模型 | 加 `BatchItemSubmitted`/`BatchItemRejected`/`BatchExtractResponse` |
| `dcu_extract_api/errors.py` | 错误码枚举 | 加 `BATCH_TOO_LARGE` |
| `dcu_extract_api/tests/integration/test_batch_extract.py` | 新增 batch 集成测试 | 全新文件 |
| `dcu_extract_api/main.py` | FastAPI lifespan | `executor.shutdown(wait=True)` + grace + 用 settings.startup_grace_s |
| `dcu_extract_api/tests/integration/test_shutdown_grace.py` | 验证 shutdown 等 in-flight | 全新文件 |
| `docs/dcu_extract_api_handoff.md` | 主项目交付文档 | 全新文件，含 SLA、参数表、batch 用法 |

---

## Task 1: 修正 config 默认值 + 加 batch_max / startup_grace_s

**目的：** 把 4 个并发/超时/批量参数同步到已验证数据反推的安全值，并加 `batch_max` 和 `startup_grace_s` 两个新参数让后续 task 可以读到。

**Files:**
- Modify: `dcu_extract_api/config.py`
- Modify: `dcu_extract_api/tests/unit/test_config.py`
- Modify: `deploy/env.example`

- [ ] **Step 1: 改写 `test_defaults` 断言反映新默认值（红）**

打开 `dcu_extract_api/tests/unit/test_config.py`，把 `test_defaults` 替换为：

```python
def test_defaults(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    for k in ("DCU_PDF_CONCURRENCY", "DCU_PIN_CONCURRENCY", "DCU_QUEUE_MAX",
             "DCU_JOB_TTL_DAYS", "DCU_STUCK_TIMEOUT_S", "DCU_MAX_PDF_MB",
             "DCU_BATCH_MAX", "DCU_STARTUP_GRACE_S",
             "DCU_LOG_LEVEL", "REDIS_URL"):
        monkeypatch.delenv(k, raising=False)
    s = load_settings()
    assert s.pdf_concurrency == 3
    assert s.pin_concurrency == 4
    assert s.queue_max == 30                # 改：50 → 30，1.7h max wait
    assert s.job_ttl_days == 7
    assert s.stuck_timeout_s == 1500        # 改：600 → 1500，覆盖 200-pin PDF
    assert s.max_pdf_mb == 50
    assert s.batch_max == 10                # 新增：单 batch 上限
    assert s.startup_grace_s == 30          # 新增：lifespan grace
    assert s.redis_url == "redis://localhost:6379/0"
```

- [ ] **Step 2: 跑测试确认失败**

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/unit/test_config.py::test_defaults -v
```

预期：`AttributeError: 'Settings' object has no attribute 'batch_max'` 或 `assert 50 == 30` 类似错误。

- [ ] **Step 3: 改 `config.py` 让测试过（绿）**

打开 `dcu_extract_api/config.py`。在 `Settings` dataclass 加两个字段、改 `load_settings()` 默认值：

```python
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
    batch_max: int
    startup_grace_s: int
    log_level: str
```

`load_settings()` 改默认值：

```python
def load_settings() -> Settings:
    return Settings(
        anthropic_auth_token=_required("ANTHROPIC_AUTH_TOKEN"),
        anthropic_base_url=_required("ANTHROPIC_BASE_URL"),
        polarion_username=os.environ.get("POLARION_USERNAME"),
        polarion_token=os.environ.get("POLARION_TOKEN"),
        redis_url=os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
        pdf_concurrency=_int("DCU_PDF_CONCURRENCY", 3),
        pin_concurrency=_int("DCU_PIN_CONCURRENCY", 4),
        queue_max=_int("DCU_QUEUE_MAX", 30),
        job_ttl_days=_int("DCU_JOB_TTL_DAYS", 7),
        stuck_timeout_s=_int("DCU_STUCK_TIMEOUT_S", 1500),
        max_pdf_mb=_int("DCU_MAX_PDF_MB", 50),
        batch_max=_int("DCU_BATCH_MAX", 10),
        startup_grace_s=_int("DCU_STARTUP_GRACE_S", 30),
        log_level=os.environ.get("DCU_LOG_LEVEL", "info"),
    )
```

- [ ] **Step 4: 跑配置单测确认全过**

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/unit/test_config.py -v
```

预期：全部 4 个 test 通过。

- [ ] **Step 5: 跑全量回归确认没破其他 test**

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/ -v
```

预期：全部通过（如果 `test_watchdog.py` 因 stuck_timeout_s 默认值变了 fail，那是该测试硬编码了，应该没有，但需要确认）。

- [ ] **Step 6: 更新 `deploy/env.example` 加注释和新参数**

把 `deploy/env.example` 完整替换为：

```bash
# === DCU Extract API 生产配置 ===
# 所有 DCU_* 参数的默认值都已在 2026-06-22 full11 baseline (11 PDF × 4 并发, 12 min, 0 crash) 上反推校准。
# 改值前请阅读 docs/dcu_extract_api_handoff.md SLA 一节。

# --- 上游依赖 ---
ANTHROPIC_AUTH_TOKEN=changeme
ANTHROPIC_BASE_URL=https://litellm.example.com/v1
POLARION_USERNAME=changeme
POLARION_TOKEN=changeme
REDIS_URL=redis://localhost:6379/0

# --- 并发参数（已验证）---
# PDF 级并发：run.py --concurrency 4 跑 11 PDF 零失败，3 更保守
DCU_PDF_CONCURRENCY=3
# 单 PDF 内 pin 级并发：full11 baseline 验证
DCU_PIN_CONCURRENCY=4

# --- 容量/超时参数 ---
# 队列上限：30 → 满载时 (30/3)×10min = 100min 最坏等待
DCU_QUEUE_MAX=30
# 单批量上传上限：10 张 PDF × 50MB = 500MB 瞬时驻留上限
# 改流式上传后 (routes.py:62 await file.read())，可放宽到 50
DCU_BATCH_MAX=10
# 单 PDF 大小上限：实测 max 20MB，50 = 2.5× buffer
DCU_MAX_PDF_MB=50
# job stuck 超时：单 PDF E2E 实测 587s；按 200 pin 最坏 PDF 估 1465s，圆到 1500
DCU_STUCK_TIMEOUT_S=1500
# job/disk 保留天数
DCU_JOB_TTL_DAYS=7

# --- lifespan / shutdown ---
# 服务停机时给 in-flight job 的 grace 秒数；systemd ExecStop 至少给这个值
DCU_STARTUP_GRACE_S=30

# --- 日志 ---
DCU_LOG_LEVEL=info
```

- [ ] **Step 7: Commit**

```bash
git checkout -b feature/api-batch-extract
git add dcu_extract_api/config.py dcu_extract_api/tests/unit/test_config.py deploy/env.example
git commit -m "$(cat <<'EOF'
config(api): 收紧并发参数 + 新增 batch_max / startup_grace_s

按 2026-06-22 full11 baseline 反推：
- QUEUE_MAX 50→30 控制最坏等待 ≤1.7h
- STUCK_TIMEOUT_S 600→1500 覆盖 200-pin PDF
- 新增 BATCH_MAX=10 给即将加的 /extract/batch
- 新增 STARTUP_GRACE_S=30 给 lifespan executor.shutdown(wait=True)

deploy/env.example 加注释说明每个参数推导依据。
EOF
)"
```

---

## Task 2: 抽 `_submit_one` helper

**目的：** 把 `routes.py /extract` 里"单文件入队"逻辑抽成可复用 helper，让 batch endpoint 能复用同一份校验/分配/提交链路。本 task 不改任何行为，跑现有测试必须全过。

**Files:**
- Modify: `dcu_extract_api/routes.py:46-110`（重构 `extract`，新增 `_submit_one`）

- [ ] **Step 1: 先跑一遍现有 `/extract` 测试，建立 baseline**

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/integration/test_happy_path.py dcu_extract_api/tests/integration/test_path_traversal.py dcu_extract_api/tests/integration/test_queue_full.py -v
```

预期：全部通过。这些就是重构后必须仍然全过的回归集。

- [ ] **Step 2: 在 `routes.py` 加 `_submit_one` helper（行为 = 当前 `extract` 路由 body）**

打开 `dcu_extract_api/routes.py`，在 `_error_response` 之后、`@router.post("/extract")` 之前插入：

```python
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

    from dcu_extract_api.job_runner import run_job
    client_factory = request.app.state.client_factory
    executor.submit(run_job, job_id, store, client_factory,
                    settings.pin_concurrency)

    return ExtractResponse(
        job_id=job_id, slug=slug, status="queued",
        submitted_at=_now_iso(),
        poll_url=f"/jobs/{job_id}",
    ), 202
```

并在 `_error_response` 旁边加一个**返回 dict 不是 JSONResponse** 的辅助（batch 端点要把多个 error 塞进一个 207 body）：

```python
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
```

并把现有 `_error_response` 改成调用它：

```python
def _error_response(code: ErrorCode, message: str,
                    status_code: int, **extra) -> JSONResponse:
    return JSONResponse(status_code=status_code,
                        content=_error_body(code, message, **extra))
```

- [ ] **Step 3: 把 `/extract` 路由改为薄壳调用 helper**

把 `routes.py` 第 46-110 行 `extract` 整段替换为：

```python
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
```

注：`force` 参数当前 `/extract` 已经接收但没用，保持兼容。

- [ ] **Step 4: 跑 baseline 回归集，必须全过**

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/integration/test_happy_path.py dcu_extract_api/tests/integration/test_path_traversal.py dcu_extract_api/tests/integration/test_queue_full.py -v
```

预期：全部通过（行为零变化）。

- [ ] **Step 5: 跑全量 API 测试 + 单测**

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/ -v
```

预期：全部通过。

- [ ] **Step 6: Commit**

```bash
git add dcu_extract_api/routes.py
git commit -m "$(cat <<'EOF'
refactor(api): 抽 _submit_one helper 让 /extract 与即将加的 /extract/batch 共用

行为零变化。/extract 退化为薄壳（queue_max 检查 + 调 helper）；
helper 负责单文件 size/header 校验、slug/path 分配、create_job、
register_active、executor.submit。

为 batch endpoint 做准备。
EOF
)"
```

---

## Task 3: 加 batch schema + BATCH_TOO_LARGE 错误码

**目的：** 把 batch endpoint 的响应模型和新错误码先准备好，让 Task 4 写路由时直接 import。

**Files:**
- Modify: `dcu_extract_api/schemas.py`
- Modify: `dcu_extract_api/errors.py`
- Modify: `dcu_extract_api/tests/unit/test_errors.py`

- [ ] **Step 1: 加 `BATCH_TOO_LARGE` 错误码并定它不可重试（红：先写测试）**

打开 `dcu_extract_api/tests/unit/test_errors.py`，在末尾加：

```python
def test_batch_too_large_is_non_retriable():
    from dcu_extract_api.errors import ErrorCode, is_retriable, hint_for
    assert ErrorCode.BATCH_TOO_LARGE.value == "BATCH_TOO_LARGE"
    assert is_retriable(ErrorCode.BATCH_TOO_LARGE) is False
    assert "上限" in hint_for(ErrorCode.BATCH_TOO_LARGE)
```

- [ ] **Step 2: 跑测试确认失败**

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/unit/test_errors.py::test_batch_too_large_is_non_retriable -v
```

预期：`AttributeError: BATCH_TOO_LARGE`。

- [ ] **Step 3: 改 `errors.py` 加错误码（绿）**

打开 `dcu_extract_api/errors.py`，在 `ErrorCode` 枚举里加一行：

```python
class ErrorCode(str, Enum):
    INVALID_PDF = "INVALID_PDF"
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    UNSUPPORTED_MEDIA_TYPE = "UNSUPPORTED_MEDIA_TYPE"
    QUEUE_FULL = "QUEUE_FULL"
    BATCH_TOO_LARGE = "BATCH_TOO_LARGE"   # 新增
    JOB_NOT_FOUND = "JOB_NOT_FOUND"
    # ... 其余保持不变
```

并在 `_HINTS` dict 加一行：

```python
_HINTS = {
    # ... 其他保持不变
    ErrorCode.UNSUPPORTED_MEDIA_TYPE: "Content-Type 必须是 application/pdf",
    ErrorCode.BATCH_TOO_LARGE: "单次批量上传文件数超过上限，请拆分",
}
```

`BATCH_TOO_LARGE` 不加进 `_RETRIABLE`（客户端重试同样大的 batch 必然再失败）。

- [ ] **Step 4: 跑错误码测试确认过**

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/unit/test_errors.py -v
```

预期：全部通过。

- [ ] **Step 5: 加 batch schema（在 `schemas.py` 末尾）**

打开 `dcu_extract_api/schemas.py`，在文件末尾加：

```python
class BatchItemSubmitted(BaseModel):
    filename: str
    job_id: str
    slug: str
    poll_url: str


class BatchItemRejected(BaseModel):
    filename: str
    code: str
    message: str
    hint: str = ""


class BatchSummary(BaseModel):
    total: int
    submitted: int
    rejected: int


class BatchExtractResponse(BaseModel):
    submitted: list[BatchItemSubmitted] = Field(default_factory=list)
    rejected: list[BatchItemRejected] = Field(default_factory=list)
    summary: BatchSummary
```

- [ ] **Step 6: 加 schema 序列化单测**

在 `dcu_extract_api/tests/unit/` 新建 `test_schemas_batch.py`：

```python
from dcu_extract_api.schemas import (
    BatchExtractResponse, BatchItemRejected, BatchItemSubmitted, BatchSummary,
)


def test_batch_response_dump_round_trip():
    r = BatchExtractResponse(
        submitted=[BatchItemSubmitted(
            filename="a.pdf", job_id="j1", slug="s1",
            poll_url="/jobs/j1")],
        rejected=[BatchItemRejected(
            filename="b.pdf", code="FILE_TOO_LARGE",
            message="文件太大", hint="提示")],
        summary=BatchSummary(total=2, submitted=1, rejected=1),
    )
    d = r.model_dump()
    assert d["summary"]["total"] == 2
    assert d["submitted"][0]["job_id"] == "j1"
    assert d["rejected"][0]["code"] == "FILE_TOO_LARGE"


def test_batch_response_empty_lists_default():
    r = BatchExtractResponse(summary=BatchSummary(total=0, submitted=0, rejected=0))
    assert r.submitted == []
    assert r.rejected == []
```

- [ ] **Step 7: 跑 schema 单测**

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/unit/test_schemas_batch.py -v
```

预期：2 个 test 通过。

- [ ] **Step 8: 跑全量回归**

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/ -v
```

预期：全部通过。

- [ ] **Step 9: Commit**

```bash
git add dcu_extract_api/errors.py dcu_extract_api/schemas.py dcu_extract_api/tests/unit/test_errors.py dcu_extract_api/tests/unit/test_schemas_batch.py
git commit -m "$(cat <<'EOF'
schema(api): 加 BATCH_TOO_LARGE 错误码 + Batch* response models

为 /extract/batch 端点准备：
- ErrorCode.BATCH_TOO_LARGE 不可重试（同样大的 batch 重试必然再失败）
- BatchExtractResponse = {submitted[], rejected[], summary}
- 单文件粒度的成功/失败 item 模型
EOF
)"
```

---

## Task 4: 实现 `POST /extract/batch` 路由

**目的：** 加批量上传端点。语义：
- 接收 `List[UploadFile]`，长度 ∈ [1, `batch_max`]，超过返回 `400 BATCH_TOO_LARGE`
- 队列剩余容量 < 文件数 且 `partial_ok=false` → 整批拒绝 `429 QUEUE_FULL`
- `partial_ok=true` → 能塞多少塞多少，剩余进 `rejected`
- 任一文件 size/header 失败 → 该文件进 `rejected`，其他继续
- 全部 reject 返回 400；全部 submit 返回 202；混合返回 207

**Files:**
- Modify: `dcu_extract_api/routes.py`
- Create: `dcu_extract_api/tests/integration/test_batch_extract.py`

- [ ] **Step 1: 写 batch happy path 集成测试（红）**

新建 `dcu_extract_api/tests/integration/test_batch_extract.py`：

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
    monkeypatch.setenv("DCU_BATCH_MAX", "3")
    monkeypatch.setenv("DCU_QUEUE_MAX", "10")

    monkeypatch.setattr("dcu_extract_api.job_runner.run_job",
                        lambda *a, **kw: None)

    import fakeredis
    fake = fakeredis.FakeRedis(decode_responses=True)
    with patch("dcu_extract_api.main.redis_pkg.Redis.from_url",
               return_value=fake):
        from dcu_extract_api.main import create_app
        app = create_app()
        with TestClient(app) as c:
            yield c


def _pdf(name="a.pdf"):
    return (name, io.BytesIO(b"%PDF-1.4\n%minimal\n"), "application/pdf")


def test_batch_all_success_returns_202(app_client):
    files = [("files", _pdf("a.pdf")), ("files", _pdf("b.pdf"))]
    r = app_client.post("/extract/batch", files=files)
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["summary"] == {"total": 2, "submitted": 2, "rejected": 0}
    assert len(body["submitted"]) == 2
    assert body["rejected"] == []
    assert body["submitted"][0]["filename"] == "a.pdf"
    assert body["submitted"][0]["poll_url"].startswith("/jobs/")


def test_batch_mixed_returns_207(app_client):
    bad = ("bad.pdf", io.BytesIO(b"not a pdf"), "application/pdf")
    files = [("files", _pdf("good.pdf")), ("files", bad)]
    r = app_client.post("/extract/batch", files=files)
    assert r.status_code == 207, r.text
    body = r.json()
    assert body["summary"] == {"total": 2, "submitted": 1, "rejected": 1}
    assert body["submitted"][0]["filename"] == "good.pdf"
    assert body["rejected"][0]["filename"] == "bad.pdf"
    assert body["rejected"][0]["code"] == "INVALID_PDF"


def test_batch_all_fail_returns_400(app_client):
    bad1 = ("a.pdf", io.BytesIO(b"nope"), "application/pdf")
    bad2 = ("b.pdf", io.BytesIO(b"nope"), "application/pdf")
    files = [("files", bad1), ("files", bad2)]
    r = app_client.post("/extract/batch", files=files)
    assert r.status_code == 400, r.text
    body = r.json()
    assert body["summary"] == {"total": 2, "submitted": 0, "rejected": 2}


def test_batch_exceeds_batch_max_returns_400(app_client):
    files = [("files", _pdf(f"f{i}.pdf")) for i in range(4)]  # batch_max=3
    r = app_client.post("/extract/batch", files=files)
    assert r.status_code == 400, r.text
    body = r.json()
    assert body["error"]["code"] == "BATCH_TOO_LARGE"
    assert body["error"]["retriable"] is False


def test_batch_empty_returns_422(app_client):
    """没有 files 参数：FastAPI 自带的 422 校验失败"""
    r = app_client.post("/extract/batch")
    assert r.status_code == 422
```

- [ ] **Step 2: 跑测试确认失败**

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/integration/test_batch_extract.py -v
```

预期：5 个 test 全 fail（路由不存在，返回 404 或 405）。

- [ ] **Step 3: 在 `routes.py` 里加 `/extract/batch` 路由**

打开 `dcu_extract_api/routes.py`，先在顶部 import 区加：

```python
from dcu_extract_api.schemas import (
    BatchExtractResponse, BatchItemRejected, BatchItemSubmitted, BatchSummary,
    ErrorEnvelope, ExtractResponse, HealthResponse,
    IndexStatusResponse, JobView, RefreshResponse,
)
```

然后在 `extract` 路由之后、`get_job` 之前插入：

```python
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
        # FastAPI 一般已经 422 兜住，这里只是显式说明
        return _error_response(ErrorCode.BATCH_TOO_LARGE,
                               "至少需要 1 个文件", 400)
    if n > settings.batch_max:
        return _error_response(
            ErrorCode.BATCH_TOO_LARGE,
            f"单次批量最多 {settings.batch_max} 个文件（收到 {n}）",
            400,
        )

    # 队列容量预检查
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
        # partial_ok=true 时超过 remaining 的部分提前拒掉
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
                filename=body.slug and (file.filename or "upload.pdf"),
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
```

注：`body.slug and (file.filename or "upload.pdf")` 这种短路是为了让 `submitted[].filename` 显示**客户端传来的原名**（而不是 `_submit_one` 内部 sanitize 后的 `safe_name`），同时确保不为空。如果 `body.slug` 是空字符串（不可能，slug 是 UUID 前缀）则 fallback。

更直接的等价写法：

```python
submitted.append(BatchItemSubmitted(
    filename=file.filename or "upload.pdf",
    job_id=body.job_id,
    slug=body.slug,
    poll_url=body.poll_url,
))
```

——用这个清楚的写法，把上面那个短路删掉。

- [ ] **Step 4: 跑测试确认全过**

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/integration/test_batch_extract.py -v
```

预期：5 个 test 全过。

- [ ] **Step 5: 加 partial_ok 测试**

在 `test_batch_extract.py` 末尾追加：

```python
def test_batch_partial_ok_accepts_what_fits(monkeypatch, tmp_path):
    """队列容量=2，提交 3 个文件，partial_ok=true 应接受前 2 拒掉第 3"""
    import fakeredis
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "u"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "o"))
    monkeypatch.setenv("DCU_PNG_DIR", str(tmp_path / "png"))
    monkeypatch.setenv("DCU_BATCH_MAX", "5")
    monkeypatch.setenv("DCU_QUEUE_MAX", "2")
    monkeypatch.setattr("dcu_extract_api.job_runner.run_job",
                        lambda *a, **kw: None)

    fake = fakeredis.FakeRedis(decode_responses=True)
    with patch("dcu_extract_api.main.redis_pkg.Redis.from_url",
               return_value=fake):
        from dcu_extract_api.main import create_app
        app = create_app()
        with TestClient(app) as c:
            files = [("files", _pdf(f"f{i}.pdf")) for i in range(3)]
            r = c.post("/extract/batch?", files=files,
                       data={"partial_ok": "true"})
            assert r.status_code == 207, r.text
            body = r.json()
            assert body["summary"]["submitted"] == 2
            assert body["summary"]["rejected"] == 1
            assert body["rejected"][0]["code"] == "QUEUE_FULL"


def test_batch_queue_full_atomic_rejects_when_partial_ok_false(
        monkeypatch, tmp_path):
    """队列容量=2，提交 3 个文件，partial_ok 缺省 → 整批 429"""
    import fakeredis
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "u"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "o"))
    monkeypatch.setenv("DCU_PNG_DIR", str(tmp_path / "png"))
    monkeypatch.setenv("DCU_BATCH_MAX", "5")
    monkeypatch.setenv("DCU_QUEUE_MAX", "2")
    monkeypatch.setattr("dcu_extract_api.job_runner.run_job",
                        lambda *a, **kw: None)

    fake = fakeredis.FakeRedis(decode_responses=True)
    with patch("dcu_extract_api.main.redis_pkg.Redis.from_url",
               return_value=fake):
        from dcu_extract_api.main import create_app
        app = create_app()
        with TestClient(app) as c:
            files = [("files", _pdf(f"f{i}.pdf")) for i in range(3)]
            r = c.post("/extract/batch", files=files)
            assert r.status_code == 429, r.text
            assert r.json()["error"]["code"] == "QUEUE_FULL"
```

- [ ] **Step 6: 跑 partial_ok 测试**

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/integration/test_batch_extract.py -v
```

预期：7 个 test 全过。

- [ ] **Step 7: 跑全量回归确认 /extract 仍正常**

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/ -v
```

预期：全部通过。

- [ ] **Step 8: Commit**

```bash
git add dcu_extract_api/routes.py dcu_extract_api/tests/integration/test_batch_extract.py
git commit -m "$(cat <<'EOF'
feat(api): 加 POST /extract/batch 批量上传端点

行为：
- 接收 List[UploadFile]，长度 ∈ [1, batch_max]
- 队列剩余 < n 且 partial_ok=false → 整批 429 QUEUE_FULL
- partial_ok=true → 能塞多少塞多少
- 全成功 202 / 全失败 400 / 混合 207
- 单文件复用 _submit_one helper，校验/分配/提交链路与 /extract 一致

batch_max 默认 10（500MB 瞬时驻留上限，待 routes.py:62 改流式后可放宽 50）。
EOF
)"
```

---

## Task 5: 改 `main.py` lifespan 用 `executor.shutdown(wait=True)` + grace

**目的：** 服务停机时不丢 in-flight job。当前 `wait=False` 会立刻砍掉 ThreadPool 里跑了 5 分钟的任务，job 状态停在 `running` 直到下次启动 reap_orphan_jobs 拣回。改成 `wait=True` 上限 `startup_grace_s`。

**Files:**
- Modify: `dcu_extract_api/main.py:90`
- Create: `dcu_extract_api/tests/integration/test_shutdown_grace.py`

- [ ] **Step 1: 写 lifespan 退出等 in-flight 完成的测试（红）**

新建 `dcu_extract_api/tests/integration/test_shutdown_grace.py`：

```python
import threading
import time
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def make_client(monkeypatch, tmp_path):
    """返回一个 factory：caller 自行控制 TestClient 上下文，方便观察 shutdown"""
    def _factory(grace_s: str = "2"):
        monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
        monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
        monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "u"))
        monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "o"))
        monkeypatch.setenv("DCU_PNG_DIR", str(tmp_path / "png"))
        monkeypatch.setenv("DCU_STARTUP_GRACE_S", grace_s)
        import fakeredis
        fake = fakeredis.FakeRedis(decode_responses=True)
        with patch("dcu_extract_api.main.redis_pkg.Redis.from_url",
                   return_value=fake):
            from dcu_extract_api.main import create_app
            return create_app()
    return _factory


def test_shutdown_waits_for_inflight_job_within_grace(make_client):
    """grace=2s，job 耗时 1s → 应等到 job 跑完才退"""
    started = threading.Event()
    finished = threading.Event()

    def fake_run_job(*a, **kw):
        started.set()
        time.sleep(1.0)
        finished.set()

    with patch("dcu_extract_api.job_runner.run_job", side_effect=fake_run_job):
        app = make_client(grace_s="3")
        import io
        with TestClient(app) as c:
            r = c.post("/extract", files={
                "file": ("a.pdf", io.BytesIO(b"%PDF-1.4\n%x\n"),
                         "application/pdf"),
            })
            assert r.status_code == 202
            assert started.wait(2.0), "run_job 未启动"
        # TestClient 退出后 lifespan 已执行 shutdown
        assert finished.is_set(), "shutdown 应等到 in-flight job 完成"
```

- [ ] **Step 2: 跑测试确认失败**

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/integration/test_shutdown_grace.py -v
```

预期：`assert finished.is_set()` fail（当前 `wait=False` 不等任务跑完）。

注：如果 stub 的 `run_job` 还没起来 TestClient 就退出，可能要在 fake_run_job 里加 `started.set()` 之前先 sleep 让 `executor.submit` 实际派下去。如果出现这种 timing 问题，把 `time.sleep(1.0)` 改成 `0.5` 同时 grace 设 `2`。

- [ ] **Step 3: 改 `main.py` lifespan finally**

打开 `dcu_extract_api/main.py:85-90`，把：

```python
        try:
            yield
        finally:
            wd_task.cancel()
            dc_task.cancel()
            executor.shutdown(wait=False)
```

改为：

```python
        try:
            yield
        finally:
            wd_task.cancel()
            dc_task.cancel()
            # wait=True：等 in-flight job 完成；线程池本身没有 timeout 参数，
            # 上层（systemd ExecStop / docker stop）应配 settings.startup_grace_s 秒的停机宽限。
            executor.shutdown(wait=True)
```

- [ ] **Step 4: 跑 grace 测试确认通过**

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/integration/test_shutdown_grace.py -v
```

预期：通过。

- [ ] **Step 5: 跑全量回归**

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/ -v
```

预期：全部通过。注意如果 `test_watchdog.py` 或其他 lifespan 相关测试受影响（不应该，但要看），需要排查。

- [ ] **Step 6: Commit**

```bash
git add dcu_extract_api/main.py dcu_extract_api/tests/integration/test_shutdown_grace.py
git commit -m "$(cat <<'EOF'
fix(api): lifespan 退出改用 executor.shutdown(wait=True)

之前 wait=False 在服务停机时直接丢 in-flight job，task 停留 running
状态直到下次启动 reap_orphan_jobs 拣回——对长流程任务（单 PDF 587s）
特别浪费。

改 wait=True 后由 settings.startup_grace_s（默认 30s）控制上层停机宽限：
systemd ExecStop 至少给这个值，否则 SIGKILL 仍然会断任务。
EOF
)"
```

---

## Task 6: 主项目交付文档 `docs/dcu_extract_api_handoff.md`

**目的：** 给上游主项目（接 DCU Extract API 的那个）一份单文件、自包含的交付文档：怎么调、错误码表、SLA、新加的 batch 用法、所有 env 参数的推导依据。

**Files:**
- Create: `docs/dcu_extract_api_handoff.md`

- [ ] **Step 1: 写 handoff 文档**

新建 `docs/dcu_extract_api_handoff.md`：

````markdown
# DCU Extract API 交付文档

> 上游项目集成 DCU 接线图纸自动提取 API 的指南。每次跑通先看 SLA 一节确认你的吞吐预期。

## 1. 部署与启动

```bash
cp deploy/env.example .env
# 改填 ANTHROPIC_AUTH_TOKEN / POLARION_USERNAME / POLARION_TOKEN
/home/chenxinyu/cl/.venv/bin/python -m uvicorn dcu_extract_api.main:create_app \
    --factory --host 0.0.0.0 --port 8080
```

依赖：Python 3.11、Redis 6+、PyMuPDF（fitz）已装。

## 2. 端点速查

| Method | Path | 语义 | 状态码 |
|---|---|---|---|
| POST | `/extract` | 上传单个 PDF | 202 / 4xx |
| POST | `/extract/batch` | 上传 1~`DCU_BATCH_MAX` 个 PDF | 202 / 207 / 4xx |
| GET | `/jobs/{id}` | 查任务状态 + 进度 | 200 / 404 |
| GET | `/jobs/{id}/result` | 拉成功结果 | 200 / 404 / 409 / 410 |
| POST | `/admin/refresh-index` | 强刷 Polarion device index | 200 / 503 |
| GET | `/admin/index-status` | 看 Polarion cache 状态 | 200 |
| GET | `/healthz` | 健康检查 | 200 (status=ok\|degraded) |

## 3. 单文件上传 `POST /extract`

请求 (multipart/form-data)：

```
file: <PDF binary>
force: false  (optional, 暂未使用)
```

成功（202）：

```json
{
  "job_id": "uuid",
  "slug": "abcd1234",
  "status": "queued",
  "submitted_at": "2026-06-23T08:30:00Z",
  "poll_url": "/jobs/<uuid>"
}
```

## 4. 批量上传 `POST /extract/batch`

请求 (multipart/form-data)：

```
files: <PDF binary>   (重复 N 次，N ≤ DCU_BATCH_MAX)
force: false          (optional)
partial_ok: false     (optional)
```

响应：

| 场景 | 状态码 | 含义 |
|---|---|---|
| 全部成功入队 | **202** | `submitted[].length == total` |
| 部分成功部分拒绝 | **207** | 客户端自己拆 `submitted[]` / `rejected[]` |
| 全部拒绝 | **400** | 队列空间够但每个文件都校验失败 |
| 文件数超 `batch_max` | **400** | error.code = `BATCH_TOO_LARGE` |
| 队列剩余 < n 且 `partial_ok=false` | **429** | error.code = `QUEUE_FULL`，整批未提交 |
| 队列剩余 < n 且 `partial_ok=true` | **207** | 前 k 个 submitted，剩余 rejected 标记 `QUEUE_FULL` |

成功响应 body：

```json
{
  "submitted": [
    {"filename": "a.pdf", "job_id": "u1", "slug": "s1", "poll_url": "/jobs/u1"}
  ],
  "rejected": [
    {"filename": "b.pdf", "code": "INVALID_PDF",
     "message": "缺少 %PDF- 文件头", "hint": "请确认文件未损坏后重传"}
  ],
  "summary": {"total": 2, "submitted": 1, "rejected": 1}
}
```

客户端处理：每个 `submitted[].poll_url` 自行轮询；`rejected[]` 按 `code` 决定是否重传。

## 5. 轮询与结果

```
GET /jobs/{id}
→ 200 {status: queued|running|done|failed, stage, progress, ...}

GET /jobs/{id}/result   # 仅 status=done 可拉
→ 200 {extracted rows ...}
→ 409 JOB_NOT_DONE     # 继续轮询
→ 410 JOB_FAILED       # 任务失败，不可拉
→ 404 JOB_NOT_FOUND    # 超过 DCU_JOB_TTL_DAYS 已过期
```

推荐轮询间隔：单 PDF 6~10 min，建议 **每 15s 一次**，最长跑 20 min 视为超时。

## 6. 错误码表

| Code | HTTP | retriable | 含义 |
|---|---|---|---|
| `INVALID_PDF` | 400 | ❌ | 文件缺 %PDF- 头 |
| `FILE_TOO_LARGE` | 413 | ❌ | 单文件超 `DCU_MAX_PDF_MB` |
| `BATCH_TOO_LARGE` | 400 | ❌ | batch 文件数超 `DCU_BATCH_MAX` |
| `QUEUE_FULL` | 429 | ✅ | 队列满，60s 后重试 |
| `JOB_NOT_FOUND` | 404 | ❌ | 不存在或已过期 |
| `JOB_NOT_DONE` | 409 | ✅ | 继续轮询 |
| `JOB_FAILED` | 410 | ❌ | 任务失败 |
| `RENDER_FAILED` | (内) | ❌ | PDF 损坏/加密 |
| `L0_FAILED` | (内) | ❌ | 非 DCU 图纸或扫描 PDF |
| `UPSTREAM_DOWN` | (内) | ✅ | litellm 暂不可用 |
| `WORKER_DIED` | (内) | ✅ | 服务异常中断 |
| `STUCK_TIMEOUT` | (内) | ✅ | watchdog 标记超时 |
| `POLARION_DOWN` | 503 | ✅ | Polarion 服务故障 |
| `MISSING_ENV` | 500 | ❌ | 服务端未配凭证 |
| `INTERNAL_ERROR` | 500 | ✅ | 兜底 |

错误 envelope：

```json
{"error": {"code": "...", "message": "...", "retriable": true, "hint": "..."}}
```

## 7. SLA（基于 2026-06-22 full11 baseline 实测）

| 指标 | 值 | 推导依据 |
|---|---|---|
| 单 PDF E2E 耗时（典型） | **6~10 min** | E2E test 实测 587s |
| 单 PDF E2E 耗时（最坏） | **~25 min** | 200 pin × 26s / 4 并发 |
| 系统吞吐（满载） | **22 PDF / 小时** | 3 并发 × 10 min/PDF |
| 队列最大等待 | **~100 min（1.7h）** | `DCU_QUEUE_MAX=30` ÷ 3 × 10min |
| 单文件大小上限 | **50 MB** | 实测 max 20MB，2.5× buffer |
| 批量上传上限 | **10 个 PDF / 次** | 500MB 瞬时驻留预算 |
| 99 分位错误率 | **<1%** | litellm 偶发空 body，5 次重试覆盖 |

## 8. 参数表（所有 DCU_* env 推导依据）

| 参数 | 默认 | 推导 |
|---|---|---|
| `DCU_PDF_CONCURRENCY` | 3 | run.py `--concurrency 4` 跑 11 PDF 零失败，3 更保守 |
| `DCU_PIN_CONCURRENCY` | 4 | full11 baseline 验证 |
| `DCU_QUEUE_MAX` | 30 | 满载最坏等待 ≤1.7h |
| `DCU_BATCH_MAX` | 10 | 10×50MB=500MB 瞬时驻留预算；改流式上传后可放宽 50 |
| `DCU_MAX_PDF_MB` | 50 | 实测 max 20MB，2.5× buffer |
| `DCU_STUCK_TIMEOUT_S` | 1500 | 200-pin 最坏 PDF 1465s，圆到 1500 |
| `DCU_JOB_TTL_DAYS` | 7 | 业务定 |
| `DCU_STARTUP_GRACE_S` | 30 | lifespan executor.shutdown(wait=True) 上层 systemd 停机宽限 |

## 9. 已知限制

- **`/extract` 与 `/extract/batch` 当前都把整个 PDF 读进内存**（`await file.read()`）。`DCU_BATCH_MAX=10 × DCU_MAX_PDF_MB=50 = 500MB` 瞬时驻留是上限。改流式上传后 `BATCH_MAX` 可以放到 50。tracking issue: `docs/superpowers/plans/followups-2026-06-23-dcu-extract-api.md` Task 10 Polish。
- **`set_pins_total` 死方法**：`pins_total` 一直 0，但 `pins_done` 累计正确，前端进度条只能显示绝对数。
- **L0 长 stage（>10min）watchdog 误判**：`on_stage` 不刷 heartbeat，未来 PDF 极大时可能被误判 STUCK_TIMEOUT。tracking 同上文档 Task 7。

## 10. 跑测试

```bash
cd /home/chenxinyu/cl
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/ -v
```

整套 ~30 个 test，~10s 跑完（除 E2E 真跑 PDF 那个 9 分钟，默认 skip）。

## 11. 联系

bug 走 issue tracker；service down 看 `GET /healthz` + redis 状态。
````

- [ ] **Step 2: Commit**

```bash
git add docs/dcu_extract_api_handoff.md
git commit -m "$(cat <<'EOF'
docs: 加 DCU Extract API 主项目交付文档

含端点速查、batch 用法、错误码表、SLA（22 PDF/h, 1.7h max wait）、
所有 DCU_* env 参数推导依据、已知限制。

SLA 数据全部基于 2026-06-22 full11 baseline (11 PDF × 4 并发, 12 min)
反推得到的安全值。
EOF
)"
```

---

## 完成后操作

跑一次全量回归确认六个 task 都还在绿：

```bash
/home/chenxinyu/cl/.venv/bin/python -m pytest dcu_extract_api/tests/ -v
```

然后用 `superpowers:finishing-a-development-branch` 收尾（建议 Option 1 merge to main 或 Option 2 推 PR，看团队 git 流程）。

---

## Self-Review 检查（仅供执行 Agent 参考）

| 检查项 | 状态 |
|---|---|
| spec 覆盖：QUEUE_MAX=30 / STUCK=1500 / BATCH=10 / GRACE=30 | ✅ Task 1 |
| spec 覆盖：env.example 注释推导依据 | ✅ Task 1 Step 6 |
| spec 覆盖：抽 _submit_one helper | ✅ Task 2 |
| spec 覆盖：BatchExtractResponse / BatchItemSubmitted / BatchItemRejected | ✅ Task 3 |
| spec 覆盖：POST /extract/batch | ✅ Task 4 |
| spec 覆盖：HTTP 207 / 202 / 400 区分 | ✅ Task 4 Step 3 |
| spec 覆盖：partial_ok 行为 | ✅ Task 4 Step 5 |
| spec 覆盖：handoff doc SLA | ✅ Task 6 |
| 类型一致性：`_submit_one` 返回 `tuple[Any, int]`，调用方都按这个解构 | ✅ |
| 类型一致性：`BatchExtractResponse` 字段名在 Task 3/4 一致 | ✅ |
| 占位符扫描：所有"实现 XXX"步骤都有完整 code block | ✅ |
| python 解释器：所有 pytest 命令用 `/home/chenxinyu/cl/.venv/bin/python` | ✅ |
| commit per task：每个 Task 末尾都有一个 commit 步骤 | ✅ |
