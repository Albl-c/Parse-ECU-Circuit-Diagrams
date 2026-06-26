# DCU Extract API 交付文档

> 交付版本：`v0.1-api-batch`（main HEAD `6b504df`，2026-06-24）
> 主项目维护者集成时只读此文档即可；深度运维细节见 [dcu_extract_api_handoff.md](dcu_extract_api_handoff.md)。

---

## 第一部分：模块概述与环境准备

### 1.1 模块功能简述

`dcu_extract_api` 把 DCU 接线图纸（PDF）自动提取流程包成 **HTTP/REST API** 对外服务。
解决的痛点：

- 主项目以前要靠 CLI（`run.py`）一张张跑 PDF，无法被业务系统直接消费；
- 单跑一张 PDF E2E ~10 分钟，业务方不能阻塞等结果；
- 没有统一的错误码 / 进度可见性 / 重试语义。

本 API 提供：

- **异步 job 模型**：上传 PDF → 立刻拿 `job_id` → 轮询状态 → done 后取结果；
- **批量上传**：一次最多 10 个 PDF（`partial_ok` 允许部分入队部分拒）；
- **后台并发**：PDF 级 + pin 级两层 ThreadPool，已用 ContextVar 隔离 per-job 配置；
- **Redis 持久化**：job 状态 + 结果 + 进度心跳，进程崩了能 reap orphan job；
- **统一错误码体系**：16 类错误 + 重试提示，前端可按 `code` 分支；
- **可观测**：`/healthz` 自检、watchdog 心跳超时、日志按模块 tag 分类。

### 1.2 新增依赖清单

文件：`dcu_extract_api/requirements.txt`

| 包 | 版本约束 | 用途 |
|---|---|---|
| `fastapi` | `>=0.110,<1` | Web 框架 |
| `uvicorn[standard]` | `>=0.27` | ASGI server（含 uvloop/httptools）|
| `python-multipart` | `>=0.0.9` | multipart/form-data 上传解析 |
| `redis` | `>=5.0` | Redis 客户端 |
| `pydantic` | `>=2` | 请求/响应 schema 验证 |
| `pytest` | `>=8` | 测试框架（dev）|
| `fakeredis` | `>=2.20` | 单元测试用内存 Redis（dev）|
| `httpx` | `>=0.27` | TestClient 依赖（dev）|
| `pymupdf` | `>=1.24` | PDF 渲染 / 矢量抽取（pipeline）|
| `Pillow` | `>=10` | PNG 处理（pipeline）|
| `anthropic` | `>=0.30` | LLM 客户端（pipeline）|

### 1.3 环境同步指令

```bash
# 1. 拉最新代码 + tag 验证
git fetch --all --tags
git checkout v0.1-api-batch    # 或 main HEAD

# 2. 装依赖（推荐 venv）
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r dcu_extract_api/requirements.txt

# 3. 配 .env（见第三部分）
cp deploy/env.example .env
$EDITOR .env

# 4. 起 Redis（任选）
docker run -d -p 6379:6379 redis:7
# 或 systemctl start redis-server

# 5. 起服务
.venv/bin/python -m uvicorn dcu_extract_api.main:create_app \
    --factory --host 0.0.0.0 --port 8080

# 6. 验证
curl http://localhost:8080/healthz
```

---

## 第二部分：API 接口详细说明

**Base URL**：`http://<host>:8080`（无 `/api/v1` 前缀；模块下 7 个端点直接挂根路径）。

### 2.1 端点列表

| Method | Path | 说明 | 成功状态 |
|---|---|---|---|
| `POST` | `/extract` | 单 PDF 上传入队 | 202 |
| `POST` | `/extract/batch` | 批量上传（≤10）| 202 / 207 |
| `GET` | `/jobs/{job_id}` | 查 job 状态 | 200 |
| `GET` | `/jobs/{job_id}/result` | 拉 job 结果 | 200 |
| `POST` | `/admin/refresh-index` | 手动刷 Polarion 索引 | 200 |
| `GET` | `/admin/index-status` | 查 Polarion 索引新鲜度 | 200 |
| `GET` | `/healthz` | 健康检查 | 200 |

---

### 2.2 `POST /extract` — 单 PDF 入队

**请求**

| 类型 | 字段 | 必填 | 说明 |
|---|---|---|---|
| `multipart/form-data` | `file` | ✅ | PDF 文件（≤`DCU_MAX_PDF_MB`，默认 50 MB）|
| Form | `force` | ❌ | 保留参数，当前忽略 |

**成功响应 202**

```json
{
  "job_id": "8f3e9a7c-...",
  "slug": "1_20260624_103014",
  "status": "queued",
  "submitted_at": "2026-06-24T10:30:14Z",
  "poll_url": "/jobs/8f3e9a7c-..."
}
```

**失败响应**

| HTTP | code | 触发 |
|---|---|---|
| 400 | `INVALID_PDF` | 不是 `%PDF-` 头 |
| 413 | `FILE_TOO_LARGE` | 超 `DCU_MAX_PDF_MB` |
| 429 | `QUEUE_FULL` | 队列满（返回 `Retry-After: 60`）|

### 2.3 `POST /extract/batch` — 批量上传

**请求**

| 类型 | 字段 | 必填 | 说明 |
|---|---|---|---|
| `multipart/form-data` | `files` | ✅ | PDF 列表，1 ≤ N ≤ `DCU_BATCH_MAX`（默认 10）|
| Form | `partial_ok` | ❌ | true：队列槽不够也接受能装下的部分；false（默认）：槽不够整批拒 |

**成功响应**

| HTTP | 触发 |
|---|---|
| 202 | 全部入队 |
| 207 | 部分入队（`partial_ok=true` 时）|

```json
{
  "submitted": [
    {"filename": "a.pdf", "job_id": "...", "slug": "...", "poll_url": "/jobs/..."}
  ],
  "rejected": [
    {"filename": "b.pdf", "code": "QUEUE_FULL", "message": "...", "hint": "..."}
  ],
  "summary": {"total": 2, "submitted": 1, "rejected": 1}
}
```

**失败响应**

| HTTP | code | 触发 |
|---|---|---|
| 400 | `BATCH_TOO_LARGE` | N=0 或 N > `DCU_BATCH_MAX` |
| 400 | （`submitted=0`）| 全部失败 → 整批 400 |
| 429 | `QUEUE_FULL` | 队列剩余<N 且 `partial_ok=false` |

### 2.4 `GET /jobs/{job_id}` — 查状态

**响应 200**（`JobView` schema）

```json
{
  "job_id": "8f3e9a7c-...",
  "slug": "1_20260624_103014",
  "pdf_filename": "X304.pdf",
  "status": "running",           // queued | running | done | failed
  "stage": "L1_bfs",             // L0_probe | L1_bfs | L4_persist | null
  "progress": {
    "pins_total": 68,
    "pins_done": 23,
    "current_pins": ["gt/HEU/X207_2/LeanVF Sensor"]
  },
  "submitted_at": "...", "started_at": "...", "finished_at": null,
  "elapsed_s": null, "eta_s": null,
  "warnings": [],
  "error": null,
  "result_url": null              // done 后填 "/jobs/.../result"
}
```

**失败 404**：`JOB_NOT_FOUND`（id 不存在或已过 `DCU_JOB_TTL_DAYS`）。

### 2.5 `GET /jobs/{job_id}/result` — 拉结果

**成功 200**：pipeline 产出的完整 JSON（含 `interfaces` 列表 + `_meta`）。

**失败响应**

| HTTP | code | 触发 |
|---|---|---|
| 404 | `JOB_NOT_FOUND` | id 不存在或结果已过期 |
| 409 | `JOB_NOT_DONE` | status 还是 queued/running |
| 410 | `JOB_FAILED` | status=failed（详情看 `/jobs/{id}.error`）|

### 2.6 `/admin/*` 管理接口

| Method | Path | 说明 |
|---|---|---|
| `POST` | `/admin/refresh-index` | 触发 Polarion 索引刷新，进程级互斥锁 |
| `GET` | `/admin/index-status` | 查索引 mtime / 新鲜度 / 行数 |

`refresh-index` 需要 `POLARION_USERNAME` + `POLARION_TOKEN`，否则返回 500 `MISSING_ENV`。

### 2.7 `GET /healthz` — 健康检查

```json
{
  "status": "ok",                  // ok | degraded
  "redis": "ok",                   // ok | ng
  "anthropic_env": "ok",
  "uptime_s": 1234.5,
  "jobs": {"queued": 2, "running": 3, "total_alive": 5}
}
```

### 2.8 错误码对照表

| code | HTTP | retriable | 含义 |
|---|---|---|---|
| `INVALID_PDF` | 400 | ❌ | 不是合法 PDF |
| `FILE_TOO_LARGE` | 413 | ❌ | 超 `DCU_MAX_PDF_MB` |
| `UNSUPPORTED_MEDIA_TYPE` | 415 | ❌ | content-type 不对 |
| `BATCH_TOO_LARGE` | 400 | ❌ | 批量超 `DCU_BATCH_MAX` |
| `QUEUE_FULL` | 429 | ✅ | 队列满，看 `Retry-After` |
| `JOB_NOT_FOUND` | 404 | ❌ | id 不存在 / 已过期 |
| `JOB_NOT_DONE` | 409 | ✅ | 还没跑完，继续轮询 |
| `JOB_FAILED` | 410 | ❌ | 看 `error` 字段细节 |
| `RENDER_FAILED` | — | ❌ | PDF 渲染失败 |
| `L0_FAILED` | — | ❌ | L0 probe 未抽到 connector pin |
| `UPSTREAM_DOWN` | — | ✅ | Anthropic / Polarion 不可达 |
| `WORKER_DIED` | — | ✅ | 进程崩溃 reap |
| `STUCK_TIMEOUT` | — | ✅ | 心跳超 `DCU_STUCK_TIMEOUT_S` |
| `MISSING_ENV` | 500 | ❌ | 必需环境变量未配 |
| `POLARION_DOWN` | 503 | ✅ | Polarion 刷索引失败 |
| `INTERNAL_ERROR` | — | ✅ | 未分类异常 |

> 「HTTP —」表示该 code 通常出现在 `/jobs/{id}.error` 里，不直接做 HTTP 响应。

### 2.9 调用示例

**curl** — 单 PDF：

```bash
JOB=$(curl -s -X POST http://localhost:8080/extract \
  -F "file=@X304.pdf" | jq -r .job_id)

while :; do
  STATUS=$(curl -s http://localhost:8080/jobs/$JOB | jq -r .status)
  [ "$STATUS" = "done" -o "$STATUS" = "failed" ] && break
  sleep 5
done

curl -s http://localhost:8080/jobs/$JOB/result | jq .interfaces
```

**curl** — 批量：

```bash
curl -X POST http://localhost:8080/extract/batch \
  -F "files=@X304.pdf" -F "files=@X305.pdf" -F "partial_ok=true"
```

**Python**：

```python
import time, requests

BASE = "http://localhost:8080"

def extract(pdf_path: str, timeout_s: int = 900) -> dict:
    with open(pdf_path, "rb") as f:
        r = requests.post(f"{BASE}/extract",
                          files={"file": (pdf_path, f, "application/pdf")})
    r.raise_for_status()
    job_id = r.json()["job_id"]

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        j = requests.get(f"{BASE}/jobs/{job_id}").json()
        if j["status"] == "done":
            return requests.get(f"{BASE}/jobs/{job_id}/result").json()
        if j["status"] == "failed":
            raise RuntimeError(f"job failed: {j['error']}")
        time.sleep(3)
    raise TimeoutError(f"job {job_id} timeout")

result = extract("X304.pdf")
print(result["interfaces"])
```

---

## 第三部分：集成配置与开关

所有配置走环境变量（`.env` 文件 + uvicorn 启动前 source）。模板：`deploy/env.example`。

### 3.1 必填项

| 变量 | 含义 |
|---|---|
| `ANTHROPIC_AUTH_TOKEN` | Anthropic / LiteLLM 代理 token |
| `ANTHROPIC_BASE_URL` | Anthropic API URL（生产用 LiteLLM 代理）|

未设置 → 启动期 `RuntimeError`，进程不起。

### 3.2 可选项

| 变量 | 默认 | 含义 |
|---|---|---|
| `REDIS_URL` | `redis://localhost:6379/0` | Redis 连接串 |
| `POLARION_USERNAME` | （空）| 刷 Polarion 索引用；空则 `/admin/refresh-index` 返回 `MISSING_ENV` |
| `POLARION_TOKEN` | （空）| 同上 |
| `DCU_PDF_CONCURRENCY` | `3` | ThreadPool worker 数（同时跑几张 PDF）|
| `DCU_PIN_CONCURRENCY` | `4` | 单 PDF 内 pin 级并发（ContextVar 注入）|
| `DCU_QUEUE_MAX` | `30` | 队列容量；满时新请求 429 |
| `DCU_BATCH_MAX` | `10` | 单次 batch 上传文件数上限 |
| `DCU_MAX_PDF_MB` | `50` | 单 PDF 大小上限 |
| `DCU_JOB_TTL_DAYS` | `7` | job 状态/结果在 Redis 保留天数；disk 同步清 |
| `DCU_STUCK_TIMEOUT_S` | `1500` | 心跳无更新超时；watchdog 标 `STUCK_TIMEOUT` |
| `DCU_STARTUP_GRACE_S` | `30` | 进程停机时给 in-flight job 的 grace 秒数 |
| `DCU_LOG_LEVEL` | `info` | `debug` / `info` / `warning` / `error` |

### 3.3 功能开关

本模块**没有**总闸开关（API 起停即开关）。细粒度控制：

- **整模块灰度**：不起 `uvicorn` 进程即"下线"；或反代/网关层屏蔽。
- **批量上传下线**：暂无单独开关。要禁用 `/extract/batch`，临时把 `DCU_BATCH_MAX=1` 并约束业务侧不调；或在反代屏蔽该路径。
- **Polarion 刷索引下线**：清空 `POLARION_USERNAME` / `POLARION_TOKEN`，端点自动 `MISSING_ENV`。
- **并发降级**：`DCU_PDF_CONCURRENCY=1` + `DCU_PIN_CONCURRENCY=1` 串行兜底。
- **L0 模式**：通过 `L0_MODE` 环境变量（pipeline 侧）；默认 `probe`，老回归用 `L0_MODE=legacy`。

---

## 第四部分：测试与联调指引

### 4.1 单元 / 集成测试

```bash
cd /home/chenxinyu/cl
# API 模块测试（fakeredis，不需要真 Redis）
.venv/bin/python -m pytest dcu_extract_api/tests/ -v

# 含 pipeline 单测的全量回归
.venv/bin/python -m pytest dcu_wiring_extract/pipeline/tests/ dcu_extract_api/tests/ -q

# 只跑某一类
.venv/bin/python -m pytest dcu_extract_api/tests/integration/ -v
.venv/bin/python -m pytest dcu_extract_api/tests/unit/ -v
```

**当前基线**：`139 passed, 1 skipped`（skipped = `test_real_pdf_end_to_end`，需 Redis + 真 Anthropic 凭证）。

### 4.2 E2E 联调

```bash
# 前置：本地 Redis 已起；ANTHROPIC_AUTH_TOKEN/BASE_URL 已 export
redis-cli ping          # PONG
echo $ANTHROPIC_AUTH_TOKEN

# 跑真 E2E（~12 min，真 PDF + 真 LLM + 真 pipeline）
.venv/bin/python -m pytest dcu_extract_api/tests/e2e/ -v -s
```

最近一次（2026-06-24）通过：`1 passed in 765.04s (0:12:45)`。

### 4.3 联调入口（Postman / Insomnia）

**暂无 collection.json 导出**。最快上手：

```bash
# 起服务后查 OpenAPI（FastAPI 自动生成）
curl http://localhost:8080/openapi.json > dcu_extract_api.openapi.json

# 在 Postman 里：Import → File → 选 dcu_extract_api.openapi.json
# 在 Insomnia 里：Application → Preferences → Data → Import → 同上
```

OpenAPI 内含全部端点、请求 schema、响应 schema、错误码示例，导入后可直接 fire。

> 如需现成 collection，可在后续 v0.2 补 `docs/dcu_extract_api.postman_collection.json`。

### 4.4 日志与监控

**日志 tag**（按 Python logger 名）：

| logger | 出处 | 关键事件 |
|---|---|---|
| `dcu_extract_api.job_runner` | `job_runner.py:18` | `reaped orphan job <id>`（启动期）/ `job <id> crashed`（异常） |
| `uvicorn.access` | uvicorn 默认 | 每个 HTTP 请求一行（method / path / status / 耗时）|
| `dcu_wiring_extract.pipeline.controller` | pipeline | `[L0] mode=probe legacy_kept=... probe=...` / `[connect] ... -> device=...` |

**关键监控指标**（建议接 Prometheus / Grafana 时埋点）：

| 指标 | 取数 | 阈值建议 |
|---|---|---|
| `extract_request_total` | `/extract` + `/extract/batch` 请求计数 | 业务量基线 |
| `extract_queue_full_total` | 响应 429 计数 | > 5/min 报警，扩容 / 升 `DCU_QUEUE_MAX` |
| `extract_job_duration_s` | `finished_at - started_at` | p95 < 900s（满载下也别超 1500）|
| `extract_job_failed_total{code}` | `/jobs/{id}.error.code` 计数 | `L0_FAILED` / `RENDER_FAILED` 短时升高 → PDF 异常 |
| `extract_stuck_total` | watchdog 标 `STUCK_TIMEOUT` 次数 | > 0 立刻看 |
| `healthz_redis_ng` | `/healthz.redis != ok` | > 0 立刻看，Redis 是硬依赖 |
| `extract_queue_size` | `store.queue_size()`（暴露到 `/healthz.jobs`）| 长时间 > `DCU_QUEUE_MAX × 0.8` → 扩容信号 |

**上线后定位问题三件套**：

1. `GET /healthz` 看 Redis / Anthropic / 队列水位；
2. `GET /jobs/{job_id}` 看具体 job 卡在哪个 `stage` + `error.code`；
3. uvicorn stdout / `journalctl -u dcu-extract-api` 找对应 `dcu_extract_api.*` 日志行（按 `job_id` grep）。

---

## 附录：版本与相关文档

- **当前 tag**：`v0.1-api-batch` → main `6b504df`
- **handoff 详细版（SLA / lifespan / followup）**：[docs/dcu_extract_api_handoff.md](dcu_extract_api_handoff.md)
- **followup 清单**：[docs/superpowers/plans/followups-2026-06-23-dcu-extract-api.md](superpowers/plans/followups-2026-06-23-dcu-extract-api.md)
- **实施 plan**：[docs/superpowers/plans/2026-06-23-dcu-extract-api-batch.md](superpowers/plans/2026-06-23-dcu-extract-api-batch.md)
