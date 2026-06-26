# Polarion 凭证自加载 + 刷新失败显式报警 — 设计

日期: 2026-06-26
背景: `dcu_extract_api` 服务运行时,Polarion 索引(index)字段长期为空。根因为:
(1) 服务进程 env 缺 `POLARION_USERNAME`/`POLARION_TOKEN`;
(2) `.cache` markdown 超 24h TTL → lookup 触发联网刷新 → login 因缺凭证抛错 →
`l4_persist._polarion_index` 静默吞掉 → 整份输出 index 全空。

目标: 把"加载凭证"变成**运行程序本身的必要步骤**(不绑定启动方式);并让
任何刷新失败**显式可见**,逼着续期 token / 修复网络,而不是静默降级或兜旧数据。

---

## 第 1 层:config.py 自加载 `.env`(核心,必做)

程序自身负责把配置读进来,无论用 uvicorn / CLI / 测试 / systemd 启动。

- 在 `dcu_extract_api/config.py` 新增 `_load_env_file()`,在 `load_settings()` 开头调用一次。
- 文件路径: `os.environ.get("DCU_ENV_FILE")`,否则仓库根 `.env`
  (`Path(__file__).resolve().parent.parent / ".env"`)。
- 解析: 跳过空行与 `#` 注释;`key, _, val = line.partition("=")`;两端 strip;
  去掉值两端成对引号;用 **`os.environ.setdefault`(override=False)** 注入。
- **语义关键**:已存在的环境变量优先 → 测试 `monkeypatch.setenv`、CI、临时 export、
  systemd `EnvironmentFile` 仍能覆盖文件,不破坏现有行为。
- 文件不存在 → 静默 no-op。
- 统一 `.env`(以 `deploy/env.example` 为模板)同时承载 `ANTHROPIC_*` 与 `POLARION_*`,
  一并根治 ANTHROPIC token 同样只活在进程内存的脆弱性。
- `.env` / `.env.*` / `.polarion.env` 已加入 `.gitignore`(本次先行落地)。

## 第 2 层:刷新失败 = 显式报警(按用户意见,不兜旧数据)

区分两种"空 index":
- **正常 miss**:某 connector 本就不在 Polarion 表(如 X309_1)→ 安静,正常空白。
- **刷新/登录失败导致全空**(token 过期/网络断)→ **大声报警**。

现状问题:`_polarion_index` 把所有异常都 `except` 成每 pin 一条 `log.warning`,被淹没。

改动:
1. `mapping/query.py` 模块级记录 `_LAST_REFRESH_ERROR` / `_LAST_REFRESH_AT`:
   `refresh_cache()` 失败时写入并向上抛;成功时清空。
2. `mapping/polarion_client.py`(或 query)加 `token_expiry_info()`:解码
   `POLARION_TOKEN` 的 JWT `exp`,返回 `{expires_at, days_remaining, expired}`;
   无 token / 无法解码 → None。→ 支持**过期前预警**。
3. `GET /admin/index-status` 增字段:`last_refresh_error`、`token_expires_in_days`、
   `token_expired`(同步更新 `schemas.IndexStatusResponse`)。
4. `GET /healthz`:Polarion 刷新失败或 token 已过期 → 整体 `degraded`,带原因
   `polarion_refresh_failed` / `polarion_token_expired`。
5. 任务结果 `_meta.warnings`:本次解析中发生刷新失败时,追加一条中文警告
   "Polarion 索引刷新失败(token 可能过期),本次 index 为空;请续期 token 后在
   `/admin/refresh-index` 重刷,再重跑解析。"(每任务去重,只加一条)→ 前端可展示。

失败时 index 仍为空(不使用旧缓存),但上述报警保证"是刷新坏了"被清楚看到。

## 不做(本次范围外)
- 自动续期 token(PAT 需人工申请)。
- 前端专门的告警 banner UI(警告已在 `_meta.warnings` 数据里;如需展示再议)。

## 测试
- 新增单测:`_load_env_file` 加载 + 既有 env 优先;`token_expiry_info` 解码与过期判断;
  refresh 失败时 `_LAST_REFRESH_ERROR` 被记录、index-status 暴露。
- 跑通既有 pytest 全集(基线 66 过)。
