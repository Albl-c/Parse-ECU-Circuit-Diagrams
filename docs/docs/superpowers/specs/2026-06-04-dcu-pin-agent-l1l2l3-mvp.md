# DCU Wiring Extraction Agent Pipeline MVP (L1/L2/L3/L4)

> 目标：最快验证"L1 确定性 + L2 规则路由 + L3 LLM agent 兜底"分层链路在 DCU 接线图提取任务上的整体成功率，且框架可在测试过程中持续补充规则与工具。

## 1. 背景

`cl/docs/dcu_wiring_extract/batch_extract.py` 已实现"PyMuPDF 矢量 BFS + 单次 Opus 4.7"的 baseline，11 PDF × 4 接口（X304/X305/X309/X310）= 220 pin 跑通。对照 `out/all_interfaces_comparison.md` 与 `test/ground_truth/truth_table/`：

| 类别 | 数量 | 占比 |
|---|---:|---:|
| match | 52 | 21% |
| diff_value | 38 | 16% |
| test_missed | 79 | 33% |
| test_extra | 22 | 9% |
| both_empty | 52 | 21% |

**baseline 命中率 = 52 / 90 = 57.8%**

主要失败模式：
- **test_missed (79)**：矢量 BFS 走不到，直接放弃（X309 系列尤甚）
- **diff_value (38)**：识别名包含自身 X-code，如 `Heater *2 (X305)` 而非 `Double Flap Heater (12V, 2W)`
- **test_extra (22)**：X310_1/X310_2 系统性误报

baseline 的局限：固定 pipeline、单次问 Opus、失败无回路、需要外部指定 interfaces，无法自主发现工作单。

## 2. 范围

**In**：
- 单 PDF → 多条 JSON record 的端到端 agent 链路
- **L0 自动发现**：从 PDF 自动识别 DCU 上所有"非 D_Bus 且有外部接线"的 interface 及其 pin 列表（按 prompt v13 规则编号）
- **L1/L2/L3/L4**：对每个待处理 pin，依次走"确定性 baseline → 规则评估 → LLM agent 兜底 → 持久化"
- 沿用 prompt v13 字段：`ecu_type / interface / device_type / connector / index`
- 11 PDF 全量回归（每 PDF 跑完所有发现到的非 D_Bus pin），对照 GT 出报告

**Out**：
- 真人工 review UI
- ECU 不是 DCU 的图
- D_Bus interface（按 prompt v13 明确排除）
- 跨 PDF / 跨 connector 一致性约束
- baseline `batch_extract.py` 本身的修改（保留作对照组）

## 3. 输入输出契约

**输入**
```python
run_pipeline(pdf_path: str) -> PipelineResult
```

**输出 JSON record（每 pin 一行 → summary.csv；全量 → output.json）**

完全照 prompt v13 字段：
```json
{
  "ecu_type": "DCU",
  "interface": "Illumination",
  "device_type": "Hygiene icon light (350mA, 1W)",
  "connector": "X304_7",
  "index": ""
}
```
- 只输出**有外部接线**的 pin（空 pin 不进 output.json，但进 trace 以便分析）
- `interface` 由 L0 discovery 阶段从 DCU 内部标注提取
- `index` 始终为 `""`（占位）

**完整 trace.json（每 pin 一份）**
```json
{
  "pdf": "10_..._CD_A11",
  "pin_id": "X305_3",
  "interface": "Heater",
  "l0_discovery": {
    "interface_label_source": "pdf_text_span",
    "pin_number_anchor": [x, y],
    "pin_number_rule_applied": "pin labeled '1' at top of left-edge connector → numbering downward"
  },
  "l1": {
    "result": {...},
    "metrics": {
      "start_degree": 1,
      "endpoint_xy": [x, y],
      "endpoint_kind": "dead_end",
      "path_length_pt": 412.5,
      "opus_confidence": "high"
    },
    "artifacts": ["crops/x305_3_anchor.png"]
  },
  "l2": {
    "triggered_rules": ["R2_endpoint_contains_xcode"],
    "escalated": true
  },
  "l3": {
    "turns": [
      {"tool": "recrop", "args": {...}, "result": {...}},
      {"tool": "ask_opus_again", "args": {...}, "result": {...}},
      {"tool": "mark_connected", "args": {"device_type": "...", "reason": "..."}}
    ],
    "total_tokens": 12450,
    "total_seconds": 18.2,
    "budget_breach": false
  },
  "final_verdict": {
    "device_type": "Double Flap Heater (12V, 2W)",
    "source": "l3"
  }
}
```

## 4. 架构

```
input (pdf)
   ↓
[L0] AutoDiscovery   ── 一次性，遍 PDF 全图
   - locate_dcu               找 ECU 框（右上方矩形 + "DCU" 文本）
   - find_interface_labels    在 DCU 内壁找文字标签 (Heater / Illumination / Ext. door sensor ...)
   - filter_non_dbus          排除标签含 "D_Bus" / "D-Bus" / "DBus" 的接口
   - resolve_pin_groups       每个 interface 找对应 pin 组（X-code 列）
   - number_pins              对每组按 v13 规则编号（pin 标注 "1" 锚点 + 远离方向 +1）
   - filter_has_external_wire 矢量层先粗筛：起点度数 >0 入候选
   ↓ 产出: List[(interface_name, connector, pin_label, anchor_xy)]
   ↓
   for each pin in worklist:
       ↓
   [L1] DeterministicPipeline   (基于 batch_extract 三段，包含必修 bug fix —— 见 §4.2)
       - vector_trace        BFS 找对端 pin / 终点（含 'c' 弧形 + dead-end 终止）
       - crop_with_anchor    PDF→PNG 裁图 + 红圆十字
       - ask_opus            一次性 vision 调用
       ↓ L1Result { device_type, metrics, artifacts }
       ↓
   [L2] RuleEngine
       - 遍 RULES_REGISTRY；任一返回非 None → escalate
       ↓
       ├── 不升级 → final_verdict.source="l1" → L4
       └── 升级 → L3
       ↓
   [L3] LLMAgent (Anthropic SDK tool_use loop)
       - system prompt: 任务描述 + interface 名 + L1 metrics + 触发规则与理由
       - tools = TOOLS_REGISTRY 全部
       - while: assistant 返回 tool_use → execute → append tool_result
       - 终止: 调用 mark_connected/mark_empty | 超预算 → 强制 mark_empty(reason="budget_exceeded")
       ↓
   [L4] Persistence
       - 追加 row → out/<run>/summary.csv
       - 写 out/<run>/trace/<pdf_stem>__<pin_id>.json
       - 中间裁图 → out/<run>/artifacts/<pdf_stem>/<pin_id>/*.png

最后:
   - 聚合 worklist 所有非空 verdict → out/<run>/<pdf_stem>.json (整 PDF 一份)
```

### 4.1 L0 自动发现细节

**locate_dcu**：在每页找最大文本框含 "DCU" 字串、矩形 stroke 包裹的区域。

**find_interface_labels**：在 DCU 矩形内壁（紧贴 stroke 的内侧带状区域）抓所有文本 span，归类为 interface 标签（如 `Heater`、`Illumination`、`Ext. door sensor`、`D_Bus`...）。

**filter_non_dbus**：标签 case-insensitive 包含 `d_bus` / `d-bus` / `dbus` 全部跳过。

**resolve_pin_groups**：interface 标签下方/旁边最近的一列黄色 pin 多边形 = 该 interface 的 pin 组；记录其外面紧挨的 X-code 文本（如 `X304`）作为 connector 名。

**number_pins**（核心，照 prompt v13 §"组内 pin 脚编号规则"）：
1. 在 pin 组里找标注内文本 = `"1"` 的 pin，确定为 pin 1
2. 若所有 pin 标签都不是 `"1"`（罕见情况）：左侧 pin 组取**最上**那个为 pin 1；底侧 pin 组取**最左**那个为 pin 1
3. 沿"远离 pin 1"的方向，相邻 pin 序号 +1，**未接线 pin 也计数**
4. 输出 pin_label 形如 `X304_3`

**filter_has_external_wire**：对每个编号好的 pin，矢量层 BFS 起点度数 ≥1 → 入 worklist；度数 0 → 标 "L0_empty"，进 trace 但不进 worklist（不消耗 L1/L2/L3 token）。

> L0 失败模式（首版不解决，进 trace 占位）：
> - DCU 框识别错 / 多个候选 → 用第一个，trace 标 `l0_warning="multiple_dcu_candidates"`
> - 找不到 pin 1 标注 → 回落到 §4.1.2 规则
> - 整张 PDF 没识别出任何 interface → 输出空 output.json + error

### 4.2 L1 baseline 必修 bug（相对 batch_extract.py）

新 pipeline 的 `l1_baseline.py` 不是简单复制 `batch_extract.py`，必须修以下两个已确认的拓扑构图 bug。这两个 bug 是 baseline 79 个 `test_missed` 的主要来源：

**Bug 1：BFS 忽略 `'c'` (bezier curve) 路径段，导致弧形跨线桥不通**

实测 PDF `1_..._4D_A11.pdf` 路径类型分布：`'l'` 2206 / `'c'` **1182** / `'re'` 194 / `'qu'` 1。`batch_extract.py:117-124` 只把 `it[0]=='l'` 并进 graph，**全 PDF 32% 几何信息被吞**。

典型失败模式（实测坐标，PNG (3613,1503) 周边）：
```
'l'  (689.4, 362.2) → (864.6, 362.2)         ← 左半 line（pin 出口侧）
'c'  (864.6, 362.2) → ... → (866.9, 359.8)   ← 上桥弧
'c'  (866.9, 359.8) → ... → (869.3, 362.2)   ← 下桥弧
'l'  (869.3, 362.2) → (1023.8, 362.2)        ← 右半 line（device 侧）
```
物理上是一根连续导线（跨过另一条线的"桥"），baseline BFS 看到两段断线，永远走不通。

**修法**：`build_pins_and_graph` 把 `'c'` 也并进 graph，用首尾两点（`it[1]` 和 `it[4]`）连边，**中间控制点忽略**——拓扑层面只关心首尾。`'qu'` (quad) 数量极少（1），可不处理或同等首尾并边。`'re'` (rectangle) 当前作为 pin 形状已处理，作为路径段时不参与连接（保持现状）。

```python
# pipeline/core/vector_trace.py 节选（伪码）
for it in d["items"]:
    if it[0] == "l":
        a, b = _snap(it[1]), _snap(it[2])
    elif it[0] == "c":
        a, b = _snap(it[1]), _snap(it[4])   # 跳过 it[2], it[3] 控制点
    else:
        continue
    if a == b: continue
    graph[a].add(b)
    graph[b].add(a)
```

**Bug 2：BFS 仅在走到另一 pin 时终止，进 device 内部就报 empty**

`batch_extract.py:143-144`：
```python
if nb in pin_wire_nodes and pin_wire_nodes[nb] is not pn:
    return pin_wire_nodes[nb], new_path
```
只在 BFS 走到 yellow pin 时返回。导线若走到嵌入栅格 device 图标的边缘（device 图标在 PDF 矢量层没有进一步延伸），BFS 死循环结束后 `return None, None` → 标 empty。但其实导线**已经走到了 device**，只是终点不是 pin 而已。

**修法**：增加第二种终止条件——BFS 出队节点若**邻居全已访问过且都不是 pin**（即 dead-end）→ 把该节点坐标返回为 endpoint，标 `endpoint_kind="dead_end"`。下游 crop+Opus 继续工作（在该坐标周围裁图让 Opus 看 device）。

```python
# pipeline/core/vector_trace.py 节选（伪码）
while q:
    node, path = q.popleft()
    fresh_nbs = [nb for nb in graph.get(node, ()) if nb not in visited]
    for nb in fresh_nbs:
        visited.add(nb)
        new_path = path + [nb]
        if nb in pin_wire_nodes and pin_wire_nodes[nb] is not pn:
            return Endpoint(kind="pin", pin=pin_wire_nodes[nb],
                            xy=nb, path=new_path)
        q.append((nb, new_path))
    # 新增: dead-end 检测
    if not fresh_nbs and not any(n in pin_wire_nodes for n in graph.get(node, ())):
        # node 是一条线的尽头，且不是 pin —— 当作 device-side endpoint
        return Endpoint(kind="dead_end", pin=None, xy=node, path=path)
return Endpoint(kind="none", pin=None, xy=None, path=None)
```

注：dead-end 判定要在**整个 BFS 出队循环**而不是单节点判定——避免把一个还未走到的分叉错当 dead-end。实现时记录 BFS 队列的最深节点，全部走完仍无 pin 命中时，把最深的非 pin 节点作为 endpoint。

**Metric 字段相应增加**：`endpoint_kind ∈ {pin, dead_end, none}`，规则引擎 R1 用这个字段决定是否升级。

### 4.3 注册表（可插拔的核心）

规则注册：
```python
# pipeline/rules/r1_bfs_dead.py
from pipeline.registry import register_rule

@register_rule(id="R1_bfs_dead", description="BFS 起点度数 0 或完全无终点")
def trigger(l1: L1Result) -> Optional[str]:
    if l1.metrics["start_degree"] == 0:
        return "start_degree=0"
    if l1.metrics["endpoint_kind"] == "none":
        return "endpoint_kind=none (无任何终点)"
    return None
```

工具注册：
```python
# pipeline/tools/recrop.py
from pipeline.registry import register_tool

@register_tool(
    name="recrop",
    description="重裁 PDF 区域。当现有裁图不清晰或裁错位置时使用。",
    input_schema={
        "type": "object",
        "properties": {
            "center_xy": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2},
            "padding": {"type": "integer", "minimum": 100, "maximum": 1500},
            "purpose": {"type": "string"}
        },
        "required": ["center_xy", "padding"]
    }
)
def execute(args, ctx) -> dict: ...
```

主流程：
- L2: `for rule in RULES_REGISTRY: if rule.trigger(l1): escalate(...)`
- L3: `tools=[t.anthropic_schema() for t in TOOLS_REGISTRY.values()]`

加规则/工具 = 加一个文件 + 自动 import；不动主流程。

### 4.4 L3 Agent loop

```python
def run_l3(pin_id, interface_name, l1_result, triggered_rules, ctx) -> Verdict:
    messages = [{"role": "user", "content": build_initial_prompt(
        pin_id, interface_name, l1_result, triggered_rules)}]
    turns, total_tokens = 0, 0
    while turns < 8 and total_tokens < 30_000:
        resp = anthropic.messages.create(
            model="claude-opus-4-7",
            max_tokens=4096,
            tools=[t.anthropic_schema() for t in TOOLS_REGISTRY.values()],
            messages=messages,
        )
        total_tokens += resp.usage.input_tokens + resp.usage.output_tokens
        messages.append({"role": "assistant", "content": resp.content})
        for block in resp.content:
            if block.type == "tool_use" and block.name in ("mark_connected", "mark_empty"):
                return Verdict(source="l3", **block.input)
        tool_results = []
        for block in resp.content:
            if block.type == "tool_use":
                result = TOOLS_REGISTRY[block.name].execute(block.input, ctx)
                tool_results.append({"type": "tool_result", "tool_use_id": block.id,
                                      "content": json.dumps(result)})
        if tool_results:
            messages.append({"role": "user", "content": tool_results})
        turns += 1
    return Verdict(source="budget_fallback", device_type=None, reason="budget_exceeded")
```

注：`claude-opus-4-7` 走 litellm 代理，不传 `temperature`（参见 [[project-cl-claude-api]]）。

## 5. 首版种子（最小够用，跑过几个 PDF 后再扩）

### 5.1 L2 规则（3 条）

| ID | 触发 | 拦截 |
|---|---|---|
| R1_bfs_dead | `start_degree==0` 或 `endpoint_kind=="none"` | test_missed |
| R1b_endpoint_not_pin | `endpoint_kind=="dead_end"`（走到 device 内部而非 pin） | 不影响 Opus 工作，但触发 agent 复核裁图选区 |
| R2_endpoint_contains_xcode | `endpoint_device` 匹配 `r'X\d{3}'` | diff_value |

### 5.2 L3 工具（4 个）

| name | 用途 | 是否终止 |
|---|---|---|
| recrop | 重裁 PDF 任意区域 | 否 |
| ask_opus_again | 对指定裁图重新提问 Opus | 否 |
| mark_connected | 终止：判定连接，写 device_type + reason | 是 |
| mark_empty | 终止：判定为空，写 reason | 是 |

故意不放进首版（等真跑遇到再加）：`bfs_visualize`、`recheck_vector`、`list_text_in_region`、`get_all_x_codes_on_page`、`flag_for_human`、`reread_interface_label`。

### 5.3 预算

- 单 pin ≤ 8 turn
- 单 pin ≤ 30k token
- 超限 → `mark_empty(reason="budget_exceeded")`，trace 标 `budget_breach=true`

## 6. 目录布局

新代码全部在 `cl/dcu_wiring_extract/pipeline/`（顶层，跟 `docs/` 平级；与旧 `docs/dcu_wiring_extract/batch_extract.py` 隔离，后者作 baseline 保留）：

```
cl/
├── dcu_wiring_extract/
│   └── pipeline/                  # 本次新增
│       ├── __init__.py
│       ├── controller.py          # 主入口 run_pipeline(pdf_path)
│       ├── l0_discovery.py        # DCU 定位 + interface/pin 发现 + 编号
│       ├── l1_baseline.py         # 复用 batch_extract 的 vector/crop/opus 三段
│       ├── l2_engine.py           # 规则遍历
│       ├── l3_loop.py             # Anthropic tool_use loop
│       ├── l4_persist.py          # csv + trace.json + artifacts 落盘
│       ├── registry.py            # @register_rule / @register_tool
│       ├── prompts.py             # L3 system prompt 模板
│       ├── types.py               # L1Result / Verdict / Context dataclass
│       ├── core/                  # 从 batch_extract.py 复制并重整的底层工具
│       │   ├── vector_trace.py
│       │   ├── pdf_png_crop.py
│       │   └── ask_opus.py
│       ├── rules/
│       │   ├── __init__.py        # auto-import 所有 r*_*.py 触发注册
│       │   ├── r1_bfs_dead.py
│       │   ├── r1b_endpoint_not_pin.py
│       │   └── r2_endpoint_contains_xcode.py
│       ├── tools/
│       │   ├── __init__.py        # auto-import
│       │   ├── recrop.py
│       │   ├── ask_opus_again.py
│       │   ├── mark_connected.py
│       │   └── mark_empty.py
│       └── eval/
│           ├── run_all.py         # 跑全部 PDF
│           └── compare_to_truth.py # 输出 agent_v1_vs_truth.md
└── docs/dcu_wiring_extract/       # 旧的 baseline，不改不删
```

## 7. 评测方法

- 输出目录：`out/agent_v1_run/`
- 跑法：
  ```bash
  source test/venv/bin/activate
  python -m dcu_wiring_extract.pipeline.eval.run_all \
    --pdf-dir test/pdfs/archived \
    --png-dir test/pdf_processor/archived \
    --out out/agent_v1_run/ \
    --concurrency 3
  ```
- 对比脚本沿用 `all_interfaces_comparison.md` 口径（match / diff_value / test_missed / test_extra / both_empty），但**键多一列 interface**（GT 与新输出都有 interface 字段，可作匹配条件）
- 报告：`out/agent_v1_vs_truth.md`
- 三组关键指标 vs baseline：
  - **device_type 命中率** match / (match + diff_value)
  - **test_missed 数**（R1+L3 是否补回）
  - **test_extra 数**（R2+L3 是否过滤掉假阳性）
  - **额外**：interface 命中率（GT vs L0 发现的 interface 名一致比例）
- **按规则分桶**：trace.json 里 `triggered_rules` 拆开统计

## 8. 错误与边界

| 情况 | 处理 |
|---|---|
| L0 找不到 DCU 框 | 整 PDF skip，output 写 `error="no_dcu_found"` |
| L0 找不到任何非 D_Bus interface | output 写 `interfaces=[], error="no_interface_found"` |
| L0 pin 编号失败（无 "1" 标注且回落规则失败） | 单 interface skip，trace 标 `l0_warning="numbering_failed"` |
| L1 vector_trace crash | trace 标 `l1_error=...`，**直接进 L2**（让规则决定升级 L3，不要白白扔掉一个 pin） |
| L3 中工具 raise | exception 当 tool_result 喂回，agent 自主恢复 |
| Opus 调用失败（litellm 4xx/5xx） | 重试 1 次仍失败 → tool_result 写 error |

## 9. 不在本次范围（后续）

- L0 自身的规则路由（L0 失败也走规则→L3 修）
- interface 名一致性约束（同 PDF 内 X-code 跟 interface 关系）
- 跨 PDF 历史对比规则
- 多 PDF 并发优化（首版 concurrency=3）
- `index` 字段非空（v13 占位字段，规则未定义）

## 10. 验收

跑完一次 11 PDF 全量，能产出：

1. `out/agent_v1_run/summary.csv` —— N 行结果（N = 各 PDF 发现的非空 pin 之和）
2. `out/agent_v1_run/<pdf_stem>.json` —— 每 PDF 一份 v13 schema 的 interfaces 列表
3. `out/agent_v1_run/trace/*.json` —— 每 pin 完整决策链
4. `out/agent_v1_vs_truth.md` —— 跟 baseline 三组指标可对比
5. 按 R1/R2 触发分桶的修对率数字 —— 决定下轮补哪些规则/工具

**success 定义**：框架跑通、trace 完整可分析、能从 trace 里看出来下一步该补什么——绝对命中率超不超 baseline 不强求（但应不退步）。
