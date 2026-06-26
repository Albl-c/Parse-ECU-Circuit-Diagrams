# wiring_extract 项目重构设计

**日期**: 2026-06-26
**目标**: 把当前臃肿的多顶层目录项目，按"前端/后端/核心库/路由/静态资源/测试/配置/数据"规范，整合进单一新文件夹 `wiring_extract/`。
**硬约束**: 不破坏、不影响任何现有功能。

---

## 1. 现状摸底

| 模块 | 现状 |
|---|---|
| 后端 | `dcu_extract_api/` — FastAPI，`create_app` 工厂模式，含 `routes.py`/`schemas.py`/`config.py`/`job_runner`/`storage`/`progress`/`errors`/`validators` |
| 前端/静态 | 唯一生产前端 = `dcu_extract_api/static/index.html`（`main.py` 挂载 `/static`，`/` 返回它） |
| 核心库 | `dcu_wiring_extract/` — L0–L4 pipeline + `core/` + `run.py`(CLI) + `mapping/`(polarion) + `confidence/`；后端**单向**依赖它 |
| 数据/产物 | `dcu_wiring_extract/{pdf,out,vsd}`、根 `pdfs/`、`dump.rdb` |
| test/ | 半独立**遗留实验子项目**：自带 venv、Flask 前端、独立 config，**不 import 主项目** |
| 配置/部署 | 根 `.env`/`.polarion.env`、`deploy/`(systemd)、`requirements.txt`、`tools/md2pdf.py` |
| 打包 | 无 pyproject/setup.py；靠"从仓库根运行 + 同名顶层包可导入" |

### 三个迁移最易坏的点
1. **包名字符串硬编码**：不止 `import`，连测试里的 `patch("dcu_wiring_extract.pipeline.controller.run_pipeline")` / `setattr("dcu_wiring_extract.run.refresh_polarion_index")` 都写死包名。改名必须全局同步，否则 patch 静默失效。所幸 patch 到不存在路径会**立刻报 `ModuleNotFoundError`/`AttributeError`**，是响亮失败，全套 pytest 能逮住。
2. **生产 pipeline 反向依赖 test/ 配置**：`pipeline/core/ask_qwen.py:27` 读 `parents[3]/test/config/.env`。删 test/ 会断 Qwen 路径。
3. **硬编码绝对路径**：`run.py:39` 的 `out_dir`、`deploy/*.service` 的 `--factory` dotted path、`tests/e2e/test_real_pdf.py:14` 的 `/home/chenxinyu/cl/...`。

---

## 2. 已定决策

| 决策点 | 选择 |
|---|---|
| 重组力度 | **A 真·语义分层重命名**（`dcu_extract_api→backend`、`dcu_wiring_extract→core`），不保留兼容别名垫片（单仓库、无外部消费者，别名只会新增冗余） |
| test/ 处理 | **归档 + 抽离配置**：生产依赖的 `.env` 抽进 `config/`，其余实验代码归档到 `experiments/`（去 venv） |
| 数据安置 | **统一 `data/` 分 inputs/outputs**：outputs gitignore；`dump.rdb` 丢弃；`baseline.json` 小数据跟代码走 |
| 导入方式 | **wiring_extract 为工作根**：import 写 `backend.*` / `core.*`；启动 `uvicorn backend.main:create_app --factory`；deploy 的 `WorkingDirectory` 指向 `wiring_extract/`。零打包改动，最贴近现有"从根跑"习惯 |
| 路由层 | 原单文件 `routes.py`（提取/confidence/polarion/admin 四类）按域拆成 `backend/routes/` 子包 |

---

## 3. 目标目录结构

```
wiring_extract/                    ← 新项目根（工作目录 / deploy WorkingDirectory）
├── backend/                       # 后端 (原 dcu_extract_api)
│   ├── main.py                    #   create_app 工厂
│   ├── routes/                    # 路由层（原 routes.py 按域拆）
│   │   ├── __init__.py            #   汇总 APIRouter
│   │   ├── extract.py             #   PDF 提取
│   │   ├── confidence.py          #   /confidence
│   │   ├── polarion.py            #   polarion refresh
│   │   └── admin.py               #   admin index status
│   ├── schemas.py  config.py  job_runner.py  storage.py
│   ├── progress.py  errors.py  validators.py  exceptions.py
│   └── static/index.html          # 前端/静态资源
├── core/                          # 核心库 (原 dcu_wiring_extract)
│   ├── pipeline/                  #   L0–L4 + core/ rules/ tools/ eval/
│   ├── mapping/                   #   polarion 子包
│   ├── confidence/                #   含 baseline.json
│   └── run.py                     #   CLI 入口
├── config/                        # 配置层
│   ├── .env.example               #   模板（真 .env gitignore）
│   ├── qwen.env                   #   ← 从 test/config/.env 抽离
│   ├── requirements.txt
│   └── deploy/                    #   systemd service + 部署 README
├── tests/                         # 测试层（汇总正式 pytest）
│   ├── backend/                   #   原 dcu_extract_api/tests
│   ├── core/                      #   原 pipeline/mapping/confidence tests
│   └── conftest.py
├── experiments/                   # test/ 遗留实验归档（去 venv）
├── data/                          # 数据层
│   ├── inputs/                    #   pdf, pdfs, vsd, gt（输入素材）
│   └── outputs/                   #   out, uploads（运行产物，gitignore）
├── docs/
└── tools/                         # md2pdf.py
```

---

## 4. 迁移映射表

| 现在 | → 迁移后 | 包名/路径变化 |
|---|---|---|
| `dcu_extract_api/*.py` | `wiring_extract/backend/` | `dcu_extract_api.` → `backend.` |
| `dcu_extract_api/routes.py` | `wiring_extract/backend/routes/{extract,confidence,polarion,admin}.py` | 拆子包，`__init__` 汇总 router |
| `dcu_extract_api/static/` | `wiring_extract/backend/static/` | 挂载路径不变 |
| `dcu_extract_api/tests/` | `wiring_extract/tests/backend/` | — |
| `dcu_extract_api/requirements.txt` | `wiring_extract/config/requirements.txt` | — |
| `dcu_wiring_extract/` | `wiring_extract/core/` | `dcu_wiring_extract.` → `core.` |
| `dcu_wiring_extract/pipeline/tests`, `mapping/tests`, `confidence/tests` | `wiring_extract/tests/core/` | — |
| `test/`（去 venv） | `wiring_extract/experiments/` | 内部 sys.path hack 不动 |
| `test/config/.env` | `wiring_extract/config/qwen.env` | 切断 ask_qwen→test 耦合 |
| `dcu_wiring_extract/{pdf,vsd}`, 根 `pdfs/` | `wiring_extract/data/inputs/` | — |
| `dcu_wiring_extract/out`, uploads | `wiring_extract/data/outputs/`（gitignore） | — |
| `deploy/` | `wiring_extract/config/deploy/` | service dotted path + WorkingDirectory 改 |
| `tools/md2pdf.py` | `wiring_extract/tools/` | — |
| `dump.rdb`, `pipeline.snap_before_probe/`, `tmp/` | **丢弃**（不迁） | — |

---

## 5. 必修硬编码点

1. `core/pipeline/core/ask_qwen.py:27` — 原读 `parents[3]/test/config/.env` → 改读 `wiring_extract/config/qwen.env`（按新层级重算 `parents[N]`）。
2. `core/run.py:39` — 原 `out_dir="/home/chenxinyu/cl/dcu_wiring_extract/out/uploads"` → 改 `data/outputs/uploads` 相对根。
3. `tests/backend/e2e/test_real_pdf.py:14` — `GT_PDF` 绝对路径 → 指向 `data/inputs/...`。
4. **全局包名字符串**：所有 `import` + `patch("dcu_wiring_extract...")` + `setattr("dcu_wiring_extract.run...")` + `patch("dcu_extract_api...")` 同步替换为新包名。
5. `config/deploy/dcu-extract-api.service` — `ExecStart` dotted path 改 `backend.main:create_app`，`WorkingDirectory` 改指向 `wiring_extract/`。
6. 各 `conftest.py` 里 `sys.path.insert(REPO_ROOT)` 的层级随新结构重算（指向 wiring_extract/）。
7. `backend/config.py` 默认 `.env` 路径、`main.py` 的 `REPO_ROOT`、`routes.py` 的 `BASELINE_PATH`、`confidence/aggregate.py` 的 `parents[N]` 全部随层级重算。

---

## 6. 验证护栏（保证不破坏功能）

1. **动手前**：新分支上跑现有全套 `pytest`，记录**绿色基线**（通过数 + 通过项清单）。
2. **执行顺序**（每步跑测试确认绿，再进下一步）：
   - 建 `wiring_extract/` 骨架与 `__init__.py`
   - 搬 `core/`（改 import）→ 跑 core 测试绿
   - 搬 `backend/`（改 import + 拆 routes）→ 跑 backend 测试绿
   - 搬 config / data / experiments → 修第 5 节所有硬编码点
   - 跑全套
3. **动完后**：全套 `pytest` 与基线**逐项对齐**（同通过数，无新失败）。
4. **手工冒烟**：
   - `uvicorn backend.main:create_app --factory` 能起、`/` 返回前端、`/confidence` 有响应
   - `python core/run.py` single 模式跑通一个 PDF
5. **旧目录保留**：迁移期间不删 `dcu_extract_api/`、`dcu_wiring_extract/`、`test/`；全绿 + 冒烟通过后，最后一步才删（或单独 commit 便于回滚）。
6. **密钥**：真 `.env`/`.polarion.env`/token 不进 git，只迁 `.env.example` 模板。

---

## 7. 非目标（YAGNI）

- 不加 pyproject 打包、不做 pip install -e（超出原需求）。
- 不为旧包名保留兼容别名垫片。
- 不重写任何业务逻辑，仅搬迁 + 改路径/import。
- 不动 `experiments/` 内部实现（仅整体归档、去 venv）。
