# DCU Wiring Extract API 设计

**日期**：2026-06-23
**作者**：brainstorming session
**状态**：spec draft，待用户 review

## 背景与目标

`dcu_wiring_extract` 是一个内部模块，输入 PDF 图纸，输出识别到的 DCU 接线信息 JSON。现状提供 Python 函数 (`extract_pdf`) 和 CLI (`python -m dcu_wiring_extract.run single/all/refresh-index`)。

业务上要把这个模块作为**独立服务**接给总项目（caller），由总项目负责接收用户上传 PDF、展示结果。本设计定义服务端 HTTP API、运行形态、错误处理、部署与测试策略。

**非目标**：
- 不重写 pipeline 业务逻辑（L0/L1/L2/L3/L4 全部复用现状代码）
- 不改 CLI（`run.py` 保留作调试/批量入口）
- 不做 pin 级断点续跑（partial success 由总项目接收 warnings 自行决策）
- 不做鉴权（内网部署，起步免鉴权；后续按需加 API Key）

---

## §1 架构总览

### 三方组件

```
                       内网
  ┌─────────────┐                ┌──────────────────────────┐
  │  总项目     │ ── HTTP ───→  │  dcu-extract-api          │
  │  (caller)   │ ← JSON ───    │  (FastAPI, 1 进程)        │
  └─────────────┘                │  ├─ 6 个 HTTP endpoints   │
                                 │  └─ ThreadPool(N=3)       │
                                 │     └─ 任务体调 run_pipeline│
                                 │        └─ 内部 pin 并发 4 │
                                 └────┬──────────────┬──────┘
                                      │              │
                                      ▼              ▼
                              ┌──────────────┐  ┌────────────────┐
                              │ Redis        │  │ 本地盘         │
                              │ ─ job:<id>   │  │ pdf/uploads/   │
                              │ ─ result:<id>│  │ out/uploads/   │
                              └──────────────┘  └────────────────┘
```

### 关键决策

| 维度 | 决策 | 理由 |
|---|---|---|
| 协议 | HTTP REST + multipart 上传 | 跨语言、跨机部署，简单 |
| 异步 | Job + 轮询，粗粒度进度（pin_done/pin_total + stage） | 单 PDF ~80s，同步会超时；粗粒度够展示进度条 |
| Worker 形态 | FastAPI 进程内 `ThreadPoolExecutor(max_workers=3)` | 起步只需 1 个 systemd unit；以后量大切 RQ |
| 单 PDF 内并发 | `DCU_PIN_CONCURRENCY=4`（3×4=12 同时调 Anthropic） | 比 batch 默认 8 调低，留 litellm 余量 |
| 存储 | Redis（job 元数据 + 最终 JSON），中间产物落本地盘 | JSON 几十 KB Redis hold 得住；artifacts/trace 落盘按 7 天清理 |
| 鉴权 | 内网免鉴权 | 假设可信网络；契约不变能随时加 |
| 进程崩溃 | systemd `Restart=always` + 启动 reap 僵尸 job | 失去运行中 job，标 WORKER_DIED 通知总项目重传 |
| 失败重试 | 整张失败 → 重传新 job；partial → 接受 warnings | 不做 pin 级 retry，简化状态机 |
| Polarion 刷新 | `POST /admin/refresh-index` 暴露给总项目，同步 30~60s | 调用频率极低，不值得做异步 |

### 进程拓扑

```
systemd: dcu-extract-api.service
   ├─ uvicorn dcu_extract_api.main:app --workers 1 --port 8000
   │     └─ 1 个 Python 进程
   │         ├─ FastAPI 路由
   │         ├─ ThreadPoolExecutor(3)  ← job 调度
   │         ├─ Redis 连接池
   │         └─ 2 个后台 asyncio task (watchdog/磁盘清理)
   │
   └─ Restart=always, RestartSec=5

外部依赖:
   ├─ Redis (localhost:6379)
   └─ litellm 代理（Anthropic API）
```

**硬性约束**：uvicorn 必须 `--workers 1`。多 worker 会让进程内 ThreadPool 并发上限、启动 reap 钩子、slug 分配三件事全部失控。要扩并发只能调 `max_workers` 或后续切 RQ worker。

### 与现状的复用

- **复用** `dcu_wiring_extract.run.extract_pdf()` 内部逻辑（提取 `run_pipeline` 调用 + Reporter 注入）
- **复用** `dcu_wiring_extract.run.refresh_polarion_index()`
- **新增** `dcu_extract_api/` 子包：HTTP/Redis/job 调度，不动 pipeline 业务代码
- **新增** `pipeline/types.py` 里 `ProgressReporter` Protocol，`run_pipeline` 多一个可选 `reporter` 参数（默认 None，CLI 路径零改动）

---

## §2 API 契约

### 总览

| # | 方法 | 路径 | 用途 |
|---|---|---|---|
| 1 | POST | `/extract` | 上传 PDF，提交解析任务 |
| 2 | GET | `/jobs/{job_id}` | 查任务状态与进度 |
| 3 | GET | `/jobs/{job_id}/result` | 拉取已完成任务的最终 JSON |
| 4 | POST | `/admin/refresh-index` | 强制刷新 polarion index |
| 5 | GET | `/admin/index-status` | 查 polarion cache 状态 |
| 6 | GET | `/healthz` | 健康检查 |

`Content-Type` 全部 `application/json`，除了 #1 是 `multipart/form-data`。

### 1. POST `/extract`

**请求**

```http
POST /extract
Content-Type: multipart/form-data

file: <binary PDF>          # 必填
force: false                # 可选，true 则 slug 已存在也强制重跑
```

约束：文件 ≤ 50MB；`Content-Type: application/pdf` 或文件头 `%PDF-` 校验；队列已满（默认 50）→ 429。

**响应 202**

```json
{
  "job_id": "8a3f1c2e-...",
  "slug": "12_20260623_141532",
  "status": "queued",
  "submitted_at": "2026-06-23T14:15:32Z",
  "poll_url": "/jobs/8a3f1c2e-..."
}
```

**错误**：400 INVALID_PDF / 413 FILE_TOO_LARGE / 415 UNSUPPORTED_MEDIA_TYPE / 429 QUEUE_FULL。

### 2. GET `/jobs/{job_id}`

**响应 200 — 进行中**

```json
{
  "job_id": "...",
  "slug": "12_20260623_141532",
  "pdf_filename": "Foo.pdf",
  "status": "running",
  "stage": "L1_bfs",
  "progress": {
    "pins_total": 42,
    "pins_done": 17,
    "current_pins": ["X305_8", "X410_2"]
  },
  "submitted_at": "2026-06-23T14:15:32Z",
  "started_at":   "2026-06-23T14:15:33Z",
  "elapsed_s": 36.2,
  "eta_s": 50,
  "result_url": null
}
```

`status` ∈ {queued, running, done, failed}。
`stage` ∈ {L0_probe, L1_bfs, L2_rules, L3_loop, L4_persist, null}。

**响应 200 — 已完成**

```json
{
  "job_id": "...",
  "status": "done",
  "stage": null,
  "progress": {"pins_total": 42, "pins_done": 42, "current_pins": []},
  "elapsed_s": 87.3,
  "warnings": [
    {"pin_id": "X305_8", "stage": "L1_bfs", "error": "anthropic_429_retry_exhausted"}
  ],
  "result_url": "/jobs/8a3f1c2e-.../result"
}
```

**响应 200 — 失败**

```json
{
  "job_id": "...",
  "status": "failed",
  "stage": "L0_probe",
  "elapsed_s": 12.3,
  "error": {
    "code": "L0_FAILED",
    "message": "vector layer 中未找到任何 connector pin",
    "retriable": false,
    "hint": "确认上传的是 DCU 接线图纸；非 DCU 图纸或扫描 PDF 不支持",
    "trace_id": "8a3f1c2e-...",
    "occurred_at": "2026-06-23T14:15:45Z"
  }
}
```

**错误**：404 JOB_NOT_FOUND。

### 3. GET `/jobs/{job_id}/result`

**响应 200**：pipeline 产出的 JSON 原样返回，加 `_meta` 字段：

```json
{
  "pdf_stem": "Foo",
  "interfaces": [
    {
      "ecu": "DCU",
      "connector": "X305",
      "pin": 8,
      "device_type": "X410_4",
      "device_class": "MD",
      "polarion_index": "...",
      ...
    }
  ],
  "l0_mode": "probe",
  "_meta": {
    "job_id": "8a3f1c2e-...",
    "elapsed_s": 87.3,
    "warnings": [...]
  }
}
```

业务字段与 `out/uploads/<slug>/<stem>.json` 完全一致，总项目读 JSON 代码无需改。

**错误**：404 JOB_NOT_FOUND / 409 JOB_NOT_DONE / 410 JOB_FAILED。

### 4. POST `/admin/refresh-index`

无 body。同步执行 30~60s。

**响应 200**

```json
{
  "status": "ok",
  "rows": 1247,
  "elapsed_s": 38.6,
  "cache_dir": "/.../mapping/.cache/",
  "refreshed_at": "2026-06-23T14:30:12Z"
}
```

**错误**：500 MISSING_ENV / 503 POLARION_DOWN。

### 5. GET `/admin/index-status`

**响应 200**

```json
{
  "cache_dir": "/.../mapping/.cache/",
  "md_mtime": "2026-06-22T08:04:53Z",
  "md_age_s": 108579,
  "is_fresh": false,
  "rows": 1247,
  "format_version": 2,
  "in_memory_table_loaded": true
}
```

### 6. GET `/healthz`

**响应 200**

```json
{
  "status": "ok",
  "redis": "ok",
  "anthropic_env": "ok",
  "uptime_s": 3621,
  "jobs": {"queued": 2, "running": 3, "total_alive": 47}
}
```

Redis 不通 / 缺环境变量 → `status: "degraded"`。

### 完整错误码表

| code | HTTP | retriable | 何时 |
|---|---|---|---|
| INVALID_PDF | 400 | ✗ | 不是 PDF / 文件头错 |
| FILE_TOO_LARGE | 413 | ✗ | >50MB |
| UNSUPPORTED_MEDIA_TYPE | 415 | ✗ | Content-Type 不对 |
| QUEUE_FULL | 429 | ✓ | 队列已满 |
| JOB_NOT_FOUND | 404 | ✗ | id 不存在/过期 |
| JOB_NOT_DONE | 409 | ✓ | 拉结果时未完成 |
| JOB_FAILED | 410 | ✗ | 拉结果时已失败 |
| RENDER_FAILED | — | ✗ | PyMuPDF 打不开 PDF |
| L0_FAILED | — | ✗ | 矢量层抽不到 connector |
| UPSTREAM_DOWN | — | ✓ | Anthropic API 持续失败 |
| WORKER_DIED | — | ✓ | 进程崩溃后 reap 标 |
| STUCK_TIMEOUT | — | ✓ | 心跳超时 10 分钟 |
| INTERNAL_ERROR | — | ✓ | 未捕获异常 |
| POLARION_DOWN | 503 | ✓ | polarion 代理不可达 |
| MISSING_ENV | 500 | ✗ | 服务端缺凭证 |

---

## §3 数据流与状态机

### 3.1 Job 状态机

```
              ┌────────┐
              │ queued │  POST /extract 落地后立刻
              └───┬────┘
                  │  ThreadPool 从队列里取出
                  ▼
              ┌────────┐
              │running │  run_pipeline 执行中
              └───┬────┘  ←─ 心跳每完成 1 pin 更新 last_heartbeat_at
       ┌──────────┼──────────────────────┬──────────────┐
       │          │                      │              │
   pipeline    pipeline             心跳超过 600s   进程崩溃
   正常返回    抛异常               (watchdog 扫到) (startup reap 扫到)
       │          │                      │              │
       ▼          ▼                      ▼              ▼
   ┌────┐    ┌──────┐               ┌──────┐       ┌──────┐
   │done│    │failed│               │failed│       │failed│
   └────┘    └──────┘               └──────┘       └──────┘
   error=    error=                 error=         error=
   null      L0_FAILED/             STUCK_         WORKER_
   (可能     INTERNAL_ERROR/...     TIMEOUT        DIED
   有 warn)
```

**单向状态机**：一旦进入 done / failed，永不再回流。

### 3.2 PDF 提取数据流

```
[t=0]     总项目 POST /extract  (multipart, Foo.pdf, 2.3MB)
[t=0.01]  FastAPI handler:
           ├─ 校验 Content-Type / 文件头 / 大小
           ├─ 校验 Redis 队列长度 < 50
           ├─ slug = INCR redis:slug_counter → "12_20260623_141532"
           ├─ 落盘 pdf/uploads/12_.../Foo.pdf
           ├─ job_id = uuid4()
           ├─ Redis SET job:<id> {status:queued, slug, pdf_path, out_dir, ...}
           ├─ Redis EXPIRE job:<id> 604800
           ├─ executor.submit(run_job, job_id)        ← 立即返回
           └─ 响应 202 {job_id, slug, poll_url}

[t=0.02]  总项目收到 job_id

[t=0.5]   ThreadPool 取出任务 → 进入 worker 线程
[t=0.5]   run_job(job_id):
           ├─ Redis update: status=running, started_at, stage=L0_probe
           ├─ resolve PNG (缺则 fitz 渲染)
           ├─ reporter = RedisProgressReporter(job_id, redis)
           │
           │  ┌─ pipeline 内部每个阶段调 reporter 报进度 ─┐
           │  │  L0 完成     → stage=L1_bfs              │
           │  │  pin K 入队  → current_pins.add(K)       │
           │  │  pin K 完成  → pins_done++, heartbeat    │
           │  │  L3 触发     → stage=L3_loop             │
           │  │  L4 写盘     → stage=L4_persist          │
           │  └─────────────────────────────────────────┘
           │
[t=87.3]  run_pipeline 返回 PipelineResult
           ├─ 读 out_dir/Foo.json 内容
           ├─ 注入 _meta {job_id, elapsed_s, warnings}
           ├─ Redis SET result:<job_id> <JSON 内容>, EXPIRE 7d
           ├─ Redis update: status=done, finished_at, elapsed_s
           └─ 任务体结束

[t=87.5]  总项目轮询: GET /jobs/<id>  → status=done
[t=87.6]  总项目: GET /jobs/<id>/result → 直接读 result:<id>，返 JSON
```

### 3.3 进度回调接口（pipeline 改动最小）

```python
# pipeline/types.py 新增
class ProgressReporter(Protocol):
    def on_stage(self, stage: str) -> None: ...
    def on_pin_start(self, pin_id: str) -> None: ...
    def on_pin_done(self, pin_id: str, ok: bool) -> None: ...
    def on_warning(self, warning: dict) -> None: ...

# pipeline/controller.py: run_pipeline 多一个可选参数
def run_pipeline(pdf, png, out_dir, client,
                 reporter: ProgressReporter | None = None) -> PipelineResult:
    if reporter: reporter.on_stage("L0_probe")
    ...
```

`reporter=None` 时行为不变，CLI 入口零影响。

### 3.4 Polarion 刷新数据流（同步）

```
[t=0]     总项目 POST /admin/refresh-index
[t=0]     FastAPI handler:
           ├─ 校验 POLARION_USERNAME/TOKEN
           ├─ 抢 Redis 锁 polarion_refresh_lock (SET NX EX 120)
           │   抢不到 → 等 0.5s 后读取上次结果返回（共享）
           ├─ 调 dcu_wiring_extract.run.refresh_polarion_index()
           │    └─ mapping/query.py: refresh_cache()
           │         ├─ proxy login → cookie
           │         ├─ list documents → download zip
           │         ├─ unzip + 解析 md
           │         ├─ 覆写 .cache/parsed_index.json
           │         └─ 覆写进程内 _TABLE
           ├─ 释放锁
[t=38]    响应 200 {status:ok, rows, elapsed_s, ...}
```

### 3.5 Redis Key 设计

| Key 模式 | 类型 | TTL | 用途 |
|---|---|---|---|
| `job:<job_id>` | String (JSON) | 7d | job 元数据/状态/进度 |
| `result:<job_id>` | String (JSON) | 7d | pipeline 最终输出 JSON |
| `slug_counter` | Integer | ∞ | 全局原子分配 slug idx (INCR) |
| `queue:active` | Set of job_id | 跟随 job TTL | 当前 queued+running 集合（限流用）|
| `polarion_refresh_lock` | String | 120s | refresh 互斥锁 |

### 3.6 本地盘文件结构（沿用现状）

```
dcu_wiring_extract/
├── pdf/uploads/<slug>/<原文件名>.pdf      ← 上传保留
├── pdf/png/<stem>.png                     ← 渲染缓存（共享）
├── out/uploads/<slug>/
│   ├── <stem>.json                        ← 主输出，读出来塞 Redis
│   ├── summary.csv
│   ├── errors.log
│   ├── artifacts/<stem>/                  ← L1 裁图
│   ├── probe_cache/<stem>/                ← L0 probe 缓存
│   └── trace/                             ← L4 trace JSON
└── mapping/.cache/                        ← polarion (沿用)
```

**清理策略**：
- `pdf/uploads/<slug>/` 和 `out/uploads/<slug>/` 同 slug 一起按 mtime > 7 天删
- `pdf/png/` 不动（共享缓存，渲染贵）
- Redis 自己按 TTL 过期

### 3.7 后台任务

API 进程里跑两个 asyncio 后台 task：

**Watchdog 心跳清理（每 60s）**：
```
for key in Redis SCAN job:*:
  if status==running and now - last_heartbeat_at > 600s:
    标 status=failed, error.code=STUCK_TIMEOUT
```

**磁盘清理（每天 03:00）**：
```
for slug_dir in pdf/uploads/* and out/uploads/*:
  if mtime > 7d:
    shutil.rmtree(slug_dir)
```

---

## §4 错误处理细节

### 4.1 三层兜底

```
Layer 1  FastAPI handler 层      → 参数校验、文件头、Content-Type → 4xx
Layer 2  Job 任务体 (run_job)    → try/except run_pipeline → 映射 error_code
Layer 3  Pipeline 内部 (现状)    → 单 pin try/except → 写 opus_error + on_warning
```

### 4.2 异常 → 错误码映射

```python
def run_job(job_id):
    try:
        result = run_pipeline(..., reporter=RedisProgressReporter(job_id))
        _mark_done(job_id, result)
    except FileNotFoundError as e:
        _mark_failed(job_id, "INVALID_PDF", str(e), retriable=False)
    except fitz.FileDataError as e:
        _mark_failed(job_id, "RENDER_FAILED", str(e), retriable=False)
    except L0EmptyError as e:            # 新增异常类
        _mark_failed(job_id, "L0_FAILED", str(e), retriable=False)
    except anthropic.APIError as e:
        _mark_failed(job_id, "UPSTREAM_DOWN", str(e), retriable=True)
    except Exception as e:
        log.exception(f"job {job_id} crashed")
        _mark_failed(job_id, "INTERNAL_ERROR",
                     f"{type(e).__name__}: {e}", retriable=True)
```

**需要在 pipeline 里新增**：`L0EmptyError` 等致命异常类，让致命错误能被 raise 出来；非致命错误（个别 pin crash）继续走 `opus_error` 字段（不抛异常）。

### 4.3 单 pin 失败的 warning 上报

```python
# controller.py 改动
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

`RedisProgressReporter.on_warning` 把它 append 到 `job:<id>.warnings` 数组。

### 4.4 给总项目的重试决策矩阵

| code | 用户该看到什么 | UI 按钮 |
|---|---|---|
| INVALID_PDF | "上传的文件不是有效 PDF" | [重选文件] |
| FILE_TOO_LARGE | "文件超过 50MB" | [重选文件] |
| RENDER_FAILED | "PDF 文件损坏或加密" | [重选文件] |
| L0_FAILED | "未能识别为 DCU 接线图" | [换文件] / [人工处理] |
| UPSTREAM_DOWN | "AI 服务暂时不可用" | [稍后重试] |
| WORKER_DIED | "服务异常中断" | [重新提交] |
| STUCK_TIMEOUT | "任务超时" | [重新提交] |
| INTERNAL_ERROR | "内部错误，请联系管理员" | [重试] + trace_id |
| QUEUE_FULL | "排队已满" | [稍后再试] |

服务端响应里的 `retriable` 直接驱动 UI 按钮是否可点，`hint` 直接当 UI 文案。

### 4.5 日志策略

服务端日志 JSON line 格式，每条带 `job_id`：

```json
{"ts":"...","level":"info","job_id":"abc","msg":"job started","stage":"L0_probe"}
{"ts":"...","level":"error","job_id":"abc","msg":"L0 probe failed","exc":"L0EmptyError: no pins"}
{"ts":"...","level":"info","job_id":"abc","msg":"job marked failed","code":"L0_FAILED"}
```

落 `/var/log/dcu-extract-api/api.jsonl` + systemd journal，按天 rotate。`trace_id == job_id`。

---

## §5 部署与监控

### 5.1 目录结构

```
/opt/dcu-extract-api/
├── dcu_wiring_extract/         ← 现有项目（git clone）
├── dcu_extract_api/            ← 新增子包
│   ├── __init__.py
│   ├── main.py                 ← FastAPI app + 后台 task 拉起
│   ├── job_runner.py           ← run_job, ThreadPool, watchdog
│   ├── progress.py             ← RedisProgressReporter
│   ├── storage.py              ← Redis 封装
│   ├── errors.py               ← 错误码与异常映射
│   └── config.py               ← env 配置
├── .venv/                      ← Python 3.11 venv
├── requirements.txt
└── README.md
```

### 5.2 新增依赖

```
fastapi>=0.110
uvicorn[standard]>=0.27
python-multipart>=0.0.9
redis>=5.0
```

### 5.3 systemd unit

```ini
[Unit]
Description=DCU Wiring Extract API
After=network.target redis-server.service
Requires=redis-server.service

[Service]
Type=simple
User=dcu
WorkingDirectory=/opt/dcu-extract-api
Environment=ANTHROPIC_AUTH_TOKEN=...
Environment=ANTHROPIC_BASE_URL=https://.../v1
Environment=POLARION_USERNAME=cxh2nj2
Environment=POLARION_TOKEN=...
Environment=REDIS_URL=redis://localhost:6379/0
Environment=DCU_PIN_CONCURRENCY=4
Environment=DCU_PDF_CONCURRENCY=3
Environment=DCU_QUEUE_MAX=50
ExecStart=/opt/dcu-extract-api/.venv/bin/uvicorn \
    dcu_extract_api.main:app \
    --host 0.0.0.0 --port 8000 --workers 1
Restart=always
RestartSec=5
LimitNOFILE=8192
MemoryMax=8G

[Install]
WantedBy=multi-user.target
```

### 5.4 配置项

| 环境变量 | 默认 | 含义 |
|---|---|---|
| ANTHROPIC_AUTH_TOKEN | 必填 | litellm key |
| ANTHROPIC_BASE_URL | 必填 | litellm 基础 URL |
| POLARION_USERNAME | 可选 | refresh-index 用 |
| POLARION_TOKEN | 可选 | refresh-index 用 |
| REDIS_URL | redis://localhost:6379/0 | Redis 连接 |
| DCU_PDF_CONCURRENCY | 3 | 同时跑 PDF 数 |
| DCU_PIN_CONCURRENCY | 4 | 单 PDF 内 pin 并发 |
| DCU_QUEUE_MAX | 50 | 队列上限 |
| DCU_JOB_TTL_DAYS | 7 | job/result/盘清理 TTL |
| DCU_STUCK_TIMEOUT_S | 600 | 心跳超时 |
| DCU_MAX_PDF_MB | 50 | 上传大小上限 |
| DCU_LOG_LEVEL | info | 日志级别 |

### 5.5 Redis 配置

```conf
maxmemory 1gb
maxmemory-policy allkeys-lru
appendonly yes
appendfsync everysec
```

### 5.6 监控

**健康检查**：`GET /healthz` 每 30s 一次，非 200 或 degraded 报警。

**报警阈值建议**：

| 指标 | 阈值 | 严重度 |
|---|---|---|
| /healthz 非 200 | 持续 2 分钟 | P1 |
| 失败 job 数 (5min) | >5 | P2 |
| queued job 数 | >40 持续 5min | P3 |
| polarion cache age | >7 天 | P3 |
| 进程重启次数/小时 | >3 | P2 |

可选起步：`GET /metrics` 暴露 Prometheus 指标。

### 5.7 升级 / 回滚

```bash
# 升级
git pull && .venv/bin/pip install -r requirements.txt
systemctl restart dcu-extract-api
# 启动 reap 会把所有 in-flight 标 failed，总项目重传

# 回滚
git checkout <prev-tag>
systemctl restart dcu-extract-api
```

**契约稳定性**：响应字段只允许加不允许改/删；删字段算 breaking change，要走版本号路径（如 `/v2/extract`）。

---

## §6 测试策略

### 6.1 测试金字塔

```
       /\
      /E2E\       5%   真 PDF + 真 Anthropic + 真 Redis
     /----\
    /Inte- \    25%   真 FastAPI + 真 Redis + Mock Anthropic
   /grati on \
  /----------\
 / Unit       \  70%   纯函数 + Mock 一切
/--------------\
```

### 6.2 Unit 测试

放在 `dcu_extract_api/tests/unit/`：

| 模块 | 测什么 |
|---|---|
| test_errors.py | 异常 → error_code 映射全覆盖 |
| test_storage.py | Redis Key 序列化/反序列化（fakeredis） |
| test_progress.py | Reporter 接收 callback 后 Redis 状态正确 |
| test_validators.py | 文件头校验、Content-Type、大小 |
| test_slug.py | slug 分配原子性（多线程 INCR） |

### 6.3 Integration 测试

放在 `dcu_extract_api/tests/integration/`，用 docker-compose Redis + mock Anthropic：

| 场景 | 做法 |
|---|---|
| Happy path 上传→轮询→拉结果 | mock run_pipeline 返回固定结果 |
| L0 失败 | mock 抛 L0EmptyError，断言 job=failed/L0_FAILED |
| 进程崩溃 reap | 手动 Redis 写 status=running，调 reap，断言变 failed/WORKER_DIED |
| 心跳超时 | 写 last_heartbeat_at=10min 前，跑 watchdog，断言 STUCK_TIMEOUT |
| 队列满 429 | mock 队列=50，第 51 次 POST 应 429 |
| 并发上传 slug | 5 个并行 POST，断言 slug 不冲突 |
| Polarion refresh 锁 | 两个并发 POST refresh，断言只刷一次 |
| 错误响应 schema | 所有 4xx/5xx 都符合 `{"error": {code,message,retriable,...}}` |

### 6.4 E2E 测试

放在 `dcu_extract_api/tests/e2e/`，需要真凭证，CI 跳过，本地/staging 跑：

```python
def test_real_pdf_end_to_end():
    pdf = "dcu_wiring_extract/pdf/gt/1_03-90_slot_in_wiring_MD_AV1_FD_BO_A3.pdf"
    job_id = client.post("/extract", files={"file": open(pdf, "rb")}).json()["job_id"]

    deadline = time.time() + 300
    while time.time() < deadline:
        s = client.get(f"/jobs/{job_id}").json()
        if s["status"] in ("done", "failed"):
            break
        time.sleep(2)

    assert s["status"] == "done"
    result = client.get(f"/jobs/{job_id}/result").json()
    assert len(result["interfaces"]) > 0
```

跑一遍 11 张 GT PDF 看 strict_accuracy 不退化。

### 6.5 负载测试（里程碑前手动）

| 场景 | 期望 |
|---|---|
| 顺序上传 11 张 PDF | 总耗时 ~5min（与 batch 一致） |
| 同时上传 10 张 | 3 跑、7 排队，无 429 |
| 同时上传 60 张 | 50 接受、10 收 429 |
| 持续 30 分钟轮询 100 个 job | 内存稳定不漏 |
| 杀掉进程模拟崩溃 | 重启后所有 in-flight 标 failed/WORKER_DIED |

### 6.6 与现有 pipeline 测试的关系

**复用** `dcu_wiring_extract/pipeline/tests/`（不动）。**新增**的全部在 `dcu_extract_api/tests/`。

CI：
```bash
pytest dcu_wiring_extract/pipeline/tests/   # 现有
pytest dcu_extract_api/tests/unit/           # 新增
pytest dcu_extract_api/tests/integration/    # 新增（需 docker-compose）
# E2E 不在 CI 跑
```

---

## 附录 A：与现状 run.py 的对照

| 现状 (run.py) | API 服务实现 |
|---|---|
| `extract_pdf(pdf_path, out_dir, png_dir, force)` | `run_job(job_id)` 任务体内调 `run_pipeline()` |
| `_allocate_upload_slug()` 扫目录 +1 | Redis `INCR slug_counter` |
| `refresh_polarion_index()` | `POST /admin/refresh-index` |
| `run_batch()` 多 PDF concurrency=3 | API 进程内 `ThreadPoolExecutor(3)` |
| 控制台打印 `[done] ... pins=42 87.3s` | Redis 写 status/elapsed/warnings + 日志 JSON line |

CLI 入口 `run.py single/all/refresh-index` **保留不动**，作为调试和批量场景的备选路径。

## 附录 B：未来扩展点（本期不做）

1. **API Key 鉴权**：加 `X-API-Key` header 校验，零接口面变更
2. **pin 级 retry**：`POST /jobs/{id}/retry-pins` 接受 pin_ids 数组，需要把每 pin 的 L1Result 中间状态落 Redis
3. **RQ worker 水平扩展**：API 进程只下发，worker 独立进程消费，重启 API 不影响跑中 job
4. **WebSocket 实时进度**：替代轮询，更细粒度的事件流
5. **多版本 API**：`/v2/extract` 与 `/v1/extract` 并存
6. **对象存储**：PDF 与 artifacts 移到 S3/MinIO，多机部署
