# wiring_extract 项目重构 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把当前多顶层目录的臃肿项目，按语义分层（backend/core/config/tests/data/...）整合进单一 `wiring_extract/` 根目录，全程不破坏现有功能。

**Architecture:** 纯搬迁 + 改路径/import，零业务逻辑改动。`dcu_extract_api→backend`、`dcu_wiring_extract→core`；`wiring_extract/` 成为新工作根（import 写 `backend.*`/`core.*`，从 `wiring_extract/` 内运行）。每个任务自带验证门，保持 pytest 逐项绿；最高风险的非机械改动（拆 routes）隔离为独立任务；旧目录最后才删，便于回滚。

**Tech Stack:** Python 3.11, FastAPI, uvicorn(--factory), pytest, Redis, PyMuPDF, anthropic SDK。无 pyproject/打包，靠"从工作根运行 + 顶层包可导入"。

**对应设计文档:** `docs/superpowers/specs/2026-06-26-wiring-extract-restructure-design.md`

---

## 关键约定（所有任务通用）

- **包名映射**：`dcu_wiring_extract` → `core`，`dcu_extract_api` → `backend`。这两个字符串出现在 `import`、`patch("...")`、`setattr("...", ...)`、`.service` 文件里，必须**全局同步**替换。
- **替换范围**：只改 `.py` 和明确点名的配置文件，**不动** `docs/` 下的 `.md`/`.pdf`。
- **运行测试**：迁移后一律 `cd /home/chenxinyu/cl/wiring_extract && python3.11 -m pytest`（工作根 = wiring_extract/）。
- **每步验证失败就停**：测试数或通过项与基线不符、出现新失败，立即停下排查，不要继续往下搬。
- **旧目录保留到最后**：`dcu_extract_api/`、`dcu_wiring_extract/`、`test/`、`deploy/`、`tools/`、`pdfs/` 在 Task 10 之前不删。

---

### Task 0: 准备分支与绿色基线

**Files:** 无（仅 git + 记录）

- [ ] **Step 1: 处理工作区 WIP**

工作区有未提交改动（model-switch 等）。迁移必须从干净树起步。先把现有 WIP 提交（由用户确认提交信息），或确认这些改动属于本分支既有工作：

```bash
cd /home/chenxinyu/cl
git status --short
# 若 WIP 属于当前分支工作，提交它：
git add -A
git commit -m "wip: model-switch 进行中改动（迁移前快照）"
```

Expected: `git status --short` 之后除忽略项外干净。

- [ ] **Step 2: 记录绿色基线**

```bash
cd /home/chenxinyu/cl
python3.11 -m pytest -q 2>&1 | tee /tmp/baseline_pytest.txt | tail -20
```

把最后的汇总行（如 `N passed, M skipped`）记到 `/tmp/baseline_pytest.txt`。这是迁移后必须逐项对齐的目标。若当前就有 fail，记下**具体失败项清单**，迁移后允许的失败 = 同一批，不得新增。

- [ ] **Step 3: 提交基线记录**

无需 commit 代码；把基线汇总数字写入本计划执行记录即可（例如贴进对话）。

---

### Task 1: 建 wiring_extract/ 骨架

**Files:**
- Create: `wiring_extract/` 目录树 + 各 `__init__.py`
- Create: `wiring_extract/.gitignore`

- [ ] **Step 1: 建目录骨架**

```bash
cd /home/chenxinyu/cl
mkdir -p wiring_extract/{backend,core,config/deploy,tests/backend,tests/core,experiments,data/inputs,data/outputs,docs,tools}
```

- [ ] **Step 2: 建 data/outputs 的 gitignore**

```bash
cat > wiring_extract/data/outputs/.gitignore <<'EOF'
# 运行产物，不入库
*
!.gitignore
EOF
```

- [ ] **Step 3: 提交骨架**

```bash
cd /home/chenxinyu/cl
git add wiring_extract/data/outputs/.gitignore
git commit -m "chore: 建 wiring_extract/ 目录骨架"
```

Expected: 骨架目录存在；空目录 git 不追踪属正常，后续搬入文件即生效。

---

### Task 2: 搬迁核心库 core/（原 dcu_wiring_extract）

**Files:**
- Move: `dcu_wiring_extract/{pipeline,mapping,confidence,run.py,...}` → `wiring_extract/core/`
- Move: `dcu_wiring_extract/pipeline/tests`, `mapping/tests`, `confidence/tests` → `wiring_extract/tests/core/`
- Modify: 全仓 `.py` 中 `dcu_wiring_extract` 字符串 → `core`

- [ ] **Step 1: git mv 核心库代码（排除数据目录与测试）**

数据目录 `pdf/ out/ vsd/` 和测试在后续任务单独处理。先搬代码：

```bash
cd /home/chenxinyu/cl
# 先搬整个包，再把数据/测试挪出去
git mv dcu_wiring_extract wiring_extract/core
# 数据目录暂留在 core/ 下，Task 5 再移；测试 Task 2 Step 4 移
```

- [ ] **Step 2: 全局替换包名字符串 dcu_wiring_extract → core**

仅限 .py 文件（含 import、patch、setattr 里的字符串）：

```bash
cd /home/chenxinyu/cl
grep -rln 'dcu_wiring_extract' --include='*.py' . | grep -v '/.venv/' | grep -v '/venv/' \
  | xargs sed -i 's/dcu_wiring_extract/core/g'
# 验证没有残留（docs 除外）
grep -rn 'dcu_wiring_extract' --include='*.py' . | grep -v '/.venv/' | grep -v '/venv/' || echo "OK 无残留"
```

Expected: 输出 `OK 无残留`。

- [ ] **Step 3: 把核心库测试移到 tests/core/**

```bash
cd /home/chenxinyu/cl
git mv wiring_extract/core/pipeline/tests wiring_extract/tests/core/pipeline
git mv wiring_extract/core/mapping/tests wiring_extract/tests/core/mapping 2>/dev/null || true
git mv wiring_extract/core/confidence/tests wiring_extract/tests/core/confidence 2>/dev/null || true
# 若测试里有 conftest.py 引用相对路径，Task 7 统一修
```

- [ ] **Step 4: 跑核心库测试**

```bash
cd /home/chenxinyu/cl/wiring_extract
python3.11 -m pytest tests/core -q 2>&1 | tail -20
```

Expected: 与基线中 core 部分逐项对齐（同通过数，无新失败）。若报 `ModuleNotFoundError: core` 或路径问题 → 检查从 `wiring_extract/` 运行、`core/__init__.py` 是否存在（git mv 应保留原有 `__init__.py`）。

- [ ] **Step 5: 提交**

```bash
cd /home/chenxinyu/cl
git add -A
git commit -m "refactor: dcu_wiring_extract → wiring_extract/core，测试归入 tests/core"
```

---

### Task 3: 搬迁后端 backend/（原 dcu_extract_api，routes.py 暂保持单文件）

**Files:**
- Move: `dcu_extract_api/*.py`、`static/` → `wiring_extract/backend/`
- Move: `dcu_extract_api/tests/` → `wiring_extract/tests/backend/`
- Move: `dcu_extract_api/requirements.txt` → `wiring_extract/config/requirements.txt`
- Modify: 全仓 `.py` 中 `dcu_extract_api` 字符串 → `backend`

- [ ] **Step 1: git mv 后端代码（routes.py 此任务不拆）**

```bash
cd /home/chenxinyu/cl
git mv dcu_extract_api/requirements.txt wiring_extract/config/requirements.txt
git mv dcu_extract_api/tests wiring_extract/tests/backend
# 剩余 .py + static + 其它
git mv dcu_extract_api wiring_extract/backend
```

- [ ] **Step 2: 全局替换包名字符串 dcu_extract_api → backend**

```bash
cd /home/chenxinyu/cl
grep -rln 'dcu_extract_api' --include='*.py' . | grep -v '/.venv/' | grep -v '/venv/' \
  | xargs sed -i 's/dcu_extract_api/backend/g'
grep -rn 'dcu_extract_api' --include='*.py' . | grep -v '/.venv/' | grep -v '/venv/' || echo "OK 无残留"
```

Expected: 输出 `OK 无残留`。

- [ ] **Step 3: 检查 backend 内对静态目录/REPO_ROOT 的路径假设**

`backend/main.py` 原有 `REPO_ROOT = Path(__file__).parents[N]` 和 static 挂载路径。确认 static 现位于 `wiring_extract/backend/static/index.html`，`main.py` 里挂载用的是相对自身的路径（`Path(__file__).parent / "static"`）则无需改；若用了 `parents[N]` 上溯到旧 REPO_ROOT，Task 7 统一重算。本步只记录，不改。

- [ ] **Step 4: 跑后端测试**

```bash
cd /home/chenxinyu/cl/wiring_extract
python3.11 -m pytest tests/backend -q 2>&1 | tail -25
```

Expected: 与基线 backend 部分逐项对齐。`patch("backend....")`/`patch("core....")` 若路径错会立刻 `ModuleNotFoundError`/`AttributeError` —— 据报错修正字符串。e2e 里的绝对路径失败留到 Task 5 修。

- [ ] **Step 5: 提交**

```bash
cd /home/chenxinyu/cl
git add -A
git commit -m "refactor: dcu_extract_api → wiring_extract/backend，测试归入 tests/backend，requirements 入 config"
```

---

### Task 4: 配置层 + 切断 ask_qwen 对 test/ 的反向耦合

**Files:**
- Create: `wiring_extract/config/qwen.env`（从 `test/config/.env` 抽离）
- Create: `wiring_extract/config/.env.example`
- Modify: `wiring_extract/core/pipeline/core/ask_qwen.py`（约原 line 27 的 `.env` 路径）

- [ ] **Step 1: 抽离 qwen 配置**

```bash
cd /home/chenxinyu/cl
cp test/config/.env wiring_extract/config/qwen.env
# qwen.env 含密钥，不入库；只入库 example
sed -E 's/=.*/=__FILL_ME__/' wiring_extract/config/qwen.env > wiring_extract/config/.env.example
```

把 `wiring_extract/config/qwen.env` 加入 gitignore（见 Step 3）。

- [ ] **Step 2: 修 ask_qwen.py 的配置路径**

文件迁移后位于 `wiring_extract/core/pipeline/core/ask_qwen.py`。
路径层级：`parents[0]=.../pipeline/core`，`parents[1]=.../pipeline`，`parents[2]=.../core`，`parents[3]=wiring_extract`。
原代码（约 line 27）形如：

```python
_ENV = Path(__file__).resolve().parents[3] / "test" / "config" / ".env"
```

改为：

```python
_ENV = Path(__file__).resolve().parents[3] / "config" / "qwen.env"
```

打开文件确认实际写法（`parents[N]` 数字可能不同），目标是稳定指向 `wiring_extract/config/qwen.env`。改完用一行验证：

```bash
cd /home/chenxinyu/cl/wiring_extract
python3.11 -c "from pathlib import Path; import core.pipeline.core.ask_qwen as m; print('import ok')"
```

Expected: `import ok`（且模块加载时若读 env 不报 FileNotFoundError）。

- [ ] **Step 3: gitignore 密钥，提交配置层**

```bash
cd /home/chenxinyu/cl
printf '\n# wiring_extract 密钥\nwiring_extract/config/qwen.env\nwiring_extract/config/.env\n' >> .gitignore
git add .gitignore wiring_extract/config/.env.example wiring_extract/core/pipeline/core/ask_qwen.py
git commit -m "refactor: 抽离 qwen 配置入 config/，切断 ask_qwen 对 test/ 的反向耦合"
```

- [ ] **Step 4: 跑相关测试确认未破坏**

```bash
cd /home/chenxinyu/cl/wiring_extract
python3.11 -m pytest tests/core -q 2>&1 | tail -15
```

Expected: 与基线对齐。

---

### Task 5: 数据层 + 修硬编码绝对路径

**Files:**
- Move: `core/{pdf,vsd}`、根 `pdfs/` → `wiring_extract/data/inputs/`
- Move: `core/out`、uploads → `wiring_extract/data/outputs/`
- Modify: `wiring_extract/core/run.py`（约原 line 39 out_dir）
- Modify: `wiring_extract/tests/backend/e2e/test_real_pdf.py`（约原 line 14 GT_PDF）

- [ ] **Step 1: 搬数据目录**

```bash
cd /home/chenxinyu/cl
git mv wiring_extract/core/pdf wiring_extract/data/inputs/pdf
git mv wiring_extract/core/vsd wiring_extract/data/inputs/vsd 2>/dev/null || true
git mv pdfs wiring_extract/data/inputs/pdfs
# out/ 多为未追踪产物，用普通 mv（git mv 对未追踪会报错）
mv wiring_extract/core/out wiring_extract/data/outputs/out 2>/dev/null || true
```

- [ ] **Step 2: 修 run.py 的 out_dir 绝对路径**

文件 `wiring_extract/core/run.py`（约 line 39）原为：

```python
out_dir="/home/chenxinyu/cl/dcu_wiring_extract/out/uploads"
```

改为基于工作根的相对/可重定位路径。`run.py` 位于 `wiring_extract/core/run.py`，`parents[1]=wiring_extract`：

```python
out_dir=str(Path(__file__).resolve().parents[1] / "data" / "outputs" / "uploads")
```

确认文件顶部已 `from pathlib import Path`（没有则加）。

- [ ] **Step 3: 修 e2e 测试的 GT_PDF 绝对路径**

文件 `wiring_extract/tests/backend/e2e/test_real_pdf.py`（约 line 14）原为：

```python
GT_PDF = "/home/chenxinyu/cl/dcu_wiring_extract/pdf/gt/..."
```

改为指向新数据位置：

```python
GT_PDF = str(Path(__file__).resolve().parents[3] / "data" / "inputs" / "pdf" / "gt" / "...原文件名...")
```

层级：`test_real_pdf.py` 在 `wiring_extract/tests/backend/e2e/`，`parents[3]=wiring_extract`。保留原文件名不变。确认顶部 import Path。

- [ ] **Step 4: 全仓扫剩余硬编码绝对路径**

```bash
cd /home/chenxinyu/cl
grep -rn '/home/chenxinyu/cl' --include='*.py' wiring_extract/ | grep -v '/data/outputs/' || echo "OK 无残留绝对路径"
```

Expected: `OK 无残留绝对路径`（`out/` 产物里的散落脚本属可丢弃，不在 wiring_extract 代码区即可忽略；若仍在则一并修或删）。

- [ ] **Step 5: 提交**

```bash
cd /home/chenxinyu/cl
git add -A
git commit -m "refactor: 数据归入 data/{inputs,outputs}，修 run.py/e2e 硬编码绝对路径"
```

- [ ] **Step 6: 跑全套确认**

```bash
cd /home/chenxinyu/cl/wiring_extract
python3.11 -m pytest -q 2>&1 | tail -25
```

Expected: 与基线逐项对齐（e2e 若依赖真实 PDF/网络且基线本就 skip，则保持 skip）。

---

### Task 6: 归档 test/ 实验子项目

**Files:**
- Move: `test/`（去 venv）→ `wiring_extract/experiments/`

- [ ] **Step 1: 搬 test/ 但排除 venv**

```bash
cd /home/chenxinyu/cl
rm -rf test/venv          # 实验子项目自带 venv，不归档
mv test wiring_extract/experiments/legacy_test
```

> 注意：`experiments/legacy_test/config/.env` 含密钥，确保在 gitignore 覆盖范围内（Step 2 处理）。`experiments/` 内部代码的 `sys.path.append` hack **不动**（它本就自洽、不 import 主项目）。

- [ ] **Step 2: gitignore 实验密钥并提交**

```bash
cd /home/chenxinyu/cl
printf 'wiring_extract/experiments/legacy_test/config/.env\nwiring_extract/experiments/**/venv/\n' >> .gitignore
git add -A
git commit -m "chore: 归档 test/ → experiments/legacy_test（去 venv）"
```

- [ ] **Step 3: 确认主测试不受影响**

```bash
cd /home/chenxinyu/cl/wiring_extract
python3.11 -m pytest -q --ignore=experiments 2>&1 | tail -20
```

Expected: 与基线对齐（`--ignore=experiments` 确保 pytest 不去收实验脚本）。

---

### Task 7: deploy + conftest/REPO_ROOT 路径收尾

**Files:**
- Move: `deploy/` → `wiring_extract/config/deploy/`
- Move: `tools/` → `wiring_extract/tools/`
- Modify: `wiring_extract/config/deploy/dcu-extract-api.service`
- Modify: 各 `conftest.py` 的 `sys.path` / `REPO_ROOT`
- Modify: `wiring_extract/backend/main.py` 等的 `parents[N]`（若 Task 3 Step 3 记录到需改）

- [ ] **Step 1: 搬 deploy 与 tools**

```bash
cd /home/chenxinyu/cl
git mv deploy/* wiring_extract/config/deploy/ && rmdir deploy
git mv tools/* wiring_extract/tools/ && rmdir tools
```

- [ ] **Step 2: 修 systemd service**

`wiring_extract/config/deploy/dcu-extract-api.service`：
- `WorkingDirectory=` 改为 `/home/chenxinyu/cl/wiring_extract`
- `ExecStart=` 的 dotted path 由 `dcu_extract_api.main:create_app` 改为 `backend.main:create_app`（仍 `--factory`）

```bash
cd /home/chenxinyu/cl
sed -i 's#dcu_extract_api.main:create_app#backend.main:create_app#g' wiring_extract/config/deploy/dcu-extract-api.service
grep -nE 'WorkingDirectory|ExecStart' wiring_extract/config/deploy/dcu-extract-api.service
```

手工确认 `WorkingDirectory` 指向 `wiring_extract/`（按你的实际部署绝对路径填）。

- [ ] **Step 3: 修各 conftest.py 的 sys.path 根**

逐个打开 `wiring_extract/tests/**/conftest.py`，把 `REPO_ROOT`/`sys.path.insert` 指向 `wiring_extract/`（含 backend/、core/ 的目录）。例如某 conftest 在 `wiring_extract/tests/backend/conftest.py`，`parents[2]=wiring_extract`：

```python
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))  # → wiring_extract/
```

用一条验证两个顶层包都可导入：

```bash
cd /home/chenxinyu/cl/wiring_extract
python3.11 -c "import backend, core; print('both importable')"
```

Expected: `both importable`。

- [ ] **Step 4: 修 main.py / aggregate.py 等的 parents[N]（若需要）**

按 Task 3 Step 3 的记录，确认 `backend/main.py` 的 static 挂载与 `REPO_ROOT`、`backend/routes...` 的 `BASELINE_PATH`、`core/confidence/aggregate.py` 的 `parents[N]` 在新层级下指向正确目标。改完用冒烟验证（Task 9）兜底。

- [ ] **Step 5: 提交**

```bash
cd /home/chenxinyu/cl
git add -A
git commit -m "refactor: deploy/tools 入 wiring_extract，修 service dotted path 与 conftest sys.path"
```

- [ ] **Step 6: 跑全套**

```bash
cd /home/chenxinyu/cl/wiring_extract
python3.11 -m pytest -q --ignore=experiments 2>&1 | tail -25
```

Expected: 与基线逐项对齐。

---

### Task 8: 拆分 routes.py → backend/routes/ 子包（隔离的高风险步）

**Files:**
- Create: `wiring_extract/backend/routes/__init__.py`、`extract.py`、`confidence.py`、`polarion.py`、`admin.py`
- Delete: `wiring_extract/backend/routes.py`
- Modify: `wiring_extract/backend/main.py`（include_router 引用）

> 此任务前置：Task 2–7 全绿。单独成任务以隔离风险——若拆分出问题，回滚仅影响本步。

- [ ] **Step 1: 通读 routes.py，按域归类 endpoint**

打开 `wiring_extract/backend/routes.py`，把每个路由 handler 按域分到四组：extract（PDF 提取/job）、confidence（`/confidence`）、polarion（refresh/index）、admin（admin index status）。记录每组用到的 import 与依赖。

- [ ] **Step 2: 建子包，逐域迁 handler（逐字保留函数体）**

每个文件建独立 `router = APIRouter()`，把对应 handler **原样**（函数体一字不改）搬入，连同该域所需 import。例如 `confidence.py`：

```python
from fastapi import APIRouter, HTTPException
# ...该域原有 import...

router = APIRouter()

# ↓↓↓ 原 routes.py 中 /confidence handler 原样粘贴 ↓↓↓
@router.get("/confidence")
async def get_confidence():
    ...  # 函数体逐字保留
```

`__init__.py` 汇总：

```python
from fastapi import APIRouter
from . import extract, confidence, polarion, admin

router = APIRouter()
router.include_router(extract.router)
router.include_router(confidence.router)
router.include_router(polarion.router)
router.include_router(admin.router)
```

- [ ] **Step 3: 改 main.py 引用**

原 `main.py` 形如 `from backend.routes import router`（或 `from .routes import router`）保持不变即可——因为 `routes` 现在是包、`__init__.py` 仍导出 `router`。确认 include 方式未变：

```bash
cd /home/chenxinyu/cl
grep -n 'routes' wiring_extract/backend/main.py
```

- [ ] **Step 4: 删旧单文件**

```bash
cd /home/chenxinyu/cl
git rm wiring_extract/backend/routes.py
```

- [ ] **Step 5: 跑后端测试 + 校验路由表完整**

```bash
cd /home/chenxinyu/cl/wiring_extract
python3.11 -m pytest tests/backend -q 2>&1 | tail -25
# 路由表对比：拆分前后 path 集合必须一致
python3.11 -c "from backend.main import create_app; app=create_app(); print(sorted({r.path for r in app.routes}))"
```

Expected: 测试与基线对齐；打印的 path 集合与拆分前一致（建议拆分前先跑一次此命令存档对比）。

- [ ] **Step 6: 提交**

```bash
cd /home/chenxinyu/cl
git add -A
git commit -m "refactor: 拆 routes.py → backend/routes/ 子包（extract/confidence/polarion/admin）"
```

---

### Task 9: 端到端冒烟验证

**Files:** 无（运行验证）

- [ ] **Step 1: 后端起服 + 关键端点**

```bash
cd /home/chenxinyu/cl/wiring_extract
# 需 Redis 在跑、config 就绪
uvicorn backend.main:create_app --factory --port 8099 &
sleep 3
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8099/            # 期望 200，返回前端
curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8099/confidence  # 期望 200 或 503（baseline 缺时）
kill %1
```

Expected: `/` 返回 200 且是 index.html；`/confidence` 返回 200/503（与迁移前同语义）。

- [ ] **Step 2: pipeline CLI single 模式**

```bash
cd /home/chenxinyu/cl/wiring_extract
python3.11 core/run.py single <一个已存在的 data/inputs/pdf 文件> 2>&1 | tail -20
```

Expected: 跑通、产物落到 `data/outputs/`，无路径错误。

- [ ] **Step 3: 全套测试最终对账**

```bash
cd /home/chenxinyu/cl/wiring_extract
python3.11 -m pytest -q --ignore=experiments 2>&1 | tee /tmp/after_pytest.txt | tail -5
diff <(grep -oE '[0-9]+ (passed|failed|skipped|error)' /tmp/baseline_pytest.txt | sort) \
     <(grep -oE '[0-9]+ (passed|failed|skipped|error)' /tmp/after_pytest.txt | sort) \
  && echo "✅ 与基线一致" || echo "⚠️ 与基线有差异，需排查"
```

Expected: `✅ 与基线一致`。

---

### Task 10: 删除旧目录（仅在全绿 + 冒烟通过后）

**Files:**
- Delete: 旧 `dcu_extract_api/`、`dcu_wiring_extract/`、根 `pdfs/`(已 mv 空)、`deploy/`、`tools/`（前序已 git mv 走则无残留）、`dump.rdb`、`pipeline.snap_before_probe/`、`tmp/`

- [ ] **Step 1: 确认旧顶层目录已无内容（前序 git mv 应已清空）**

```bash
cd /home/chenxinyu/cl
ls -d dcu_extract_api dcu_wiring_extract deploy tools pdfs 2>/dev/null || echo "旧目录已不存在"
```

若因 git mv 已不存在则跳过删除；若有残留（未追踪文件）确认无用后删。

- [ ] **Step 2: 清理可丢弃产物**

```bash
cd /home/chenxinyu/cl
rm -f dump.rdb
rm -rf wiring_extract/core/pipeline.snap_before_probe wiring_extract/core/tmp 2>/dev/null || true
```

- [ ] **Step 3: 最终提交**

```bash
cd /home/chenxinyu/cl
git add -A
git commit -m "chore: 清理迁移后旧目录与可丢弃产物，wiring_extract 重构完成"
```

- [ ] **Step 4: 最终全套验证**

```bash
cd /home/chenxinyu/cl/wiring_extract
python3.11 -m pytest -q --ignore=experiments 2>&1 | tail -5
```

Expected: 与基线一致。

---

## Self-Review 备注（计划作者自检）

- **Spec 覆盖**：分层结构(Task1/2/3/7)、test 归档+抽配置(Task4/6)、data 分输入输出(Task5)、导入方式 wiring_extract 为根(贯穿)、路由拆包(Task8)、六大硬编码点(Task4/5/7)、验证护栏(Task0/9/10) —— 全覆盖。
- **风险隔离**：routes 拆分(Task8)独立于纯搬迁；旧目录删除(Task10)在所有验证之后。
- **可回滚**：每任务一 commit；旧目录保留到最后；qwen.env/密钥仅本地不入库。
- **执行须知**：`parents[N]` 的具体数字执行时以打开文件确认为准（计划已给出目标语义与层级推算）；sed 全局替换后必有 `grep 无残留` 验证；每任务后必跑 pytest 对齐基线。
