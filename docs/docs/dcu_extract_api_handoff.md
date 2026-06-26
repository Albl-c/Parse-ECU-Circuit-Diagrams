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

推荐轮询间隔：单 PDF 6~10 min，建议 **每 15s 一次**，最长跑 30 min 视为超时（与 §7 SLA 最坏耗时一致）。

## 6. 错误码表

| Code | HTTP | retriable | 含义 |
|---|---|---|---|
| `INVALID_PDF` | 400 | ❌ | 文件缺 %PDF- 头 |
| `FILE_TOO_LARGE` | 413 | ❌ | 单文件超 `DCU_MAX_PDF_MB` |
| `UNSUPPORTED_MEDIA_TYPE` | 415 | ❌ | Content-Type 不是 application/pdf（当前未启用拦截） |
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
