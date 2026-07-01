# wiring_extract

> 把车载电气接线图 PDF 自动抽成结构化 JSON 的 pipeline + FastAPI 服务。
> 覆盖的 ECU：**DCU / HEU(FC/RC) / IWS / PuMu**。

## 它做什么

输入一张接线图 PDF，输出每个接口的每根 pin 接到了什么器件、哪一端：

```
 PDF (vector)
   │
   ▼
┌──────────────────────────────────────────────────────────┐
│  L0 probe   定位 ECU 框 + 接口标签 + pin 编号             │
│  L1 BFS     PyMuPDF 矢量层 BFS 追线 → Claude Vision 读对端│
│  L2 rules   规则评估（孤立点 / X 代号回显 等触发条件）    │
│  L3 escalate Opus 多轮工具调用回退（仅 L2 命中才进）      │
│  L4 persist  落盘 JSON + trace + Polarion index 回填      │
└──────────────────────────────────────────────────────────┘
   │
   ▼
 <pdf_stem>.json   每个 pin 一行 verdict
```

技术原理与坑点详见 [`docs/docs/dcu_wiring_extract/README.md`](docs/docs/dcu_wiring_extract/README.md)。

## 30 秒 quickstart

```bash
# 1. 装依赖
python3.11 -m venv .venv
source .venv/bin/activate
pip install -e .

# 2. 配环境变量
cp .env.example .env
# 编辑 .env，至少填 ANTHROPIC_AUTH_TOKEN + ANTHROPIC_BASE_URL
set -a; source .env; set +a

# 3. 跑一张 PDF
python -m core.run single /path/to/your_wiring.pdf
# → 结果落在 data/outputs/out/uploads/<idx>_<timestamp>/
```

只想跑 pipeline 不需要 Redis/FastAPI。**想跑后端服务**才需要 Redis（见下文部署）。

## 启动后端 API（可选）

```bash
# 1. 起 Redis（系统 systemd 或用户态都行）
sudo systemctl start redis-server   # 或参考 config/deploy/README.md 的用户态方案

# 2. 起 FastAPI
uvicorn backend.main:create_app --factory --host 127.0.0.1 --port 8000

# 3. 验证
curl http://localhost:8000/healthz
# → {"status":"ok"}
```

主要端点：

| Method | Path | 用途 |
|---|---|---|
| `POST` | `/jobs` | 上传 PDF，返回 `job_id` |
| `GET` | `/jobs/{id}` | 查 job 状态 |
| `GET` | `/jobs/{id}/result` | 拿最终 JSON |
| `GET` | `/confidence` | 模块级置信度基线 |
| `GET` | `/admin/index-status` | Polarion index 缓存状态 |
| `GET` | `/healthz` | 健康检查 |

完整 API 契约见 [`docs/docs/dcu_extract_api_client_guide.md`](docs/docs/dcu_extract_api_client_guide.md)。

## 目录结构

```
wiring_extract/
├── core/                       # pipeline 主体
│   ├── pipeline/               # L0~L4 各层
│   ├── mapping/                # Polarion device-index 客户端 + 缓存
│   ├── confidence/             # 模块置信度基线
│   ├── run.py                  # CLI 入口（single / all / refresh-index）
│   └── USAGE.md                # 详细 CLI 文档（强烈推荐）
├── backend/                    # FastAPI 应用
│   ├── main.py                 # create_app() factory
│   ├── routes.py               # /jobs /healthz /confidence 等
│   ├── jobs/                   # JobStore (Redis) + worker
│   └── static/                 # index.html 单页前端
├── config/
│   ├── requirements.txt        # 依赖锁定（pyproject 的 pinned 参考）
│   ├── .env.example            # Qwen 专用 env 模板
│   ├── qwen.env                # （本地，.gitignore）
│   └── deploy/
│       ├── README.md           # 生产部署 / systemd / 用户态运行
│       ├── env.example         # 生产 env 模板（含 DCU_* 调参）
│       └── dcu-extract-api.service
├── data/                       # 运行时数据（只保留骨架 .gitkeep）
│   ├── inputs/pdf/{gt,png,uploads}/
│   └── outputs/out/{uploads,run_*}/
├── docs/docs/                  # 技术文档
│   ├── dcu_wiring_extract/README.md         # pipeline 原理 + 坑点表
│   ├── dcu_extract_api_client_guide.md      # API 契约
│   └── litellm_qwen_compatibility.md
├── tests/                      # pytest 测试套
├── tools/                      # 一次性脚本
├── pyproject.toml              # PEP 621 安装 + scripts
├── .env.example                # ★ 顶层环境变量模板（覆盖所有必填）
└── .gitignore
```

## 配置模板速查

| 文件 | 何时用 | 关键字段 |
|---|---|---|
| `.env.example` | 本地开发 / 跑 pipeline | `ANTHROPIC_*` `POLARION_*` `REDIS_URL` `WIRING_TEST_*` |
| `config/.env.example` | 仅 Qwen 路径调参 | `QWEN_*` `PDF_DPI` `BATCH_SIZE` `MAX_PIXELS` |
| `config/deploy/env.example` | systemd 生产部署 | 上述全部 + `DCU_*` 并发/容量/超时调参 |

最小可跑配置只需两个变量：

```bash
ANTHROPIC_AUTH_TOKEN=<litellm key>
ANTHROPIC_BASE_URL=<litellm base url>
```

Polarion 字段只在跑 `refresh-index` 或 pipeline 命中冷缓存联网时才需要。

## 跑测试

```bash
pip install -e ".[test]"
pytest                          # 不含 fixture 的测试都会跑

# 想跑真 PDF 回归（可选）
export WIRING_TEST_PDF=/abs/path/to/dcu_wiring.pdf
export WIRING_TEST_PNG=/abs/path/to/dcu_wiring.png
export WIRING_MULTI_ECU_PDF=/abs/path/to/multi_ecu_wiring.pdf
pytest tests/core/pipeline/   # 现在会跑 L0/L1/controller 真 PDF 回归
```

未设 `WIRING_*` env 时相关测试自动 `pytest.skip`，不会因缺 fixture 而失败。

## 部署到服务器

见 [`config/deploy/README.md`](config/deploy/README.md) —— 涵盖：

- systemd unit + 系统用户隔离
- 用户态 Redis 编译安装（无 sudo 环境）
- user-level systemd（容器 / 共享主机）
- 升级流程 + grace shutdown

**重要**：`--workers 1` **不能改大**。要扩并发改 `DCU_PDF_CONCURRENCY`。

## 模型路由

`ANTHROPIC_MODEL` 决定 `core.pipeline.core.ask_llm` 走哪条后端：

| `ANTHROPIC_MODEL` | 走向 |
|---|---|
| `claude-opus-4-7`（默认）/ `claude-*` | litellm 代理的 Anthropic 端点 |
| `qwen*` / `qvq*` / `glm*` | `core.pipeline.core.ask_qwen`（OpenAI-compatible） |

Qwen 路径需要 `QWEN_API_KEY` + `QWEN_API_BASE`，详见 [`docs/docs/litellm_qwen_compatibility.md`](docs/docs/litellm_qwen_compatibility.md)。

## 许可证

Proprietary。
