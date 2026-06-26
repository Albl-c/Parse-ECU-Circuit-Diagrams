# DCU Pin Agent L0/L1/L2/L3/L4 MVP Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 `cl/dcu_wiring_extract/pipeline/` 下建一条 "L0 自动发现 → L1 确定性 baseline（修 BFS bug）→ L2 规则路由 → L3 LLM agent 兜底 → L4 持久化" 的可插拔 pipeline，跑通 11 PDF × 全部非 D_Bus pin，与 baseline 同口径出对比报告。

**Architecture:** 单 PDF 进 `controller.run_pipeline(pdf_path)`，先 L0 在 PDF 矢量层定位 DCU 框、识别 interface 标签、按 v13 规则给 pin 编号、矢量度筛掉 L0 empty；剩余 pin 进 L1 baseline（含 `'c'` bezier 桥接 + dead-end 终止两个 bug fix），出 metrics；L2 遍 `RULES_REGISTRY` 决定是否升级；L3 跑 Anthropic tool_use loop（4 个工具：recrop / ask_opus_again / mark_connected / mark_empty）；L4 把每 pin 一条 record 写 summary.csv、整 PDF 一份 v13 schema JSON、每 pin 一份 trace.json。规则与工具都用 `@register_rule` / `@register_tool` 注册，加规则/工具 = 加一个文件。

**Tech Stack:** Python 3.12 / `PyMuPDF==1.23.8` (矢量 + 文本) / `Pillow==10.2.0` (PNG 裁图 + 红圆十字) / `anthropic` SDK 走 litellm 代理 (`ANTHROPIC_AUTH_TOKEN` + `ANTHROPIC_BASE_URL`，Opus 4.7 不传 `temperature`) / `pytest` (单元测试).

**Repo note:** `/home/chenxinyu/cl` 不是 git 仓库。任务里**不包含 commit 步骤**，每个 task 末尾用单元测试或脚本运行结果验证。

**Spec:** `docs/superpowers/specs/2026-06-04-dcu-pin-agent-l1l2l3-mvp.md`

**Baseline 不动：** `docs/dcu_wiring_extract/batch_extract.py` 保留作为对照组，本计划全部新增代码在 `cl/dcu_wiring_extract/pipeline/`，与旧 baseline 完全隔离。

---

## File Structure

新增代码全部位于 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/`：

| 路径 | 责任 |
|---|---|
| `pipeline/__init__.py` | 空，标记 package |
| `pipeline/types.py` | dataclass：`L1Result` / `Endpoint` / `Verdict` / `PinTask` / `Context` / `PipelineResult` |
| `pipeline/registry.py` | `@register_rule` / `@register_tool` 装饰器 + `RULES_REGISTRY` / `TOOLS_REGISTRY` dict + `load_all()` 自动 import |
| `pipeline/prompts.py` | L3 system prompt 模板 + 初始 user prompt 构造函数 |
| `pipeline/core/__init__.py` | 空 |
| `pipeline/core/vector_trace.py` | `build_pins_and_graph(page)` + `trace_pin(pn, graph, pin_wire_nodes) -> Endpoint`（含 `'c'` 桥接 + dead-end 终止 bug fix） |
| `pipeline/core/pdf_png_crop.py` | `crop_with_anchor(png_img, scale, center_xy_pdf, pad, out_path) -> PIL.Image`（PDF 坐标 → PNG 像素 + 红圆十字） |
| `pipeline/core/ask_opus.py` | `ask_opus(client, crop_path, hint, system_prompt) -> dict`（1 次重试，去 ```json fence） |
| `pipeline/l0_discovery.py` | `discover(page) -> list[PinTask]`：locate_dcu / find_interface_labels / filter_non_dbus / resolve_pin_groups / number_pins / filter_has_external_wire |
| `pipeline/l1_baseline.py` | `run_l1(pin_task, page, png_img, scale, client, ctx) -> L1Result` |
| `pipeline/l2_engine.py` | `evaluate(l1_result) -> tuple[list[str], bool]` 遍 `RULES_REGISTRY` |
| `pipeline/l3_loop.py` | `run_l3(pin_task, l1_result, triggered_rules, ctx) -> Verdict`（anthropic messages.create + tool_use loop，8 turn / 30k token 预算） |
| `pipeline/l4_persist.py` | `append_summary_row()` / `write_trace()` / `write_pdf_json()` / `save_artifact()` |
| `pipeline/controller.py` | `run_pipeline(pdf_path, png_path, out_dir, client) -> PipelineResult` 主编排 |
| `pipeline/rules/__init__.py` | 自动 import 所有 `r*_*.py` 触发 `@register_rule` 副作用 |
| `pipeline/rules/r1_bfs_dead.py` | `start_degree==0` 或 `endpoint_kind=="none"` 升级 |
| `pipeline/rules/r1b_endpoint_not_pin.py` | `endpoint_kind=="dead_end"` 升级（让 agent 复核裁图） |
| `pipeline/rules/r2_endpoint_contains_xcode.py` | `endpoint_device` 匹配 `r'X\d{3}'` 升级 |
| `pipeline/tools/__init__.py` | 自动 import 所有 `*.py` 触发 `@register_tool` 副作用 |
| `pipeline/tools/recrop.py` | 重裁 PDF 区域，返回 base64 PNG + 写入 artifacts |
| `pipeline/tools/ask_opus_again.py` | 对指定 crop_id 重新跑 Opus，可换 hint |
| `pipeline/tools/mark_connected.py` | 终止工具：返回 `Verdict(connected=True, device_type, reason)` |
| `pipeline/tools/mark_empty.py` | 终止工具：返回 `Verdict(connected=False, device_type=None, reason)` |
| `pipeline/eval/__init__.py` | 空 |
| `pipeline/eval/run_all.py` | CLI：`--pdf-dir --png-dir --out --concurrency` 跑全部 PDF |
| `pipeline/eval/compare_to_truth.py` | 与 `test/ground_truth/truth_table/*.json` 对比，按 `interface + connector` 做 match/diff_value/test_missed/test_extra/both_empty 桶，分别按 PDF 和按 R1/R2 触发再次分桶 |
| `pipeline/tests/__init__.py` | 空 |
| `pipeline/tests/test_vector_trace.py` | BFS bug fix 单元测试 |
| `pipeline/tests/test_registry.py` | 装饰器注册 + auto-import |
| `pipeline/tests/test_l0_discovery.py` | DCU 定位 / interface 过滤 / pin 编号 |
| `pipeline/tests/test_l2_engine.py` | 3 条规则触发条件 |
| `pipeline/tests/test_l4_persist.py` | csv / trace 落盘格式 |
| `pipeline/tests/fixtures/` | 测试用小 fixture（dataclass 实例，不要拷大 PDF） |

**对比口径**：`compare_to_truth.py` 沿用 `out/all_interfaces_comparison.md` 五桶定义，但**比对键加上 interface 字段**——v13 schema 的 GT 已含 `Interface`，pipeline 输出也已含 `interface`，直接拼接 `(interface, connector)` 作为主键。

**输出目录**（运行时）：

```
out/agent_v1_run/
├── summary.csv                              # 行 = (pdf, interface, connector, device_type, source, status)
├── <pdf_stem>.json                          # 每 PDF 一份 v13 schema {interfaces: [...]}
├── trace/<pdf_stem>__<connector>.json       # 每 pin 一份完整决策链
├── artifacts/<pdf_stem>/<connector>/*.png   # L1 锚点裁图 + L3 recrop 裁图
└── errors.log
out/agent_v1_vs_truth.md                     # 评测报告
```

---

## Task 1: 目录骨架 + types + registry + auto-import

**Files:**
- Create: `pipeline/__init__.py`、`pipeline/types.py`、`pipeline/registry.py`、`pipeline/core/__init__.py`、`pipeline/rules/__init__.py`、`pipeline/tools/__init__.py`、`pipeline/eval/__init__.py`、`pipeline/tests/__init__.py`
- Create: `pipeline/tests/test_registry.py`

- [ ] **Step 1: 建目录树**

Run:
```bash
mkdir -p /home/chenxinyu/cl/dcu_wiring_extract/pipeline/{core,rules,tools,eval,tests/fixtures}
```

Expected: 命令静默成功，`ls /home/chenxinyu/cl/dcu_wiring_extract/pipeline/` 显示 `core eval rules tests tools`。

- [ ] **Step 2: 写 `pipeline/__init__.py` 和所有子包的 `__init__.py`**

`pipeline/__init__.py`、`pipeline/core/__init__.py`、`pipeline/eval/__init__.py`、`pipeline/tests/__init__.py` 全部写**空文件**（一个空行即可）。

Run:
```bash
for f in pipeline pipeline/core pipeline/eval pipeline/tests; do
  : > /home/chenxinyu/cl/dcu_wiring_extract/$f/__init__.py
done
```

`pipeline/rules/__init__.py` 写自动 import：

```python
"""Auto-import all rule modules so @register_rule decorators fire."""
import importlib
import pkgutil

for _mod in pkgutil.iter_modules(__path__):
    if _mod.name.startswith("r"):
        importlib.import_module(f"{__name__}.{_mod.name}")
```

`pipeline/tools/__init__.py` 同理（匹配前缀放宽，全部 import）：

```python
"""Auto-import all tool modules so @register_tool decorators fire."""
import importlib
import pkgutil

for _mod in pkgutil.iter_modules(__path__):
    if _mod.name == "__init__":
        continue
    importlib.import_module(f"{__name__}.{_mod.name}")
```

- [ ] **Step 3: 写 `pipeline/types.py`**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/types.py`：

```python
"""Shared dataclasses for the DCU pin agent pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional


EndpointKind = Literal["pin", "dead_end", "none"]


@dataclass
class Endpoint:
    """BFS terminus on the PDF vector layer."""
    kind: EndpointKind
    pin_id: Optional[int]          # source pin id when kind == "pin"
    xy: Optional[tuple[float, float]]  # PDF pt coords
    path_length_pt: float


@dataclass
class PinTask:
    """One pin to process, produced by L0 discovery."""
    pdf_stem: str
    interface: str                 # e.g. "Heater"
    connector: str                 # e.g. "X305_3"
    pin_rect_pdf: tuple[float, float, float, float]
    anchor_xy_pdf: tuple[float, float]  # exit point on wire side
    pin_label_text: Optional[str]  # raw text inside the pin polygon, e.g. "1"
    l0_warnings: list[str] = field(default_factory=list)


@dataclass
class L1Result:
    """Output of L1 deterministic baseline for a single pin."""
    device_type: Optional[str]     # raw device name from Opus, may be None
    terminal: Optional[str]
    confidence: Optional[str]
    endpoint: Endpoint
    start_degree: int              # graph degree at the pin's wire entry node
    crop_path: Optional[Path]      # primary anchor crop sent to Opus
    opus_error: Optional[str] = None

    @property
    def metrics(self) -> dict[str, Any]:
        return {
            "start_degree": self.start_degree,
            "endpoint_kind": self.endpoint.kind,
            "endpoint_xy": list(self.endpoint.xy) if self.endpoint.xy else None,
            "path_length_pt": self.endpoint.path_length_pt,
            "opus_confidence": self.confidence,
        }


@dataclass
class Verdict:
    """Final decision for a pin. source ∈ {l1, l3, budget_fallback, l0_empty}."""
    source: str
    connected: bool
    device_type: Optional[str]
    reason: Optional[str] = None


@dataclass
class Context:
    """Runtime context shared with rules and tools."""
    pdf_path: Path
    png_path: Optional[Path]
    out_dir: Path
    pdf_stem: str
    page: Any                      # fitz.Page — typed loosely to keep types.py import-light
    png_img: Any = None            # PIL.Image
    scale_png_per_pt: float = 1.0
    client: Any = None             # anthropic.Anthropic


@dataclass
class PipelineResult:
    pdf_stem: str
    interfaces: list[dict[str, str]]   # v13 schema rows
    error: Optional[str] = None
```

- [ ] **Step 4: 写 `pipeline/registry.py`**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/registry.py`：

```python
"""Pluggable rule + tool registry.

Usage:
    @register_rule(id="R1_bfs_dead", description="...")
    def trigger(l1: L1Result) -> Optional[str]: ...

    @register_tool(name="recrop", description="...", input_schema={...})
    def execute(args: dict, ctx: Context) -> dict: ...
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional


@dataclass
class Rule:
    id: str
    description: str
    trigger: Callable[[Any], Optional[str]]   # (L1Result) -> reason or None


@dataclass
class Tool:
    name: str
    description: str
    input_schema: dict
    execute: Callable[[dict, Any], dict]      # (args, Context) -> result dict

    def anthropic_schema(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.input_schema,
        }


RULES_REGISTRY: dict[str, Rule] = {}
TOOLS_REGISTRY: dict[str, Tool] = {}


def register_rule(*, id: str, description: str):
    def deco(func):
        if id in RULES_REGISTRY:
            raise ValueError(f"duplicate rule id: {id}")
        RULES_REGISTRY[id] = Rule(id=id, description=description, trigger=func)
        return func
    return deco


def register_tool(*, name: str, description: str, input_schema: dict):
    def deco(func):
        if name in TOOLS_REGISTRY:
            raise ValueError(f"duplicate tool name: {name}")
        TOOLS_REGISTRY[name] = Tool(
            name=name, description=description,
            input_schema=input_schema, execute=func,
        )
        return func
    return deco


def load_all() -> None:
    """Import rules + tools packages so all decorators fire."""
    import importlib
    importlib.import_module("dcu_wiring_extract.pipeline.rules")
    importlib.import_module("dcu_wiring_extract.pipeline.tools")
```

- [ ] **Step 5: 写 `pipeline/tests/test_registry.py`**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/tests/test_registry.py`：

```python
"""Verify @register_rule / @register_tool work and auto-import populates registries."""
from dcu_wiring_extract.pipeline.registry import (
    RULES_REGISTRY, TOOLS_REGISTRY, register_rule, register_tool, load_all,
)


def test_register_rule_populates_registry():
    @register_rule(id="TEST_dummy_rule", description="dummy")
    def trigger(l1):
        return "always" if getattr(l1, "always", False) else None

    assert "TEST_dummy_rule" in RULES_REGISTRY
    assert RULES_REGISTRY["TEST_dummy_rule"].description == "dummy"
    # cleanup so duplicate-id check stays clean across tests
    del RULES_REGISTRY["TEST_dummy_rule"]


def test_register_tool_anthropic_schema():
    schema = {"type": "object", "properties": {"x": {"type": "integer"}},
              "required": ["x"]}

    @register_tool(name="TEST_dummy_tool", description="dummy", input_schema=schema)
    def execute(args, ctx):
        return {"echo": args["x"]}

    t = TOOLS_REGISTRY["TEST_dummy_tool"]
    assert t.anthropic_schema() == {
        "name": "TEST_dummy_tool",
        "description": "dummy",
        "input_schema": schema,
    }
    del TOOLS_REGISTRY["TEST_dummy_tool"]


def test_load_all_imports_rules_and_tools_packages():
    """After load_all(), the real rule + tool modules should have registered."""
    # At Task 1 time the packages are empty; just assert no ImportError.
    load_all()
    # Sanity: registries are dicts (may be empty here, will fill in later tasks).
    assert isinstance(RULES_REGISTRY, dict)
    assert isinstance(TOOLS_REGISTRY, dict)
```

- [ ] **Step 6: 跑测试**

Run:
```bash
source /home/chenxinyu/cl/test/venv/bin/activate && \
\
python -m pytest dcu_wiring_extract/pipeline/tests/test_registry.py -v
```

Expected: 3 个 test 全 PASS。如果 `ModuleNotFoundError: No module named 'dcu_wiring_extract'`，确认是从 `/home/chenxinyu/cl` 目录跑（包根目录），并检查 `pipeline/__init__.py` 存在。

- [ ] **Step 7: 写 conftest.py 确保 import 路径稳定**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/tests/conftest.py`：

```python
"""Make the pipeline package importable when pytest is run from any cwd."""
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]   # cl/
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
```

再跑一次确认从任意目录都行：

Run:
```bash
cd /tmp && python -m pytest /home/chenxinyu/cl/dcu_wiring_extract/pipeline/tests/test_registry.py -v
```

Expected: 3 个 test 全 PASS（即便 cwd 不在 cl 下也能 import）。

---

## Task 2: core/vector_trace.py（含两个 bug fix，TDD）

**目的：** 把 `batch_extract.py:90-146` 的 `build_pins_and_graph` 和 `trace_pin` 复制并修两个已确认 bug——
1. BFS 必须把 `'c'` (bezier) 路径段的首尾连进图（baseline 只连 `'l'`，吞 32% 几何）
2. BFS 走到 dead-end（路径尽头但不是 pin）时返回 `Endpoint(kind="dead_end", ...)`，而不是直接报 empty

**Files:**
- Create: `pipeline/core/vector_trace.py`
- Create: `pipeline/tests/test_vector_trace.py`

- [ ] **Step 1: 写失败测试——bezier 桥应当让两段直线连通**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/tests/test_vector_trace.py`：

```python
"""Vector layer BFS — must handle bezier bridges and dead-ends."""
from types import SimpleNamespace
from unittest.mock import MagicMock

from dcu_wiring_extract.pipeline.core.vector_trace import (
    _snap, _build_graph_from_drawings, trace_pin,
)


def _rect(x0, y0, x1, y1):
    return SimpleNamespace(x0=x0, y0=y0, x1=x1, y1=y1)


def _line(p1, p2):
    """Drawing item shaped like fitz returns for 'l'."""
    return ("l", SimpleNamespace(x=p1[0], y=p1[1]),
                 SimpleNamespace(x=p2[0], y=p2[1]))


def _curve(p1, c1, c2, p2):
    """Drawing item shaped like fitz returns for 'c': (kind, p1, c1, c2, p2)."""
    return ("c",
            SimpleNamespace(x=p1[0], y=p1[1]),
            SimpleNamespace(x=c1[0], y=c1[1]),
            SimpleNamespace(x=c2[0], y=c2[1]),
            SimpleNamespace(x=p2[0], y=p2[1]))


def test_bezier_curve_connects_two_lines():
    """L=line1 -- C=bezier-bridge -- L=line2 should form one connected graph."""
    drawings = [
        {"items": [_line((0, 0), (10, 0))], "fill": None, "rect": _rect(0, 0, 10, 1)},
        {"items": [_curve((10, 0), (10.5, -0.5), (10.5, 0.5), (11, 0))],
         "fill": None, "rect": _rect(10, -1, 11, 1)},
        {"items": [_line((11, 0), (20, 0))], "fill": None, "rect": _rect(11, 0, 20, 1)},
    ]
    graph = _build_graph_from_drawings(drawings, skip_ids=set())
    # _snap rounds to 0.5; (0,0) should reach (20,0).
    start, end = _snap((0, 0)), _snap((20, 0))
    seen = {start}
    stack = [start]
    while stack:
        n = stack.pop()
        for nb in graph.get(n, ()):
            if nb not in seen:
                seen.add(nb)
                stack.append(nb)
    assert end in seen, f"bezier did not bridge: graph={dict(graph)}"


def test_trace_pin_returns_dead_end_when_path_ends_inside_device():
    """BFS that walks to a non-pin leaf node should return Endpoint(kind='dead_end')."""
    # Pin polygon's wire entry at (0, 0); wire runs (0,0)->(10,0)->(15,0) leaf.
    pin = {"rect": _rect(-1, -1, 1, 1),
           "wire_entries": [(0, 0)], "id": 0, "orient": "H"}
    drawings = [
        {"items": [_line((0, 0), (10, 0)), _line((10, 0), (15, 0))],
         "fill": None, "rect": _rect(0, 0, 15, 1)},
    ]
    graph = _build_graph_from_drawings(drawings, skip_ids=set())
    pin_wire_nodes = {_snap((0, 0)): pin}
    ep = trace_pin(pin, graph, pin_wire_nodes)
    assert ep.kind == "dead_end", f"expected dead_end, got {ep.kind}"
    assert ep.xy == _snap((15, 0))


def test_trace_pin_returns_pin_when_endpoint_is_another_pin():
    pin_a = {"rect": _rect(-1, -1, 1, 1),
             "wire_entries": [(0, 0)], "id": 0, "orient": "H"}
    pin_b = {"rect": _rect(19, -1, 21, 1),
             "wire_entries": [(20, 0)], "id": 1, "orient": "H"}
    drawings = [
        {"items": [_line((0, 0), (20, 0))], "fill": None, "rect": _rect(0, 0, 20, 1)},
    ]
    graph = _build_graph_from_drawings(drawings, skip_ids=set())
    pin_wire_nodes = {_snap((0, 0)): pin_a, _snap((20, 0)): pin_b}
    ep = trace_pin(pin_a, graph, pin_wire_nodes)
    assert ep.kind == "pin"
    assert ep.pin_id == 1
    assert ep.xy == _snap((20, 0))


def test_trace_pin_returns_none_when_isolated():
    pin = {"rect": _rect(-1, -1, 1, 1),
           "wire_entries": [(0, 0)], "id": 0, "orient": "H"}
    graph = {}    # no edges from (0, 0)
    pin_wire_nodes = {_snap((0, 0)): pin}
    ep = trace_pin(pin, graph, pin_wire_nodes)
    assert ep.kind == "none"
    assert ep.xy is None
```

- [ ] **Step 2: 跑测试验证失败**

Run:
```bash
\
source test/venv/bin/activate && \
python -m pytest dcu_wiring_extract/pipeline/tests/test_vector_trace.py -v
```

Expected: `ImportError: cannot import name '_build_graph_from_drawings'` 或类似——模块还没建。

- [ ] **Step 3: 写实现**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/core/vector_trace.py`：

```python
"""PDF vector layer parsing + BFS pin tracing.

Two bug fixes vs the baseline (docs/dcu_wiring_extract/batch_extract.py):

1. 'c' (cubic bezier) path segments now bridge the graph by their first +
   last anchors. The baseline only walks 'l' segments and silently drops
   ~32% of geometry in real DCU PDFs — wire "bridges" that arc over other
   wires look like two disconnected line stubs to a line-only BFS.

2. BFS that walks to a non-pin leaf (a path tail that disappears into a
   device symbol's edge instead of hitting another yellow pin) now returns
   Endpoint(kind="dead_end", xy=<that leaf>) instead of None. Downstream
   crop+Opus can still answer at the dead-end location.
"""
from __future__ import annotations

from collections import Counter, defaultdict, deque
from typing import Any, Optional

from dcu_wiring_extract.pipeline.types import Endpoint


YELLOW = (1.0, 0.800000011920929, 0.0)


def _snap(pt) -> tuple[float, float]:
    """Round to 0.5 pt grid so float jitter doesn't fragment the graph."""
    if isinstance(pt, tuple):
        return (round(pt[0] * 2) / 2, round(pt[1] * 2) / 2)
    return (round(pt.x * 2) / 2, round(pt.y * 2) / 2)


def _pin_wire_entries(drawing) -> Optional[tuple[str, list[tuple[float, float]]]]:
    """Return (orientation, [wire-entry points]) for a yellow pin polygon."""
    bb = drawing["rect"]
    w, h = bb.x1 - bb.x0, bb.y1 - bb.y0
    if w < 2 or h < 2 or max(w, h) / min(w, h) < 1.7:
        return None
    orient = "H" if w > h else "V"
    l_items = [it for it in drawing["items"] if it[0] == "l"]
    if l_items:
        xc, yc = Counter(), Counter()
        for it in l_items:
            xc[round(it[1].x, 1)] += 1
            xc[round(it[2].x, 1)] += 1
            yc[round(it[1].y, 1)] += 1
            yc[round(it[2].y, 1)] += 1
        if orient == "H":
            flat_x = max(xc.items(), key=lambda kv: kv[1])[0]
            return orient, [(flat_x, (bb.y0 + bb.y1) / 2)]
        flat_y = max(yc.items(), key=lambda kv: kv[1])[0]
        return orient, [((bb.x0 + bb.x1) / 2, flat_y)]
    mx, my = (bb.x0 + bb.x1) / 2, (bb.y0 + bb.y1) / 2
    return orient, [(bb.x0, my), (bb.x1, my), (mx, bb.y0), (mx, bb.y1)]


def _build_graph_from_drawings(drawings, skip_ids: set[int]) -> dict:
    """Build adjacency graph from drawing items, skipping yellow pin polygons.

    Bug fix #1: also bridge 'c' (bezier) by its first and last anchors.
    'qu' (quadratic) is rare (~1 per DCU PDF) — same treatment for safety.
    'l' (line) is the original behavior.
    'c' control points (it[2], it[3]) are ignored — topology only cares about
    endpoints.
    """
    graph: dict[tuple[float, float], set] = defaultdict(set)
    for idx, d in enumerate(drawings):
        if idx in skip_ids:
            continue
        for it in d.get("items", ()):
            kind = it[0]
            if kind == "l":
                a, b = _snap(it[1]), _snap(it[2])
            elif kind == "c":
                a, b = _snap(it[1]), _snap(it[4])   # first + last anchor
            elif kind == "qu":
                a, b = _snap(it[1]), _snap(it[3])
            else:
                continue
            if a == b:
                continue
            graph[a].add(b)
            graph[b].add(a)
    return graph


def build_pins_and_graph(page) -> tuple[list[dict], dict, dict]:
    """Wrap fitz Page → (pins, graph, pin_wire_nodes)."""
    drs = page.get_drawings()
    pin_ids: set[int] = set()
    pins: list[dict] = []
    for idx, d in enumerate(drs):
        if d.get("fill") != YELLOW:
            continue
        res = _pin_wire_entries(d)
        if not res:
            continue
        orient, entries = res
        pins.append({
            "rect": d["rect"], "wire_entries": entries,
            "id": idx, "orient": orient,
        })
        pin_ids.add(idx)

    # dedupe pins by rect
    seen, uniq = set(), []
    for p in pins:
        k = (round(p["rect"].x0, 1), round(p["rect"].y0, 1),
             round(p["rect"].x1, 1), round(p["rect"].y1, 1))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(p)
    pins = uniq

    graph = _build_graph_from_drawings(drs, skip_ids=pin_ids)

    pin_wire_nodes: dict[tuple[float, float], dict] = {}
    for pn in pins:
        for we in pn["wire_entries"]:
            pin_wire_nodes[_snap(we)] = pn
    return pins, graph, pin_wire_nodes


def _path_length_pt(path: list[tuple[float, float]]) -> float:
    total = 0.0
    for i in range(1, len(path)):
        dx = path[i][0] - path[i - 1][0]
        dy = path[i][1] - path[i - 1][1]
        total += (dx * dx + dy * dy) ** 0.5
    return total


def trace_pin(pn: dict, graph: dict, pin_wire_nodes: dict) -> Endpoint:
    """BFS from a pin's wire entry. Three outcomes:

    - reaches another yellow pin           -> Endpoint(kind='pin', pin_id, xy)
    - exhausts queue without hitting a pin -> Endpoint(kind='dead_end', xy=deepest non-pin node)
    - no edges at all from any entry       -> Endpoint(kind='none', xy=None)
    """
    starts = [_snap(we) for we in pn["wire_entries"]]
    visited = set(starts)
    q = deque([(s, [s]) for s in starts if s in graph])
    if not q:
        return Endpoint(kind="none", pin_id=None, xy=None, path_length_pt=0.0)

    deepest_path: list[tuple[float, float]] = []
    while q:
        node, path = q.popleft()
        if len(path) > len(deepest_path):
            deepest_path = path
        for nb in graph.get(node, ()):
            if nb in visited:
                continue
            visited.add(nb)
            new_path = path + [nb]
            if nb in pin_wire_nodes and pin_wire_nodes[nb] is not pn:
                target = pin_wire_nodes[nb]
                return Endpoint(kind="pin", pin_id=target["id"], xy=nb,
                                path_length_pt=_path_length_pt(new_path))
            q.append((nb, new_path))

    # Bug fix #2: BFS finished without hitting another pin. The wire physically
    # ends somewhere — return the deepest non-pin node as a dead-end endpoint
    # so L1 can still crop+Opus there.
    if deepest_path and deepest_path[-1] not in pin_wire_nodes:
        return Endpoint(kind="dead_end", pin_id=None, xy=deepest_path[-1],
                        path_length_pt=_path_length_pt(deepest_path))
    return Endpoint(kind="none", pin_id=None, xy=None, path_length_pt=0.0)
```

- [ ] **Step 4: 跑测试验证通过**

Run:
```bash
cd /home/chenxinyu/cl && \
python -m pytest dcu_wiring_extract/pipeline/tests/test_vector_trace.py -v
```

Expected: 4 个 test 全 PASS。

- [ ] **Step 5: 在真 PDF 上手动 smoke-check**

Run:
```bash
cd /home/chenxinyu/cl && python - << 'PY'
import fitz
from dcu_wiring_extract.pipeline.core.vector_trace import (
    build_pins_and_graph, trace_pin,
)

doc = fitz.open("test/pdfs/archived/1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.pdf")
page = doc[0]
pins, graph, pwn = build_pins_and_graph(page)
print(f"pins={len(pins)} graph_nodes={len(graph)} pin_wire_nodes={len(pwn)}")
ends = {"pin": 0, "dead_end": 0, "none": 0}
for p in pins:
    ep = trace_pin(p, graph, pwn)
    ends[ep.kind] += 1
print("endpoint kinds:", ends)
PY
```

Expected:
- `pins=` 数量约 60~80（量级），`graph_nodes` 应当显著大于 baseline（`'c'` 已并入）
- `endpoint kinds:` 中 `dead_end` > 0（spec §4.2 bug 2 已修），三个数加起来 = pins 数量

---

## Task 3: core/pdf_png_crop.py

**目的：** 把 `batch_extract.py:205-222` 的 `crop_with_anchor` 改为接受**任意 PDF 坐标中心点**（不只是 endpoint rect），并支持多次裁同 PNG（L3 工具 recrop 用）。

**Files:**
- Create: `pipeline/core/pdf_png_crop.py`
- Create: `pipeline/tests/test_pdf_png_crop.py`

- [ ] **Step 1: 写失败测试**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/tests/test_pdf_png_crop.py`：

```python
"""crop_with_anchor — center-based crop + red anchor + PDF→PNG scale."""
from pathlib import Path

from PIL import Image

from dcu_wiring_extract.pipeline.core.pdf_png_crop import crop_with_anchor


def _make_white(w, h, path):
    Image.new("RGB", (w, h), (255, 255, 255)).save(path)


def test_crop_centered_at_pdf_point(tmp_path):
    src = tmp_path / "src.png"
    _make_white(1000, 1000, src)
    img = Image.open(src).convert("RGB")
    out = tmp_path / "crop.png"
    crop = crop_with_anchor(img, scale=2.0, center_xy_pdf=(100, 100),
                            pad=50, out_path=out)
    # PDF (100,100) * scale 2 = PNG (200, 200). pad=50 → bbox (150,150)-(250,250).
    assert crop.size == (100, 100)
    assert out.exists()


def test_crop_clamps_at_image_edge(tmp_path):
    src = tmp_path / "src.png"
    _make_white(400, 400, src)
    img = Image.open(src).convert("RGB")
    crop = crop_with_anchor(img, scale=1.0, center_xy_pdf=(5, 5),
                            pad=50, out_path=None)
    # Center at PNG (5,5) - clamps to (0,0)-(55,55)
    assert crop.size == (55, 55)


def test_crop_draws_red_anchor(tmp_path):
    src = tmp_path / "src.png"
    _make_white(200, 200, src)
    img = Image.open(src).convert("RGB")
    crop = crop_with_anchor(img, scale=1.0, center_xy_pdf=(100, 100),
                            pad=50, out_path=None)
    pixels = list(crop.getdata())
    has_red = any(r > 200 and g < 80 and b < 80 for r, g, b in pixels)
    assert has_red, "expected red anchor pixels on the crop"
```

- [ ] **Step 2: 跑测试验证失败**

Run:
```bash
cd /home/chenxinyu/cl && python -m pytest dcu_wiring_extract/pipeline/tests/test_pdf_png_crop.py -v
```

Expected: `ImportError`.

- [ ] **Step 3: 写实现**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/core/pdf_png_crop.py`：

```python
"""Crop PNG around a PDF-coord point and draw a red anchor for Opus."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw


DEFAULT_PAD_PX = 700
ANCHOR_RADIUS_PX = 28
ANCHOR_LINE_WIDTH = 4
ANCHOR_CIRCLE_WIDTH = 8


def crop_with_anchor(
    png_img: Image.Image,
    scale: float,
    center_xy_pdf: tuple[float, float],
    pad: int = DEFAULT_PAD_PX,
    out_path: Optional[Path] = None,
) -> Image.Image:
    """Crop `png_img` around the PNG-projection of a PDF point, mark with red.

    - `scale`: PNG pixels per PDF point (== png_w / pdf_w_pt).
    - `pad`: half-window in PNG pixels.
    - Anchor (red circle + crosshair) is drawn at the cropped center.
    - If the center is near an edge, the crop is clamped (asymmetric).
    """
    cx = center_xy_pdf[0] * scale
    cy = center_xy_pdf[1] * scale
    x0 = max(0, int(cx - pad))
    y0 = max(0, int(cy - pad))
    x1 = min(png_img.size[0], int(cx + pad))
    y1 = min(png_img.size[1], int(cy + pad))
    crop = png_img.crop((x0, y0, x1, y1)).copy()
    draw = ImageDraw.Draw(crop)
    ax, ay = cx - x0, cy - y0
    r = ANCHOR_RADIUS_PX
    draw.ellipse((ax - r, ay - r, ax + r, ay + r),
                 outline="red", width=ANCHOR_CIRCLE_WIDTH)
    draw.line((ax - r * 2, ay, ax + r * 2, ay),
              fill="red", width=ANCHOR_LINE_WIDTH)
    draw.line((ax, ay - r * 2, ax, ay + r * 2),
              fill="red", width=ANCHOR_LINE_WIDTH)
    if out_path is not None:
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        crop.save(out_path)
    return crop
```

- [ ] **Step 4: 跑测试验证通过**

Run:
```bash
cd /home/chenxinyu/cl && python -m pytest dcu_wiring_extract/pipeline/tests/test_pdf_png_crop.py -v
```

Expected: 3 个 test 全 PASS。

---

## Task 4: core/ask_opus.py

**目的：** 封装 baseline `ask_opus`（去 ```json fence、1 次重试），但接受任意 system prompt（baseline 写死了一种），且不传 `temperature`（litellm + Opus 4.7 限制，见 memory `project_cl_claude_api`）。

**Files:**
- Create: `pipeline/core/ask_opus.py`
- Create: `pipeline/tests/test_ask_opus.py`

- [ ] **Step 1: 写测试（mock anthropic）**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/tests/test_ask_opus.py`：

```python
"""ask_opus — JSON fence stripping, retry, error capture."""
from pathlib import Path
from unittest.mock import MagicMock, patch

from PIL import Image

from dcu_wiring_extract.pipeline.core.ask_opus import ask_opus


def _make_png(tmp_path) -> Path:
    p = tmp_path / "x.png"
    Image.new("RGB", (10, 10), (255, 255, 255)).save(p)
    return p


def _mock_response(text: str) -> MagicMock:
    resp = MagicMock()
    resp.content = [MagicMock(text=text)]
    resp.usage.input_tokens = 100
    resp.usage.output_tokens = 50
    return resp


def test_strips_json_fence(tmp_path):
    client = MagicMock()
    client.messages.create.return_value = _mock_response(
        '```json\n{"device": "Foo", "terminal": "+"}\n```'
    )
    out = ask_opus(client, _make_png(tmp_path), hint="h", system_prompt="s")
    assert out == {"device": "Foo", "terminal": "+"}


def test_no_temperature_in_call(tmp_path):
    """Opus 4.7 via litellm rejects temperature; ask_opus must omit it."""
    client = MagicMock()
    client.messages.create.return_value = _mock_response('{"device":"X","terminal":""}')
    ask_opus(client, _make_png(tmp_path), hint="h", system_prompt="s")
    _, kwargs = client.messages.create.call_args
    assert "temperature" not in kwargs, f"temperature leaked: {kwargs}"
    assert kwargs["model"] == "claude-opus-4-7"


def test_retries_once_then_returns_error(tmp_path):
    client = MagicMock()
    client.messages.create.side_effect = RuntimeError("boom")
    out = ask_opus(client, _make_png(tmp_path), hint="h", system_prompt="s",
                   retries=1)
    assert "error" in out
    assert "boom" in out["error"]
    assert client.messages.create.call_count == 2   # initial + 1 retry


def test_returns_error_on_invalid_json(tmp_path):
    client = MagicMock()
    client.messages.create.return_value = _mock_response("not json at all")
    out = ask_opus(client, _make_png(tmp_path), hint="h", system_prompt="s",
                   retries=0)
    assert "error" in out
```

- [ ] **Step 2: 跑测试验证失败**

Run:
```bash
python -m pytest dcu_wiring_extract/pipeline/tests/test_ask_opus.py -v
```

Expected: `ImportError`.

- [ ] **Step 3: 写实现**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/core/ask_opus.py`：

```python
"""Wrap anthropic.messages.create for vision Q&A on a single PNG."""
from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from typing import Any


MODEL = "claude-opus-4-7"
MAX_TOKENS = 400


def _strip_fence(txt: str) -> str:
    txt = txt.strip()
    if not txt.startswith("```"):
        return txt
    txt = txt.strip("`")
    if "\n" in txt:
        txt = txt.split("\n", 1)[1]
    if txt.endswith("```"):
        txt = txt[:-3]
    if txt.startswith("json"):
        txt = txt[4:]
    return txt.strip()


def ask_opus(
    client: Any,
    crop_path: Path,
    hint: str,
    system_prompt: str,
    retries: int = 1,
) -> dict:
    """Call Opus 4.7 with one PNG + a text hint, parse JSON reply.

    No temperature param — litellm proxy + Opus 4.7 rejects it
    (see memory project_cl_claude_api).
    """
    img_b64 = base64.b64encode(Path(crop_path).read_bytes()).decode()
    last_err: str = ""
    for _ in range(retries + 1):
        try:
            resp = client.messages.create(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                system=system_prompt,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "image",
                         "source": {"type": "base64",
                                    "media_type": "image/png",
                                    "data": img_b64}},
                        {"type": "text", "text": hint},
                    ],
                }],
            )
            txt = resp.content[0].text
            return json.loads(_strip_fence(txt))
        except Exception as e:
            last_err = str(e)
            time.sleep(1)
    return {"error": last_err}
```

- [ ] **Step 4: 跑测试验证通过**

Run:
```bash
cd /home/chenxinyu/cl && python -m pytest dcu_wiring_extract/pipeline/tests/test_ask_opus.py -v
```

Expected: 4 个 test 全 PASS。

---

## Task 5: l0_discovery.py 上半——locate_dcu + find_interface_labels + filter_non_dbus

**目的：** L0 第一阶段：在 PDF 矢量层定位 DCU 外框，抓 DCU 内壁的文字 span 作为 interface 标签，排掉所有含 `d_bus`/`d-bus`/`dbus` 的标签。

**Files:**
- Create: `pipeline/l0_discovery.py`（先写上半，下半在 Task 6 补）
- Create: `pipeline/tests/test_l0_discovery.py`

- [ ] **Step 1: 写测试（用真 PDF 1 号文件作 fixture）**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/tests/test_l0_discovery.py`：

```python
"""L0 discovery — DCU bbox, interface labels, non-DBus filter."""
import fitz
import pytest

from dcu_wiring_extract.pipeline.l0_discovery import (
    locate_dcu, find_interface_labels, filter_non_dbus,
)


PDF_FIXTURE = (
    "/home/chenxinyu/cl/test/pdfs/archived/"
    "1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.pdf"
)


@pytest.fixture(scope="module")
def page():
    doc = fitz.open(PDF_FIXTURE)
    return doc[0]


def test_locate_dcu_returns_top_right_rect(page):
    rect = locate_dcu(page)
    assert rect is not None, "DCU not located in PDF 1"
    # PDF 1 has DCU in the top-right quadrant. Sanity check.
    page_w, page_h = page.rect.width, page.rect.height
    cx = (rect.x0 + rect.x1) / 2
    cy = (rect.y0 + rect.y1) / 2
    assert cx > page_w / 2, f"DCU center x={cx} not on right half"
    assert cy < page_h / 2, f"DCU center y={cy} not on top half"


def test_find_interface_labels_includes_known_names(page):
    rect = locate_dcu(page)
    labels = find_interface_labels(page, rect)
    label_texts = {lb["text"] for lb in labels}
    # PDF 1 ground truth has Heater, Illumination, Ext. door sensor.
    assert any("Heater" in t for t in label_texts), f"missing Heater: {label_texts}"
    assert any("Illumination" in t for t in label_texts), f"missing Illumination: {label_texts}"


def test_filter_non_dbus_drops_dbus_variants():
    labels = [
        {"text": "Heater", "xy": (0, 0)},
        {"text": "D_Bus", "xy": (0, 0)},
        {"text": "d-bus rear", "xy": (0, 0)},
        {"text": "DBus_main", "xy": (0, 0)},
        {"text": "Illumination", "xy": (0, 0)},
    ]
    kept = filter_non_dbus(labels)
    texts = {lb["text"] for lb in kept}
    assert texts == {"Heater", "Illumination"}
```

- [ ] **Step 2: 跑测试验证失败**

Run:
```bash
cd /home/chenxinyu/cl && python -m pytest dcu_wiring_extract/pipeline/tests/test_l0_discovery.py -v
```

Expected: `ImportError`.

- [ ] **Step 3: 写 `locate_dcu`、`find_interface_labels`、`filter_non_dbus`**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/l0_discovery.py`（先写上半部分；下半在 Task 6 追加，不要覆盖）：

```python
"""L0: discover DCU pins worth processing.

Stage layout (Task 5 writes the first three; Task 6 appends the rest):

    locate_dcu(page) -> fitz.Rect | None
    find_interface_labels(page, dcu_rect) -> list[{text, xy, rect}]
    filter_non_dbus(labels) -> list[...]
    resolve_pin_groups(page, dcu_rect, labels, all_pins) -> list[{interface, connector_xcode, pins:[pin_obj]}]
    number_pins(page, group) -> list[{label_text, pin_obj}]
    filter_has_external_wire(group_numbered, graph, pin_wire_nodes) -> list[PinTask]
    discover(page, pdf_stem) -> list[PinTask]
"""
from __future__ import annotations

import re
from typing import Optional

import fitz


DBUS_RE = re.compile(r"d[_\-]?bus", re.IGNORECASE)
DCU_KEYWORD = "DCU"
LABEL_MARGIN_PT = 8.0     # text spans within this many pt inside the DCU border count as interface labels


def locate_dcu(page: fitz.Page) -> Optional[fitz.Rect]:
    """Find the rectangle stroke that surrounds the 'DCU' text label.

    Heuristic:
      1. Find every text occurrence of 'DCU' (case-sensitive — schematic uses caps).
      2. For each, find the smallest stroked rectangle in page.get_drawings()
         that contains the text's bbox.
      3. Return the largest such rect (the ECU frame, not nested badges).
    """
    matches = [w for w in page.get_text("words") if w[4].strip() == DCU_KEYWORD]
    if not matches:
        return None
    candidates = []
    drawings = page.get_drawings()
    for w in matches:
        wx0, wy0, wx1, wy1 = w[:4]
        text_rect = fitz.Rect(wx0, wy0, wx1, wy1)
        containing = []
        for d in drawings:
            r = d.get("rect")
            if r is None:
                continue
            # require a stroke (frame), not just a fill
            if d.get("color") is None and d.get("stroke") is None:
                continue
            if (r.x0 <= text_rect.x0 and r.y0 <= text_rect.y0
                    and r.x1 >= text_rect.x1 and r.y1 >= text_rect.y1):
                area = (r.x1 - r.x0) * (r.y1 - r.y0)
                containing.append((area, r))
        if containing:
            # pick the *largest* containing rect = the ECU outer frame
            containing.sort(reverse=True)
            candidates.append(containing[0])
    if not candidates:
        return None
    candidates.sort(reverse=True)   # largest first
    return candidates[0][1]


def find_interface_labels(page: fitz.Page,
                          dcu_rect: fitz.Rect) -> list[dict]:
    """Return text spans sitting on the inner edge of the DCU frame.

    Approximation: any word fully inside the DCU rect AND within
    LABEL_MARGIN_PT of one of the four inner borders. Excludes the literal
    'DCU' text and bare X-code tokens (those are connector names, not
    interface labels).
    """
    x_code_re = re.compile(r"^X\d{3}(_\d+)?$")
    words = page.get_text("words")
    labels = []
    for w in words:
        wx0, wy0, wx1, wy1, text = w[:5]
        text = text.strip()
        if not text or text == DCU_KEYWORD or x_code_re.match(text):
            continue
        if not (dcu_rect.x0 <= wx0 and wx1 <= dcu_rect.x1
                and dcu_rect.y0 <= wy0 and wy1 <= dcu_rect.y1):
            continue
        near_left   = (wx0 - dcu_rect.x0) < LABEL_MARGIN_PT * 6
        near_right  = (dcu_rect.x1 - wx1) < LABEL_MARGIN_PT * 6
        near_top    = (wy0 - dcu_rect.y0) < LABEL_MARGIN_PT * 6
        near_bottom = (dcu_rect.y1 - wy1) < LABEL_MARGIN_PT * 6
        if not (near_left or near_right or near_top or near_bottom):
            continue
        labels.append({
            "text": text,
            "xy": ((wx0 + wx1) / 2, (wy0 + wy1) / 2),
            "rect": fitz.Rect(wx0, wy0, wx1, wy1),
        })

    # Adjacent words on the same row often belong to one label
    # (e.g. "Ext.", "door", "sensor"). Greedy merge by y proximity + x adjacency.
    labels.sort(key=lambda lb: (round(lb["xy"][1], 1), lb["xy"][0]))
    merged: list[dict] = []
    for lb in labels:
        if merged:
            prev = merged[-1]
            same_row = abs(lb["xy"][1] - prev["xy"][1]) < 3
            close_x = (lb["rect"].x0 - prev["rect"].x1) < 6
            if same_row and close_x:
                prev["text"] = prev["text"] + " " + lb["text"]
                prev["rect"] = fitz.Rect(prev["rect"].x0, prev["rect"].y0,
                                          lb["rect"].x1, lb["rect"].y1)
                prev["xy"] = ((prev["rect"].x0 + prev["rect"].x1) / 2,
                              (prev["rect"].y0 + prev["rect"].y1) / 2)
                continue
        merged.append(dict(lb))
    return merged


def filter_non_dbus(labels: list[dict]) -> list[dict]:
    """Drop any label whose text contains 'd_bus' / 'd-bus' / 'dbus' (case-insens)."""
    return [lb for lb in labels if not DBUS_RE.search(lb["text"])]
```

- [ ] **Step 4: 跑测试验证通过**

Run:
```bash
cd /home/chenxinyu/cl && python -m pytest dcu_wiring_extract/pipeline/tests/test_l0_discovery.py -v
```

Expected: 3 个 test 全 PASS。如果 `locate_dcu` 返回 None 或框错，先用 `python -c "import fitz; doc=fitz.open('...'); print([w for w in doc[0].get_text('words') if w[4]=='DCU'])"` 看 PDF 里 DCU 文本是否真的存在；不存在则 spec 假设有问题，停下来 escalate。

如果 `find_interface_labels` 没找到 Heater/Illumination：
- 先 print 所有 labels 看是否被 margin 过严过滤掉；调大 `LABEL_MARGIN_PT * 6` 这个 magic 数到 `* 10`
- 不要 hardcode 已知 interface 名单——这是 L0，靠 PDF 文本

---

## Task 6: l0_discovery.py 下半——resolve_pin_groups + number_pins + filter_has_external_wire + discover

**目的：** L0 第二阶段：每个 interface 标签 → 找它对应的一列 pin（黄色多边形）+ 旁边的 X-code → 按 v13 规则编号 → 矢量度 ≥1 进 worklist。

**Files:**
- Modify: `pipeline/l0_discovery.py`（append，不动 Task 5 已写的）
- Modify: `pipeline/tests/test_l0_discovery.py`（append 测试）

- [ ] **Step 1: append 新测试**

把以下追加到 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/tests/test_l0_discovery.py`：

```python
from dcu_wiring_extract.pipeline.l0_discovery import (
    resolve_pin_groups, number_pins, filter_has_external_wire, discover,
)
from dcu_wiring_extract.pipeline.core.vector_trace import build_pins_and_graph


def test_resolve_pin_groups_picks_closest_xcode_column(page):
    rect = locate_dcu(page)
    labels = filter_non_dbus(find_interface_labels(page, rect))
    pins, _, _ = build_pins_and_graph(page)
    groups = resolve_pin_groups(page, rect, labels, pins)
    # PDF 1 should have at least 3 non-DBus groups (Heater, Illumination, Ext. door sensor).
    assert len(groups) >= 3
    xcodes = {g["connector_xcode"] for g in groups}
    # Ground truth uses X304/X305/X309/X310
    assert xcodes & {"X304", "X305", "X309", "X310"}, f"unexpected xcodes: {xcodes}"


def test_number_pins_with_explicit_one(page):
    """v13 rule 1: pin labeled '1' anchors numbering, others count outward (incl. empty)."""
    rect = locate_dcu(page)
    labels = filter_non_dbus(find_interface_labels(page, rect))
    pins, _, _ = build_pins_and_graph(page)
    groups = resolve_pin_groups(page, rect, labels, pins)
    for g in groups:
        numbered = number_pins(page, g)
        # Every pin in the group must be assigned a numeric label '1'..'N'.
        labels_assigned = [n["pin_number"] for n in numbered]
        assert all(isinstance(x, int) and x >= 1 for x in labels_assigned), \
            f"group {g['connector_xcode']} numbering failed: {labels_assigned}"
        assert len(set(labels_assigned)) == len(labels_assigned), \
            f"duplicate numbers in {g['connector_xcode']}: {labels_assigned}"


def test_discover_returns_pin_tasks_with_v13_connector_format(page):
    """End-to-end L0: PinTasks with connector like 'X305_3' and an anchor xy."""
    tasks = discover(page, pdf_stem="1_test")
    assert len(tasks) > 0
    sample = tasks[0]
    assert sample.pdf_stem == "1_test"
    assert "_" in sample.connector
    assert sample.connector.split("_")[0].startswith("X")
    assert isinstance(sample.anchor_xy_pdf, tuple) and len(sample.anchor_xy_pdf) == 2
    assert sample.interface  # non-empty
```

- [ ] **Step 2: 跑测试验证失败**

Run:
```bash
python -m pytest dcu_wiring_extract/pipeline/tests/test_l0_discovery.py -v
```

Expected: 后 3 个新 test ImportError。

- [ ] **Step 3: 追加实现到 `pipeline/l0_discovery.py`**

在文件末尾追加：

```python
from collections import defaultdict

from dcu_wiring_extract.pipeline.core.vector_trace import (
    YELLOW, _snap, build_pins_and_graph,
)
from dcu_wiring_extract.pipeline.types import PinTask


X_CODE_RE = re.compile(r"^X\d{3}$")
GROUP_X_TOLERANCE_PT = 40.0     # how far an X-code text can sit from its pin column
GROUP_Y_LABEL_RADIUS_PT = 30.0   # vertical distance from interface label to its pin column header


def _pin_center(pin: dict) -> tuple[float, float]:
    r = pin["rect"]
    return ((r.x0 + r.x1) / 2, (r.y0 + r.y1) / 2)


def resolve_pin_groups(
    page: fitz.Page,
    dcu_rect: fitz.Rect,
    labels: list[dict],
    all_pins: list[dict],
) -> list[dict]:
    """For each interface label, find its column of yellow pins + the X-code text.

    Strategy:
      1. Build map (X-code text -> bbox) by scanning page words.
      2. For each label, search outward toward the DCU border for the closest
         X-code text; the column of pins between them belongs to this label.
    """
    words = page.get_text("words")
    x_code_locs = [
        (X_CODE_RE.match(w[4].strip()).group(0),
         (w[0] + w[2]) / 2, (w[1] + w[3]) / 2)
        for w in words if X_CODE_RE.match(w[4].strip())
    ]

    groups: list[dict] = []
    for lb in labels:
        lx, ly = lb["xy"]
        # nearest X-code text within reach
        cands = [(abs(x - lx) + abs(y - ly), code, x, y)
                 for (code, x, y) in x_code_locs
                 if abs(x - lx) < GROUP_X_TOLERANCE_PT * 3]
        if not cands:
            continue
        cands.sort()
        _, code, cx_text, cy_text = cands[0]

        # pins in the column under the X-code label
        col_pins = []
        for p in all_pins:
            px, py = _pin_center(p)
            if abs(px - cx_text) < GROUP_X_TOLERANCE_PT and py > min(cy_text, ly) - 5:
                col_pins.append(p)
        # sort top-to-bottom (left-edge column) or left-to-right (bottom-edge)
        col_pins.sort(key=lambda p: (_pin_center(p)[1], _pin_center(p)[0]))
        if not col_pins:
            continue
        groups.append({
            "interface": lb["text"],
            "connector_xcode": code,
            "label_xy": lb["xy"],
            "xcode_xy": (cx_text, cy_text),
            "pins": col_pins,
        })
    return groups


def _pin_text_label(page: fitz.Page, pin: dict) -> Optional[str]:
    """Return the text that sits *inside* the pin polygon (e.g. '1')."""
    r = pin["rect"]
    for w in page.get_text("words"):
        wx0, wy0, wx1, wy1, text = w[:5]
        if (r.x0 <= wx0 and wx1 <= r.x1
                and r.y0 <= wy0 and wy1 <= r.y1):
            t = text.strip()
            if t:
                return t
    return None


def number_pins(page: fitz.Page, group: dict) -> list[dict]:
    """Apply v13 numbering rules.

    Rule 1: If any pin in the group has internal text '1', that pin is #1;
            adjacent pins increment in the away-from-#1 direction.
    Rule 2: Fallback — leftmost pin (bottom-edge column) or topmost (left-edge column)
            is #1.

    Returns list of dicts {pin_number, pin_obj, pin_label_text}.
    """
    pins = list(group["pins"])
    labels_inner = [(p, _pin_text_label(page, p)) for p in pins]

    pin1_idx: Optional[int] = None
    for i, (p, t) in enumerate(labels_inner):
        if t == "1":
            pin1_idx = i
            break

    if pin1_idx is None:
        # Rule 2 fallback. Pin polygons in `pins` are already sorted ascending
        # by (y, x), so index 0 = topmost / leftmost.
        pin1_idx = 0

    # Pins are sorted by (y, x); numbering walks outward from pin1_idx.
    # Spec: "未接线的 pin 也要进行计算加 pin 的序列" — so the slot at
    # index pin1_idx gets #1, index pin1_idx+k gets #(1+k), pin1_idx-k gets... -
    # in practice v13 wiring diagrams always grow in one direction from the
    # labeled "1" because "1" sits at the top/left. We assert that here and
    # raise PinNumberingError if "1" is found in the middle of the column.
    if pin1_idx != 0:
        raise PinNumberingError(
            f"group {group['connector_xcode']}: pin '1' at index {pin1_idx} "
            f"of {len(pins)} — not at column head. Spec assumes head; "
            f"add a rule to handle this case before continuing."
        )

    numbered = []
    for i, (p, t) in enumerate(labels_inner):
        numbered.append({
            "pin_number": i + 1,
            "pin_obj": p,
            "pin_label_text": t,
        })
    return numbered


class PinNumberingError(RuntimeError):
    pass


def _pin_external_anchor(pin: dict, dcu_rect: fitz.Rect) -> tuple[float, float]:
    """Wire entry point on the side facing AWAY from the DCU center."""
    cx_dcu = (dcu_rect.x0 + dcu_rect.x1) / 2
    cy_dcu = (dcu_rect.y0 + dcu_rect.y1) / 2
    px = (pin["rect"].x0 + pin["rect"].x1) / 2
    py = (pin["rect"].y0 + pin["rect"].y1) / 2
    # pick the wire_entry farthest from the DCU center
    best = max(pin["wire_entries"],
               key=lambda we: (we[0] - cx_dcu) ** 2 + (we[1] - cy_dcu) ** 2)
    return best


def filter_has_external_wire(
    numbered: list[dict],
    graph: dict,
    pin_wire_nodes: dict,
    interface_name: str,
    connector_xcode: str,
    dcu_rect: fitz.Rect,
    pdf_stem: str,
) -> list[PinTask]:
    """Vector-layer pre-filter: degree 0 at the external entry → L0 empty (skipped)."""
    out: list[PinTask] = []
    for n in numbered:
        p = n["pin_obj"]
        anchor = _pin_external_anchor(p, dcu_rect)
        deg = len(graph.get(_snap(anchor), ()))
        if deg == 0:
            continue   # L0-empty: do not enter worklist
        out.append(PinTask(
            pdf_stem=pdf_stem,
            interface=interface_name,
            connector=f"{connector_xcode}_{n['pin_number']}",
            pin_rect_pdf=(p["rect"].x0, p["rect"].y0, p["rect"].x1, p["rect"].y1),
            anchor_xy_pdf=anchor,
            pin_label_text=n["pin_label_text"],
            l0_warnings=[],
        ))
    return out


def discover(page: fitz.Page, pdf_stem: str) -> list[PinTask]:
    """End-to-end L0: page -> list[PinTask] ready for L1."""
    dcu_rect = locate_dcu(page)
    if dcu_rect is None:
        return []
    labels = filter_non_dbus(find_interface_labels(page, dcu_rect))
    if not labels:
        return []
    pins, graph, pin_wire_nodes = build_pins_and_graph(page)
    groups = resolve_pin_groups(page, dcu_rect, labels, pins)
    out: list[PinTask] = []
    for g in groups:
        try:
            numbered = number_pins(page, g)
        except PinNumberingError:
            continue   # skip this group; controller will log warning
        tasks = filter_has_external_wire(
            numbered, graph, pin_wire_nodes,
            interface_name=g["interface"],
            connector_xcode=g["connector_xcode"],
            dcu_rect=dcu_rect,
            pdf_stem=pdf_stem,
        )
        out.extend(tasks)
    return out
```

- [ ] **Step 4: 跑测试验证通过**

Run:
```bash
cd /home/chenxinyu/cl && python -m pytest dcu_wiring_extract/pipeline/tests/test_l0_discovery.py -v
```

Expected: 6 个 test 全 PASS。

- [ ] **Step 5: 在所有 11 个 PDF 上 smoke-check**

Run:
```bash
cd /home/chenxinyu/cl && python - << 'PY'
import fitz
from pathlib import Path
from dcu_wiring_extract.pipeline.l0_discovery import discover

for pdf in sorted(Path("test/pdfs/archived").glob("*.pdf")):
    doc = fitz.open(str(pdf))
    tasks = discover(doc[0], pdf.stem)
    by_iface = {}
    for t in tasks:
        by_iface.setdefault(t.interface, []).append(t.connector)
    print(f"{pdf.stem[:40]:40s}  tasks={len(tasks):3d}  ifaces={dict((k, len(v)) for k, v in by_iface.items())}")
PY
```

Expected:
- 11 行打印，每行 `tasks=N`，N 一般 10~25 之间
- interface 名包含 `Heater`、`Illumination`、`Ext. door sensor`（典型 DCU 三个接口）
- 没有任何含 `D_Bus` 的 interface
- 如果某些 PDF `tasks=0`，把那个 PDF 的 PNG 用 Read 工具肉眼看一遍，确认要么 PDF 真没有非 D_Bus interface（罕见），要么 L0 heuristic 还需调整——记下来在 Task 16 整体回归时统一处理，不要单点调

---

## Task 7: l1_baseline.py（vector_trace → crop → ask_opus 三段整合）

**目的：** 给一个 `PinTask`，跑确定性 baseline：在矢量层做 BFS，按 endpoint 类型 crop 锚点图，喂 Opus 一次。返回 `L1Result` + metrics 给 L2 用。

**Files:**
- Create: `pipeline/l1_baseline.py`
- Create: `pipeline/tests/test_l1_baseline.py`

- [ ] **Step 1: 写测试（mock ask_opus + 用真 PDF/PNG 1 号）**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/tests/test_l1_baseline.py`：

```python
"""L1 baseline — orchestrates vector_trace + crop + opus into an L1Result."""
from pathlib import Path
from unittest.mock import patch

import fitz
import pytest
from PIL import Image

from dcu_wiring_extract.pipeline.l0_discovery import discover
from dcu_wiring_extract.pipeline.l1_baseline import run_l1
from dcu_wiring_extract.pipeline.types import Context


PDF = ("/home/chenxinyu/cl/test/pdfs/archived/"
       "1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.pdf")
PNG = ("/home/chenxinyu/cl/test/pdf_processor/archived/"
       "1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.png")


@pytest.fixture
def ctx(tmp_path):
    doc = fitz.open(PDF)
    page = doc[0]
    png_img = Image.open(PNG).convert("RGB")
    scale = png_img.size[0] / page.rect.width
    return Context(
        pdf_path=Path(PDF), png_path=Path(PNG), out_dir=tmp_path,
        pdf_stem="1_test", page=page,
        png_img=png_img, scale_png_per_pt=scale, client=None,
    )


def test_run_l1_fills_metrics_and_writes_crop(ctx):
    tasks = discover(ctx.page, ctx.pdf_stem)
    assert tasks, "L0 produced no tasks for PDF 1"
    t = tasks[0]
    with patch("dcu_wiring_extract.pipeline.l1_baseline.ask_opus",
               return_value={"device": "Foo Device", "terminal": "+",
                             "confidence": "high"}):
        l1 = run_l1(t, ctx)
    assert l1.device_type == "Foo Device"
    assert l1.terminal == "+"
    assert l1.confidence == "high"
    assert l1.metrics["endpoint_kind"] in ("pin", "dead_end", "none")
    assert l1.metrics["start_degree"] >= 0
    assert l1.crop_path is not None and l1.crop_path.exists()


def test_run_l1_skips_opus_when_endpoint_is_none(ctx):
    """If BFS returns 'none', L1 should not call Opus and should report empty."""
    from dcu_wiring_extract.pipeline.types import PinTask
    fake_task = PinTask(
        pdf_stem=ctx.pdf_stem, interface="Fake", connector="X999_1",
        pin_rect_pdf=(0, 0, 1, 1), anchor_xy_pdf=(99999, 99999),
        pin_label_text=None,
    )
    with patch("dcu_wiring_extract.pipeline.l1_baseline.ask_opus") as m:
        l1 = run_l1(fake_task, ctx)
        assert m.call_count == 0
    assert l1.metrics["endpoint_kind"] == "none"
    assert l1.device_type is None
```

- [ ] **Step 2: 跑测试验证失败**

Run:
```bash
python -m pytest dcu_wiring_extract/pipeline/tests/test_l1_baseline.py -v
```

Expected: `ImportError`.

- [ ] **Step 3: 写实现**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/l1_baseline.py`：

```python
"""L1: deterministic vector BFS + anchor crop + single Opus call."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from dcu_wiring_extract.pipeline.core.ask_opus import ask_opus
from dcu_wiring_extract.pipeline.core.pdf_png_crop import crop_with_anchor
from dcu_wiring_extract.pipeline.core.vector_trace import (
    _snap, build_pins_and_graph, trace_pin,
)
from dcu_wiring_extract.pipeline.types import Context, Endpoint, L1Result, PinTask


L1_SYSTEM_PROMPT = (
    "You are reading a wiring schematic crop. A red circle + crosshair marks "
    "one terminal on a device. Identify the device and the specific terminal "
    "the marker is on. Return STRICT JSON only with keys: device, terminal, "
    "confidence (high|medium|low), notes. "
    "device = labeled device name above/beside the symbol (verbatim, include "
    "spec in parentheses if present). "
    "terminal = label printed on/next to the marked pin (e.g. '+', '-', "
    "'LED+'); positional descriptor if no label. "
    "Lower confidence if marker lands between pins."
)


def _safe_conn(conn: str) -> str:
    return conn.replace("/", "_").replace(" ", "_")


def _start_degree(graph: dict, anchor_xy_pdf: tuple[float, float]) -> int:
    return len(graph.get(_snap(anchor_xy_pdf), ()))


def run_l1(task: PinTask, ctx: Context) -> L1Result:
    """Run vector trace + crop + opus for a single pin.

    - If BFS returns kind='none', do NOT call Opus (L1 reports empty; rules decide).
    - If kind='pin' or 'dead_end', crop around endpoint xy and ask Opus.
    """
    # We rebuild graph+pin_wire_nodes on demand. controller.py caches them per page.
    pins, graph, pin_wire_nodes = build_pins_and_graph(ctx.page)
    # Locate the originating pin by rect match
    src_pin = next(
        (p for p in pins
         if abs(p["rect"].x0 - task.pin_rect_pdf[0]) < 0.5
            and abs(p["rect"].y0 - task.pin_rect_pdf[1]) < 0.5),
        None,
    )
    if src_pin is None:
        endpoint = Endpoint(kind="none", pin_id=None, xy=None, path_length_pt=0.0)
        return L1Result(device_type=None, terminal=None, confidence=None,
                        endpoint=endpoint, start_degree=0,
                        crop_path=None,
                        opus_error="src_pin_not_found_in_rebuilt_graph")

    endpoint = trace_pin(src_pin, graph, pin_wire_nodes)
    start_degree = _start_degree(graph, task.anchor_xy_pdf)

    if endpoint.kind == "none" or endpoint.xy is None or ctx.png_img is None:
        return L1Result(device_type=None, terminal=None, confidence=None,
                        endpoint=endpoint, start_degree=start_degree,
                        crop_path=None)

    crop_dir = ctx.out_dir / "artifacts" / task.pdf_stem / _safe_conn(task.connector)
    crop_path = crop_dir / "l1_anchor.png"
    crop_with_anchor(
        ctx.png_img, ctx.scale_png_per_pt,
        center_xy_pdf=endpoint.xy, pad=700, out_path=crop_path,
    )

    hint = (f"Interface '{task.interface}' source pin '{task.connector}'. "
            f"Marker is on the device-side endpoint.")
    res = ask_opus(ctx.client, crop_path, hint, system_prompt=L1_SYSTEM_PROMPT)
    if "error" in res:
        return L1Result(device_type=None, terminal=None, confidence=None,
                        endpoint=endpoint, start_degree=start_degree,
                        crop_path=crop_path, opus_error=res["error"])

    return L1Result(
        device_type=res.get("device"),
        terminal=res.get("terminal"),
        confidence=res.get("confidence"),
        endpoint=endpoint,
        start_degree=start_degree,
        crop_path=crop_path,
    )
```

- [ ] **Step 4: 跑测试验证通过**

Run:
```bash
python -m pytest dcu_wiring_extract/pipeline/tests/test_l1_baseline.py -v
```

Expected: 2 个 test 全 PASS。

---

## Task 8: l2_engine.py + 3 条规则

**目的：** 实现 `evaluate(L1Result) -> (triggered_rules, escalate)`，并把 spec §5.1 的 3 条种子规则各写一文件。

**Files:**
- Create: `pipeline/l2_engine.py`
- Create: `pipeline/rules/r1_bfs_dead.py`
- Create: `pipeline/rules/r1b_endpoint_not_pin.py`
- Create: `pipeline/rules/r2_endpoint_contains_xcode.py`
- Create: `pipeline/tests/test_l2_engine.py`

- [ ] **Step 1: 写测试**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/tests/test_l2_engine.py`：

```python
"""L2 rule engine — three seed rules cover spec §5.1."""
import pytest

from dcu_wiring_extract.pipeline.l2_engine import evaluate
from dcu_wiring_extract.pipeline.registry import RULES_REGISTRY, load_all
from dcu_wiring_extract.pipeline.types import Endpoint, L1Result


@pytest.fixture(autouse=True)
def _load_rules():
    load_all()


def _l1(*, device=None, endpoint_kind="pin", start_degree=2):
    ep = Endpoint(kind=endpoint_kind, pin_id=99 if endpoint_kind == "pin" else None,
                  xy=(0, 0) if endpoint_kind != "none" else None,
                  path_length_pt=10.0)
    return L1Result(device_type=device, terminal=None, confidence=None,
                    endpoint=ep, start_degree=start_degree, crop_path=None)


def test_r1_triggers_when_start_degree_zero():
    triggered, esc = evaluate(_l1(device="Foo", start_degree=0))
    assert "R1_bfs_dead" in triggered and esc is True


def test_r1_triggers_when_endpoint_none():
    triggered, esc = evaluate(_l1(device=None, endpoint_kind="none", start_degree=1))
    assert "R1_bfs_dead" in triggered and esc is True


def test_r1b_triggers_on_dead_end():
    triggered, esc = evaluate(_l1(device="Foo", endpoint_kind="dead_end"))
    assert "R1b_endpoint_not_pin" in triggered and esc is True


def test_r2_triggers_when_device_contains_xcode():
    triggered, esc = evaluate(_l1(device="Heater *2 (X305)", endpoint_kind="pin"))
    assert "R2_endpoint_contains_xcode" in triggered and esc is True


def test_no_rule_triggers_on_clean_result():
    triggered, esc = evaluate(_l1(device="RC top light primary light (TL17)",
                                   endpoint_kind="pin"))
    assert triggered == []
    assert esc is False


def test_three_rules_registered():
    """Spec §5.1 lists R1/R1b/R2 — auto-import must load them all."""
    expected = {"R1_bfs_dead", "R1b_endpoint_not_pin", "R2_endpoint_contains_xcode"}
    assert expected.issubset(set(RULES_REGISTRY.keys()))
```

- [ ] **Step 2: 跑测试验证失败**

Run:
```bash
python -m pytest dcu_wiring_extract/pipeline/tests/test_l2_engine.py -v
```

Expected: `ImportError` 或注册表 keys 缺失。

- [ ] **Step 3: 写 `pipeline/l2_engine.py`**

```python
"""L2: walk RULES_REGISTRY; return triggered IDs and whether to escalate."""
from __future__ import annotations

from dcu_wiring_extract.pipeline.registry import RULES_REGISTRY, load_all
from dcu_wiring_extract.pipeline.types import L1Result


def evaluate(l1: L1Result) -> tuple[list[str], bool]:
    """Run every registered rule; collect IDs that trigger. Escalate if any does."""
    load_all()
    triggered: list[str] = []
    for rule in RULES_REGISTRY.values():
        reason = rule.trigger(l1)
        if reason:
            triggered.append(rule.id)
    return triggered, bool(triggered)
```

- [ ] **Step 4: 写 3 条规则**

`pipeline/rules/r1_bfs_dead.py`:

```python
"""R1: BFS starts isolated or terminates with no endpoint at all."""
from typing import Optional

from dcu_wiring_extract.pipeline.registry import register_rule
from dcu_wiring_extract.pipeline.types import L1Result


@register_rule(id="R1_bfs_dead",
               description="start_degree==0 or endpoint_kind=='none'")
def trigger(l1: L1Result) -> Optional[str]:
    if l1.start_degree == 0:
        return "start_degree=0"
    if l1.endpoint.kind == "none":
        return "endpoint_kind=none"
    return None
```

`pipeline/rules/r1b_endpoint_not_pin.py`:

```python
"""R1b: BFS terminated at a non-pin leaf — likely inside device symbol."""
from typing import Optional

from dcu_wiring_extract.pipeline.registry import register_rule
from dcu_wiring_extract.pipeline.types import L1Result


@register_rule(id="R1b_endpoint_not_pin",
               description="endpoint_kind=='dead_end' (BFS into device interior)")
def trigger(l1: L1Result) -> Optional[str]:
    if l1.endpoint.kind == "dead_end":
        return "endpoint_kind=dead_end"
    return None
```

`pipeline/rules/r2_endpoint_contains_xcode.py`:

```python
"""R2: Opus replied with a device string that contains an X-code (diff_value)."""
import re
from typing import Optional

from dcu_wiring_extract.pipeline.registry import register_rule
from dcu_wiring_extract.pipeline.types import L1Result


XCODE_RE = re.compile(r"X\d{3}")


@register_rule(id="R2_endpoint_contains_xcode",
               description="device_type contains literal X\\d{3} (likely connector echo)")
def trigger(l1: L1Result) -> Optional[str]:
    if l1.device_type and XCODE_RE.search(l1.device_type):
        return f"xcode in device_type: {l1.device_type!r}"
    return None
```

- [ ] **Step 5: 跑测试验证通过**

Run:
```bash
cd /home/chenxinyu/cl && python -m pytest dcu_wiring_extract/pipeline/tests/test_l2_engine.py -v
```

Expected: 6 个 test 全 PASS。

---

## Task 9: prompts.py + 4 个 L3 工具（recrop / ask_opus_again / mark_connected / mark_empty）

**目的：** 给 L3 agent 准备 system + 初始 user prompt 模板，以及 4 个工具（2 个执行类、2 个终止类）。终止类工具的 `execute` 返回带 `__terminate__` 标志的 dict，l3_loop 收到后停止循环。

**Files:**
- Create: `pipeline/prompts.py`
- Create: `pipeline/tools/recrop.py`
- Create: `pipeline/tools/ask_opus_again.py`
- Create: `pipeline/tools/mark_connected.py`
- Create: `pipeline/tools/mark_empty.py`
- Create: `pipeline/tests/test_tools.py`

- [ ] **Step 1: 写 `pipeline/prompts.py`**

```python
"""L3 prompt templates."""
from __future__ import annotations

from dcu_wiring_extract.pipeline.types import L1Result, PinTask


L3_SYSTEM_PROMPT = """You are debugging one pin of a DCU wiring schematic.

A deterministic baseline (L1) already ran:
- It traced the pin's wire on the PDF vector layer with BFS.
- It cropped the PNG around the wire endpoint and asked Claude Opus once for
  the device + terminal label.
- One or more rules then flagged the result as suspicious.

Your job: figure out the correct device_type for this pin and end the loop
with either `mark_connected(device_type, reason)` or
`mark_empty(reason)`.

Hard rules:
- A pin is "connected" only if you can physically follow its wire on the
  schematic to the body of an external device. Label proximity is NOT enough.
- The wire crosses other wires via small bezier "bridges" — those count as
  one continuous wire.
- `device_type` must be the **verbatim** device name printed next to the
  symbol (include the spec in parentheses if shown, e.g.
  `RC top light primary light (TL17, 700mA, 6W)`).
- Do NOT echo the connector X-code in device_type (that is what flagged R2).

Budget: at most 8 tool turns and 30k tokens. If you cannot decide in time, the
loop force-terminates with `mark_empty(reason="budget_exceeded")` — call
`mark_empty` yourself before that if you genuinely cannot tell."""


def build_l3_initial_prompt(
    task: PinTask, l1: L1Result, triggered_rules: list[str],
) -> str:
    lines = [
        f"Pin: {task.connector}  (interface={task.interface})",
        f"L1 baseline says: device_type={l1.device_type!r}  terminal={l1.terminal!r}  "
        f"confidence={l1.confidence!r}",
        f"L1 metrics: {l1.metrics}",
        f"Triggered rules: {triggered_rules}",
        f"L1 crop is available at tool-arg crop_id='l1_anchor'.",
        "",
        "Available tools:",
        "  recrop(center_xy_pdf, pad, crop_id, purpose)",
        "  ask_opus_again(crop_id, hint)",
        "  mark_connected(device_type, reason)   # terminates",
        "  mark_empty(reason)                    # terminates",
        "",
        "Start by re-examining the L1 crop (call ask_opus_again on l1_anchor "
        "with a fresh hint), then recrop if needed.",
    ]
    return "\n".join(lines)
```

- [ ] **Step 2: 写 `pipeline/tools/recrop.py`**

```python
"""recrop: redo a PDF→PNG crop at a different center / pad."""
from __future__ import annotations

from pathlib import Path

from dcu_wiring_extract.pipeline.core.pdf_png_crop import crop_with_anchor
from dcu_wiring_extract.pipeline.registry import register_tool


_SCHEMA = {
    "type": "object",
    "properties": {
        "center_xy_pdf": {
            "type": "array",
            "items": {"type": "number"},
            "minItems": 2, "maxItems": 2,
            "description": "PDF point coordinates (pt). Use endpoint_xy from L1 metrics as starting reference.",
        },
        "pad": {"type": "integer", "minimum": 200, "maximum": 1500,
                "description": "Half-window in PNG pixels. 400 = tight, 700 = default, 1200 = wide view."},
        "crop_id": {"type": "string",
                    "description": "Short slug to address this crop later (e.g. 'wider_view')."},
        "purpose": {"type": "string",
                    "description": "Why this recrop — recorded in trace."},
    },
    "required": ["center_xy_pdf", "pad", "crop_id"],
}


@register_tool(name="recrop",
               description="Re-crop the PNG around a PDF point with custom pad. "
                           "Use to widen the view, shift focus, or zoom in. "
                           "Subsequent ask_opus_again calls can target this crop_id.",
               input_schema=_SCHEMA)
def execute(args: dict, ctx) -> dict:
    if ctx.png_img is None:
        return {"error": "no_png_available"}
    cx, cy = args["center_xy_pdf"]
    pad = args["pad"]
    crop_id = args["crop_id"]
    crop_dir = ctx.out_dir / "artifacts" / ctx.pdf_stem / ctx._current_pin_slug
    crop_dir.mkdir(parents=True, exist_ok=True)
    out = crop_dir / f"l3_{crop_id}.png"
    crop_with_anchor(ctx.png_img, ctx.scale_png_per_pt,
                     center_xy_pdf=(cx, cy), pad=pad, out_path=out)
    return {"crop_id": crop_id, "path": str(out),
            "size_px": [pad * 2, pad * 2],
            "purpose": args.get("purpose", "")}
```

- [ ] **Step 3: 写 `pipeline/tools/ask_opus_again.py`**

```python
"""ask_opus_again: re-run Opus vision on a stored crop_id with a fresh hint."""
from __future__ import annotations

from pathlib import Path

from dcu_wiring_extract.pipeline.core.ask_opus import ask_opus
from dcu_wiring_extract.pipeline.l1_baseline import L1_SYSTEM_PROMPT
from dcu_wiring_extract.pipeline.registry import register_tool


_SCHEMA = {
    "type": "object",
    "properties": {
        "crop_id": {"type": "string",
                    "description": "'l1_anchor' or any crop_id produced by recrop earlier."},
        "hint": {"type": "string",
                 "description": "Free-form text guiding Opus on what to focus on."},
    },
    "required": ["crop_id", "hint"],
}


@register_tool(name="ask_opus_again",
               description="Ask Claude Opus 4.7 to re-read a stored crop. "
                           "Returns {device, terminal, confidence, notes}.",
               input_schema=_SCHEMA)
def execute(args: dict, ctx) -> dict:
    crop_id = args["crop_id"]
    crop_dir = ctx.out_dir / "artifacts" / ctx.pdf_stem / ctx._current_pin_slug
    if crop_id == "l1_anchor":
        crop_path = crop_dir / "l1_anchor.png"
    else:
        crop_path = crop_dir / f"l3_{crop_id}.png"
    if not crop_path.exists():
        return {"error": f"crop_not_found: {crop_id}",
                "available_crops": [p.name for p in crop_dir.glob("*.png")]}
    res = ask_opus(ctx.client, crop_path, hint=args["hint"],
                   system_prompt=L1_SYSTEM_PROMPT)
    return res
```

- [ ] **Step 4: 写 `pipeline/tools/mark_connected.py`**

```python
"""mark_connected: terminate L3 with a 'connected' verdict."""
from dcu_wiring_extract.pipeline.registry import register_tool


_SCHEMA = {
    "type": "object",
    "properties": {
        "device_type": {"type": "string",
                        "description": "Verbatim device name + spec in parens, "
                                       "e.g. 'RC top light primary light (TL17, 700mA, 6W)'."},
        "reason": {"type": "string",
                   "description": "Short justification: which crop showed which evidence."},
    },
    "required": ["device_type", "reason"],
}


@register_tool(name="mark_connected",
               description="TERMINATING. Declare the pin is connected to a specific external device. "
                           "Call this only after visually confirming the wire reaches the device body.",
               input_schema=_SCHEMA)
def execute(args: dict, ctx) -> dict:
    return {
        "__terminate__": True,
        "verdict": {
            "source": "l3",
            "connected": True,
            "device_type": args["device_type"],
            "reason": args["reason"],
        },
    }
```

- [ ] **Step 5: 写 `pipeline/tools/mark_empty.py`**

```python
"""mark_empty: terminate L3 with an 'empty / unresolvable' verdict."""
from dcu_wiring_extract.pipeline.registry import register_tool


_SCHEMA = {
    "type": "object",
    "properties": {
        "reason": {"type": "string",
                   "description": "Why this pin is empty or unresolvable, "
                                  "e.g. 'wire ends in unlabeled junction box'."},
    },
    "required": ["reason"],
}


@register_tool(name="mark_empty",
               description="TERMINATING. Declare the pin has no resolvable external device. "
                           "Use when wire physically does not reach any device, "
                           "or after exhausting all reasonable recrops.",
               input_schema=_SCHEMA)
def execute(args: dict, ctx) -> dict:
    return {
        "__terminate__": True,
        "verdict": {
            "source": "l3",
            "connected": False,
            "device_type": None,
            "reason": args["reason"],
        },
    }
```

- [ ] **Step 6: 写 `pipeline/tests/test_tools.py`**

```python
"""Tool registry + terminate flag semantics."""
from types import SimpleNamespace
from unittest.mock import MagicMock

from dcu_wiring_extract.pipeline.registry import TOOLS_REGISTRY, load_all


def setup_module(_):
    load_all()


def test_four_tools_registered():
    assert {"recrop", "ask_opus_again", "mark_connected", "mark_empty"} \
        .issubset(set(TOOLS_REGISTRY.keys()))


def test_terminating_tools_return_terminate_flag():
    for name in ("mark_connected", "mark_empty"):
        t = TOOLS_REGISTRY[name]
        args = ({"device_type": "X", "reason": "r"} if name == "mark_connected"
                else {"reason": "r"})
        out = t.execute(args, ctx=None)
        assert out.get("__terminate__") is True
        assert out["verdict"]["source"] == "l3"


def test_non_terminating_tools_do_not_terminate(tmp_path):
    """recrop on a PinTask with no png returns an error, not a verdict."""
    ctx = SimpleNamespace(png_img=None, out_dir=tmp_path, pdf_stem="t",
                          _current_pin_slug="X1_1", scale_png_per_pt=1.0)
    out = TOOLS_REGISTRY["recrop"].execute(
        {"center_xy_pdf": [0, 0], "pad": 700, "crop_id": "x"}, ctx,
    )
    assert "__terminate__" not in out


def test_recrop_anthropic_schema_has_required_fields():
    t = TOOLS_REGISTRY["recrop"]
    s = t.anthropic_schema()
    assert s["name"] == "recrop"
    assert "center_xy_pdf" in s["input_schema"]["required"]
    assert "pad" in s["input_schema"]["required"]
```

- [ ] **Step 7: 跑测试**

Run:
```bash
python -m pytest dcu_wiring_extract/pipeline/tests/test_tools.py -v
```

Expected: 4 个 test 全 PASS。

---

## Task 10: l3_loop.py（Anthropic tool_use loop，8 turn / 30k token 预算）

**目的：** Anthropic SDK 的标准 `tool_use` 循环：发请求 → 收 assistant 消息（含 `tool_use` block 或终止工具）→ 执行工具 → 把 `tool_result` 喂回 → 直到调到 `mark_connected` / `mark_empty` 或撞预算。

**Files:**
- Create: `pipeline/l3_loop.py`
- Create: `pipeline/tests/test_l3_loop.py`

- [ ] **Step 1: 写测试（mock client，构造两种场景）**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/tests/test_l3_loop.py`：

```python
"""L3 agent loop — terminates on mark_connected/empty, falls back on budget."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from dcu_wiring_extract.pipeline.l3_loop import run_l3
from dcu_wiring_extract.pipeline.registry import load_all
from dcu_wiring_extract.pipeline.types import Context, Endpoint, L1Result, PinTask


@pytest.fixture(autouse=True)
def _load():
    load_all()


def _block(type_, **kw):
    b = MagicMock()
    b.type = type_
    for k, v in kw.items():
        setattr(b, k, v)
    return b


def _resp(*blocks, in_tok=100, out_tok=50):
    r = MagicMock()
    r.content = list(blocks)
    r.usage.input_tokens = in_tok
    r.usage.output_tokens = out_tok
    return r


def _ctx(tmp_path):
    return Context(
        pdf_path=Path("/dev/null"), png_path=None, out_dir=tmp_path,
        pdf_stem="t", page=None, png_img=None,
        scale_png_per_pt=1.0, client=MagicMock(),
    )


def _l1():
    ep = Endpoint(kind="dead_end", pin_id=None, xy=(100, 100), path_length_pt=20)
    return L1Result(device_type="Heater *2 (X305)", terminal="+",
                    confidence="medium", endpoint=ep, start_degree=2,
                    crop_path=None)


def _task():
    return PinTask(pdf_stem="t", interface="Heater", connector="X305_3",
                   pin_rect_pdf=(0, 0, 1, 1), anchor_xy_pdf=(0, 0),
                   pin_label_text="1")


def test_terminates_on_mark_connected(tmp_path):
    ctx = _ctx(tmp_path)
    ctx.client.messages.create.return_value = _resp(
        _block("tool_use", id="t1", name="mark_connected",
               input={"device_type": "Double Flap Heater (12V, 2W)",
                      "reason": "wire reaches heater symbol body"}),
    )
    v = run_l3(_task(), _l1(), ["R2_endpoint_contains_xcode"], ctx)
    assert v.source == "l3" and v.connected and v.device_type == "Double Flap Heater (12V, 2W)"


def test_falls_back_when_budget_exhausted(tmp_path):
    """Loop should give up after MAX_TURNS without a terminate call."""
    ctx = _ctx(tmp_path)
    # Every response is just text (no tool calls) — model is stalling.
    ctx.client.messages.create.return_value = _resp(
        _block("text", text="hmm"),
    )
    v = run_l3(_task(), _l1(), ["R1b_endpoint_not_pin"], ctx)
    assert v.source == "budget_fallback"
    assert v.connected is False
    assert v.device_type is None


def test_handles_multi_turn_with_tool_results(tmp_path):
    ctx = _ctx(tmp_path)
    # First response: call ask_opus_again. Second: mark_connected.
    second = _resp(_block("tool_use", id="t2", name="mark_connected",
                          input={"device_type": "Foo", "reason": "ok"}))
    first = _resp(_block("tool_use", id="t1", name="ask_opus_again",
                         input={"crop_id": "l1_anchor", "hint": "re-read"}))
    ctx.client.messages.create.side_effect = [first, second]
    v = run_l3(_task(), _l1(), [], ctx)
    assert v.device_type == "Foo"
    # 2 SDK calls
    assert ctx.client.messages.create.call_count == 2
```

- [ ] **Step 2: 写实现**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/l3_loop.py`：

```python
"""L3: Anthropic tool_use loop with hard budget."""
from __future__ import annotations

import json
from typing import Any

from dcu_wiring_extract.pipeline.prompts import (
    L3_SYSTEM_PROMPT, build_l3_initial_prompt,
)
from dcu_wiring_extract.pipeline.registry import TOOLS_REGISTRY, load_all
from dcu_wiring_extract.pipeline.types import Context, L1Result, PinTask, Verdict


MODEL = "claude-opus-4-7"
MAX_TURNS = 8
MAX_TOKENS_BUDGET = 30_000
PER_CALL_MAX_TOKENS = 4096


def _slug(conn: str) -> str:
    return conn.replace("/", "_").replace(" ", "_")


def run_l3(task: PinTask, l1: L1Result, triggered_rules: list[str],
           ctx: Context) -> Verdict:
    """Run the L3 agent loop. Returns the final Verdict."""
    load_all()
    # ctx is mutated with a pin slug so recrop/ask_opus_again know where to put files
    ctx._current_pin_slug = _slug(task.connector)
    ctx._l3_turns = []   # populated for trace

    tools_schema = [t.anthropic_schema() for t in TOOLS_REGISTRY.values()]
    messages: list[dict[str, Any]] = [
        {"role": "user",
         "content": build_l3_initial_prompt(task, l1, triggered_rules)},
    ]
    total_tokens = 0

    for turn in range(MAX_TURNS):
        if total_tokens >= MAX_TOKENS_BUDGET:
            break
        resp = ctx.client.messages.create(
            model=MODEL,
            max_tokens=PER_CALL_MAX_TOKENS,
            system=L3_SYSTEM_PROMPT,
            tools=tools_schema,
            messages=messages,
        )
        total_tokens += resp.usage.input_tokens + resp.usage.output_tokens

        # Append assistant message verbatim (anthropic message blocks)
        messages.append({"role": "assistant", "content": resp.content})

        tool_uses = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]
        if not tool_uses:
            ctx._l3_turns.append({"turn": turn, "no_tool_use": True})
            continue

        tool_results: list[dict[str, Any]] = []
        for block in tool_uses:
            name = block.name
            args = block.input
            tool = TOOLS_REGISTRY.get(name)
            if tool is None:
                result = {"error": f"unknown_tool: {name}"}
            else:
                try:
                    result = tool.execute(args, ctx)
                except Exception as e:
                    result = {"error": f"tool_exception: {e!r}"}
            ctx._l3_turns.append({
                "turn": turn, "tool": name, "args": args, "result": result,
            })
            tool_results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": json.dumps(result),
            })
            if result.get("__terminate__"):
                v = result["verdict"]
                return Verdict(source=v["source"], connected=v["connected"],
                               device_type=v["device_type"], reason=v.get("reason"))

        messages.append({"role": "user", "content": tool_results})

    return Verdict(source="budget_fallback", connected=False,
                   device_type=None, reason="budget_exceeded")
```

- [ ] **Step 3: 跑测试**

Run:
```bash
python -m pytest dcu_wiring_extract/pipeline/tests/test_l3_loop.py -v
```

Expected: 3 个 test 全 PASS。

---

## Task 11: l4_persist.py（summary.csv + trace.json + 整 PDF v13 schema JSON）

**目的：** 一处管所有落盘格式。
- `summary.csv`：每 pin 一行，列 = `pdf, interface, connector, device_type, source, status`
- `trace/<pdf_stem>__<connector>.json`：每 pin 完整决策链（L0/L1/L2/L3）
- `<pdf_stem>.json`：每 PDF 一份 v13 schema `{"interfaces": [...]}` 列表

**Files:**
- Create: `pipeline/l4_persist.py`
- Create: `pipeline/tests/test_l4_persist.py`

- [ ] **Step 1: 写测试**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/tests/test_l4_persist.py`：

```python
"""L4 persistence — csv row format, trace json shape, v13 schema PDF json."""
import csv
import json
from pathlib import Path

from dcu_wiring_extract.pipeline.l4_persist import (
    append_summary_row, write_trace, write_pdf_json,
)
from dcu_wiring_extract.pipeline.types import Endpoint, L1Result, PinTask, Verdict


def _t(connector="X305_3"):
    return PinTask(pdf_stem="pdfA", interface="Heater",
                   connector=connector, pin_rect_pdf=(0, 0, 1, 1),
                   anchor_xy_pdf=(10, 20), pin_label_text="1")


def _l1():
    ep = Endpoint(kind="pin", pin_id=42, xy=(100, 200), path_length_pt=15)
    return L1Result(device_type="Double Flap Heater", terminal="+",
                    confidence="high", endpoint=ep, start_degree=1,
                    crop_path=Path("/tmp/x.png"))


def test_summary_row_header_and_format(tmp_path):
    csv_path = tmp_path / "summary.csv"
    v = Verdict(source="l1", connected=True, device_type="Double Flap Heater")
    append_summary_row(csv_path, _t(), v, status="connected")
    rows = list(csv.reader(csv_path.open()))
    assert rows[0] == ["pdf", "interface", "connector", "device_type", "source", "status"]
    assert rows[1] == ["pdfA", "Heater", "X305_3", "Double Flap Heater", "l1", "connected"]


def test_summary_row_appends_without_duplicate_header(tmp_path):
    csv_path = tmp_path / "summary.csv"
    v = Verdict(source="l1", connected=True, device_type="A")
    append_summary_row(csv_path, _t("X305_3"), v, status="connected")
    append_summary_row(csv_path, _t("X305_4"), v, status="connected")
    rows = list(csv.reader(csv_path.open()))
    assert len(rows) == 3   # header + 2 data
    assert rows[0][0] == "pdf"


def test_write_trace_creates_nested_dir_and_json(tmp_path):
    v = Verdict(source="l3", connected=True, device_type="X", reason="r")
    out = write_trace(
        out_dir=tmp_path, task=_t(), l1=_l1(),
        triggered_rules=["R2_endpoint_contains_xcode"],
        l3_turns=[{"turn": 0, "tool": "mark_connected"}],
        verdict=v,
    )
    assert out.exists()
    data = json.loads(out.read_text())
    assert data["pin_id"] == "X305_3"
    assert data["interface"] == "Heater"
    assert data["l1"]["metrics"]["endpoint_kind"] == "pin"
    assert data["l2"]["triggered_rules"] == ["R2_endpoint_contains_xcode"]
    assert data["l3"]["turns"] == [{"turn": 0, "tool": "mark_connected"}]
    assert data["final_verdict"]["device_type"] == "X"


def test_write_pdf_json_v13_schema(tmp_path):
    verdicts = [
        (_t("X305_3"), Verdict(source="l1", connected=True, device_type="Double Flap Heater")),
        (_t("X305_4"), Verdict(source="l3", connected=True, device_type="Double Flap Heater")),
        (_t("X310_5"), Verdict(source="l3", connected=False, device_type=None, reason="empty")),
    ]
    out = write_pdf_json(tmp_path, "pdfA", verdicts)
    data = json.loads(out.read_text())
    assert "interfaces" in data
    # Empty verdicts must NOT appear in v13 output (spec §3 "只输出有外部接线的 pin")
    keys = [(r["interface"], r["connector"]) for r in data["interfaces"]]
    assert ("Heater", "X305_3") in keys
    assert ("Heater", "X310_5") not in keys
    # required v13 fields
    for r in data["interfaces"]:
        assert set(r.keys()) == {"ecu_type", "interface", "device_type",
                                  "connector", "index"}
        assert r["ecu_type"] == "DCU"
        assert r["index"] == ""
```

- [ ] **Step 2: 写实现**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/l4_persist.py`：

```python
"""L4: persist all artifacts (summary.csv, per-pin trace, per-pdf v13 JSON)."""
from __future__ import annotations

import csv
import json
from pathlib import Path

from dcu_wiring_extract.pipeline.types import L1Result, PinTask, Verdict


SUMMARY_HEADER = ["pdf", "interface", "connector", "device_type", "source", "status"]


def _safe_conn(c: str) -> str:
    return c.replace("/", "_").replace(" ", "_")


def append_summary_row(csv_path: Path, task: PinTask, verdict: Verdict,
                       status: str) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    new = not csv_path.exists()
    with csv_path.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(SUMMARY_HEADER)
        w.writerow([task.pdf_stem, task.interface, task.connector,
                    verdict.device_type or "", verdict.source, status])


def write_trace(*, out_dir: Path, task: PinTask, l1: L1Result,
                triggered_rules: list[str], l3_turns: list,
                verdict: Verdict) -> Path:
    trace_dir = out_dir / "trace"
    trace_dir.mkdir(parents=True, exist_ok=True)
    out = trace_dir / f"{task.pdf_stem}__{_safe_conn(task.connector)}.json"
    payload = {
        "pdf": task.pdf_stem,
        "pin_id": task.connector,
        "interface": task.interface,
        "l0_discovery": {
            "anchor_xy_pdf": list(task.anchor_xy_pdf),
            "pin_label_text": task.pin_label_text,
            "warnings": task.l0_warnings,
        },
        "l1": {
            "result": {"device_type": l1.device_type,
                       "terminal": l1.terminal,
                       "confidence": l1.confidence,
                       "opus_error": l1.opus_error},
            "metrics": l1.metrics,
            "artifacts": [str(l1.crop_path)] if l1.crop_path else [],
        },
        "l2": {
            "triggered_rules": triggered_rules,
            "escalated": bool(triggered_rules),
        },
        "l3": {
            "turns": l3_turns,
        },
        "final_verdict": {
            "device_type": verdict.device_type,
            "source": verdict.source,
            "connected": verdict.connected,
            "reason": verdict.reason,
        },
    }
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    return out


def write_pdf_json(out_dir: Path, pdf_stem: str,
                   verdicts: list[tuple[PinTask, Verdict]]) -> Path:
    """Emit a single PDF's v13 schema: {"interfaces": [{...}, ...]}.

    Only connected pins appear. Empty pins live in the trace files.
    """
    rows = []
    for task, v in verdicts:
        if not v.connected or not v.device_type:
            continue
        rows.append({
            "ecu_type": "DCU",
            "interface": task.interface,
            "device_type": v.device_type,
            "connector": task.connector,
            "index": "",
        })
    out = out_dir / f"{pdf_stem}.json"
    out.write_text(json.dumps({"interfaces": rows}, indent=2, ensure_ascii=False))
    return out
```

- [ ] **Step 3: 跑测试**

Run:
```bash
python -m pytest dcu_wiring_extract/pipeline/tests/test_l4_persist.py -v
```

Expected: 4 个 test 全 PASS。

---

## Task 12: controller.py（主编排：L0 → 逐 pin 跑 L1/L2/L3/L4）

**目的：** `run_pipeline(pdf_path, png_path, out_dir, client) -> PipelineResult`。把 Task 1-11 的零件串起来。串行处理一个 PDF 的所有 pin；并发由 Task 13 的 `eval/run_all.py` 在 PDF 之间做。

**Files:**
- Create: `pipeline/controller.py`
- Create: `pipeline/tests/test_controller.py`

- [ ] **Step 1: 写测试（mock client，跑 PDF 1，检查 trace + summary + per-pdf JSON 都生成）**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/tests/test_controller.py`：

```python
"""controller — end-to-end with mocked Opus, verifies all L4 outputs land."""
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from dcu_wiring_extract.pipeline.controller import run_pipeline


PDF = ("/home/chenxinyu/cl/test/pdfs/archived/"
       "1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.pdf")
PNG = ("/home/chenxinyu/cl/test/pdf_processor/archived/"
       "1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.png")


def _mock_resp(text):
    r = MagicMock()
    r.content = [MagicMock(text=text)]
    r.usage.input_tokens = 100
    r.usage.output_tokens = 50
    return r


def test_pipeline_smoke_on_pdf1(tmp_path):
    """L1 returns a clean device every time → no escalation, all L1-source verdicts."""
    client = MagicMock()
    client.messages.create.return_value = _mock_resp(
        '{"device": "Double Flap Heater (12V, 2W)", "terminal": "+", "confidence": "high"}'
    )
    result = run_pipeline(Path(PDF), Path(PNG), out_dir=tmp_path, client=client)

    assert result.error is None
    assert len(result.interfaces) > 0

    # File outputs
    assert (tmp_path / "summary.csv").exists()
    assert (tmp_path / f"{Path(PDF).stem}.json").exists()
    pdf_json = json.loads((tmp_path / f"{Path(PDF).stem}.json").read_text())
    assert pdf_json["interfaces"]
    assert all(r["ecu_type"] == "DCU" for r in pdf_json["interfaces"])

    trace_files = list((tmp_path / "trace").glob("*.json"))
    assert len(trace_files) >= len(pdf_json["interfaces"])
```

- [ ] **Step 2: 写实现**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/controller.py`：

```python
"""run_pipeline: L0 → for each PinTask {L1, L2, L3?, L4} → aggregate."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

import fitz
from PIL import Image

from dcu_wiring_extract.pipeline.l0_discovery import discover
from dcu_wiring_extract.pipeline.l1_baseline import run_l1
from dcu_wiring_extract.pipeline.l2_engine import evaluate
from dcu_wiring_extract.pipeline.l3_loop import run_l3
from dcu_wiring_extract.pipeline.l4_persist import (
    append_summary_row, write_pdf_json, write_trace,
)
from dcu_wiring_extract.pipeline.registry import load_all
from dcu_wiring_extract.pipeline.types import (
    Context, PipelineResult, PinTask, Verdict,
)


def _verdict_from_l1(l1) -> Verdict:
    if l1.device_type:
        return Verdict(source="l1", connected=True,
                       device_type=l1.device_type, reason=None)
    return Verdict(source="l1", connected=False, device_type=None,
                   reason="l1_empty")


def _verdict_l0_empty() -> Verdict:
    return Verdict(source="l0_empty", connected=False, device_type=None,
                   reason="vector_degree_zero")


def run_pipeline(pdf_path: Path, png_path: Optional[Path], out_dir: Path,
                 client) -> PipelineResult:
    load_all()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_csv = out_dir / "summary.csv"
    pdf_stem = pdf_path.stem

    doc = fitz.open(str(pdf_path))
    page = doc[0]

    png_img = None
    scale = 1.0
    if png_path and Path(png_path).exists():
        png_img = Image.open(png_path).convert("RGB")
        scale = png_img.size[0] / page.rect.width

    ctx = Context(
        pdf_path=Path(pdf_path), png_path=Path(png_path) if png_path else None,
        out_dir=out_dir, pdf_stem=pdf_stem, page=page,
        png_img=png_img, scale_png_per_pt=scale, client=client,
    )

    try:
        tasks: list[PinTask] = discover(page, pdf_stem=pdf_stem)
    except Exception as e:
        return PipelineResult(pdf_stem=pdf_stem, interfaces=[],
                               error=f"l0_failed: {e!r}")
    if not tasks:
        return PipelineResult(pdf_stem=pdf_stem, interfaces=[],
                               error="no_pin_tasks")

    verdicts: list[tuple[PinTask, Verdict]] = []
    for task in tasks:
        try:
            l1 = run_l1(task, ctx)
        except Exception as e:
            # spec §8: treat L1 crash as empty L1 result, let L2 decide
            from dcu_wiring_extract.pipeline.types import Endpoint, L1Result
            l1 = L1Result(device_type=None, terminal=None, confidence=None,
                          endpoint=Endpoint(kind="none", pin_id=None, xy=None,
                                            path_length_pt=0.0),
                          start_degree=0, crop_path=None,
                          opus_error=f"l1_crash: {e!r}")
        triggered, escalate = evaluate(l1)
        l3_turns: list = []
        if escalate:
            verdict = run_l3(task, l1, triggered, ctx)
            l3_turns = getattr(ctx, "_l3_turns", [])
        else:
            verdict = _verdict_from_l1(l1)

        status = ("connected" if verdict.connected
                  else ("empty" if l1.endpoint.kind == "none" else "unresolved"))
        append_summary_row(summary_csv, task, verdict, status=status)
        write_trace(out_dir=out_dir, task=task, l1=l1,
                    triggered_rules=triggered, l3_turns=l3_turns, verdict=verdict)
        verdicts.append((task, verdict))

    write_pdf_json(out_dir, pdf_stem, verdicts)
    return PipelineResult(
        pdf_stem=pdf_stem,
        interfaces=[
            {"ecu_type": "DCU", "interface": t.interface, "device_type": v.device_type,
             "connector": t.connector, "index": ""}
            for t, v in verdicts if v.connected and v.device_type
        ],
        error=None,
    )
```

- [ ] **Step 3: 跑测试**

Run:
```bash
python -m pytest dcu_wiring_extract/pipeline/tests/test_controller.py -v
```

Expected: 1 个 test PASS。`tmp_path` 下会留下 `summary.csv` + `<pdf>.json` + `trace/`，pytest 跑完自动清理。

---

## Task 13: eval/run_all.py + eval/compare_to_truth.py

**目的：**
- `run_all.py`：CLI，跑全部 11 PDF（PDF 间用 `ThreadPoolExecutor` 并发，单 PDF 内串行），断点续跑（已存在 `<pdf>.json` 就 skip）
- `compare_to_truth.py`：把 pipeline 输出与 GT 按 `(interface, connector)` 主键对比，按 5 桶（match / diff_value / test_missed / test_extra / both_empty）汇总，按 PDF 和按规则触发再分别分桶

**Files:**
- Create: `pipeline/eval/run_all.py`
- Create: `pipeline/eval/compare_to_truth.py`
- Create: `pipeline/tests/test_compare_to_truth.py`

- [ ] **Step 1: 写 `pipeline/eval/run_all.py`**

```python
"""Run the full pipeline over a directory of PDFs, with per-PDF concurrency."""
from __future__ import annotations

import argparse
import os
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from anthropic import Anthropic

from dcu_wiring_extract.pipeline.controller import run_pipeline


def _client() -> Anthropic:
    return Anthropic(
        api_key=os.environ["ANTHROPIC_AUTH_TOKEN"],
        base_url=os.environ["ANTHROPIC_BASE_URL"],
    )


def _process_one(pdf: Path, png_dir: Path, out_dir: Path,
                 errlog_path: Path, force: bool) -> str:
    out_json = out_dir / f"{pdf.stem}.json"
    if out_json.exists() and not force:
        return f"SKIP {pdf.name}"
    png = png_dir / f"{pdf.stem}.png"
    if not png.exists():
        with errlog_path.open("a") as f:
            f.write(f"{pdf.stem}\tno_png\n")
        return f"NOPNG {pdf.name}"
    t0 = time.time()
    try:
        client = _client()
        result = run_pipeline(pdf, png, out_dir, client)
        elapsed = time.time() - t0
        n = len(result.interfaces)
        return f"OK   {pdf.name}  pins={n}  {elapsed:.1f}s  err={result.error}"
    except Exception as e:
        with errlog_path.open("a") as f:
            f.write(f"{pdf.stem}\tcrash\t{e!r}\n")
            f.write(traceback.format_exc())
        return f"CRASH {pdf.name}: {e!r}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf-dir", required=True)
    ap.add_argument("--png-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--force", action="store_true",
                    help="re-process PDFs whose JSON already exists")
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    errlog = out_dir / "errors.log"
    pdfs = sorted(Path(args.pdf_dir).glob("*.pdf"))
    print(f"[info] {len(pdfs)} PDFs, concurrency={args.concurrency}, out={out_dir}")

    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        futs = {ex.submit(_process_one, p, Path(args.png_dir), out_dir,
                          errlog, args.force): p for p in pdfs}
        for fut in as_completed(futs):
            print(fut.result(), flush=True)


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: 写 `pipeline/eval/compare_to_truth.py`**

```python
"""Compare pipeline JSON outputs with ground-truth truth_table JSONs.

Same 5-bucket logic as the baseline report
(out/all_interfaces_comparison.md), but keyed by (interface, connector)
instead of just connector.
"""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path


def _norm(s: str) -> str:
    if not s:
        return ""
    s = s.strip().lower()
    s = re.sub(r"[\s_()（）]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _pdf_index(pdf_stem: str) -> str:
    """`1_(2024-020) ...` -> `1` (matches truth_table/1.json)."""
    m = re.match(r"(\d+)_", pdf_stem)
    return m.group(1) if m else pdf_stem


def _load_pipeline(out_dir: Path) -> dict[str, dict[tuple[str, str], str]]:
    """{pdf_stem: {(interface, connector): device_type}}"""
    out: dict = defaultdict(dict)
    for p in out_dir.glob("*.json"):
        try:
            data = json.loads(p.read_text())
        except json.JSONDecodeError:
            continue
        if "interfaces" not in data:
            continue
        for r in data["interfaces"]:
            out[p.stem][(r["interface"], r["connector"])] = r.get("device_type") or ""
    return out


def _load_gt(truth_dir: Path) -> dict[str, dict[tuple[str, str], str]]:
    """Index GT by the same key shape."""
    out: dict = defaultdict(dict)
    for p in truth_dir.glob("*.json"):
        data = json.loads(p.read_text())
        idx = p.stem
        for row in data.get("rows", []):
            key = (row["Interface"], row["Connector"])
            out[idx][key] = row.get("Device_Type") or ""
    return out


def _load_trace_rule_buckets(out_dir: Path) -> dict[tuple[str, str, str], list[str]]:
    """{(pdf_stem, interface, connector): triggered_rules}"""
    out: dict = {}
    trace_dir = out_dir / "trace"
    if not trace_dir.exists():
        return out
    for p in trace_dir.glob("*.json"):
        d = json.loads(p.read_text())
        out[(d["pdf"], d["interface"], d["pin_id"])] = d["l2"]["triggered_rules"]
    return out


def compare(pipeline_dir: Path, truth_dir: Path) -> dict:
    pl = _load_pipeline(pipeline_dir)
    gt = _load_gt(truth_dir)
    rules_by_pin = _load_trace_rule_buckets(pipeline_dir)

    totals = Counter()
    per_pdf = defaultdict(Counter)
    per_rule = defaultdict(Counter)

    for pdf_stem, pl_rows in pl.items():
        gt_idx = _pdf_index(pdf_stem)
        gt_rows = gt.get(gt_idx, {})
        all_keys = set(pl_rows) | set(gt_rows)
        for key in all_keys:
            pl_dev = pl_rows.get(key, "")
            gt_dev = gt_rows.get(key, "")
            if pl_dev and gt_dev:
                bucket = "match" if _norm(pl_dev) == _norm(gt_dev) else "diff_value"
            elif gt_dev and not pl_dev:
                bucket = "test_missed"
            elif pl_dev and not gt_dev:
                bucket = "test_extra"
            else:
                bucket = "both_empty"
            totals[bucket] += 1
            per_pdf[pdf_stem][bucket] += 1
            for rid in rules_by_pin.get((pdf_stem, key[0], key[1]), []):
                per_rule[rid][bucket] += 1

    hit_rate = (totals["match"] /
                max(1, totals["match"] + totals["diff_value"]))
    return {"totals": dict(totals), "per_pdf": {k: dict(v) for k, v in per_pdf.items()},
            "per_rule": {k: dict(v) for k, v in per_rule.items()},
            "device_hit_rate": hit_rate}


def render_md(report: dict) -> str:
    lines = ["# Agent v1 vs Truth Table", "", "## Totals", ""]
    lines.append("| Bucket | Count |")
    lines.append("|---|---:|")
    for k in ("match", "diff_value", "test_missed", "test_extra", "both_empty"):
        lines.append(f"| {k} | {report['totals'].get(k, 0)} |")
    lines.append("")
    lines.append(f"**device_type hit rate** = "
                 f"`match / (match+diff_value)` = "
                 f"`{report['device_hit_rate']:.1%}`")

    lines += ["", "## Per PDF", "",
              "| PDF | match | diff_value | test_missed | test_extra | both_empty |",
              "|---|---:|---:|---:|---:|---:|"]
    for pdf, c in sorted(report["per_pdf"].items()):
        lines.append(f"| {pdf} | {c.get('match',0)} | {c.get('diff_value',0)} | "
                     f"{c.get('test_missed',0)} | {c.get('test_extra',0)} | "
                     f"{c.get('both_empty',0)} |")

    lines += ["", "## Per Rule (counts only for pins where rule triggered)", "",
              "| Rule | match | diff_value | test_missed | test_extra | both_empty |",
              "|---|---:|---:|---:|---:|---:|"]
    for rid, c in sorted(report["per_rule"].items()):
        lines.append(f"| {rid} | {c.get('match',0)} | {c.get('diff_value',0)} | "
                     f"{c.get('test_missed',0)} | {c.get('test_extra',0)} | "
                     f"{c.get('both_empty',0)} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pipeline-out", required=True,
                    help="dir containing <pdf>.json + trace/")
    ap.add_argument("--truth-dir", required=True,
                    help="test/ground_truth/truth_table/")
    ap.add_argument("--report", required=True, help="output .md path")
    args = ap.parse_args()

    rep = compare(Path(args.pipeline_out), Path(args.truth_dir))
    md = render_md(rep)
    Path(args.report).write_text(md)
    print(md)


if __name__ == "__main__":
    main()
```

- [ ] **Step 3: 写 compare_to_truth 单元测试**

写入 `/home/chenxinyu/cl/dcu_wiring_extract/pipeline/tests/test_compare_to_truth.py`：

```python
"""compare_to_truth: 5-bucket logic on synthetic fixtures."""
import json
from pathlib import Path

from dcu_wiring_extract.pipeline.eval.compare_to_truth import compare


def _write(p: Path, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False))


def test_five_buckets(tmp_path):
    pdir = tmp_path / "pipeline"
    tdir = tmp_path / "truth"

    _write(pdir / "1_foo.json", {"interfaces": [
        {"ecu_type": "DCU", "interface": "Heater", "connector": "X305_3",
         "device_type": "Double Flap Heater", "index": ""},          # match
        {"ecu_type": "DCU", "interface": "Heater", "connector": "X305_4",
         "device_type": "Wrong Name", "index": ""},                  # diff_value
        {"ecu_type": "DCU", "interface": "Heater", "connector": "X310_9",
         "device_type": "Spurious", "index": ""},                    # test_extra
    ]})
    _write(tdir / "1.json", {"rows": [
        {"ECU_Type": "DCU", "Interface": "Heater", "Connector": "X305_3",
         "Device_Type": "double  flap heater", "Index": ""},
        {"ECU_Type": "DCU", "Interface": "Heater", "Connector": "X305_4",
         "Device_Type": "Real Name", "Index": ""},
        {"ECU_Type": "DCU", "Interface": "Heater", "Connector": "X305_5",
         "Device_Type": "Missing Device", "Index": ""},              # test_missed
    ]})
    rep = compare(pdir, tdir)
    assert rep["totals"]["match"] == 1
    assert rep["totals"]["diff_value"] == 1
    assert rep["totals"]["test_missed"] == 1
    assert rep["totals"]["test_extra"] == 1
    assert rep["device_hit_rate"] == 0.5
```

- [ ] **Step 4: 跑测试**

Run:
```bash
cd /home/chenxinyu/cl && python -m pytest dcu_wiring_extract/pipeline/tests/test_compare_to_truth.py -v
```

Expected: 1 个 test PASS。

- [ ] **Step 5: 跑全部单元测试做总验收**

Run:
```bash
cd /home/chenxinyu/cl && python -m pytest dcu_wiring_extract/pipeline/tests/ -v
```

Expected: 全部 PASS（30+ 个 test 横跨 7 个 test 文件）。如果有 fail，回到对应 task 修复——不要继续 Task 14。

---

## Task 14: 单 PDF 真跑冒烟（PDF 1，真 Opus 调用）

**目的：** 用真 token 跑 PDF 1，确认整链路活的：L0 出 worklist、L1 真调 Opus、有规则触发就走 L3、L4 各文件齐全。**不**对正确率做要求——只看活性。

**Files:**
- 无新文件，全部用 Task 13 的 CLI

- [ ] **Step 1: 准备环境**

Run（用户需先 export 真 token + base url）：
```bash
source /home/chenxinyu/cl/test/venv/bin/activate
cd /home/chenxinyu/cl
echo "ANTHROPIC_AUTH_TOKEN set: $([ -n "$ANTHROPIC_AUTH_TOKEN" ] && echo yes || echo NO)"
echo "ANTHROPIC_BASE_URL: $ANTHROPIC_BASE_URL"
```

Expected: 两个变量都已 set。若 NO，向用户索取——**不要硬编码 token 进代码或脚本**。

- [ ] **Step 2: 跑 PDF 1 一份**

`run_all.py` 接受目录参数，所以先把 PDF 1 单独放进临时目录。

Run:
```bash
mkdir -p /tmp/smoke_pdfs /tmp/agent_v1_smoke
cp "/home/chenxinyu/cl/test/pdfs/archived/1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.pdf" /tmp/smoke_pdfs/
python -m dcu_wiring_extract.pipeline.eval.run_all \
  --pdf-dir /tmp/smoke_pdfs \
  --png-dir /home/chenxinyu/cl/test/pdf_processor/archived \
  --out /tmp/agent_v1_smoke \
  --concurrency 1 \
  --force
```

Expected:
- 终端打印 `OK   1_(2024-020) ... pins=N ...`，N > 0
- `ls /tmp/agent_v1_smoke/` 至少含 `summary.csv`、`1_*.json`、`trace/`、`artifacts/`

- [ ] **Step 3: 看 trace 里有几个走了 L3**

Run:
```bash
ls /tmp/agent_v1_smoke/trace/ | wc -l
python - << 'PY'
import json, glob
total = l3 = 0
rules = {}
for p in glob.glob("/tmp/agent_v1_smoke/trace/*.json"):
    d = json.load(open(p))
    total += 1
    if d["l2"]["escalated"]:
        l3 += 1
        for r in d["l2"]["triggered_rules"]:
            rules[r] = rules.get(r, 0) + 1
print(f"trace files: {total}  L3-escalated: {l3}  rule breakdown: {rules}")
PY
```

Expected:
- `trace files` ≈ pipeline 报告的 pin 数 + L0 跳过的（实际只有 worklist 内的 pin 写 trace；L0 跳过的不写）
- `L3-escalated` 若 = 0，触发不到任何规则——可能 R1/R1b/R2 阈值还太松；继续 task 15 全量看
- 至少有一条规则被触发证明 L3 链路是活的

- [ ] **Step 4: 看一条 L3 trace 的细节（如果有的话）**

Run:
```bash
python - << 'PY'
import json, glob
for p in glob.glob("/tmp/agent_v1_smoke/trace/*.json"):
    d = json.load(open(p))
    if d["l2"]["escalated"] and d["l3"]["turns"]:
        print(f"--- {d['pin_id']} ({d['interface']}) ---")
        print(f"rules: {d['l2']['triggered_rules']}")
        print(f"L1 device: {d['l1']['result']['device_type']!r}")
        print(f"final: {d['final_verdict']}")
        print(f"turns: {len(d['l3']['turns'])}")
        for t in d['l3']['turns']:
            print(f"  turn {t.get('turn')}: tool={t.get('tool')} args={t.get('args')}")
        break
PY
```

Expected：能看到一条 L3 决策链，turn 数 1~8，最后调到 `mark_connected` 或 `mark_empty` 或 `budget_fallback`。

- [ ] **Step 5: 比对真值（仅 PDF 1）**

Run:
```bash
python -m dcu_wiring_extract.pipeline.eval.compare_to_truth \
  --pipeline-out /tmp/agent_v1_smoke \
  --truth-dir /home/chenxinyu/cl/test/ground_truth/truth_table \
  --report /tmp/agent_v1_smoke/vs_truth.md
```

Expected：
- 报告打印 5 桶数字 + hit_rate
- 不强求 hit_rate ≥ baseline；只要数字合理（match + diff_value > 0）就算活
- 如果有 crash 或 hit_rate 远低于 baseline（< 20%），停下来肉眼看 trace 找原因，不要继续 Task 15

---

## Task 15: 11 PDF 全量回归 + 出报告

**目的：** spec §10 验收：跑完一次 11 PDF 全量，产出 5 个验收物（summary.csv、每 PDF v13 JSON、trace、对比报告 md、按规则分桶数字）。

**Files:**
- 无新文件

- [ ] **Step 1: 跑全量**

Run:
```bash
source /home/chenxinyu/cl/test/venv/bin/activate
cd /home/chenxinyu/cl
mkdir -p out/agent_v1_run
python -m dcu_wiring_extract.pipeline.eval.run_all \
  --pdf-dir test/pdfs/archived \
  --png-dir test/pdf_processor/archived \
  --out out/agent_v1_run \
  --concurrency 3
```

Expected：
- 11 行 `OK ... pins=N` 打印（顺序可能乱因为并发）
- 没有 `CRASH` 行；若有，打开 `out/agent_v1_run/errors.log` 查
- `ls out/agent_v1_run/` 至少有 `summary.csv` + 11 个 `*_A*.json` + `trace/`

- [ ] **Step 2: 出对比报告**

Run:
```bash
python -m dcu_wiring_extract.pipeline.eval.compare_to_truth \
  --pipeline-out out/agent_v1_run \
  --truth-dir test/ground_truth/truth_table \
  --report out/agent_v1_vs_truth.md
```

Expected：
- 报告写到 `out/agent_v1_vs_truth.md`
- 终端打印总表 + per-PDF + per-rule

- [ ] **Step 3: 验收 checklist（对照 spec §10）**

Run（手动一项一项核对）：
```bash
echo "=== summary.csv 行数 ==="
wc -l out/agent_v1_run/summary.csv
echo "=== 每 PDF JSON 数 ==="
ls out/agent_v1_run/*_A*.json out/agent_v1_run/*_Without*.json 2>/dev/null | wc -l
echo "=== trace 数 ==="
ls out/agent_v1_run/trace/ | wc -l
echo "=== artifacts 数 ==="
find out/agent_v1_run/artifacts -name '*.png' | wc -l
echo "=== 对比报告存在 ==="
ls -la out/agent_v1_vs_truth.md
echo "=== 按规则分桶（在报告最后一节） ==="
grep -A 20 "Per Rule" out/agent_v1_vs_truth.md
```

Expected：
- `summary.csv` 行数 = 1 (header) + 全部 worklist pin 数
- 11 个 PDF JSON
- trace 数 ≥ summary 行数 - 1（每 worklist pin 一份 trace）
- artifacts 含 `l1_anchor.png` + L3 recrop 产物
- 对比报告 5 桶 + hit_rate + per-PDF + per-rule 三表齐全

- [ ] **Step 4: 把数字汇报给用户**

把以下信息整理后报告给用户（不要写文件）：
- 总命中率 vs baseline（baseline 是 52/90 = 57.8%）
- `test_missed` 是否减少（R1+L3 是否补回 baseline 漏的 79 个）
- `test_extra` 是否减少（R2+L3 是否过滤掉 baseline 假阳性 22 个）
- per-rule 表里每条规则的 match/diff_value 分布 —— 用来回答 spec §10 "下轮补哪些规则/工具"
- 任何 crash / `error="..."` 的 PDF 名单
- 给一两个典型 L3 决策案例的 trace 摘要（包含 turn 数、最终 tool）

**success 判定**（按 spec §10）：框架跑通、trace 完整、能从 trace 看出下一步该补什么；**绝对命中率不强求超 baseline，但应不退步**（≥ 57.8% 即可）。如果显著低于 baseline，回到 Task 14 找 L1 baseline 复制时是否漏改、L0 发现是否过度过滤、L3 prompt 是否反推作用。

---

## Self-Review

### 1. Spec coverage

| Spec 节 | Task 覆盖 |
|---|---|
| §2 In: 单 PDF 端到端 agent 链路 | Task 12 |
| §2 In: L0 自动发现 | Task 5 + 6 |
| §2 In: L1/L2/L3/L4 | Task 7 + 8 + 10 + 11 |
| §2 In: prompt v13 字段 | Task 11 (`write_pdf_json` v13 schema 测试) |
| §2 In: 11 PDF 全量回归 | Task 15 |
| §2 Out: 不修 baseline | Header 已声明，全部新代码在 `pipeline/` |
| §3 输入 `run_pipeline(pdf_path)` | Task 12 |
| §3 输出 v13 JSON + summary.csv + trace.json | Task 11 (`write_pdf_json` / `append_summary_row` / `write_trace`) |
| §4 架构图（L0→L1→L2→L3→L4） | Task 12 主编排 |
| §4.1 L0 各子步 | Task 5 (locate/labels/filter) + Task 6 (groups/numbering/wire-filter/discover) |
| §4.2 Bug 1 (`'c'` 桥) | Task 2 step 3 `_build_graph_from_drawings` 含 elif "c" |
| §4.2 Bug 2 (dead-end 终止) | Task 2 step 3 `trace_pin` 末尾返回 `Endpoint(kind="dead_end")` |
| §4.3 注册表 | Task 1 `pipeline/registry.py` + Task 1 自动 import `__init__.py` |
| §4.4 L3 Agent loop（8 turn / 30k token） | Task 10 `MAX_TURNS=8` + `MAX_TOKENS_BUDGET=30_000` |
| §5.1 3 条规则 | Task 8 (3 rule 文件 + `evaluate`) |
| §5.2 4 个工具 | Task 9 (recrop / ask_opus_again / mark_connected / mark_empty) |
| §5.3 预算（8 turn / 30k） | Task 10 常量；超 budget 返回 `Verdict(source="budget_fallback")` |
| §6 目录布局 | Header File Structure 表 + Task 1 mkdir |
| §7 评测方法 | Task 13 (`run_all.py` + `compare_to_truth.py`) + Task 15 |
| §8 错误处理 | Task 12 (L0 失败 → `error`；L1 crash → `Endpoint(none)` 走 L2)；Task 10 (tool exception 当 tool_result)；Task 4 (Opus 重试 1 次) |
| §10 验收 5 物 | Task 15 step 3 全部核对 |

**未覆盖**：spec §9 "不在本次范围" 列的内容（L0 自身规则路由、跨 PDF 一致性、并发优化 > 3、`index` 字段非空）—— 这些被显式 out-of-scope，无需覆盖。

### 2. Placeholder 扫描

- 无 "TBD"、"TODO"、"implement later"
- 每个 step 都有完整代码或完整命令
- 没有 "Similar to Task N" —— 重复的代码片段（例如 `_safe_conn`）显式写出
- 所有 import 都指向真实路径

### 3. 类型 / 命名一致性

- `Endpoint(kind, pin_id, xy, path_length_pt)` —— Task 1 types.py 定义；Task 2 `trace_pin` 用；Task 7 `run_l1` 构造；Task 11 trace JSON 用 `endpoint.kind`、`endpoint.xy`；Task 10 测试 `_l1()` 构造一致
- `L1Result(device_type, terminal, confidence, endpoint, start_degree, crop_path, opus_error)` —— Task 1 定义；Task 7 构造；Task 8 规则 `l1.start_degree` / `l1.endpoint.kind` / `l1.device_type` 一致；Task 10 trace 用 `l1.metrics` property
- `Verdict(source, connected, device_type, reason)` —— Task 1 定义；Task 9 mark_* tools 返回 `verdict` dict 字段同名；Task 10 解构构造；Task 11 trace + summary 字段一致
- `Context` 字段：`pdf_path, png_path, out_dir, pdf_stem, page, png_img, scale_png_per_pt, client` —— Task 1 定义；Task 7、9、10、12 构造和使用一致；Task 10 动态附加 `ctx._current_pin_slug` / `ctx._l3_turns`（Task 9 tools 读，Task 12 controller 读 `_l3_turns` 写 trace）
- `PinTask(pdf_stem, interface, connector, pin_rect_pdf, anchor_xy_pdf, pin_label_text, l0_warnings)` —— Task 1 定义；Task 6 `discover` 构造；Task 7/10/11/12 用 `.interface` / `.connector` / `.anchor_xy_pdf` / `.pin_rect_pdf` / `.pdf_stem` 一致
- `RULES_REGISTRY` / `TOOLS_REGISTRY` 在 Task 1 / 8 / 9 / 10 / 12 一致
- 模型 ID `"claude-opus-4-7"` 出现在 Task 4 `ask_opus.py` 和 Task 10 `l3_loop.py`，**一致**
- summary.csv 列名 `pdf, interface, connector, device_type, source, status` 在 Task 11 header 定义、测试断言一致
- v13 JSON 字段名 `ecu_type, interface, device_type, connector, index` 在 Task 11 写、测试断言、Task 13 `compare_to_truth.py` 读，一致
- GT JSON 字段名（大写） `ECU_Type, Interface, Device_Type, Connector` 在 Task 13 `_load_gt` 读，与 `test/ground_truth/truth_table/1.json` 实际格式一致（已核对）

### 4. Ambiguity 检查

- `pin_number_anchor` 在 spec §3 trace 示例里出现但未在主文档明定义 → plan 改用 `anchor_xy_pdf`（PinTask 字段）+ `pin_label_text`（pin 内部文本），trace JSON Task 11 实现里命名为 `anchor_xy_pdf` 和 `pin_label_text`，与 spec 示例命名稍异但语义对齐
- `l0_warnings` —— 当前任何 task 都没真正写 warning 字符串进去（PinTask 默认 `field(default_factory=list)`），Task 6 `number_pins` 抛 PinNumberingError 时 group 直接 skip 不入 worklist。后续若要细粒度追踪，可在 Task 6 改成 `task.l0_warnings.append(...)` 然后照常入 worklist——属于 spec §4.1 末尾"首版不解决"显式接受的范畴
- L3 tool `recrop` 用 `ctx._current_pin_slug` 找当前 pin 的 artifacts 目录——这是 Task 10 / 12 / 9 之间的隐式契约。已在 Task 10 step 2 明确说"ctx is mutated with a pin slug so tools know where to put files"
