# DCU Extract API 实施 followup 清单

quality 评审中发现但**不阻塞当前 task** 的问题。每条标注源 task / 修复时机 / 影响面。

## Task 9 (Job Runner) 遗留

### ~~C1 — PNG 渲染异常无错误码包裹~~ ✅ Task 11 已修
- Task 11 commit `14de20f9` 把 render + update_job(running) 移进同一 try 块；fitz.FileDataError → classify_exception → RENDER_FAILED。

### C2 — `register_active` / `unregister_active` 配对
- 现状：`run_job` 在 happy path 末尾 + `_mark_failed` 里调 `unregister_active`，但 `register_active` 在 routes 层调。如果 routes 已 register 但 worker 没起来（线程池排队/进程崩溃），active 槽位泄漏。
- 修复时机：**Task 18**。route 端 register 后用 ThreadPool submit 失败要回滚；worker 端用 try/finally 兜底。

### ~~C3 — `classify_exception` 不识别 pipeline 异常~~ ✅ Task 11 已修
- errors.py 已加 fitz.FileDataError/EmptyFileError → RENDER_FAILED 映射。
- 残留：`pipeline.exceptions.RenderError` 仍未列入映射表，但目前 pipeline 未抛该异常类，暂无影响。

### ~~I1 — `DCU_PIN_CONCURRENCY` 多 worker 竞写~~ ✅ 2026-06-24 已修
- 改 `contextvars.ContextVar` 落地：`controller.PIN_CONCURRENCY` + `l0_probe` 读 `PIN_CONCURRENCY.get()`；`job_runner` 用 `.set()` 注入 per-job 值。
- 测试：`dcu_wiring_extract/pipeline/tests/test_pin_concurrency_isolation.py` 4 例（并发隔离 + default + 两端 env var 不再被读）。
- commit：`17777c5` (fix 分支) → main `c7d940f` → feature/api-batch-extract `343bdc9` (merge)。

### Polish (Task 18 前低优)
- `job_runner.py:6` `traceback` import 未用（plan 写的，照抄即可）
- 函数内 `import os/fitz/json` 应提到模块顶层（plan 照抄）
- `pdf_path.parent.parent.parent / "png"` magic path 应抽 docstring 写明目录约定
- `cleanup_disk` `ttl_days * 86400` 抽 `SECONDS_PER_DAY` 常量
- `_mark_failed` 显式写 `stage=None` 会覆盖原 stage（reap 场景下丢上下文）

### 测试覆盖缺口
- `run_job` 整合测试：用 monkeypatch mock `run_pipeline` 测 success/L0EmptyError/Exception 三条线 → **Task 18** 端到端覆盖
- `cleanup_disk` 单测 → **Task 18**
- reap 测试未断言 `stage=None`/`finished_at`/`queue:active` srem → 可在 Task 18 加 1 个补丁测试

## Task 7 (Progress Reporter) 遗留

### `set_pins_total` 死方法
- 现状：`RedisProgressReporter.set_pins_total(n)` 在 plan 里定义但没人调（不在 `ProgressReporter` Protocol 里，controller 不会用）。导致 `pins_total` 永 0。
- 修复时机：**plan v2 / 独立 PR**。两条路：
  - A: 把 `set_pins_total` 加进 `ProgressReporter` Protocol；controller L0 完成后调一次
  - B: controller 内添加 `on_pins_total(n)` 回调，progress.py 实现
- 影响：前端进度条永远是 `0/0`，但 `pins_done` 累计正确——降级体验，不影响最终结果。

### `on_stage` 不刷 heartbeat
- 现状：watchdog 看 `last_heartbeat_at`，但 RedisProgressReporter 只在 `on_pin_done` 刷。L0 长 stage（>10 min）会被 watchdog 误判 STUCK_TIMEOUT。
- 修复时机：**Task 18** 加 stage 变化也刷 heartbeat（progress.py 改 1 行）。

## Task 10 (Routes + main.py) 遗留

### C1 — `executor.shutdown(wait=False)` 丢任务
- 现状：`main.py` lifespan 退出时 `executor.shutdown(wait=False)`，in-flight 的 `run_job` 直接被丢，长流程任务断在中途。
- 修复时机：**Task 18**。改 `wait=True` 或 `cancel_futures=True` + grace period（如 30s）。systemd ExecStop 也要给足停机时间。

### C2 — watchdog/disk_cleanup 阻塞 event loop
- 现状：`main.py:_watchdog` / `_disk_cleanup` 用 `asyncio.create_task`，但 `sweep_stuck_jobs` 和 `cleanup_disk` 是同步函数，在 event loop 内直接调用会阻塞所有 HTTP 请求。
- 修复时机：**Task 18**。改 `await asyncio.to_thread(sweep_stuck_jobs, store, ...)`。1 行修改。

### Polish
- `routes.py` 多个未用 import：`shutil`/`HTTPException`/`ErrorEnvelope`/`JobView`（plan 原文如此，未删）。可加 `# noqa: F401` 或 Task 18 清理。
- `routes.py:150` `os.getpid().__str__()` → 改 `str(os.getpid())`。
- `routes.py /extract` 路径 `await file.read()` 全读进内存，max_pdf_mb=50 × queue=50 理论 2.5GB 驻留。改流式写盘 + `stat().st_size` 验证大小。**Task 18 性能优化项**。
- `create_app` 每次重建 `ThreadPoolExecutor`；test fixture 已用 `with TestClient` 上下文兜底关闭，OK。

## Task 11 (pipeline 异常映射) 遗留

### ~~.venv 缺 pipeline 重依赖~~ ✅ Task 11 收尾已修
- commit `bed4b80` 把 pymupdf/Pillow/anthropic 加进 requirements.txt 并装齐 .venv。

## Task 16 (E2E) 遗留

### deadline 数字偏离 plan 注释
- plan Step 2 注释写 "耗时 80~120s"，Step 3 注释写 "80~200s"，实测单 PDF 端到端 587 秒（9:46）：L0 probe ~165s + L1 BFS 63 pins ~420s。
- 测试里 `deadline = time.time() + 900`（实施期授权改动，从 plan 原值 300 拉到 900），实际跑通。
- 修复时机：plan v2 / 文档更新。plan 文档里应改成 "单 PDF 端到端 6~10 分钟，deadline 设 900s"。
- 影响：仅文档；测试代码已正确。

### litellm 偶发空 body 触发 ask_opus 重试
- 现象：E2E 跑期间出现 11 条 `[ask_opus] attempt=N/5 sleep=Xs err=Expecting value: line 1 column 1 (char 0)` 警告，指数退避后均恢复。
- 根因：litellm 代理偶尔返回空 body 或非 JSON 内容（非本项目层 bug）。
- 影响：使端到端时间多 30~60s，但不致命（5 次重试上限够）。
- 修复时机：plan v2 / 长期。可在 ask_opus 层加详细诊断日志（请求体 hash + response status code），或在 litellm 代理端排查；优先级低。

### 启动期 reap orphan job 日志
- 现象：测试启动时打 `reaped orphan job <uuid> (was running) ... reaped 1 orphan jobs at startup`。
- 根因：上一次被中断的 pytest 跑残留 `job:*` key 在 redis，main.py lifespan 启动时正确 reap。
- 这是 watchdog 设计行为，不是 bug。但 E2E 测试如果与其他 redis 用户共享 db，可能 reap 误伤别人。
- 修复时机：plan v2。E2E 测试可走独立 db（`REDIS_URL=redis://localhost:6379/1`），或 setup 阶段 flush 自己的命名前缀。

## Task 18 (回归) 遗留

### ~~4 集成测试 fitz stub guard 跨污染~~ ✅ 2026-06-24 已修
- 测试：`test_queue_full::test_queue_full_returns_429` / `test_pipeline_failures::test_l0_empty_maps_to_l0_failed` / `test_pipeline_failures::test_internal_error_when_unknown_exc` / `test_error_schema::test_result_not_done_envelope`。
- 根因：`if "fitz" not in sys.modules: install stub` guard 在 pipeline 测试先跑过、真 PyMuPDF 已 import 时被跳过，job_runner 拿真 `fitz.open(假 PDF 字节)` → `FileDataError` → job fail-fast → queue/状态全乱。
- 修法：方案 A。`_FakeDoc / _fake_fitz_open` 提到 guard 外；在需要 fitz 成功的测试里加 `patch("fitz.open", side_effect=_fake_fitz_open)`。不动 `test_render_fail / test_invalid_pdf`（它们故意要真 fitz 失败）。
- commit：`595d9b7` on feature/api-batch-extract。

### dcu_wiring_extract pipeline fixture 漂移（非本 PR 引入）
- 测试：`dcu_wiring_extract/pipeline/tests/test_l0_discovery.py::test_number_pins_raises_when_pin_one_in_middle`
- 根因：测试 fixture `mk_pin` 合成 pin dict 时未提供 `id` 字段；产品代码 `dcu_wiring_extract/pipeline/l0_discovery.py:377` `_build_pin_label_map` 已升级到读 `p["id"]`，触发 `KeyError: 'id'`。
- 验证：commit 范围内未动 `dcu_wiring_extract/pipeline/`，本次 API 集成无关。
- 修复时机：dcu_wiring_extract 独立 PR 修 fixture（补 `"id"` 字段）。
- 影响：仅该测试，不影响 pipeline 实际跑（生产路径 pins 永远带 id）。
