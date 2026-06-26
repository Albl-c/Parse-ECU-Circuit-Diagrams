# Prompt 精炼闭环 — 顶层架构设计

> 状态：待用户审阅
> 关联：
> - `docs/superpowers/specs/2026-05-19-evaluator-design.md`（loader + scorer 的更细规划，本 spec 沿用其 normalize 思路）
> - `docs/superpowers/specs/2026-05-22-prompt-v2-design.md`（prompt v2 的 schema，是本闭环验证的第一个非 v1 版本）

---

## 1. 范围与目标

**做什么**：搭一条从"prompt 版本"到"F1 评分"再到"下一版 prompt 草稿"的闭环管线，让 prompt 精炼有数据支撑、可重复、可对比。

**为什么**：当前 prompt 优化靠手工对 markdown 表，没有量化指标，也没有按版本组织的产物。要做到"换 prompt → 重跑 → 看分数 → 让 Claude 提改进"这个循环可以一条命令走完。

**不做什么**：
- 不让 refiner 自动覆盖 prompt 文件（草稿走 `refiner/drafts/`，人工 review 后才落地）
- 不改 `l2_tester.runner` / `analyzer.py` 内部（只在外层做路径包装）
- 不动 `pdf_processor/converter.py`（共享代码）
- 不引入 React/Vue 前端（数据量小，vanilla JS 够用）
- 不做 prompt 自动 A/B 路由（按 `--prompt vN` 显式切换）

---

## 2. 顶层架构

四个组件 + 一条数据流。

```
ground_truth/source.xlsx ──► loader ──► ground_truth/N.json (每图一份, canonical 列名)
                                            │
prompts/vN/{prompt.md, meta.yaml}            │
        │                                    │
        ▼                                    ▼
   l2_tester.runner ──► result/vN/{run_id}/raw.json
                                            │
                                            ▼
                              scorer (读 raw + meta + GT)
                                            │
                                            ▼
                          result/vN/{run_id}/eval.json
                                            │
                              ┌─────────────┴─────────────┐
                              ▼                           ▼
                  frontend (Flask, 浏览器对比)   refiner (Claude API)
                                                          │
                                                          ▼
                                          refiner/drafts/v(N+1).prompt.md
                                          (人工 review 后落地为 prompts/v(N+1)/)
```

组件职责：

| 组件 | 职责 | 触发 |
|------|------|------|
| **loader** | `source.xlsx` 11 sheet → 11 份 `ground_truth/N.json`，列名规范化为 canonical | 一次性 / GT 变更时 |
| **runner**（已有，包一层） | 跑模型推理，产出 `raw.json` | 每次 `loop run` |
| **scorer** | 读 raw + 当前 prompt 的 `meta.yaml` 字段映射 + GT → 行级匹配 + F1 → `eval.json` | 每次 `loop score` |
| **frontend** | 本地 Flask，按 (version, run) 双层导航，每图三栏（图 / predicted / gt）展示 diff | `loop serve` |
| **refiner** | Claude API 读 `eval.json` + 当前 prompt → 写下一版 prompt 草稿 | `loop refine` |

**关键架构原则**：scorer / frontend / refiner 都不感知 prompt 内部字段差异，全靠 `prompts/vN/meta.yaml` 的 `output_schema` 字段映射做规范化。新版 prompt 改字段名 → 只动 yaml，不动代码。

---

## 3. 目录布局

Round 模型 = **version + run** 双层。version 是 prompt 版本（v1 / v2 / ...），run 是同 version 下一次具体跑（时间戳）。

```
prompts/
  v1/
    prompt.md
    meta.yaml          ← 含 output_schema 字段映射 + 版本元数据
  v2/
    prompt.md
    meta.yaml
ground_truth/
  source.xlsx          ← 已就位（11 sheet，列名 ECU_Type/Interface/Device_Type/Connector/Index）
  1.json               ← loader 产出，固定 canonical 列名
  ...
  11.json
pdf_processor/archived/
  1_*.pdf + 1_*.png    ← 已转好 11 对（convert_archived.py 完成）
  ...
result/
  v1/
    20260522_015415/   ← run_id = 时间戳
      raw.json
      eval.json
      runner.log
    20260523_090000/   ← 同 v1 多跑允许（重测 / 采样）
      ...
  v2/
    20260524_103000/
      raw.json
      eval.json
refiner/
  drafts/
    v3.prompt.md       ← refiner 输出，待人工 review → 落地为 prompts/v3/
  instruction.md       ← 给 Claude 的元指令模板
loop/                  ← CLI 入口包
  __main__.py
  run.py
  paths.py
scorer/
  score.py
  match.py
frontend/
  app.py
  templates/index.html
  static/
```

历史目录 `result/time_0/` `time3/` `time4/` 保留为快照，不迁移、新链路不写入。

---

## 4. 数据契约

### 4.1 `prompts/vN/meta.yaml`

```yaml
version: v2
base: v1                         # 继承自哪一版（refiner 生成时填）
description: "device_type 重命名 + Connector 含针号"
prompt_sha: abc123def            # prompt.md 的 SHA，scorer 写入 eval.json 用于追溯

output_schema:
  # 模型 raw 字段 → canonical 列名（与 GT 对齐）
  ecu_type: ECU_Type
  interface: Interface
  device_type: Device_Type       # v1 是 connected_device
  connector: Connector
  index: Index

normalize:                       # 比对前的规范化策略
  trim: true                     # 两端空白
  collapse_ws: true              # 多空白合一
  strip_parens: false            # 是否丢弃括号内容（v1 评分时建议 true 减少 FN）
  case_insensitive: true

changes:                         # 仅文档用途，scorer 不读
  - "device_type 替换 connected_device"
  - "Connector 形如 X304_7_8（含针号）"
```

`output_schema` 是 scorer 唯一需要知道的"prompt 差异点"。

### 4.2 `ground_truth/N.json`

loader 从 `source.xlsx` 第 N 个 sheet 提取，列名规范化（去 `\n`、trim、空 cell → `""`）：

```json
{
  "image": "1_xxx.png",
  "sheet": "1",
  "rows": [
    {
      "ECU_Type": "DCU",
      "Interface": "Heater",
      "Device_Type": "Hygiene icon light(12V)",
      "Connector": "X304_7_8",
      "Index": ""
    }
  ]
}
```

`image` 字段通过 `pdf_processor/archived/{N}_*.png` glob 解析（每个 sheet 必须能解到唯一 PNG，否则报错）。

### 4.3 `result/vN/{run_id}/raw.json`

直接沿用 `l2_tester.runner` 现有输出结构（list-of-dict），不改 runner：

```json
[
  {
    "image": "1_xxx.png",
    "prompt_version": "v2",
    "elapsed": 312.7,
    "overall_success": true,
    "parsed_data": {
      "interfaces": [
        {"ecu_type": "DCU", "interface": "Heater", "device_type": "...", "connector": "X304_7_8", "index": ""}
      ],
      "notes": "..."
    }
  }
]
```

### 4.4 `result/vN/{run_id}/eval.json`（scorer 产出，frontend + refiner 共吃）

```json
{
  "prompt_version": "v2",
  "run_id": "20260522_103000",
  "prompt_sha": "abc123def",
  "n_images": 11,
  "overall": {
    "precision": 0.84,
    "recall": 0.78,
    "f1": 0.81,
    "tp": 92, "fp": 18, "fn": 26
  },
  "images": [
    {
      "image": "1_xxx.png",
      "elapsed": 312.7,
      "success": true,
      "scores": {"precision": 0.90, "recall": 0.85, "f1": 0.87, "tp": 35, "fp": 4, "fn": 6},
      "predicted_rows": [ /* 已按 output_schema 映射成 canonical 列名 */ ],
      "gt_rows":        [ /* 来自 ground_truth/N.json */ ],
      "diff": {
        "tp": [ {"row": {...}, "matched_gt_idx": 3} ],
        "fp": [ {"row": {...}, "reason": "no GT match"} ],
        "fn": [ {"row": {...}, "missed_by_model": true} ]
      },
      "notes": "模型自带的备注"
    }
  ]
}
```

**匹配策略**（scorer/match.py 实现）：

- 行级 exact-match，键 = 5 个 canonical 字段经 `normalize` 处理后的拼接
- 同图内若 GT 行重复，按出现顺序一对一消费（贪心匹配）
- normalize 由 meta.yaml 控制，便于不同版本试不同松紧度

---

## 5. CLI 编排

统一入口 `python -m loop`，子命令：

```
loop run    --prompt v2 [--only 1,3,5]   # 调 l2_tester.runner，写 result/v2/{ts}/raw.json + runner.log
                                         # --only 跑指定 sheet ID 子集（默认全跑）
loop score  --prompt v2 [--run <ts>]     # 默认取该 version 最新 run
loop round  --prompt v2 [--only 1,3,5]   # run + score 一气呵成（最常用）
loop serve  [--port 5000]                # 起 Flask，浏览器进入
loop refine --prompt v2 [--run <ts>] [--model sonnet|opus]
                                         # Claude API → refiner/drafts/v{N+1}.prompt.md
loop gt-build                            # 一次性把 source.xlsx → ground_truth/*.json
```

约定：

- `--prompt` 不传时取 `prompts/` 下字典序最大版本
- `--run` 不传时取该 version 最新 run_id
- `run_id` 一律 `YYYYMMDD_HHMMSS`
- 所有命令幂等（重跑同 run 覆盖 eval.json，不动 raw.json）

### 5.1 Prompt 切换机制

切换 prompt 版本 = 改 `--prompt` 参数。每个组件通过共享的 `prompts/loader.py`（已存在）解析该参数到磁盘文件，没有运行时配置、没有环境变量、没有全局开关。

**已就位**（`prompts/loader.py`）：

```python
load_prompt(version)   # → prompts/<version>/prompt.md 文本
load_meta(version)     # → prompts/<version>/meta.yaml dict
list_versions()        # → 字典序排好的所有版本目录名
```

**单次 `loop round --prompt v2` 的切换路径**：

```
用户 CLI
  │ --prompt v2
  ▼
loop/__main__.py            ── 解析 --prompt，往下透传 version 字符串
  │
  ├──► loop/run.py
  │       │
  │       ▼
  │     l2_tester.runner.run(images, prompt_version="v2")
  │       │
  │       ▼
  │     prompts.loader.load_prompt("v2")   ← 读 prompts/v2/prompt.md
  │       │
  │       ▼
  │     L2Analyzer(prompt=…).analyze(image)
  │       │
  │       ▼
  │     result/results_v2_{ts}.json  ── wrapper 后挪到 result/v2/{ts}/raw.json
  │
  └──► scorer/score.py(version="v2", run=ts)
          │
          ▼
        prompts.loader.load_meta("v2")     ← 读 prompts/v2/meta.yaml（含 output_schema + normalize）
          │
          ▼
        rename_keys(raw["interfaces"], output_schema)   ← raw 字段 → canonical
          │
          ▼
        match.compare(predicted_canonical, gt_rows, normalize)
          │
          ▼
        result/v2/{ts}/eval.json   ── 写入时含 prompt_version + prompt_sha
```

**Frontend 切换**：浏览器侧不传 version 参数，前端启动时通过 `list_versions()` + 扫描 `result/v*/` 拿到所有 (version, run) 二元组，sidebar 让用户点选。点哪个就请求 `/api/eval/<v>/<run>` 加载对应 `eval.json`。**完全消费成品**，不再触碰 `prompts/`。

**Refiner 切换**：`loop refine --prompt v2` 时

1. `load_prompt("v2")` → 当前 prompt 全文
2. `load_meta("v2")` → schema + base 版本号
3. 读最新（或指定）`result/v2/{ts}/eval.json`
4. 喂给 Claude → 输出 `refiner/drafts/v{N+1}.prompt.md`（N+1 取 `max(list_versions())` + 1）
5. **不写 meta.yaml**：版本号 / output_schema / changes 由人工 review 时填，避免 LLM 改字段名导致 scorer 静默失配

**新版 prompt 落地流程**（人工动作，CLI 不自动）：

```
refiner/drafts/v3.prompt.md          ← refiner 输出
        │  人工 review + 复制
        ▼
prompts/v3/prompt.md
prompts/v3/meta.yaml                 ← 人工写：output_schema / base: v2 / changes
        │
        ▼
loop round --prompt v3               ← 新一轮闭环
```

**版本兼容**：v1 当前已有 `meta.yaml`（含 `name / date / base / author / notes / changes`），但缺 `output_schema` 和 `normalize` 两个字段——scorer 必读。本 spec 把"补全 `prompts/v1/meta.yaml`"列为前置任务（§6 清单），追加：

```yaml
output_schema:
  ecu_type: ECU_Type
  interface: Interface
  connected_device: Device_Type   # v1 字段名
  connector: Connector
  index: Index
normalize:
  trim: true
  collapse_ws: true
  strip_parens: true              # v1 输出常带括号附注，松一点
  case_insensitive: true
```

---

## 6. 模块文件清单

| 文件 | 类型 | 职责 |
|------|------|------|
| `loop/__main__.py` | 新增 | argparse 子命令分发 |
| `loop/run.py` | 新增 | 包 `l2_tester.runner`，跑完后把产物挪到 `result/vN/{ts}/raw.json` |
| `loop/paths.py` | 新增 | `result_dir(version, run)` / `latest_run(version)` 等路径工具 |
| `ground_truth/loader.py` | 新增 | xlsx → `ground_truth/N.json`（含 norm()） |
| `scorer/score.py` | 新增 | 读 raw + meta.yaml + GT → F1 + diff → `eval.json` |
| `scorer/match.py` | 新增 | normalize + 行匹配算法 |
| `frontend/app.py` | 新增 | Flask；`/`、`/api/runs`、`/api/eval/<v>/<run>`、`/img/<name>` |
| `frontend/templates/index.html` | 新增 | 两层导航（version → run），每图三栏：图 / predicted / gt + diff 标色 |
| `frontend/static/` | 新增 | 极简 CSS + vanilla JS |
| `refiner/refine.py` | 新增 | Anthropic SDK，读 prompt.md + meta.yaml + eval.json → 写草稿 |
| `refiner/instruction.md` | 新增 | 给 Claude 的元指令模板 |
| `prompts/v1/meta.yaml` | 改 | 已有基本元数据，追加 `output_schema`（含 `connected_device → Device_Type`）和 `normalize` 块 |

**不动的现有文件**：`l2_tester/runner.py`、`l2_tester/analyzer.py`、`prompts/v1/prompt.md`、`pdf_processor/converter.py`、`pdf_processor/convert_archived.py`。

### 6.1 模型 / SDK 选择

- Refiner：`anthropic` SDK，默认 `claude-sonnet-4-6`，`--model opus` 切 `claude-opus-4-7`
- API key 从 `ANTHROPIC_API_KEY` 环境变量读
- 不流式（refiner 一次性产出 prompt 草稿）

### 6.2 前端形态

- 左侧 sidebar：version 列表 → 展开 run 列表 → 点开右侧载入 eval.json
- 右侧顶部：overall F1 / P / R 大字
- 右侧主体：每图一个 collapsible 卡片，含
  - PNG 缩略图（懒加载）
  - 两栏表：predicted vs gt，TP 绿 / FP 红 / FN 灰
  - 折叠的原始 notes
- Flask + Jinja2 + vanilla JS + fetch，不上构建链

---

## 7. 风险

| 风险 | 缓解 |
|------|------|
| F1 exact-match 太严，prompt 文字微差就 FN | `meta.yaml.normalize` 给开关（strip_parens / case_insensitive 等），不同版本试不同松紧度 |
| 11 张图全跑 ~50 分钟（test1.png 312s × 11） | `loop run --only 1,3,5` 支持子集；refiner 只看子集也能给建议 |
| refiner 输出格式可能跑偏（漏字段、夹解释文本） | refiner 输出走"草稿"路径，人工 review 才落地；草稿头部嵌 sha 链回 eval.json |
| `l2_tester.runner` 写死输出到 `result/`，run.py wrapper 要么改 runner 要么后挪文件 | 后挪：runner 跑完后 wrapper 把 `result/results_{v}_{ts}.json` mv 进 `result/v{N}/{ts}/raw.json`，不动 runner 内部 |
| 双层目录 (version, run) 导致旧 `time3/` `time4/` 不一致 | 保留为历史，不迁移；新链路只看 `result/v*/`；README 注明 |
| Excel sheet ID 与 PNG 文件名 N 前缀的对应靠 glob | loader 加显式校验：每个 sheet 必须解到唯一 `{N}_*.png`，缺/多则报错 |
| 与 prompt-v2-design.md 的 analyzer 改动重叠 | analyzer 改动属于 prompt-v2 独立工作流（field 校验），本 spec 的 scorer 在更外层做 canonical 映射，两者不冲突；v2 真上线时 analyzer 校验先把关，scorer 再算 F1 |

---

## 8. 验收

1. `python -m loop gt-build` → 生成 11 份 `ground_truth/*.json`，每份 `rows` 非空、列名 canonical
2. `python -m loop round --prompt v1` → `result/v1/{ts}/{raw,eval}.json` 都有，overall F1 数字合理（非 0、非 1）
3. `python -m loop serve` → 浏览器进入，左侧能看到 v1 一个 run，点开 11 张图全展示，diff 着色正确
4. `python -m loop refine --prompt v1` → `refiner/drafts/v2.prompt.md` 出现，内容含具体修改建议（针对 FP/FN 行）
5. 人工把 draft 落地为 `prompts/v2/prompt.md` + 写 `meta.yaml`，重跑 `loop round --prompt v2`，前端能并列看 v1 / v2 的 F1
6. 同一 version 跑两次（两个 run_id）→ 前端两个 run 都可点开，互不污染

---

## 9. 与既有 spec 的关系

- **`2026-05-19-evaluator-design.md`**：本 spec 的 loader + scorer 是其轻量化复刻。该 spec 的细节（norm() 策略、xlsx 解析）此处直接复用；本 spec 在其上补了 prompt 版本维度、CLI 编排、frontend、refiner 三块。
- **`2026-05-22-prompt-v2-design.md`**：是本闭环要验证的"第一个非 v1 prompt"。v2 spec 的 analyzer 字段校验属于 runner 内的事，本 spec 的 scorer 在外层做 canonical 映射，互不冲突。
- **`2026-05-19-l2-refactor-design.md`**：refactor 已部分落地（`l2_tester/runner.py` 现状），本 spec 不再触碰 runner 内部。
