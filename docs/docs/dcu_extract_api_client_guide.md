# DCU 接线提取 API — 调用方接入说明

> 面向：调用本 API 的业务侧/前端/集成方。
> 不涉及：服务部署、运维、监控（见 [`dcu_extract_api_delivery.md`](dcu_extract_api_delivery.md)）。
> 版本：v0.1（tag `v0.1-api-batch`，2026-06-24）。

---

## 1. 一句话说明

上传 DCU 接线 PDF（单个或批量），异步返回每个接口/Pin 的对端器件、连接器编号、`device_type`/`device_class`/`polarion_index` 等结构化结果。

**典型流程（务必异步轮询，单文件 6~10 分钟）：**

```
POST /extract            → 拿 job_id
GET  /jobs/{job_id}      → 轮询 status (queued → running → done / failed)
GET  /jobs/{job_id}/result → status=done 后拉结果
```

---

## 2. 接入信息

| 项 | 值 |
|---|---|
| Base URL | **由服务提供方告知**（默认开发环境 `http://localhost:8000`） |
| 协议 | HTTP/1.1 + JSON |
| 鉴权 | **当前版本无鉴权**。如部署在公网，需由提供方在网关侧加 IP 白名单 / Bearer Token |
| Content-Type | 上传：`multipart/form-data`；其余：`application/json` |
| 字符集 | UTF-8 |

### 2.1 向前兼容契约（重要）

**API 后续小版本会以"增量加字段"的方式扩展**（例如 v0.2 计划在每条 pin 结果上加 `confidence: float`，可能在 response 顶层加 `meta: {...}`）。所有此类新增都保证：

- 不删字段、不改字段类型、不改字段含义
- 不改 HTTP 状态码语义、不改错误码集合
- 老调用方代码无需任何改动即可继续运行

**为了享受这一保证，请调用方解析 response 时遵守以下任一写法（默认）：**

| 语言 / 库 | 安全写法 | 不安全写法 |
|---|---|---|
| Python `pydantic` v2 | 默认 `extra="ignore"`（无需配置） / `extra="allow"` | `model_config = {"extra": "forbid"}` ❌ |
| Python `dataclasses` + `dataclass_json` | 默认行为 | `infer_missing=False` 且字段未声明 ❌ |
| Python 裸 dict | `data["connector"]` / `data.get("confidence")` | — |
| TypeScript | `Record<string, any>` / `interface` 不加 `exact` | 严格 schema validator 开 `additionalProperties:false` ❌ |
| Java Jackson | 默认 `FAIL_ON_UNKNOWN_PROPERTIES=false`（Spring Boot 默认） | 显式 `true` ❌ |
| Go `encoding/json` | 默认（未知字段自动忽略） | `DisallowUnknownFields()` ❌ |

**一句话**：**别开"严格模式"拒绝未知字段**，否则任何新增字段都会让调用方崩。

---

## 3. 接口清单

| 方法 | 路径 | 用途 | 同步/异步 |
|---|---|---|---|
| `POST` | `/extract` | 单文件提交，入队 | 异步（返回 job_id） |
| `POST` | `/extract/batch` | 批量提交（≤ 服务端 `batch_max`） | 异步（返回多个 job_id） |
| `GET`  | `/jobs/{job_id}` | 查询任务状态 / 进度 / 错误 | 同步 |
| `GET`  | `/jobs/{job_id}/result` | 拉取最终结果（仅 status=done） | 同步 |
| `GET`  | `/healthz` | 探活（依赖 Redis / Anthropic 凭证状态） | 同步 |
| `GET`  | `/confidence` | 模块置信度基线（每个 ECU 输出可信度） | 同步 |

> 管理面端点 `/admin/refresh-index`、`/admin/index-status` 仅供运维方刷新 Polarion 索引，业务方无需调用。

---

## 4. 接口详细说明

### 4.1 `POST /extract` — 单文件提交

**请求**

```
POST /extract
Content-Type: multipart/form-data

file=@my_wiring.pdf
[force=false]    # 可选，预留字段，当前未启用
```

**响应（成功 `202 Accepted`）**

```json
{
  "job_id": "8e2a1c4f-...",
  "slug": "20260624-001",
  "status": "queued",
  "submitted_at": "2026-06-24T08:30:12Z",
  "poll_url": "/jobs/8e2a1c4f-..."
}
```

**失败状态码**

| HTTP | code | 触发条件 |
|---|---|---|
| 400 | `INVALID_PDF` | 文件头不是 `%PDF-` |
| 413 | `FILE_TOO_LARGE` | 超过服务端 `max_pdf_mb`（默认 50MB） |
| 429 | `QUEUE_FULL` | 队列已满，响应含 `retry_after_s` 建议等待秒数 |

### 4.2 `POST /extract/batch` — 批量提交

**请求**

```
POST /extract/batch
Content-Type: multipart/form-data

files=@a.pdf
files=@b.pdf
files=@c.pdf
[partial_ok=false]   # 队列剩余不足时：false=整批拒绝；true=尽量入队、剩余记入 rejected
```

**响应**

| HTTP | 含义 |
|---|---|
| `202 Accepted` | 全部入队 |
| `207 Multi-Status` | 部分入队，部分被拒（看 `rejected[].code`） |
| `400 Bad Request` | 全部失败（`BATCH_TOO_LARGE` / 全部 INVALID） |
| `429 Too Many Requests` | 队列剩余不足且 `partial_ok=false` |

**body 示例（207）**

```json
{
  "submitted": [
    {"filename": "a.pdf", "job_id": "...", "slug": "...", "poll_url": "/jobs/..."},
    {"filename": "b.pdf", "job_id": "...", "slug": "...", "poll_url": "/jobs/..."}
  ],
  "rejected": [
    {"filename": "c.pdf", "code": "FILE_TOO_LARGE", "message": "文件 60MB 超过 50MB 上限", "hint": "上传文件不能超过 50MB"}
  ],
  "summary": {"total": 3, "submitted": 2, "rejected": 1}
}
```

> 调用方 **必须按 `job_id` 逐个轮询**——批量入口只负责入队，不做汇总等待。

### 4.3 `GET /jobs/{job_id}` — 任务状态

**响应（`200 OK`）**

```json
{
  "job_id": "8e2a1c4f-...",
  "slug": "20260624-001",
  "pdf_filename": "my_wiring.pdf",
  "status": "running",            // queued | running | done | failed
  "stage": "L1_bfs",              // L0_probe | L1_bfs | L2_classify | L3_persist | null
  "progress": {
    "pins_total": 68,
    "pins_done": 12,
    "current_pins": ["gt/HEU/X207_2/LeanVF Sensor"]
  },
  "submitted_at": "2026-06-24T08:30:12Z",
  "started_at":  "2026-06-24T08:30:15Z",
  "finished_at": null,
  "elapsed_s": 142.3,
  "eta_s": 380.0,
  "warnings": [],
  "error": null,
  "result_url": null
}
```

- `status=done` 时 `result_url` 会被填上（即 `/jobs/{id}/result`）。
- `status=failed` 时 `error.code` 必有值，参见错误码表。

**404** — `JOB_NOT_FOUND`（job_id 不存在或已过期，默认保留 7 天）。

**推荐轮询节奏：** 每 3 秒一次；单 PDF 端到端 6~10 分钟，可设 deadline 900 秒。

### 4.4 `GET /jobs/{job_id}/result` — 拉取结果

**前置条件：** 必须先轮询到 `status=done`。否则拿到错误码。

**响应（`200 OK`）**

```json
{
  "_meta": {
    "job_id": "8e2a1c4f-...",
    "slug": "20260624-001",
    "pdf_filename": "my_wiring.pdf",
    "started_at": "2026-06-24T08:30:15Z",
    "finished_at": "2026-06-24T08:38:42Z",
    "pipeline_version": "..."
  },
  "interfaces": [
    {
      "interface": "Heater",
      "connector_xcode": "X305",
      "pins": [
        {
          "pin_number": 1,
          "device_type": "Heater Front",
          "device_class": "Heater",
          "polarion_index": "I-12345",
          "evidence": {...}
        },
        ...
      ]
    },
    ...
  ]
}
```

**失败状态码**

| HTTP | code | 含义 |
|---|---|---|
| 404 | `JOB_NOT_FOUND` | 任务不存在或结果已过期 |
| 409 | `JOB_NOT_DONE` | 尚未完成，继续轮询 `/jobs/{id}` |
| 410 | `JOB_FAILED` | 任务已失败，看 `/jobs/{id}` 里的 `error` 字段 |

### 4.5 `GET /healthz` — 探活

**`200 OK`**

```json
{
  "status": "ok",                 // ok | degraded
  "redis": "ok",                  // ok | ng
  "anthropic_env": "ok",          // ok | ng
  "uptime_s": 3600.0,
  "jobs": {"queued": 0, "running": 2, "total_alive": 2}
}
```

> 集成方在重试逻辑里可以加一道：上游 5xx 时先打 `/healthz`，`status=degraded` 就停止重试。

### 4.6 `GET /confidence` — 模块置信度基线

**用途**

返回每个 ECU 模块的输出置信度基线，用于客户判断该模块结果可信几成。

**请求**

```
GET /confidence
```

**响应（`200 OK`）**

```json
{
  "schema_version": "1",
  "baseline_run_id": "20260622_080453_reliab32",
  "n_pdfs": 11,
  "pdf_stems": ["1_...", "2_...", "..."],
  "generated_at": "2026-06-24T15:30:00+00:00",
  "ecu_confidence": [
    {
      "ecu": "DCU",
      "match": 168, "diff": 16, "missed": 2,
      "precision": 0.913, "strict": 0.903, "n_samples": 186
    }
  ]
}
```

**`503 Service Unavailable`**

- baseline 尚未生成（后端首次部署或刚 clone）
- 不代表 ECU 不可用；是后端缺基线产物

**字段语义**

| 字段 | 说明 |
|---|---|
| `ecu` | ECU 模块标识。HEU 拆 FC/RC。 |
| `match` | 预测对的条数 |
| `diff` | 预测错的条数（值不对） |
| `missed` | GT 有但预测漏检的条数 |
| `precision` | `match / (match + diff)` — **不带漏检** 的可信度 |
| `strict` | `match / (match + diff + missed)` — **带漏检** 的可信度 |
| `n_samples` | 总样本数 = `match + diff + missed` |

**版本兼容**

`schema_version` 用于跨版本迁移。v1 → v2 仅会 **加字段**，不会破坏现有 reader（符合本文档 §2.1 的全局 forward-compat 契约）。请勿在解析时开启 strict 模式拒绝未知字段。

**刷新频率**

基线随后端 commit 刷新，不实时更新。如需最新一轮 run 的置信度，通知后端跑 `python -m dcu_wiring_extract.confidence.aggregate`。

---

## 5. 错误码与重试策略

所有错误统一信封：

```json
{
  "error": {
    "code": "QUEUE_FULL",
    "message": "队列已满（50/50）",
    "retriable": true,
    "hint": "服务端任务队列已满，请稍后再试",
    "retry_after_s": 60         // 可选，仅 429/503 含
  }
}
```

| code | 典型 HTTP | retriable | 建议处理 |
|---|---|---|---|
| `INVALID_PDF` | 400 | 否 | 检查文件，不要重试 |
| `FILE_TOO_LARGE` | 413 | 否 | 拆分/压缩 PDF |
| `UNSUPPORTED_MEDIA_TYPE` | 415 | 否 | Content-Type 改 `application/pdf` |
| `BATCH_TOO_LARGE` | 400 | 否 | 拆批 |
| `QUEUE_FULL` | 429 | **是** | 按 `retry_after_s` 退避（默认 60s） |
| `JOB_NOT_FOUND` | 404 | 否 | 检查 job_id 或确认未超 7 天 |
| `JOB_NOT_DONE` | 409 | **是** | 继续轮询，不要去打 `/result` |
| `JOB_FAILED` | 410 | 否 | 读 `/jobs/{id}` 里 `error.code` 判断根因 |
| `RENDER_FAILED` | (job error) | 否 | PDF 损坏/加密，重新上传也无效 |
| `L0_FAILED` | (job error) | 否 | 非 DCU 图纸或扫描 PDF，不支持 |
| `UPSTREAM_DOWN` | (job error) | **是** | AI 服务不可用，10~30s 后重新上传 |
| `WORKER_DIED` | (job error) | **是** | 服务异常中断，重新上传 |
| `STUCK_TIMEOUT` | (job error) | **是** | 单任务 > 15 分钟被回收，重新上传 |
| `INTERNAL_ERROR` | 5xx / (job error) | **是** | 联系管理员，带上 `trace_id` |
| `POLARION_DOWN` | 503 | **是** | 仅 admin 接口；业务方无关 |
| `MISSING_ENV` | 500 | 否 | 服务端缺凭证，联系管理员 |

**通用重试规则**

1. **只对 `retriable=true` 的 code 重试**，对 4xx 业务错（INVALID_PDF / FILE_TOO_LARGE / L0_FAILED）不要重试。
2. **指数退避**：`QUEUE_FULL` 起步 60s，最大 5 次；`UPSTREAM_DOWN` / `WORKER_DIED` 起步 30s，最大 3 次。
3. **轮询 `/jobs/{id}` 自身不算重试**，每 3s 一次即可。
4. **同一文件不要并发提交**——会拿到两个 job_id 重复跑。

---

## 6. 限制与约定

| 维度 | 限制 | 说明 |
|---|---|---|
| 单文件大小 | ≤ 50MB | 服务端 `max_pdf_mb`，超出 → 413 |
| 单次批量数 | ≤ 服务端 `batch_max`（默认 10） | 超出 → 400 BATCH_TOO_LARGE |
| 并发队列 | 50 个排队任务 | 满 → 429 QUEUE_FULL |
| 单任务时长 | 典型 6~10 分钟，硬上限 15 分钟 | 超过 → STUCK_TIMEOUT |
| job 状态保留 | 7 天 | 之后 `/jobs/{id}` → 404 |
| 结果保留 | 7 天 | 之后 `/result` → 404 |
| Content-Type | 必须 `application/pdf`（multipart 内层） | 否则 415 |
| 文件类型 | 仅文本 PDF（PyMuPDF 可读出矢量） | 扫描件会触发 L0_FAILED |

---

## 7. 完整调用示例

### 7.1 curl

```bash
BASE=http://your-host:8000

# 1) 上传
RESP=$(curl -s -X POST "$BASE/extract" -F "file=@my_wiring.pdf")
JOB_ID=$(echo "$RESP" | jq -r .job_id)
echo "job_id=$JOB_ID"

# 2) 轮询
while :; do
  J=$(curl -s "$BASE/jobs/$JOB_ID")
  ST=$(echo "$J" | jq -r .status)
  echo "$(date +%T)  $ST  $(echo "$J" | jq -c .progress)"
  [ "$ST" = "done" ] && break
  [ "$ST" = "failed" ] && { echo "$J" | jq .error; exit 1; }
  sleep 3
done

# 3) 拉结果
curl -s "$BASE/jobs/$JOB_ID/result" | jq .
```

### 7.2 Python（标准库 `requests`）

```python
import time, requests

BASE = "http://your-host:8000"

def extract(pdf_path: str, timeout_s: int = 900) -> dict:
    with open(pdf_path, "rb") as f:
        r = requests.post(f"{BASE}/extract",
                          files={"file": (pdf_path, f, "application/pdf")})
    if r.status_code == 429:
        raise RuntimeError(f"queue full, retry after {r.json()['error'].get('retry_after_s', 60)}s")
    r.raise_for_status()
    job_id = r.json()["job_id"]

    deadline = time.time() + timeout_s
    while time.time() < deadline:
        j = requests.get(f"{BASE}/jobs/{job_id}").json()
        st = j["status"]
        if st == "done":
            return requests.get(f"{BASE}/jobs/{job_id}/result").json()
        if st == "failed":
            raise RuntimeError(f"job failed: {j['error']}")
        time.sleep(3)
    raise TimeoutError(f"job {job_id} > {timeout_s}s")

result = extract("my_wiring.pdf")
for itf in result["interfaces"]:
    for pin in itf["pins"]:
        print(itf["connector_xcode"], pin["pin_number"], pin["device_type"])
```

### 7.3 Python 批量

```python
files = [("files", (p, open(p, "rb"), "application/pdf"))
         for p in ["a.pdf", "b.pdf", "c.pdf"]]
r = requests.post(f"{BASE}/extract/batch",
                  files=files, data={"partial_ok": "true"})
resp = r.json()
print(f"submitted={resp['summary']['submitted']} rejected={resp['summary']['rejected']}")
job_ids = [s["job_id"] for s in resp["submitted"]]
# 逐个 job_id 按 7.2 的轮询拉结果
```

---

## 8. FAQ

**Q1：可以同步等结果吗？**
不可以。单 PDF 处理 6~10 分钟，远超任何反向代理的默认超时。必须用 job_id 轮询模式。

**Q2：可以收到 webhook 推送代替轮询吗？**
当前版本不支持。如需，告知服务方排进 v0.2。

**Q3：`status=done` 后还能再拉几次结果？**
可以，7 天内任意次。结果是只读快照，不会被覆盖。

**Q4：连续两次上传同一文件，会拿到相同 job_id 吗？**
不会。每次 POST 都生成新 job_id，独立计算。请在调用侧做去重。

**Q5：`L0_FAILED` 是什么意思？我的 PDF 没问题啊。**
L0 阶段从 PDF 矢量层抽 DCU 边界框 + 接口标签，如果一个都抽不出，通常是：
- 上传的不是 DCU 主接线图（用错了图纸）
- PDF 是扫描件/位图（没有矢量层）
- DCU 区域被遮挡或图纸格式与训练数据差异过大
不属于服务侧 bug，不要重试。

**Q6：服务端会保留我上传的 PDF 吗？**
临时存盘（`upload/` 目录），7 天后随磁盘清理一起删除。结果 JSON 同步过期。

**Q7：能拿到中间产物（PNG / L0 bbox / L1 BFS 路径）吗？**
当前版本不暴露中间产物，仅返回最终 `interfaces` 数组。如需 evidence 字段加 PNG 截图链接，告知服务方排进 v0.2。

---

## 9. 联系方式 / 反馈

- 故障/错误码不清楚：把 `job_id` + `/jobs/{id}` 的完整 body 截给服务方。
- 字段缺失/想加新字段：直接提需求，会评估到 v0.2。
- 调用频率/限额需要调整：告知服务方按部署侧配置。
