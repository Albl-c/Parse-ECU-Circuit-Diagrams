# 多 ECU L0 发现 + 全字段对照 — 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 `l0_discovery.discover` 支持可扩展 ECU 集合（当前 DCU + PuMu），把 ECU 显示文本带到输出 JSON；让 `compare_to_truth` 对全部字段比较，并能跨 `Sheet1` / `1_foo` 两种 stem 命名对齐。

**Architecture:**
- L0 维护 `ECU_KEYWORDS` tuple；`locate_dcu` 转通用 `locate_ecu_frame(page, kw)`，保留 thin shim；新增 `_extract_ecu_display_text` 用同字体 + 欧氏最近的 `(...)` 抽出显示文本（如 `"PuMu (36W)"`）；`PinTask` 加 `ecu_keyword` / `ecu_display`；`discover` 循环每个关键字调用现有逻辑（重构成 `_discover_one_ecu`）。
- 输出侧 `controller.py` / `l4_persist.py` 的 `"ecu_type": "DCU"` 改成 `task.ecu_display`。
- `compare_to_truth.py` 重写：value 由字符串变 dict `{ECU_Type, Device_Type, Index}`；`_pdf_index` 删除，改为 `_to_index` 两边都用；`_norm` 改成「去空白 + 去逗号 + 转小写」；key `(Interface, Connector)` 在装载时就归一化。

**Tech Stack:** Python 3.11, PyMuPDF (fitz), pytest, openpyxl（仅 GT 生成）。

**仓库非 git 工作树。** 步骤里的 `git commit` 全部替换成「打 checkpoint：人工 review 一下，没问题进入下一 task」，不要执行 git。

---

## 文件结构

- 修改：`dcu_wiring_extract/pipeline/types.py` — `PinTask` 加 2 个字段（带默认值，保持现有测试不挂）
- 修改：`dcu_wiring_extract/pipeline/l0_discovery.py` — 加常量 + 通用 frame 定位 + 显示文本抽取 + discover 重构
- 修改：`dcu_wiring_extract/pipeline/controller.py` — 第 104 行硬编码改为 `t.ecu_display`
- 修改：`dcu_wiring_extract/pipeline/l4_persist.py` — `write_pdf_json` 第 78 行硬编码改为 `task.ecu_display`
- 修改：`dcu_wiring_extract/pipeline/eval/compare_to_truth.py` — `_norm` / `_to_index` / `_load_*` / `compare` / `render_md` 全面改
- 修改：`dcu_wiring_extract/pipeline/tests/test_l0_discovery.py` — `_t` fixture 兼容 ecu_display；测试值不变
- 修改：`dcu_wiring_extract/pipeline/tests/test_l4_persist.py` — fixture `_t()` 设 `ecu_display="DCU"`，新增 PuMu 行测试
- 修改：`dcu_wiring_extract/pipeline/tests/test_compare_to_truth.py` — fixture 改新 value schema（dict）
- 新建：`dcu_wiring_extract/pipeline/tests/test_l0_multi_ecu.py` — 针对 PuMu 的 locate / display 单测
- 新建：`dcu_wiring_extract/pipeline/tests/test_compare_helpers.py` — `_norm` / `_to_index` 纯函数表驱动测试

---

## Task 1: 扩 `PinTask` 字段

**Files:**
- Modify: `dcu_wiring_extract/pipeline/types.py:22-30`

- [ ] **Step 1: 看现状（确认行号）**

Run: `sed -n '20,32p' /home/chenxinyu/cl/dcu_wiring_extract/pipeline/types.py`

Expected: 输出包含 `@dataclass`、`class PinTask:` 至 `l0_warnings: list[str] = field(default_factory=list)`。

- [ ] **Step 2: 加字段（默认 `"DCU"`，保持现有测试零改动）**

把 `PinTask` 改为：

```python
@dataclass
class PinTask:
    """One pin to process, produced by L0 discovery."""
    pdf_stem: str
    interface: str
    connector: str
    pin_rect_pdf: tuple[float, float, float, float]
    anchor_xy_pdf: tuple[float, float]
    pin_label_text: Optional[str]
    l0_warnings: list[str] = field(default_factory=list)
    ecu_keyword: str = "DCU"
    ecu_display: str = "DCU"
```

字段必须放在最后，避免破坏现有 positional 构造（`test_l0_discovery.py` 用 keyword args 构造，安全）。

- [ ] **Step 3: 跑 types 相关的测试**

Run: `cd /home/chenxinyu/cl && /home/chenxinyu/cl/test/venv/bin/python -m pytest dcu_wiring_extract/pipeline/tests/test_l0_discovery.py dcu_wiring_extract/pipeline/tests/test_l4_persist.py dcu_wiring_extract/pipeline/tests/test_controller.py -q`

Expected: 全部 PASS（默认值兜底，没有任何字段读写改动）。

- [ ] **Step 4: checkpoint**

人工 review `types.py` 改动；OK 进 Task 2。

---

## Task 2: L0 多 ECU 重构

**Files:**
- Modify: `dcu_wiring_extract/pipeline/l0_discovery.py`（多处）

> 总体思路：① 把 `DCU_KEYWORD = "DCU"` 升级为 `ECU_KEYWORDS` tuple；② `locate_dcu` 重命名为 `locate_ecu_frame(page, kw)` 并保留 thin shim；③ 新增 `DISPLAY_TEXT_RADIUS_PT` + `_extract_ecu_display_text`；④ `discover` body 抽到 `_discover_one_ecu`，新 `discover` 对每个关键字调用一次。
>
> `find_interface_labels` 内部当前用了硬编码 `DCU_KEYWORD` 来过滤同名 header span — 也需要参数化。

- [ ] **Step 1: 加常量 + 改 module 头**

把 `DCU_KEYWORD = "DCU"` 那一行替换为：

```python
DCU_KEYWORD = "DCU"  # back-compat for callers still using this constant
ECU_KEYWORDS: tuple[str, ...] = ("DCU", "PuMu")
DISPLAY_TEXT_RADIUS_PT = 100.0  # search radius for ECU display text near keyword
```

`DCU_KEYWORD` 不删除——只是不再被 `discover` 自身使用，但仍可被外部代码引用。

- [ ] **Step 2: `locate_dcu` 改名 + shim**

把现有函数签名 `def locate_dcu(page: fitz.Page)` 改为 `def locate_ecu_frame(page: fitz.Page, ecu_keyword: str)`，函数体里把所有出现的字面量 `DCU_KEYWORD`（仅 `w[4].strip() == DCU_KEYWORD` 这一处）替换为 `ecu_keyword`。

然后在 `locate_ecu_frame` 之后追加 shim：

```python
def locate_dcu(page: fitz.Page) -> Optional[fitz.Rect]:
    """Back-compat: equivalent to locate_ecu_frame(page, 'DCU')."""
    return locate_ecu_frame(page, DCU_KEYWORD)
```

- [ ] **Step 3: 参数化 `find_interface_labels`**

把签名改为 `def find_interface_labels(page, ecu_rect, ecu_keyword=DCU_KEYWORD)`，函数体里把 `text == DCU_KEYWORD` 改为 `text == ecu_keyword`。其它逻辑不动。

> 现有 `test_find_interface_labels_includes_known_names` 不传第三参，会走默认 `DCU` — 与原行为等价。

- [ ] **Step 4: 加 `_extract_ecu_display_text`**

在 `find_interface_labels` 后插入新函数：

```python
def _extract_ecu_display_text(page: fitz.Page, keyword: str,
                              frame_rect: fitz.Rect) -> str:
    """Return e.g. 'PuMu (36W)' for PuMu, 'DCU' for DCU (no bracket suffix).

    Algorithm:
      1. Find the span containing exactly `keyword`; capture its (font, size).
      2. Among OTHER spans with the SAME (font, size) on the page, keep those
         whose text matches ^\(.*\)$.
      3. Filter to spans whose center is within DISPLAY_TEXT_RADIUS_PT of the
         keyword span's center (Euclidean).
      4. If any survive, pick the nearest; return f"{keyword} {bracket}".
         Else return keyword unchanged.
    """
    text_dict = page.get_text("dict")
    kw_span = None
    other_spans: list[dict] = []
    for block in text_dict.get("blocks", []):
        for line in block.get("lines", []):
            for span in line.get("spans", []):
                txt = span.get("text", "").strip()
                if not txt:
                    continue
                bbox = span.get("bbox")
                if bbox is None:
                    continue
                font = span.get("font", "")
                size = span.get("size", 0.0)
                cx = (bbox[0] + bbox[2]) / 2
                cy = (bbox[1] + bbox[3]) / 2
                rec = {"text": txt, "font": font, "size": size,
                       "cx": cx, "cy": cy}
                if txt == keyword and kw_span is None:
                    kw_span = rec
                else:
                    other_spans.append(rec)
    if kw_span is None:
        return keyword
    bracket_re = re.compile(r"^\(.*\)$")
    cands = []
    for s in other_spans:
        if s["font"] != kw_span["font"] or s["size"] != kw_span["size"]:
            continue
        if not bracket_re.match(s["text"]):
            continue
        d = ((s["cx"] - kw_span["cx"]) ** 2
             + (s["cy"] - kw_span["cy"]) ** 2) ** 0.5
        if d > DISPLAY_TEXT_RADIUS_PT:
            continue
        cands.append((d, s["text"]))
    if not cands:
        return keyword
    cands.sort()
    return f"{keyword} {cands[0][1]}"
```

- [ ] **Step 5: `discover` body 抽到 `_discover_one_ecu`**

把现有 `discover` 函数完整重命名为 `_discover_one_ecu`，并改签名 + 改字段填充：

```python
def _discover_one_ecu(
    page: fitz.Page,
    pdf_stem: str,
    ecu_keyword: str,
    ecu_display: str,
    ecu_rect: fitz.Rect,
    pins: list[dict],
    graph: dict,
    pin_wire_nodes: dict,
) -> list[PinTask]:
    labels = filter_non_dbus(
        find_interface_labels(page, ecu_rect, ecu_keyword=ecu_keyword)
    )
    if not labels:
        return []
    groups = resolve_pin_groups(page, ecu_rect, labels, pins)
    out: list[PinTask] = []
    for g in groups:
        try:
            numbered = number_pins(page, g)
        except PinNumberingError:
            continue
        clean_iface = re.sub(r"\s*\*\d+\s*$", "", g["interface"]).strip()
        tasks = filter_has_external_wire(
            numbered, graph, pin_wire_nodes,
            interface_name=clean_iface,
            connector_xcode=g["connector_xcode"],
            dcu_rect=ecu_rect,
            pdf_stem=pdf_stem,
        )
        for t in tasks:
            t.ecu_keyword = ecu_keyword
            t.ecu_display = ecu_display
        out.extend(tasks)
    return out
```

要点：
- `build_pins_and_graph` 不在这里调；由外层 `discover` 调一次后传入。
- 写 `task.ecu_keyword` / `task.ecu_display` 直接赋值（`PinTask` 是 `@dataclass`，字段可变）。

- [ ] **Step 6: 新 `discover` 循环关键字**

在 `_discover_one_ecu` 后追加新 `discover`：

```python
def discover(page: fitz.Page, pdf_stem: str) -> list[PinTask]:
    """End-to-end L0: page -> list[PinTask] across all ECU_KEYWORDS."""
    pins, graph, pin_wire_nodes, _non_wire_nodes = build_pins_and_graph(page)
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

- [ ] **Step 7: 跑 L0 现有测试**

Run: `cd /home/chenxinyu/cl && /home/chenxinyu/cl/test/venv/bin/python -m pytest dcu_wiring_extract/pipeline/tests/test_l0_discovery.py -q`

Expected: 全 PASS。

> 关键回归点：`test_locate_dcu_returns_top_right_rect`（走 shim）、`test_find_interface_labels_includes_known_names`（默认 keyword=DCU）、`test_discover_returns_pin_tasks_with_v13_connector_format`（新 discover 对 MD90 PDF 1 行为不变，因为 PDF 没有 PuMu 框）。

- [ ] **Step 8: checkpoint**

review `l0_discovery.py` 整体；OK 进 Task 3。

---

## Task 3: 输出端用 `ecu_display`

**Files:**
- Modify: `dcu_wiring_extract/pipeline/controller.py:104`
- Modify: `dcu_wiring_extract/pipeline/l4_persist.py:78`

- [ ] **Step 1: controller.py**

把 controller.py 第 101-108 行的 `interfaces=[...]` 推导式里 `"ecu_type": "DCU"` 改为 `"ecu_type": t.ecu_display`：

```python
    return PipelineResult(
        pdf_stem=pdf_stem,
        interfaces=[
            {"ecu_type": t.ecu_display, "interface": t.interface,
             "device_type": v.device_type,
             "connector": t.connector, "index": ""}
            for t, v in verdicts if v.connected and v.device_type
        ],
        error=None,
    )
```

- [ ] **Step 2: l4_persist.py**

把 `write_pdf_json` 内 `rows.append({...})` 的 `"ecu_type": "DCU"` 改为 `"ecu_type": task.ecu_display`：

```python
        rows.append({
            "ecu_type": task.ecu_display,
            "interface": task.interface,
            "device_type": v.device_type,
            "connector": task.connector,
            "index": "",
        })
```

- [ ] **Step 3: 跑这两个文件的 test**

Run: `cd /home/chenxinyu/cl && /home/chenxinyu/cl/test/venv/bin/python -m pytest dcu_wiring_extract/pipeline/tests/test_controller.py dcu_wiring_extract/pipeline/tests/test_l4_persist.py -q`

Expected: 全 PASS（`PinTask` 默认 `ecu_display="DCU"`，MD90 PDF 1 没有 PuMu，所以行为等价；test_l4_persist 的 `_t()` 不传 `ecu_display`，默认值也是 `"DCU"`）。

- [ ] **Step 4: checkpoint**

review controller / l4 改动；OK 进 Task 4。

---

## Task 4: `compare_to_truth.py` 重写

**Files:**
- Modify: `dcu_wiring_extract/pipeline/eval/compare_to_truth.py`

> 注：此 task 改动较大，但完全替换 `_norm` / `_pdf_index` / `_load_pipeline` / `_load_gt` / `compare` 主循环；`render_md` 和 trace helpers 不动。

- [ ] **Step 1: 替换 `_norm` 与 index helper**

把文件顶部的 `_norm` 和 `_pdf_index` 整段替换为：

```python
_NORM_RE = re.compile(r"[\s,]+")


def _norm(s) -> str:
    return _NORM_RE.sub("", str(s or "").lower())


_DIGIT_RE = re.compile(r"(\d+)")


def _to_index(stem: str) -> str:
    """Extract the first digit run from any stem.

    Examples:
        '1_MD70 P_Fit AdV_Concept' -> '1'
        '13_(2024-020) MD90 P-Fit ...' -> '13'
        'Sheet1' -> '1'
        '1' -> '1'
        'foobar' -> 'foobar'  (no digits → pass-through)
    """
    m = _DIGIT_RE.search(stem)
    return m.group(1) if m else stem
```

`_pdf_index` 整个删掉（调用方在 Step 4 一起改）。

- [ ] **Step 2: `_load_pipeline` 改成 dict value + 归一化 key**

把现有 `_load_pipeline` 整段替换为：

```python
def _load_pipeline(out_dir: Path) -> dict[str, dict[tuple[str, str], dict]]:
    out: dict = defaultdict(dict)
    for p in out_dir.glob("*.json"):
        try:
            data = json.loads(p.read_text())
        except json.JSONDecodeError:
            continue
        if "interfaces" not in data:
            continue
        for r in data["interfaces"]:
            key = (_norm(r.get("interface")), _norm(r.get("connector")))
            out[p.stem][key] = {
                "ECU_Type": r.get("ecu_type") or "",
                "Device_Type": r.get("device_type") or "",
                "Index": r.get("index") or "",
            }
    return out
```

- [ ] **Step 3: `_load_gt` 改成 dict value + 归一化 key**

把现有 `_load_gt` 整段替换为：

```python
def _load_gt(truth_dir: Path) -> dict[str, dict[tuple[str, str], dict]]:
    out: dict = defaultdict(dict)
    for p in truth_dir.glob("*.json"):
        data = json.loads(p.read_text())
        for row in data.get("rows", []):
            key = (_norm(row.get("Interface")), _norm(row.get("Connector")))
            out[p.stem][key] = {
                "ECU_Type": row.get("ECU_Type") or "",
                "Device_Type": row.get("Device_Type") or "",
                "Index": row.get("Index") or "",
            }
    return out
```

> 注意：装载时不 `_to_index` —— 维持 stem 原样（`compare` 内部把双方 stem 都过 `_to_index` 后才关联）。

- [ ] **Step 4: `compare` 主循环改为全字段对比**

把现有 `compare` 函数里下面这块：

```python
for pdf_stem, pl_rows in pl.items():
    gt_idx = _pdf_index(pdf_stem)
    gt_rows = gt.get(gt_idx, {})
    ...
    for key in all_keys:
        pl_dev_raw = pl_rows.get(key, None)
        pl_dev = pl_dev_raw or ""
        gt_dev = gt_rows.get(key, "")
        if pl_dev and gt_dev:
            bucket = "match" if _norm(pl_dev) == _norm(gt_dev) else "diff_value"
            if bucket == "diff_value":
                rec = (pdf_stem, key, pl_dev, gt_dev)
                if XCODE_RE.search(pl_dev):
                    diff_xcode_echo.append(rec)
                else:
                    diff_other.append(rec)
        elif gt_dev and not pl_dev:
            ...
        elif pl_dev and not gt_dev:
            ...
        else:
            bucket = "both_empty"
        totals[bucket] += 1
        per_pdf[pdf_stem][bucket] += 1
        for rid in rules_by_pin.get((pdf_stem, key[0], key[1]), []):
            per_rule[rid][bucket] += 1
    gt_total_nonempty += sum(1 for v in gt_rows.values() if v)
```

替换为：

```python
# Re-key GT by normalized index so we can look up by pipeline's _to_index(stem).
gt_by_idx: dict[str, dict[tuple[str, str], dict]] = defaultdict(dict)
for gt_stem, rows in gt.items():
    gt_by_idx[_to_index(gt_stem)].update(rows)

CMP_FIELDS = ("ECU_Type", "Device_Type", "Index")

for pdf_stem, pl_rows in pl.items():
    gt_rows = gt_by_idx.get(_to_index(pdf_stem), {})
    all_keys = set(pl_rows) | set(gt_rows)
    for key in all_keys:
        pl_val = pl_rows.get(key)
        gt_val = gt_rows.get(key)
        pl_has = pl_val is not None and any(pl_val.get(f) for f in CMP_FIELDS)
        gt_has = gt_val is not None and any(gt_val.get(f) for f in CMP_FIELDS)
        if pl_has and gt_has:
            matched = all(
                _norm(pl_val.get(f)) == _norm(gt_val.get(f))
                for f in CMP_FIELDS
            )
            if matched:
                bucket = "match"
            else:
                bucket = "diff_value"
                pl_dev = pl_val.get("Device_Type", "")
                gt_dev = gt_val.get("Device_Type", "")
                rec = (pdf_stem, key, pl_dev, gt_dev)
                if XCODE_RE.search(pl_dev):
                    diff_xcode_echo.append(rec)
                else:
                    diff_other.append(rec)
        elif gt_has and not pl_has:
            bucket = "test_missed"
            gt_dev = gt_val.get("Device_Type", "")
            tr = traces.get((pdf_stem, key[0], key[1]))
            if tr is None:
                test_missed_l0.append((pdf_stem, key, gt_dev))
            else:
                test_missed_pipeline.append((pdf_stem, key, gt_dev, tr))
                test_missed_pipeline_by_src[
                    tr["final_verdict"]["source"]
                ] += 1
        elif pl_has and not gt_has:
            bucket = "test_extra"
            test_extra_list.append(
                (pdf_stem, key, pl_val.get("Device_Type", ""))
            )
        else:
            bucket = "both_empty"
        totals[bucket] += 1
        per_pdf[pdf_stem][bucket] += 1
        for rid in rules_by_pin.get((pdf_stem, key[0], key[1]), []):
            per_rule[rid][bucket] += 1
    gt_total_nonempty += sum(
        1 for v in gt_rows.values() if v.get("Device_Type")
    )
```

要点：
- key 已经在 `_load_*` 里 normalize 过了，所以 `rules_by_pin` 的查找直接用 `(pdf_stem, key[0], key[1])`（`key` 已是 normalized 形式）。但 `rules_by_pin` 在 `_load_trace_rule_buckets` 里用 trace 文件里的 raw `interface`/`pin_id` 建索引——不匹配。**因此 trace 的 key 也要归一化**：
- 同步改 `_load_trace_rule_buckets` 和 `_load_trace_index`：

```python
def _load_trace_rule_buckets(out_dir: Path):
    out: dict = {}
    trace_dir = out_dir / "trace"
    if not trace_dir.exists():
        return out
    for p in trace_dir.glob("*.json"):
        d = json.loads(p.read_text())
        out[(d["pdf"], _norm(d["interface"]), _norm(d["pin_id"]))] = (
            d["l2"]["triggered_rules"]
        )
    return out


def _load_trace_index(out_dir: Path):
    out: dict = {}
    trace_dir = out_dir / "trace"
    if not trace_dir.exists():
        return out
    for p in trace_dir.glob("*.json"):
        d = json.loads(p.read_text())
        out[(d["pdf"], _norm(d["interface"]), _norm(d["pin_id"]))] = d
    return out
```

- [ ] **Step 5: 跑 compare_to_truth 现有测试（预期 FAIL，下个 task 修 fixture）**

Run: `cd /home/chenxinyu/cl && /home/chenxinyu/cl/test/venv/bin/python -m pytest dcu_wiring_extract/pipeline/tests/test_compare_to_truth.py -q`

Expected: 现有 `test_five_buckets` 的 `match` 用例期望 `_norm("Double Flap Heater") == _norm("double  flap heater")`。新 `_norm` 把空格全删，两侧得到 `"doubleflapheater"`，仍然相等 → match=1 不变。`diff_value`/`test_missed`/`test_extra` 计数也应不变（fixture 里 `ECU_Type` / `Index` 双方都对齐）。所以预期 **PASS**，无需改 fixture。若失败，按 Step 6。

- [ ] **Step 6: 如失败：修 fixture（仅在 Step 5 失败时）**

如果 `test_five_buckets` 挂了，把 fixture 里的 dict value 检查（match=1 等）保持不变，但确认 `_load_pipeline` 装载产出的 dict shape 与新代码一致；通常不需要改 fixture。

- [ ] **Step 7: checkpoint**

review `compare_to_truth.py` 改动；OK 进 Task 5。

---

## Task 5: 新增 `_norm` / `_to_index` 单测

**Files:**
- Create: `dcu_wiring_extract/pipeline/tests/test_compare_helpers.py`

- [ ] **Step 1: 写表驱动测试**

```python
"""compare_to_truth helpers: _norm, _to_index — table-driven."""
import pytest

from dcu_wiring_extract.pipeline.eval.compare_to_truth import _norm, _to_index


@pytest.mark.parametrize("raw, expected", [
    ("PuMu \n(36W)",              "pumu(36w)"),
    ("PuMu (36W)",                "pumu(36w)"),
    ("Top Light -TL14\n(350mA, 3W)", "toplight-tl14(350ma3w)"),
    ("Top Light -TL14 (350mA,3W)",   "toplight-tl14(350ma3w)"),
    ("", ""),
    (None, ""),
    ("DCU", "dcu"),
])
def test_norm_strips_whitespace_and_commas(raw, expected):
    assert _norm(raw) == expected


@pytest.mark.parametrize("stem, expected", [
    ("1_MD70 P_Fit AdV_Concept", "1"),
    ("13_(2024-020) MD90 P-Fit ...", "13"),
    ("Sheet1", "1"),
    ("Sheet13", "13"),
    ("1", "1"),
    ("foobar", "foobar"),
])
def test_to_index_extracts_first_digit_run(stem, expected):
    assert _to_index(stem) == expected
```

- [ ] **Step 2: 跑**

Run: `cd /home/chenxinyu/cl && /home/chenxinyu/cl/test/venv/bin/python -m pytest dcu_wiring_extract/pipeline/tests/test_compare_helpers.py -v`

Expected: 全 PASS。

- [ ] **Step 3: checkpoint**

OK 进 Task 6。

---

## Task 6: 新增 PuMu locate / display 单测

**Files:**
- Create: `dcu_wiring_extract/pipeline/tests/test_l0_multi_ecu.py`

- [ ] **Step 1: 确认 MD70 PDF 路径**

Run: `ls "/home/chenxinyu/cl/pdfs/MD70 P-fit/"`

Expected: 列出 `1_MD70 P_Fit AdV_Concept.pdf` 等。

- [ ] **Step 2: 写单测**

```python
"""Multi-ECU L0: locate_ecu_frame + _extract_ecu_display_text on MD70 PuMu."""
import fitz
import pytest

from dcu_wiring_extract.pipeline.l0_discovery import (
    DCU_KEYWORD,
    ECU_KEYWORDS,
    _extract_ecu_display_text,
    discover,
    locate_dcu,
    locate_ecu_frame,
)


MD70_PDF = "/home/chenxinyu/cl/pdfs/MD70 P-fit/1_MD70 P_Fit AdV_Concept.pdf"


@pytest.fixture(scope="module")
def md70_page():
    doc = fitz.open(MD70_PDF)
    return doc[0]


def test_ecu_keywords_includes_dcu_and_pumu():
    assert "DCU" in ECU_KEYWORDS
    assert "PuMu" in ECU_KEYWORDS


def test_locate_dcu_shim_equivalent_to_locate_ecu_frame(md70_page):
    a = locate_dcu(md70_page)
    b = locate_ecu_frame(md70_page, DCU_KEYWORD)
    assert (a is None and b is None) or (a == b)


def test_locate_ecu_frame_pumu_returns_subpage_rect(md70_page):
    rect = locate_ecu_frame(md70_page, "PuMu")
    assert rect is not None, "PuMu frame not located in MD70 PDF 1"
    area = (rect.x1 - rect.x0) * (rect.y1 - rect.y0)
    page_area = md70_page.rect.width * md70_page.rect.height
    assert area < 0.5 * page_area, f"PuMu rect too large: {area} vs page {page_area}"


def test_extract_ecu_display_text_pumu_has_bracket(md70_page):
    rect = locate_ecu_frame(md70_page, "PuMu")
    txt = _extract_ecu_display_text(md70_page, "PuMu", rect)
    assert txt.startswith("PuMu"), f"got {txt!r}"
    assert "(" in txt and ")" in txt, f"PuMu display should include bracket: {txt!r}"


def test_extract_ecu_display_text_dcu_no_bracket(md70_page):
    rect = locate_ecu_frame(md70_page, "DCU")
    if rect is None:
        pytest.skip("DCU not present in this MD70 fixture")
    txt = _extract_ecu_display_text(md70_page, "DCU", rect)
    assert txt == "DCU", f"DCU should not pick up a spurious bracket: {txt!r}"


def test_discover_stamps_ecu_display_on_tasks(md70_page):
    tasks = discover(md70_page, pdf_stem="1_MD70")
    assert tasks, "no tasks discovered"
    displays = {t.ecu_display for t in tasks}
    assert any(d.startswith("PuMu") for d in displays), \
        f"no PuMu task found, displays={displays}"
```

- [ ] **Step 3: 跑**

Run: `cd /home/chenxinyu/cl && /home/chenxinyu/cl/test/venv/bin/python -m pytest dcu_wiring_extract/pipeline/tests/test_l0_multi_ecu.py -v`

Expected: 全 PASS。若 `test_locate_ecu_frame_pumu_returns_subpage_rect` 失败 → PuMu 在 MD70 1 号 PDF 里的实际形态与 DCU 不同（spec §3 列为非目标，转人工 debug）。

- [ ] **Step 4: checkpoint**

OK 进 Task 7。

---

## Task 7: 集成验证 — MD90 回归 + MD70 跑一遍

**Files:**
- Run scripts; produce outputs under `out/multi_ecu/`.

- [ ] **Step 1: 重新生成 MD70 GT**

Run:

```bash
cd /home/chenxinyu/cl/pdfs/truth_table && \
/home/chenxinyu/cl/test/venv/bin/python convert.py \
  Excel/MD70\ P-fit.xlsx --out ./gt/
```

Expected: stdout 含 `[convert] wrote N files`；`gt/` 下新增 MD70 对应 sheet 的 JSON（具体 sheet 名取决于 Excel）。

> 若 sheet 名是 `Sheet1` 等，文件就是 `Sheet1.json`，由 `_to_index` 在比对时归一化为 `"1"`，与 PDF stem `1_MD70...` 对齐。

- [ ] **Step 2: MD90 11-PDF 回归（零回归门禁）**

Run（用之前的 MD90 跑批入口；如不确定，先 list 一下 driver）：

```bash
ls /home/chenxinyu/cl/dcu_wiring_extract/scripts/ 2>/dev/null
ls /home/chenxinyu/cl/dcu_wiring_extract/run_all.py 2>/dev/null
```

找到 MD90 11-PDF 的入口脚本（之前用过；若忘了路径，grep `archived` / `run_all` 即可）。

跑一次 11-PDF，输出到 `out/multi_ecu_md90/`，再跑 compare：

```bash
/home/chenxinyu/cl/test/venv/bin/python \
  -m dcu_wiring_extract.pipeline.eval.compare_to_truth \
  --pipeline-out out/multi_ecu_md90 \
  --truth-dir pdfs/truth_table/gt \
  --report out/multi_ecu_md90/report.md
```

Expected: `strict_accuracy = 169/169 = 100%`（与 [[project_dcu_pin_agent_progress]] 一致；spec §7 集成项）。若回归，停下，找出哪个新代码路径破坏了 MD90。

- [ ] **Step 3: MD70 3-PDF 跑通**

对 `pdfs/MD70 P-fit/{1_,2_,3_}*.pdf` 各跑一遍 `run_pipeline`，输出到 `out/multi_ecu_md70/`：

```python
# scripts/run_md70.py (新建)
from pathlib import Path
from dcu_wiring_extract.pipeline.controller import run_pipeline
from anthropic import Anthropic
import os

client = Anthropic(
    api_key=os.environ["ANTHROPIC_API_KEY"],
    base_url=os.environ.get("ANTHROPIC_BASE_URL"),
)
out = Path("out/multi_ecu_md70")
for pdf in sorted(Path("pdfs/MD70 P-fit").glob("*.pdf")):
    print(f"=== {pdf.name} ===")
    res = run_pipeline(pdf, png_path=None, out_dir=out, client=client)
    print(f"  interfaces={len(res.interfaces)} err={res.error}")
```

> `png_path=None` 时 L1 会跳过 crop+Opus；为了真出数字，需要 PNG。先用 PyMuPDF 渲染：

```python
# 在 loop 内：
import fitz
doc = fitz.open(str(pdf))
pix = doc[0].get_pixmap(dpi=300)
png_path = out / f"{pdf.stem}.png"
png_path.parent.mkdir(parents=True, exist_ok=True)
pix.save(str(png_path))
```

跑：

```bash
cd /home/chenxinyu/cl && /home/chenxinyu/cl/test/venv/bin/python scripts/run_md70.py
```

Expected: 3 个 PDF 各产出 `out/multi_ecu_md70/{stem}.json` + `trace/*.json` + `summary.csv`；无 `l0_failed` / `no_pin_tasks` 错误。

- [ ] **Step 4: MD70 比对**

Run:

```bash
/home/chenxinyu/cl/test/venv/bin/python \
  -m dcu_wiring_extract.pipeline.eval.compare_to_truth \
  --pipeline-out out/multi_ecu_md70 \
  --truth-dir pdfs/truth_table/gt \
  --report out/multi_ecu_md70/report.md
```

Expected: 报表生成；按 spec §7 初期门槛 = 「不崩、能输出真实 diff 数」。看 `per_pdf` 表里 MD70 3 个 PDF 都有行（即 GT 关联上了）；ECU_Type 列里出现 `PuMu (36W)` 类的非 `DCU` 值。

- [ ] **Step 5: checkpoint**

把 MD90 strict_acc 数字、MD70 报表摘要贴给用户复核。

---

## Self-Review 备注

写完计划后已自查：

1. **Spec coverage** — §4.1 ECU_KEYWORDS（Task 2 Step 1）✓；§4.2 locate_ecu_frame + shim（Task 2 Step 2）✓；§4.3 display extraction + DISPLAY_TEXT_RADIUS_PT（Task 2 Step 4）✓；§4.4 discover rewrite（Task 2 Step 5-6）✓；§4.5 PinTask 字段（Task 1）✓；§4.6 输出端（Task 3）✓；§4.7 _norm/_to_index/dict value/key 归一化（Task 4）+ 单测（Task 5）✓；§6 evaluation companion work（Task 7）✓；§7 测试（Task 5/6/7）✓。
2. **Placeholder scan** — 所有 Step 含完整代码或可执行命令；无 TODO / "适当处理" 类占位。
3. **Type consistency** — `_load_pipeline` / `_load_gt` 都返回 `dict[str, dict[tuple[str, str], dict]]`，value dict 都用 `{"ECU_Type", "Device_Type", "Index"}` 这三个 key；`compare` 主循环只读这三个 key，签名一致。`_discover_one_ecu` 入参 `(page, pdf_stem, ecu_keyword, ecu_display, ecu_rect, pins, graph, pin_wire_nodes)` 与 `discover` 调用点一致。`PinTask` 新字段 `ecu_keyword`/`ecu_display` 在 controller / l4_persist 读取处都拼写一致。

无遗漏；交付。
