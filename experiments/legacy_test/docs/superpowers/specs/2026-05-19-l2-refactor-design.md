# L2 链路重构与目录整理 — 设计文档

> 状态：待用户审阅
> 范围：仅做"重构 + 删 L1/L3 + 提示词独立"。不改 L2 算法、不引入新功能。
> 后续：本 spec 完成后会有 #2（真值与评估）、#3（前端）、#4（精炼循环）独立 spec。

---

## 1. 背景与目标

当前 `test/` 项目同时包含 L1、L2、L3 三层 DCU 接线图识别测试。实战表明 L2（"列出每个非 D_Bus Interface 的接线信息"）是最稳定、最有业务价值的链路。L1、L3 的代码、产物、入口散落多处，已成为后续做"提示词精炼流程"的负担。

**本次目标**：

1. **删干净 L1/L3**：相关代码、入口、产物文件、文档段落全部移除。
2. **目录重组**：按"输入→处理→输出"链路重排，预留 `ground_truth/`、`evaluator/` 给后续子项目。
3. **提示词独立成版本化目录**：每个版本一个文件夹 (`prompt.md` + `meta.yaml`)，通过 `prompts/loader.py` 统一加载。
4. **保留 L2 链路的完整性和可用性**：业务逻辑（API 调用、JSON 解析、字段校验、stream 模式、timeout 等）逐字保留，只调整位置和 import。
5. **入口**：保留单张图测试入口，新增批量入口（默认跑约 20 张 archived 图）。

**非目标**（本 spec 不做）：

- 不引入真值数据
- 不实现正确率评估
- 不做前端
- 不改 L2 提示词内容
- 不修改 API 调用参数（DPI/timeout/retry/optimize 等仍由 `config/settings.py` 控制）

---

## 1.5 L2 链路完整性保证（最高优先级约束）

本次重构的**第一硬约束**：重构前能跑通的 L2 链路，重构后必须**逐字节等价**地跑通。具体如下：

1. **业务逻辑零改动**。以下代码块从原位置整体复制到新位置，**不允许**任何函数体改动、参数语义改动、字段名改动：
   - `model_tester/api_client.py` 全文 → `l2_tester/api_client.py`
   - `model_tester/image_analyzer.py` 中 `_extract_json_from_response`、`_validate_json_structure` 的 `level2` 分支、`test_level2` 的方法体、`save_results`
   - `run_l2_time.py` 全文（除 import 行）→ `l2_tester/profile_time.py`

2. **提示词字节级等价**。`prompts/v1/prompt.md` 的字节内容必须与原 `LEVEL2_PROMPT` 字符串完全一致；`load_prompt("v1")` 返回值与原 `prompts.get_prompt("level2")` 返回值 `==` 比较为 True。

3. **API 行为不变**。模型、stream、timeout、retry、image optimization 全部沿用 `config/settings.py`；本次重构**不**修改 settings 中任何 API 行为参数（仅修改路径常量）。

4. **结果 JSON 结构不变**。`L2Analyzer.test_image()` 返回字典的键名、嵌套结构与原 `test_level2()` 完全相同（`level / api_success / api_error / elapsed_time / raw_response / parsed_data / json_valid / structure_valid / validation_error / overall_success`）。下游 `analysis/json_to_dsv.py` 读这份 JSON 不需要任何字段重映射。

5. **被允许修改的只有三类**：
   - import 语句（路径变了）
   - 方法/类的**外层包装**（如把 `test_level2(image)` 改名为 `test_image(image)`，但方法**体**不变）
   - 配置路径常量（`MODEL_TESTER_DIR → L2_TESTER_DIR` 等）

6. **验证手段**：§6 中每条验收脚本都是"原链路本来能跑、重构后也必须能跑"的等价测试。任何一条失败即视为重构失败，必须修复后才能进入下一子项目。

---

## 2. 重构后目录结构

每一行都注明"在 L2 链路中扮演什么角色"，对应原代码位置一并标出，保证重构后整条链路（PDF→PNG→prompt→API→JSON→DSV/图表）每一环都有归属。

```
test/
├── config/                       # —— L2 链路的"配置中枢"
│   ├── __init__.py
│   └── settings.py               # API_KEY / API_BASE / MODEL / DPI / TIMEOUT 等参数；
│                                 # 被 l2_tester、pdf_processor、analysis 共同 import
│                                 # （原文件保留，仅更新路径常量到新模块名）
│
├── pdf_processor/                # —— L2 链路第 1 环：PDF → PNG（已完成，整体不动）
│   ├── converter.py              # PDFConverter 类：fitz 渲染 PDF 为 PNG
│   ├── convert_archived.py       # 批量转换 archived 目录的 19 个 PDF
│   ├── output_images/            # 普通样本图像输出位置
│   └── archived/                 # archived PDF 转换后的 19 张 PNG（L2 批量测试默认输入）
│
├── prompts/                      # —— L2 链路第 2 环：提示词存储与加载（新增）
│   ├── __init__.py
│   ├── loader.py                 # load_prompt("v1") -> str；list_versions() -> [..]
│   │                             # 调用方：l2_tester.runner / l2_tester.profile_time / main.py
│   └── v1/                       # v1 = baseline（原 config/prompts.py 中 LEVEL2_PROMPT）
│       ├── prompt.md             # ★ 必须与原 LEVEL2_PROMPT 字符串完全相等（diff 为空）
│       └── meta.yaml             # 版本元信息：date/base/author/notes/changes
│
├── l2_tester/                    # —— L2 链路第 3 环：调用模型 + 解析校验（取代 model_tester/）
│   ├── __init__.py
│   ├── api_client.py             # QwenVisionAPI 类：encode_image / analyze_image(stream)
│   │                             # （从 model_tester/api_client.py 整体迁入，零逻辑改动）
│   ├── analyzer.py               # L2Analyzer 类：对单张图执行 L2 测试
│   │                             # 保留原 test_level2 的核心方法体、_extract_json_from_response、
│   │                             # _validate_json_structure 的 level2 分支、save_results
│   │                             # 提供单张入口：L2Analyzer(prompt=...).test_image(png)
│   ├── runner.py                 # 批量入口：默认遍历 pdf_processor/archived/*.png 跑 L2
│   │                             # CLI: python -m l2_tester.runner [--prompt v1] [--image ...] [--dir ...]
│   │                             # 复用原 run_l1_l2.py 的 L2 循环骨架（独立 client、累计耗时打印）
│   └── profile_time.py           # 单张图各阶段耗时探针（从 run_l2_time.py 迁入，仅改 import）
│
├── ground_truth/                 # —— 预留：未来 #2 子项目放人工标注（本期仅 README 占位）
│   └── README.md
│
├── evaluator/                    # —— 预留：未来 #2 子项目放正确率评估（本期仅 README 占位）
│   └── README.md                 # 与 analysis 边界：analysis 看"格式合法率"，evaluator 看"内容正确率"
│
├── analysis/                     # —— L2 链路第 4 环：结果聚合与可视化
│   ├── __init__.py
│   ├── summarizer.py             # 输入 result/results_*.json，输出 L2 success_rate、
│   │                             # 失败类型计数（api/json_parse/structure）
│   │                             # （重写自 analyzer.py，去掉三层结构）
│   ├── visualizer.py             # 输入 summarizer 结果，输出 L2 成功柱状图 + 失败原因饼图
│   │                             # （重写自原 visualizer.py，去掉三层多组对比）
│   └── json_to_dsv.py            # 输入 result/results_*.json，输出 l2_connections.dsv +
│                                 # l2_table.md + summary.dsv（删原 L1 函数）
│
├── result/                       # —— L2 链路终点：所有测试 JSON / DSV / MD 产物落盘
│   ├── results_v1_<ts>.json      # ★ l2_tester.runner 的标准输出
│   ├── time_2/                   # profile_time 的耗时 JSON（保留原目录名）
│   ├── l2_connections_*.dsv      # 保留历史 L2 产物
│   ├── l2_table_*.dsv / .md      # 保留历史 L2 产物
│   └── summary_*.dsv             # 保留历史汇总
│   # 删除：所有 l1_*.dsv 和 l1_*.md（与 L2 无关）
│
├── logs/                         # —— 运行日志（迁出 model_tester/logs）
│
├── docs/
│   ├── README.md                 # 项目说明（从原 README.md 改写，删 L1/L3 段落）
│   └── superpowers/specs/        # 设计文档归档（本 spec 所在地）
│
├── main.py                       # —— L2 链路一键入口
│                                 # --stage convert|test|analyze（默认全跑）
│                                 # --prompt v1（默认 v1）
├── requirements.txt              # 追加 pyyaml（loader 用）
└── test_samples.txt              # 测试样本 PDF 路径清单（不变）
```

### 删除清单（物理 `rm`）

- `model_tester/`（整体删，内容迁入 `l2_tester/`）
- `run_l1_l2.py`, `run_l3.py`, `run_l2_time.py`（迁入后删原文件）
- `analysis/l3_table.py`
- `analysis/charts/`, `analysis/data/`, `analysis/reports/` 下的旧产物（保留空目录）
- `Qwen_test.py`（一次性 API 探针）
- `config/prompts.py`（功能迁到 `prompts/loader.py`）
- `run.md`, `test_plan.md`（过时，关键内容合并入 `docs/README.md`）
- `result/l1_*.dsv`, `result/l1_*.md`

---

## 3. 模块职责（一句话）

| 模块 | 职责 | 输入 | 输出 |
|---|---|---|---|
| `config/` | 集中存放路径常量、API 密钥、DPI 等参数 | `.env` 文件 | `from config import settings` |
| `pdf_processor/` | PDF → PNG | PDF 路径 | `output_images/` 或 `archived/` 下的 PNG |
| `prompts/` | 存放并加载 L2 提示词版本 | 版本号字符串 (`"v1"`) | prompt 正文字符串 |
| `l2_tester/` | 对单张图跑 L2 测试 | PNG 路径 + prompt 文本 | 含 `interfaces` 数组的 JSON 结果 |
| `ground_truth/` | **预留**：未来放人工标注 | — | — |
| `evaluator/` | **预留**：未来对比正确率 | — | — |
| `analysis/` | 多张图测试结果 → 报表/图 | `result/*.json` | DSV/MD/PNG |
| `result/` | 测试 JSON 与报表落盘 | — | — |
| `main.py` | 一键入口 | CLI 参数 | 调度上面各模块 |

### 端到端链路

```
PDF ──► pdf_processor/converter.py ──► PNG
                                         │
                  prompts/loader.py ──► prompt 文本
                                         │
                                         ▼
                              l2_tester/runner.py
                                     │ (api_client + analyzer)
                                     ▼
                          result/results_*.json
                                     │
                                     ▼
                  analysis/summarizer.py + json_to_dsv.py
                                     │
                                     ▼
                               DSV + 图表
```

---

## 4. 关键模块设计

### 4.1 `prompts/`

**`prompts/v1/prompt.md`**：把 `config/prompts.py` 中 `LEVEL2_PROMPT` 的正文（第 40–96 行）**原样**复制进来，不改一字、不加 markdown 转义。

**`prompts/v1/meta.yaml`**：

```yaml
name: v1
date: 2026-05-19
base: null
author: chenxinyu
notes: |
  原 config/prompts.py 中 LEVEL2_PROMPT 的 baseline 版本，
  迁移自重构前的代码，未做内容改动。
changes: []
```

**`prompts/loader.py`** 公共 API：

```python
PROMPTS_DIR = Path(__file__).parent

def load_prompt(version: str) -> str:
    """读取 prompts/{version}/prompt.md 内容并返回。"""

def load_meta(version: str) -> dict:
    """读取 prompts/{version}/meta.yaml 并返回 dict。"""

def list_versions() -> list[str]:
    """返回所有版本目录名（如 ["v1", "v2"]），按字典序排序。"""
```

**约定**：版本目录必须同时包含 `prompt.md` 和 `meta.yaml`；缺一报错。

**依赖**：`pyyaml`（如未在 `requirements.txt` 中加上）。

### 4.2 `l2_tester/api_client.py`

- 从 `model_tester/api_client.py` **整体复制**，不改任何逻辑。
- 只调整 `sys.path` / `from config import settings` 这类 import（如果原本是相对路径或硬编码，调整为新位置可用即可）。

### 4.3 `l2_tester/analyzer.py`

从 `model_tester/image_analyzer.py` 抽出 L2 路径。**保留**：

- `_extract_json_from_response`（不变）
- `_validate_json_structure` 的 `level2` 分支（不变）
- `test_level` 的方法体（不变），但**不再接 `level` 参数**——重命名为 `test_image(image_path, prompt)`，prompt 由调用方传入（即从 `prompts/loader.py` 加载后传进来）

**删除**：`test_level1` / `test_level3` / `test_all_levels` / `batch_test`（batch 由新的 `runner.py` 负责）/ 与 L1/L3 相关的 validate 分支。

**`save_results`** 保留（写 JSON）。

类签名建议：

```python
class L2Analyzer:
    def __init__(self, api_client: QwenVisionAPI = None, prompt: str = None):
        """prompt 由调用方提供，默认 None 时由调用方负责报错。"""

    def test_image(self, image_path) -> dict:
        """对单张图执行 L2，返回结果字典（结构与原 test_level2 完全一致）。"""

    def save_results(self, results: list[dict], output_file: Path = None) -> Path:
        """与原 save_results 一致。"""
```

**单张图测试入口**：直接 `analyzer.test_image(png)`，等价于原 `test_level2`。

### 4.4 `l2_tester/runner.py`

批量入口，默认行为：

- 默认遍历 `pdf_processor/archived/*.png`（约 19 张，与本次 archived 转换产物一致）
- 可通过 CLI 参数指定其它目录或单张文件
- 使用 `prompts/loader.py` 加载 `--prompt` 指定版本（默认 `v1`）
- 调用 `L2Analyzer.test_image` 逐张测试
- 结果汇总成一份 `result/results_<promptver>_<timestamp>.json`
- 终端打印每张图成功/失败、总成功率

CLI：

```bash
python -m l2_tester.runner                        # 默认 archived/, v1
python -m l2_tester.runner --prompt v2            # 换提示词
python -m l2_tester.runner --image /path/to.png   # 单张
python -m l2_tester.runner --dir other/dir        # 自定义目录
```

实现要点：复用原 `run_l1_l2.py` 中的 L2 循环骨架（独立 client、try/except、累计耗时打印），删 L1 部分。

### 4.5 `l2_tester/profile_time.py`

从 `run_l2_time.py` 整体迁入。改动只有：

- import 路径：`from prompts.loader import load_prompt; prompt = load_prompt("v1")` 取代 `from config import prompts; prompts.get_prompt("level2")`
- 输出目录：`result/time_2/` 保持不变
- 其它代码（各阶段计时、JSON 落盘）原样保留

### 4.6 `analysis/summarizer.py`

重写 `analysis/analyzer.py`，只支持单层 L2 输入格式。保留指标：

- `total_images` / `successful_images`
- L2 成功率
- 失败类型计数（api_failure / json_parse_failure / structure_failure）
- 每张图的字段缺失统计（沿用 `_validate_json_structure` 报错信息）

不再有 "三层 success_rates" 这种结构。

### 4.7 `analysis/visualizer.py`

重写：

- 一张柱状图：每张图 L2 成功/失败状态
- 一张饼图：失败原因分布
- 删除所有 Level 1/2/3 多组对比图

### 4.8 `analysis/json_to_dsv.py`

- 删除 `l1_pins.dsv` 和 `l1_*` 相关函数
- 保留 `l2_connections.dsv` + `summary.dsv` 输出
- 保留 markdown 表格输出（`l2_table_*.md`）

### 4.9 `main.py`

简化为三阶段 CLI：

```bash
python main.py --stage convert                       # 调 pdf_processor
python main.py --stage test --prompt v1              # 调 l2_tester.runner（默认 v1）
python main.py --stage analyze                       # 调 analysis
python main.py                                       # 三阶段全跑（默认 prompt=v1）
```

`--prompt` 缺省值 `v1`；传入不存在的版本由 `prompts/loader.py` 抛 `FileNotFoundError`。
删除原 L1/L3 调用、`--samples` 参数（样本固定由 archived 目录决定）。

### 4.10 `ground_truth/README.md` 与 `evaluator/README.md`

各放一份占位说明，明确：

- 这是预留目录，本期不实现
- 未来 schema 约定（与 `l2_tester` 输出一致）
- 与 `analysis/` 的边界（`analysis` 看"格式合法率"，`evaluator` 看"内容正确率"）

---

## 5. 配置变更

`config/settings.py` 中需要更新的常量：

- `MODEL_TESTER_DIR = ROOT_DIR / "model_tester"` → `L2_TESTER_DIR = ROOT_DIR / "l2_tester"`
- `TEST_RESULTS_DIR = MODEL_TESTER_DIR / "test_results"` → 改为 `ROOT_DIR / "result"`（与现有 `result/` 目录统一）
- `LOGS_DIR = MODEL_TESTER_DIR / "logs"` → 改为 `ROOT_DIR / "logs"`；原 `model_tester/logs/` 内容随 `model_tester/` 整体物理删除（git 可回退）

新增：

- `PROMPTS_DIR = ROOT_DIR / "prompts"`
- `GROUND_TRUTH_DIR = ROOT_DIR / "ground_truth"`（预留）
- `EVALUATOR_DIR = ROOT_DIR / "evaluator"`（预留）

`mkdir(parents=True, exist_ok=True)` 列表同步更新。

---

## 6. 验收标准

重构完成后必须满足：

1. **L2 单张图测试可用**：
   ```bash
   python -c "from l2_tester.analyzer import L2Analyzer; from prompts.loader import load_prompt; \
              a = L2Analyzer(prompt=load_prompt('v1')); \
              r = a.test_image('pdf_processor/archived/<任意一张>.png'); \
              print(r['overall_success'])"
   ```
   返回 `True`（或 `False` + 错误信息——但无 ImportError、无 KeyError）。

2. **L2 批量测试可用**：
   ```bash
   python -m l2_tester.runner --prompt v1
   ```
   逐张跑完 `pdf_processor/archived/` 下 ~19 张图，输出 `result/results_v1_<ts>.json`。

3. **耗时探针可用**：
   ```bash
   python l2_tester/profile_time.py
   ```
   生成 `result/time_2/<...>.json`，包含各阶段耗时。

4. **分析可用**：
   ```bash
   python analysis/json_to_dsv.py result/results_v1_<ts>.json
   ```
   生成 `result/l2_connections_<ts>.dsv` 和 `result/summary_<ts>.dsv`。

5. **代码扫描**：`grep -rn -E "(level1|level3|LEVEL1|LEVEL3|test_level1|test_level3|l1_|l3_)" --include='*.py' test/` 在 `venv` 之外**零结果**。

6. **目录结构**：与本 spec §2 完全一致。

7. **提示词正文**：`prompts/v1/prompt.md` 与原 `LEVEL2_PROMPT` 字符串完全相等（`diff` 为空）。

---

## 7. 风险与回退

- **风险 1**：import 路径调整破坏既有功能。**缓解**：每搬一个模块就跑一次 §6 的对应验收脚本；任何一步失败立刻定位修复。
- **风险 2**：`config/settings.py` 中的目录常量被其它代码硬依赖。**缓解**：先 grep 所有引用再改名。
- **风险 3**：原 prompt 字符串中含反引号 / 引号被 markdown 误解析。**缓解**:用 `prompt.md` 纯文本读取（loader 返回 file 原始字节解码字符串），不走 markdown 渲染。
- **回退**：本次重构在 git 上单独成提交序列，任意一步失败可 `git reset`。
