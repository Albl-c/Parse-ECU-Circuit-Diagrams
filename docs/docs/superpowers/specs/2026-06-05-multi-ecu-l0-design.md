# 多 ECU L0 发现 + 全字段对照

**日期：** 2026-06-05
**状态：** 已批准进入规划阶段
**涉及文件：** `dcu_wiring_extract/pipeline/l0_discovery.py`、`controller.py`、`l4_persist.py`、`types.py`、`eval/compare_to_truth.py`

## 1. 问题

`l0_discovery.discover()` 当前硬编码为单一 ECU 关键字（`"DCU"`）。MD70 P-fit 的 PDF 内含 **两** 个 ECU 框（DCU + PuMu），GT 也覆盖了两者。没有多 ECU 支持，pipeline 会静默丢弃所有 PuMu 引脚（MD70 大概每 PDF 4 个），并且 `compare_to_truth` 只比 `Device_Type`，错过 `ECU_Type` / `Index` 上的潜在偏差。

## 2. 目标

- L0 可发现属于一个可扩展关键字集合中任一 ECU 的引脚。
- 输出记录 ECU 在图上的 **显示文本**（如 `"PuMu (36W)"`、`"DCU"`），而不仅是关键字。
- `compare_to_truth` 在归一化（忽略空白和逗号）后，要求 **GT 的全部 5 个字段** 都相等（Interface、Connector 作为 key；ECU_Type、Device_Type、Index 作为 value）。
- Index 逻辑兼容两边的不同命名风格（`"1_MD70..."`、`"Sheet1"`、`"13_(2024-020)..."`）。
- 不破坏现有 MD90 评测（`strict_acc 100%`，169/169 —— 见 [[project_dcu_pin_agent_progress]]）。

## 3. 非目标

- PuMu 专有的几何（假定与 DCU 同；仅在 MD70 评测暴露结构性失败时再回看）。
- 报告中按 ECU 拆分准确率（主数字稳定后做小补丁）。
- 第三种 ECU —— 增加只需改一行 tuple，不预设插件钩子。

## 4. 设计

### 4.1 ECU 关键字集合

```python
# l0_discovery.py —— 模块级
ECU_KEYWORDS: tuple[str, ...] = ("DCU", "PuMu")
```

用 tuple 而非 set，保证输出 JSON 中的发现顺序确定。

### 4.2 框定位 —— 关键字参数化

`locate_dcu(page)` 改成 `locate_ecu_frame(page, ecu_keyword)`。算法不变：找包含关键字文本 bbox 的最小描边矩形，排除整页大框（保留现有 `page_area` 截断）。

兼容垫片（4 个测试文件 import 了 `locate_dcu`）：

```python
def locate_dcu(page):                           # 向后兼容
    return locate_ecu_frame(page, "DCU")
```

### 4.3 显示文本抽取

新增 `_extract_ecu_display_text(page, keyword, frame_rect) -> str`。模块级常量 `DISPLAY_TEXT_RADIUS_PT = 100.0` 控制搜索半径 —— 作为模块属性暴露，方便测试 monkey-patch。

```
1. 用 page.get_text("dict") 找包含 `keyword` 的 span；
   记录其 (font_name, font_size)。
2. 在所有 (font_name, font_size) 相同的其它 span 中：
   - 过滤出与关键字 span 中心欧氏距离 ≤ DISPLAY_TEXT_RADIUS_PT
     （默认 100pt）的
   - 过滤出文本匹配 ^\(.*\)$ 的
3. 若有命中，取距离最近的，返回
   f"{keyword} {bracket}"（如 "PuMu (36W)"）。
4. 否则原样返回 keyword（"DCU"）。
```

同字体过滤是关键的消歧器 —— ECU 框内的接口标签用的是另一种字体，所以紧挨某加热器标签的 `(12V, 2W)` 即使距离近也会被排除。

### 4.4 `discover()` 重写

```python
def discover(page, pdf_stem) -> list[PinTask]:
    pins, graph, pin_wire_nodes, non_wire_nodes = build_pins_and_graph(page)
    out: list[PinTask] = []
    for kw in ECU_KEYWORDS:
        rect = locate_ecu_frame(page, kw)
        if rect is None:
            continue
        display = _extract_ecu_display_text(page, kw, rect)
        out.extend(_discover_one_ecu(
            page, pdf_stem, kw, display, rect,
            pins, graph, pin_wire_nodes,
        ))
    return out
```

`build_pins_and_graph(page)` 每页只跑 **一次**（它是整页范围、不依赖框）。每个 ECU 的发现用自己的 rect 切同一份引脚列表。

`_discover_one_ecu(...)` 即现有的 `discover` 函数体，签名加两个入参 `ecu_kw`、`ecu_display`，并把它们盖到每个输出的 `PinTask` 上。

### 4.5 `PinTask` schema

新增两个字段：

```python
@dataclass
class PinTask:
    ...                       # 现有字段不变
    ecu_keyword: str          # 如 "DCU" —— 属 ECU_KEYWORDS
    ecu_display: str          # 如 "PuMu (36W)" —— 供下游输出
```

### 4.6 输出点

两处硬编码从字符串字面量改为 task 字段：

| 文件 | 行 | 改前 | 改后 |
|---|---|---|---|
| `l4_persist.py` | 78 | `"ecu_type": "DCU"` | `"ecu_type": task.ecu_display` |
| `controller.py` | 104 | `"ecu_type": "DCU", ...` | `"ecu_type": t.ecu_display, ...` |

### 4.7 `compare_to_truth.py` —— 全字段、归一化

#### 归一化

```python
_NORM_RE = re.compile(r"[\s,]+")
def _norm(s: str) -> str:
    return _NORM_RE.sub("", str(s or "").lower())
```

吃掉所有空格、换行、逗号；转小写。示例：

- `"PuMu \n(36W)"`             → `"pumu(36w)"`
- `"PuMu (36W)"`               → `"pumu(36w)"`
- `"Top Light -TL14\n(350mA, 3W)"` → `"toplight-tl14(350ma3w)"`
- `"Top Light -TL14 (350mA,3W)"`   → `"toplight-tl14(350ma3w)"`

#### Index 抽取（单函数，两边都用）

```python
_DIGIT_RE = re.compile(r"(\d+)")
def _to_index(stem: str) -> str:
    m = _DIGIT_RE.search(stem)
    return m.group(1) if m else stem
```

- pipeline 输出 stem `"1_MD70 P_Fit AdV_Concept"` → `"1"`
- pipeline 输出 stem `"13_(2024-020) MD90 P-Fit ..."` → `"13"`
- GT JSON stem `"Sheet1"` → `"1"`
- GT JSON stem `"1"` → `"1"`

两边都过 `_to_index`，按同一个 key 关联。原有 `_pdf_index` 删除（调用方切到 `_to_index`）。

#### Value schema

`_load_gt` 与 `_load_pipeline` 把 value 从字符串改成 dict：

```python
# value 现为 {"ECU_Type": str, "Device_Type": str, "Index": str}
# key 仍为 (Interface, Connector)
```

#### 比较

```python
# pl_val 和 gt_val 字段名一致（取 GT 的大小写：ECU_Type、Device_Type、
# Index）。_load_pipeline 把 pipeline JSON 中小写的 ecu_type/device_type/index
# 重映射成这种大小写。
fields = ("ECU_Type", "Device_Type", "Index")
matched = all(_norm(pl_val.get(f)) == _norm(gt_val.get(f)) for f in fields)
```

`_load_pipeline` 把 pipeline JSON 的 `ecu_type` / `device_type` / `index` 改写成 title-case key，让两边 dict 形状一致。

若 `matched` → `match`；否则 `diff_value`（报告里附带逐字段 diff，便于看清是哪一列偏了）。

key `(Interface, Connector)` **同样** 在关联前过 `_norm`，让 GT 行 `"Ext. door sensor "`（尾随空格）和 pipeline 行 `"Ext. door sensor"` 落在同一个 key：

```python
# _load_pipeline / _load_gt 内
key = (_norm(row["Interface"]), _norm(row["Connector"]))
```

## 5. 兼容性

- `locate_dcu` 保留为薄垫片 → 现有 4 个测试文件不改即可通过。
- Pipeline 输出 JSON 形状不变，仅 `ecu_type` 的值变成动态 —— 现有读取方（评测脚本、前端）继续可用。
- GT JSON 形状不变。本 spec 不动 `convert.py` —— 它继续按 sheet 名为 stem 各出一个文件（`Sheet1.json` 和 `1.json` 都合法；`_to_index` 都能归一化）。

## 6. 评测侧配套工作（不在 L0 spec 主体）

下面这些是 L0 改动之外的依赖项，是 MD70 跑出数字的前提：

1. **MD70 Excel sheet 改名** —— `Sheet1/2/3` → `1/2/3` 因为 `_to_index` 已 **无需** 改名。Excel 保持原样。
2. **MD70 PDF 加前缀** —— 用户已完成（`pdfs/MD70 P-fit/{1_,2_,3_}<原名>.pdf`）。
3. **执行顺序** —— 
   1. 用 `convert.py` 基于改名后的 PDF 重新生成 MD70 GT
   2. 对 3 个 MD70 PDF 跑 pipeline（PNG 在驱动内渲染，不走外部 `--png-dir`）
   3. 跑新的 `compare`，报告 per-PDF per-ECU 拆分

## 7. 测试

### 单元（新增）

- `locate_ecu_frame(page, "PuMu")` 在 `MD70 P_Fit AdV_Concept.pdf` 上返回面积 < 100k pt² 的 rect（即不是整页 rect）且包含 PuMu 文本。
- `_extract_ecu_display_text` 在所有 3 个 MD70 PDF 上对 PuMu 返回 `"PuMu (36W)"`、对 DCU 返回 `"DCU"`。
- `_to_index` 对等：`"1_foo"` → `"1"`、`"Sheet1"` → `"1"`、`"1"` → `"1"`、`"Sheet13"` → `"13"`、`"foobar"` → `"foobar"`。
- `_norm`：§4.7 表格用例。

### 单元（回归）

- 现有 `test_l0_discovery.py` 全绿（靠 `locate_dcu` 垫片）。
- 现有 `test_compare_to_truth.py` 用新 value schema 跑通 —— 可能需要小幅 fixture 更新（4-tuple → dict）。本 PR 内一并改。

### 集成

- MD90 11-PDF 评测：`strict_acc` ≥ 现有 169/169（零回归）。
- MD90 sheet 12-16 评测（此前 70/70）：仍为 70/70。
- MD70 3-PDF 评测：pipeline 跑通；按 PDF 报拆分。初期目标是「不崩、能输出真实 diff 数」，不设具体准确率阈值（PuMu 的结构假设尚未验证）。

## 8. 推出

单 PR，无 feature flag。靠以下三点天然向后兼容：`locate_dcu` 垫片 + 动态 `ecu_type` 值 + 宽松的 `_to_index`。

## 9. 待定 / 推迟

- 若 MD70 评测显示 PuMu 引脚几何与 DCU 不同（如长宽比不同、X-code 编号规则不同），另起一份 PuMu 专有覆盖 spec。
- 报告中按 ECU 拆分准确率 —— 小补丁，主数字落地后再做。
