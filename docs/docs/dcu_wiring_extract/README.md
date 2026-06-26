# DCU 接口接线提取：PDF 矢量层方案

> 案例：从 `2_(2024-020) MD90 P-Fit Wiring_Value 1_A1(archive).pdf` 提取 DCU 左侧 X304 Illumination 接口 8 个 pin 的接线情况。

## 处理流程

```
PDF
 ├─[1] PyMuPDF 解析矢量层
 │      ├─ 识别黄色 pin 形状 (filled polygon / rectangle, fill=(1.0, 0.8, 0.0))
 │      └─ 提取所有 line 段 → 建无向图 (snap 到 0.5 分辨率)
 │
 ├─[2] 锚定目标接口
 │      ├─ get_text("words") 找标签 "X304" / "Illumination" / "LED+" / "LED-"
 │      └─ 用 pin 矩形的 x/y 范围筛出 8 个 DCU pin，按 y 排序映射 LED+/-_1..4
 │
 ├─[3] BFS 追踪每个 pin
 │      ├─ 从 pin 的 wire-entry 节点出发遍历图
 │      ├─ 命中另一个 pin 的 wire-entry → 即为对端
 │      └─ 起点 deg=0 或无法命中 → 标 empty
 │
 ├─[4] PDF→PNG 坐标映射（scale = png.w / pdf.w）
 │      └─ 对端坐标 + padding 700px 裁出子图，画红色锚点（圆+十字）
 │
 └─[5] Claude Opus 4.7（litellm 代理）读图返回 {device, terminal, confidence}
```

## 关键坑点与对策

| # | 现象 | 原因 | 对策 |
|---|------|------|------|
| 1 | pin 形状不统一 | 大 pin 是 6 边箭头 polygon (有 `l` items)，小 pin 是 `re` 单矩形 | polygon 用「平边 = 出现次数最多的 x/y」找出唯一 wire 入口；矩形把 4 个边中点都注册为候选 wire 入口 |
| 2 | aspect 阈值 | 我先按 `20<w<35 & 4<h<10` 抓 horizontal pin，小立式 pin (7.7×15.4) 漏掉 | 改用 `max(w,h)/min(w,h) ≥ 1.7` 通用阈值，同时区分 H/V |
| 3 | 节点 snap 精度 | PDF 浮点坐标差 0.01 即不匹配 | snap 到 0.5（×2 取整再 ÷2） |
| 4 | 同一接口多种 pin | DCU 一边的 pin 是箭头，另一边接 LED 的 pin 是小矩形 | 上面 #1 的混合处理同时支持两种 |
| 5 | LED+_3/_3 假阴性？ | 矢量层 deg=0 真无线 | 用 PNG 裁 DCU 侧再核对一次，确认无线 |
| 6 | 浪费 token | 大图直接发 Opus | 裁切 (1400×1400)，加红色锚点，padding≥600px（满足 [[project_dcu_pin_classification_test]]） |

## 结果（本例）

| pin | endpoint | terminal |
|-----|----------|----------|
| LED+_1 / LED-_1 | RC top light (350mA, 3W) | + / - |
| LED+_2 / LED-_2 | **FC light L (+) 与 FC light R (-) 串联** | + / - |
| LED+_3 / LED-_3 | **empty** | — |
| LED+_4 / LED-_4 | Hygiene icon light (350mA, 1W) | + / - |

## 可复用代码

### `vector_trace.py` — 矢量层抓 pin + BFS 追踪

```python
"""
Generic DCU-style schematic wiring tracer using PyMuPDF vector layer.

Usage:
    from vector_trace import load_pins_and_graph, trace_pin
    pins, graph, pin_wire_nodes = load_pins_and_graph(pdf_path, page=0)
    # filter your pins of interest (e.g. by location)
    target_pin, path = trace_pin(my_pin, graph, pin_wire_nodes)
"""
import fitz
from collections import defaultdict, deque, Counter

YELLOW = (1.0, 0.800000011920929, 0.0)

def _snap(pt):
    if isinstance(pt, tuple):
        return (round(pt[0] * 2) / 2, round(pt[1] * 2) / 2)
    return (round(pt.x * 2) / 2, round(pt.y * 2) / 2)

def _pin_wire_entries(drawing):
    """Return list of (x,y) wire entry points for a yellow pin shape."""
    bb = drawing['rect']
    w, h = bb.x1 - bb.x0, bb.y1 - bb.y0
    if w < 2 or h < 2 or max(w, h) / min(w, h) < 1.7:
        return None  # not pin-shaped
    orient = 'H' if w > h else 'V'
    l_items = [it for it in drawing['items'] if it[0] == 'l']
    if l_items:
        xc, yc = Counter(), Counter()
        for it in l_items:
            xc[round(it[1].x, 1)] += 1
            xc[round(it[2].x, 1)] += 1
            yc[round(it[1].y, 1)] += 1
            yc[round(it[2].y, 1)] += 1
        if orient == 'H':
            flat_x = max(xc.items(), key=lambda kv: kv[1])[0]
            return orient, [(flat_x, (bb.y0 + bb.y1) / 2)]
        else:
            flat_y = max(yc.items(), key=lambda kv: kv[1])[0]
            return orient, [((bb.x0 + bb.x1) / 2, flat_y)]
    # Rectangle pin: register all 4 side midpoints
    mx, my = (bb.x0 + bb.x1) / 2, (bb.y0 + bb.y1) / 2
    return orient, [
        (bb.x0, my), (bb.x1, my),
        (mx, bb.y0), (mx, bb.y1),
    ]

def load_pins_and_graph(pdf_path, page=0):
    doc = fitz.open(pdf_path)
    page_obj = doc[page]
    drs = page_obj.get_drawings()

    pin_ids, pins = set(), []
    for idx, d in enumerate(drs):
        if d.get('fill') != YELLOW:
            continue
        res = _pin_wire_entries(d)
        if not res:
            continue
        orient, entries = res
        pins.append({
            'rect': d['rect'], 'wire_entries': entries,
            'id': idx, 'orient': orient,
        })
        pin_ids.add(idx)
    # dedupe by bounding rect (some drawings duplicated as fill + stroke)
    seen, uniq = set(), []
    for p in pins:
        k = (round(p['rect'].x0, 1), round(p['rect'].y0, 1),
             round(p['rect'].x1, 1), round(p['rect'].y1, 1))
        if k in seen: continue
        seen.add(k); uniq.append(p)
    pins = uniq

    # Build wire-segment graph (skip pin shapes)
    graph = defaultdict(set)
    for idx, d in enumerate(drs):
        if idx in pin_ids:
            continue
        for it in d['items']:
            if it[0] == 'l':
                a, b = _snap(it[1]), _snap(it[2])
                if a == b: continue
                graph[a].add(b); graph[b].add(a)

    pin_wire_nodes = {}
    for pn in pins:
        for we in pn['wire_entries']:
            pin_wire_nodes[_snap(we)] = pn
    return pins, graph, pin_wire_nodes

def trace_pin(source_pin, graph, pin_wire_nodes):
    starts = [_snap(we) for we in source_pin['wire_entries']]
    visited = set(starts)
    q = deque([(s, [s]) for s in starts if s in graph])
    while q:
        node, path = q.popleft()
        for nb in graph.get(node, ()):
            if nb in visited: continue
            visited.add(nb)
            new_path = path + [nb]
            if nb in pin_wire_nodes and pin_wire_nodes[nb] is not source_pin:
                return pin_wire_nodes[nb], new_path
            q.append((nb, new_path))
    return None, None
```

### `pdf_png_crop.py` — 对端坐标转 PNG 并加锚点

```python
from PIL import Image, ImageDraw

def crop_with_anchor(png_path, pdf_box, pdf_page_size,
                     pad_px=700, out_path=None):
    """
    Crop a PNG render of the PDF page around pdf_box's center with a red
    crosshair anchor for downstream visual model identification.

    pdf_box: (x0, y0, x1, y1) in PDF coordinates
    pdf_page_size: (pdf_w, pdf_h)
    """
    img = Image.open(png_path).convert("RGB")
    scale = img.size[0] / pdf_page_size[0]
    cx_pdf = (pdf_box[0] + pdf_box[2]) / 2
    cy_pdf = (pdf_box[1] + pdf_box[3]) / 2
    cx, cy = cx_pdf * scale, cy_pdf * scale
    x0 = max(0, int(cx - pad_px)); y0 = max(0, int(cy - pad_px))
    x1 = min(img.size[0], int(cx + pad_px)); y1 = min(img.size[1], int(cy + pad_px))
    crop = img.crop((x0, y0, x1, y1)).copy()
    draw = ImageDraw.Draw(crop)
    ax, ay = cx - x0, cy - y0
    r = 28
    draw.ellipse((ax-r, ay-r, ax+r, ay+r), outline='red', width=8)
    draw.line((ax-r*2, ay, ax+r*2, ay), fill='red', width=4)
    draw.line((ax, ay-r*2, ax, ay+r*2), fill='red', width=4)
    if out_path:
        crop.save(out_path)
    return crop, (x0, y0, x1, y1), (cx, cy)
```

### `ask_opus.py` — 调用 Claude Opus 4.7 识别对端

```python
import os, base64, json
from anthropic import Anthropic

SYSTEM = (
    "You are reading a wiring schematic crop. A red circle + crosshair marks "
    "one terminal pin on a device. Identify the device and the specific terminal. "
    "Return STRICT JSON only with keys: device, terminal, confidence "
    "(high|medium|low), notes. device = verbatim labeled name including spec in "
    "parentheses. terminal = printed label on/next to the marked pin (e.g. '+', "
    "'-', 'LED+') or positional descriptor if no label. If marker lands between "
    "pins, lower confidence."
)

def ask_opus_about_crop(crop_png_path, hint_text=""):
    client = Anthropic(
        api_key=os.environ['ANTHROPIC_AUTH_TOKEN'],
        base_url=os.environ['ANTHROPIC_BASE_URL'],
    )
    img_b64 = base64.b64encode(open(crop_png_path, 'rb').read()).decode()
    msg = client.messages.create(
        model="claude-opus-4-7",
        max_tokens=400,
        system=SYSTEM,
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64",
                                         "media_type": "image/png",
                                         "data": img_b64}},
            {"type": "text", "text": hint_text or "Identify the marked terminal."},
        ]}],
    )
    txt = msg.content[0].text.strip()
    if txt.startswith("```"):
        txt = txt.strip("`")
        if "\n" in txt: txt = txt.split("\n", 1)[1]
        if txt.endswith("```"): txt = txt[:-3]
        if txt.startswith("json"): txt = txt[4:]
    try:
        return json.loads(txt.strip())
    except Exception as e:
        return {"raw": txt, "error": str(e)}
```

## 复用建议

- 不同接口只需改步骤 [2]：用 `get_text("words")` 找接口标签，再按 pin 矩形坐标范围筛 DCU 侧 pin、按 y / x 排序映射 pin 名。
- DCU 非空 pin 判定走矢量层 BFS：起点 deg=0 或追不到对端 → 必为空（实测与人眼一致）。空 pin 不再扔 Opus，节省 token。
- 矢量层证据已足够时（confidence high）可跳过 PNG 视觉兜底；只对 deg=0 / 路径异常的 pin 做 PNG fallback。
