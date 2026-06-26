# NC_pin 分类测试程序 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 `cl/claude/NC_pin/` 下建一个 Claude Opus 4.7 测试脚本，让模型对 MD90 P-Fit 接线图里 DCU 模块的每个 pin 做"接线 pin / 空 pin"二分类，并在 PDF、PNG 全图、PNG 裁剪三种输入下各跑一次，输出带坐标的结果。

**Architecture:** 单脚本 `test_nc_pin.py`。流程：(1) 用 PNG 调一次 Claude 拿 DCU 的 bbox；(2) 给 bbox 加 padding 后裁剪并落盘；(3) 用同一 prompt 模板（按输入路径替换坐标说明）分别调三次 Claude；(4) 脚本把模型给的坐标做必要换算（PDF 路 pt→px、裁剪路加 offset），按"每行一 pin"格式写到 `output/` 下的三个 txt。

**Tech Stack:** Python 3 / `anthropic` SDK（走 litellm 网关）/ `PyMuPDF` 读 PDF 页尺寸 / `Pillow` 裁剪 PNG。

**Repo note:** `/home/chenxinyu/cl` 不是 git 仓库。任务里**不包含 commit 步骤**，每个 task 末尾用脚本运行/文件检查代替。

**Spec:** `docs/superpowers/specs/2026-06-02-nc-pin-test-design.md`

---

## File Structure

| 路径 | 责任 |
|---|---|
| `/home/chenxinyu/cl/claude/NC_pin/test_nc_pin.py` | 唯一脚本，含所有逻辑：token 获取、文件编码、bbox 调用、裁剪、三路分类调用、坐标换算、写文件 |
| `/home/chenxinyu/cl/claude/NC_pin/crops/dcu_crop.png` | 运行时产物，裁剪后的 DCU 区域图 |
| `/home/chenxinyu/cl/claude/NC_pin/output/dcu_bbox.json` | 运行时产物，bbox 原始 + padding 后的值 + 图/PDF 尺寸 |
| `/home/chenxinyu/cl/claude/NC_pin/output/pdf_result.txt` | 运行时产物，PDF 路结果 |
| `/home/chenxinyu/cl/claude/NC_pin/output/png_full_result.txt` | 运行时产物，PNG 全图路结果 |
| `/home/chenxinyu/cl/claude/NC_pin/output/png_crop_result.txt` | 运行时产物，裁剪路结果 |

脚本内部用 module-level 函数组织，不分多个文件 —— 一次性测试脚本，YAGNI。

**全局常量集中放在文件顶部，便于调参：**
```python
BASE_URL = "https://litellm.bsh-gcp.cloud"
MODEL = "claude-opus-4-7"
BBOX_PADDING_PX = 300   # 裁剪 padding，留出 pin 外侧导线
MAX_TOKENS = 8192

PDF_PATH = "/home/chenxinyu/cl/claude/1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.pdf"
PNG_PATH = "/home/chenxinyu/cl/claude/1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.png"

OUT_DIR = "/home/chenxinyu/cl/claude/NC_pin"
CROP_DIR = OUT_DIR + "/crops"
RESULT_DIR = OUT_DIR + "/output"
```

---

## Task 1: 建目录 + 骨架脚本

**Files:**
- Create: `/home/chenxinyu/cl/claude/NC_pin/test_nc_pin.py`

- [ ] **Step 1: 创建目录**

Run:
```bash
mkdir -p /home/chenxinyu/cl/claude/NC_pin/crops /home/chenxinyu/cl/claude/NC_pin/output
```

Expected: 命令静默成功，`ls /home/chenxinyu/cl/claude/NC_pin/` 显示 `crops  output`。

- [ ] **Step 2: 写骨架脚本**

写入 `/home/chenxinyu/cl/claude/NC_pin/test_nc_pin.py`：

```python
"""
测试 Claude Opus 4.7 对 DCU 模块 pin 做"接线 pin / 空 pin"二分类的能力。

三路输入：PDF 原文档、PNG 全图、PNG 裁剪图（带 padding）。
每路输出一个 txt，每行：<connector_pin> <类型> <坐标>
PDF 路坐标同时给 pt 和换算出的像素。

用法:
    source /home/chenxinyu/cl/claude/venv/bin/activate
    export ANTHROPIC_AUTH_TOKEN="你的token"
    python /home/chenxinyu/cl/claude/NC_pin/test_nc_pin.py
"""

from __future__ import annotations

import base64
import getpass
import json
import os
import sys
from typing import Any

try:
    import fitz  # PyMuPDF
    from anthropic import Anthropic
    from PIL import Image
except ImportError as e:
    print(f"缺少依赖: {e}. 请先 `source cl/claude/venv/bin/activate`")
    sys.exit(1)


BASE_URL = "https://litellm.bsh-gcp.cloud"
MODEL = "claude-opus-4-7"
BBOX_PADDING_PX = 300
MAX_TOKENS = 8192

PDF_PATH = "/home/chenxinyu/cl/claude/1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.pdf"
PNG_PATH = "/home/chenxinyu/cl/claude/1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.png"

OUT_DIR = "/home/chenxinyu/cl/claude/NC_pin"
CROP_DIR = os.path.join(OUT_DIR, "crops")
RESULT_DIR = os.path.join(OUT_DIR, "output")
CROP_PATH = os.path.join(CROP_DIR, "dcu_crop.png")
BBOX_JSON = os.path.join(RESULT_DIR, "dcu_bbox.json")
PDF_RESULT = os.path.join(RESULT_DIR, "pdf_result.txt")
PNG_FULL_RESULT = os.path.join(RESULT_DIR, "png_full_result.txt")
PNG_CROP_RESULT = os.path.join(RESULT_DIR, "png_crop_result.txt")


def get_token() -> str:
    token = os.environ.get("ANTHROPIC_AUTH_TOKEN")
    if token:
        print("[info] 已从环境变量读取 token")
        return token
    return getpass.getpass("请输入 ANTHROPIC_AUTH_TOKEN: ").strip()


def encode_file(path: str) -> str:
    with open(path, "rb") as f:
        return base64.standard_b64encode(f.read()).decode("utf-8")


def main() -> None:
    for p in (PDF_PATH, PNG_PATH):
        if not os.path.exists(p):
            print(f"[error] 找不到输入文件: {p}")
            sys.exit(1)
    token = get_token()
    if not token:
        print("[error] 未提供 token")
        sys.exit(1)
    client = Anthropic(base_url=BASE_URL, api_key=token)
    print(f"[info] 连接 {BASE_URL}，模型 {MODEL}")
    print("[stub] 骨架就绪，待填充 bbox / 裁剪 / 三路分类逻辑")


if __name__ == "__main__":
    main()
```

- [ ] **Step 3: 验证骨架能跑**

Run:
```bash
source /home/chenxinyu/cl/claude/venv/bin/activate && \
ANTHROPIC_AUTH_TOKEN=dummy python /home/chenxinyu/cl/claude/NC_pin/test_nc_pin.py
```

Expected 输出：
```
[info] 已从环境变量读取 token
[info] 连接 https://litellm.bsh-gcp.cloud，模型 claude-opus-4-7
[stub] 骨架就绪，待填充 bbox / 裁剪 / 三路分类逻辑
```
退出码 0。如果 import 报错，检查 venv 是否激活。

---

## Task 2: bbox 调用 + 落盘

**Files:**
- Modify: `/home/chenxinyu/cl/claude/NC_pin/test_nc_pin.py`

- [ ] **Step 1: 加 `get_dcu_bbox` 函数**

在 `encode_file` 后面追加：

```python
BBOX_PROMPT = (
    "这是一张 ECU wiring diagram。请只识别右上方 DCU 模块的边框，"
    "返回一个 JSON 对象 {\"x1\": int, \"y1\": int, \"x2\": int, \"y2\": int}，"
    "坐标是原图像素，对应 DCU 模块**边框本身**（不要包含外侧导线）。"
    "除 JSON 外不要输出任何内容。"
)


def get_dcu_bbox(client: Anthropic, png_path: str) -> dict[str, int]:
    """让模型在原 PNG 上指出 DCU 模块的 bbox（像素）。返回 {'x1','y1','x2','y2'}。"""
    b64 = encode_file(png_path)
    resp = client.messages.create(
        model=MODEL,
        max_tokens=512,
        messages=[
            {
                "role": "user",
                "content": [
                    {
                        "type": "image",
                        "source": {"type": "base64", "media_type": "image/png", "data": b64},
                    },
                    {"type": "text", "text": BBOX_PROMPT},
                ],
            }
        ],
    )
    print(f"[bbox usage] input={resp.usage.input_tokens}, output={resp.usage.output_tokens}")
    text = resp.content[0].text.strip()
    # 容错：去掉 ```json fence
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
        text = text.strip()
    bbox = json.loads(text)
    for k in ("x1", "y1", "x2", "y2"):
        if k not in bbox:
            raise ValueError(f"bbox 缺少字段 {k}: {bbox}")
        bbox[k] = int(bbox[k])
    return bbox
```

- [ ] **Step 2: 在 `main()` 里调用 bbox 并落盘**

把 `main()` 的最后一行 `print("[stub] ...")` 替换为：

```python
    print("[step] 1/4 让模型给 DCU bbox...")
    bbox = get_dcu_bbox(client, PNG_PATH)
    print(f"[bbox] {bbox}")

    with Image.open(PNG_PATH) as im:
        png_w, png_h = im.size
    pdf_doc = fitz.open(PDF_PATH)
    pdf_page = pdf_doc[0]
    pdf_w_pt, pdf_h_pt = pdf_page.rect.width, pdf_page.rect.height
    pdf_doc.close()
    scale = png_w / pdf_w_pt

    meta = {
        "bbox_raw": bbox,
        "png_size": [png_w, png_h],
        "pdf_size_pt": [pdf_w_pt, pdf_h_pt],
        "scale_png_per_pt": scale,
    }
    with open(BBOX_JSON, "w", encoding="utf-8") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)
    print(f"[info] bbox 写入 {BBOX_JSON}")
```

- [ ] **Step 3: 跑一次，验证 bbox**

Run（需要真 token）:
```bash
source /home/chenxinyu/cl/claude/venv/bin/activate && \
python /home/chenxinyu/cl/claude/NC_pin/test_nc_pin.py
```

Expected：
- 终端打印 `[bbox] {'x1': ..., 'y1': ..., 'x2': ..., 'y2': ...}`，四个值在合理范围内（PNG 通常 5000×3500 量级；DCU 在右上，期待 x1 > png_w/2，y1 < png_h/2）
- `cat /home/chenxinyu/cl/claude/NC_pin/output/dcu_bbox.json` 显示 bbox + png_size + pdf_size_pt + scale 四项

如果 bbox 不合理（例如把整图框住、或在左下），先记录现象，不要急着改 prompt —— 在 Task 8 整体跑通后再回头调。

---

## Task 3: padding + 裁剪

**Files:**
- Modify: `/home/chenxinyu/cl/claude/NC_pin/test_nc_pin.py`

- [ ] **Step 1: 加 `pad_and_crop` 函数**

在 `get_dcu_bbox` 后追加：

```python
def pad_bbox(bbox: dict[str, int], padding: int, img_w: int, img_h: int) -> dict[str, int]:
    """向外扩 padding 像素，并 clamp 到图像范围。"""
    return {
        "x1": max(0, bbox["x1"] - padding),
        "y1": max(0, bbox["y1"] - padding),
        "x2": min(img_w, bbox["x2"] + padding),
        "y2": min(img_h, bbox["y2"] + padding),
    }


def crop_png(src_path: str, dst_path: str, bbox: dict[str, int]) -> None:
    with Image.open(src_path) as im:
        cropped = im.crop((bbox["x1"], bbox["y1"], bbox["x2"], bbox["y2"]))
        cropped.save(dst_path)
```

- [ ] **Step 2: 在 `main()` 里调用裁剪**

在 `main()` 写入 `dcu_bbox.json` **之前**（即获取 `png_w/png_h` 之后），插入：

```python
    bbox_padded = pad_bbox(bbox, BBOX_PADDING_PX, png_w, png_h)
    print(f"[bbox padded] {bbox_padded}  (padding={BBOX_PADDING_PX})")
    crop_png(PNG_PATH, CROP_PATH, bbox_padded)
    print(f"[info] 裁剪图写入 {CROP_PATH}")
```

并把 `meta` 字典里加上一项：
```python
        "bbox_padded": bbox_padded,
        "padding_px": BBOX_PADDING_PX,
```

完整 `meta` 应为：
```python
    meta = {
        "bbox_raw": bbox,
        "bbox_padded": bbox_padded,
        "padding_px": BBOX_PADDING_PX,
        "png_size": [png_w, png_h],
        "pdf_size_pt": [pdf_w_pt, pdf_h_pt],
        "scale_png_per_pt": scale,
    }
```

- [ ] **Step 3: 跑一次，肉眼检查裁剪图**

Run:
```bash
python /home/chenxinyu/cl/claude/NC_pin/test_nc_pin.py
```

Expected：
- `ls -la /home/chenxinyu/cl/claude/NC_pin/crops/dcu_crop.png` 存在，文件大小 > 50KB
- 用 Read 工具（或图片查看器）打开 `dcu_crop.png` 确认：
  - DCU 模块完整在图内
  - **左、右、上、下都看得到 pin 外侧的一段导线**（这是 padding 的目的）
  - 如果某一侧导线被裁掉，调大 `BBOX_PADDING_PX`（如 500）重跑

---

## Task 4: 通用分类调用函数

**Files:**
- Modify: `/home/chenxinyu/cl/claude/NC_pin/test_nc_pin.py`

设计：三路调用共用一个 prompt 模板，差异只在 `{coord_desc}` 和 content block 类型。

- [ ] **Step 1: 加 prompt 模板和 `classify_pins` 函数**

在 `BBOX_PROMPT` 下面追加：

```python
CLASSIFY_PROMPT_TMPL = """这是一张 ECU wiring diagram。只看 DCU 模块的 pin 脚（如 X304_1、X305_3 …）。
对每个能看清的 pin，判断它的边框外侧是否有横向导线引出：
- 有 → `接线pin`
- 没有 / 边框外侧是空白 → `空pin`

严格按下面格式输出，每行一个 pin，不要表格、不要解释：
`<connector_pin> <接线pin|空pin> (<x>, <y>)`

坐标说明：{coord_desc}
顺序：先按 connector 编号升序，再按 pin 序号升序。
看不清的 pin 请直接跳过。"""


COORD_DESC = {
    "pdf": "PDF 第 1 页的 pt 坐标（1pt = 1/72 inch），原点在左上角。",
    "png_full": "原图像素坐标，原点在左上角。",
    "png_crop": "这张裁剪图内的像素坐标，原点在裁剪图左上角。",
}


def build_block(path: str) -> dict[str, Any]:
    """根据后缀生成 anthropic content block。"""
    b64 = encode_file(path)
    ext = os.path.splitext(path)[1].lower()
    if ext == ".pdf":
        return {
            "type": "document",
            "source": {"type": "base64", "media_type": "application/pdf", "data": b64},
        }
    if ext == ".png":
        return {
            "type": "image",
            "source": {"type": "base64", "media_type": "image/png", "data": b64},
        }
    raise ValueError(f"unsupported ext: {ext}")


def classify_pins(client: Anthropic, path: str, route: str) -> str:
    """对单一输入文件调一次分类。route ∈ {'pdf','png_full','png_crop'}。返回模型原始文本。"""
    if route not in COORD_DESC:
        raise ValueError(f"unknown route: {route}")
    prompt = CLASSIFY_PROMPT_TMPL.format(coord_desc=COORD_DESC[route])
    resp = client.messages.create(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        messages=[
            {
                "role": "user",
                "content": [build_block(path), {"type": "text", "text": prompt}],
            }
        ],
    )
    print(f"[{route} usage] input={resp.usage.input_tokens}, output={resp.usage.output_tokens}")
    return resp.content[0].text
```

- [ ] **Step 2: 不要在 main 里调用 —— 留到 Task 5/6/7**

仅运行一次确认 import 不破：
```bash
python -c "import sys; sys.path.insert(0, '/home/chenxinyu/cl/claude/NC_pin'); import test_nc_pin; print('ok')"
```

Expected: `ok`。

---

## Task 5: PNG 全图分类路（最简单，先验证 prompt）

**Files:**
- Modify: `/home/chenxinyu/cl/claude/NC_pin/test_nc_pin.py`

- [ ] **Step 1: 在 `main()` 末尾追加 PNG 全图路**

在写 `dcu_bbox.json` 之后追加：

```python
    print("[step] 2/4 PNG 全图分类...")
    png_full_text = classify_pins(client, PNG_PATH, "png_full")
    with open(PNG_FULL_RESULT, "w", encoding="utf-8") as f:
        f.write(png_full_text.strip() + "\n")
    print(f"[info] 写入 {PNG_FULL_RESULT}")
```

- [ ] **Step 2: 跑一次，检查输出格式**

Run:
```bash
python /home/chenxinyu/cl/claude/NC_pin/test_nc_pin.py
```

Expected：
- `head -20 /home/chenxinyu/cl/claude/NC_pin/output/png_full_result.txt`
- 每行形如 `X304_1 接线pin (4302, 1320)` 或 `X310_3 空pin (4789, 2138)`
- 没有表格头 `|---|`、没有 markdown 标题

如果模型仍输出表格：
- 不要 hardcode 解析，先在 prompt 里把"不要表格、不要解释"加重（已在模板里），实在不行加示例 line。
- 当前这是测试程序，输出原样落盘，质量问题在 Task 8 之后人工评估再改。

---

## Task 6: PNG 裁剪分类路 + 坐标平移

**Files:**
- Modify: `/home/chenxinyu/cl/claude/NC_pin/test_nc_pin.py`

- [ ] **Step 1: 加坐标平移函数**

在 `classify_pins` 后追加：

```python
import re

PIN_LINE_RE = re.compile(
    r"^(?P<pin>\S+)\s+(?P<kind>接线pin|空pin)\s*\(\s*(?P<x>-?\d+(?:\.\d+)?)\s*,\s*(?P<y>-?\d+(?:\.\d+)?)\s*\)\s*$"
)


def shift_coords(raw_text: str, dx: int, dy: int) -> str:
    """把模型输出里每行的 (x, y) 加上 (dx, dy)。无法解析的行原样保留。"""
    out_lines: list[str] = []
    for line in raw_text.splitlines():
        s = line.strip()
        if not s:
            continue
        m = PIN_LINE_RE.match(s)
        if not m:
            out_lines.append(line)
            continue
        x = int(round(float(m.group("x")) + dx))
        y = int(round(float(m.group("y")) + dy))
        out_lines.append(f"{m.group('pin')} {m.group('kind')} ({x}, {y})")
    return "\n".join(out_lines) + "\n"
```

**注意：** `import re` 放到文件顶部其他 import 旁边，不要写在函数体内部。

- [ ] **Step 2: 在 `main()` 追加裁剪路**

在 PNG 全图路之后：

```python
    print("[step] 3/4 PNG 裁剪图分类...")
    png_crop_text = classify_pins(client, CROP_PATH, "png_crop")
    shifted = shift_coords(png_crop_text, bbox_padded["x1"], bbox_padded["y1"])
    with open(PNG_CROP_RESULT, "w", encoding="utf-8") as f:
        f.write(shifted)
    print(f"[info] 写入 {PNG_CROP_RESULT}")
```

- [ ] **Step 3: 跑一次，对比裁剪路 vs 全图路坐标**

Run:
```bash
python /home/chenxinyu/cl/claude/NC_pin/test_nc_pin.py
```

Expected：
- `head /home/chenxinyu/cl/claude/NC_pin/output/png_crop_result.txt`
- 取一个两边都识别到的 pin（例如 `X304_1`），它在裁剪路里的坐标应当与全图路接近（误差几十像素正常，因为模型估的中心点不一定一致）
- 如果裁剪路 pin 数明显多过全图路 → 印证 padding+裁剪有效（视野更聚焦）

---

## Task 7: PDF 分类路 + pt→px 换算

**Files:**
- Modify: `/home/chenxinyu/cl/claude/NC_pin/test_nc_pin.py`

- [ ] **Step 1: 加 pt→px 重写函数**

在 `shift_coords` 后追加：

```python
def rewrite_pdf_line(raw_text: str, scale: float) -> str:
    """PDF 路：模型给的是 pt 坐标，重写为 `pdf=(x_pt, y_pt) px=(X, Y)` 形式。"""
    out_lines: list[str] = []
    for line in raw_text.splitlines():
        s = line.strip()
        if not s:
            continue
        m = PIN_LINE_RE.match(s)
        if not m:
            out_lines.append(line)
            continue
        x_pt = float(m.group("x"))
        y_pt = float(m.group("y"))
        x_px = int(round(x_pt * scale))
        y_px = int(round(y_pt * scale))
        out_lines.append(
            f"{m.group('pin')} {m.group('kind')} pdf=({x_pt:.1f}, {y_pt:.1f}) px=({x_px}, {y_px})"
        )
    return "\n".join(out_lines) + "\n"
```

- [ ] **Step 2: 在 `main()` 追加 PDF 路**

在裁剪路之后：

```python
    print("[step] 4/4 PDF 分类...")
    pdf_text = classify_pins(client, PDF_PATH, "pdf")
    pdf_out = rewrite_pdf_line(pdf_text, scale)
    with open(PDF_RESULT, "w", encoding="utf-8") as f:
        f.write(pdf_out)
    print(f"[info] 写入 {PDF_RESULT}")

    print("\n[done] 三路结果均已落盘：")
    for p in (PDF_RESULT, PNG_FULL_RESULT, PNG_CROP_RESULT):
        print(f"  - {p}")
```

- [ ] **Step 3: 跑一次完整流程**

Run:
```bash
python /home/chenxinyu/cl/claude/NC_pin/test_nc_pin.py
```

Expected：
- 4 个 step 都打印
- `head /home/chenxinyu/cl/claude/NC_pin/output/pdf_result.txt` 形如：
  ```
  X304_1 接线pin pdf=(412.5, 188.3) px=(4302, 1320)
  X310_3 空pin pdf=(488.0, 305.4) px=(4789, 2138)
  ```
- PDF 路 px 列与 PNG 全图路坐标量级一致（误差几十像素正常）

---

## Task 8: 收尾检查 + 文档

**Files:**
- Modify: `/home/chenxinyu/cl/claude/NC_pin/test_nc_pin.py`（如有微调）

- [ ] **Step 1: 全量产物清单**

Run:
```bash
ls -la /home/chenxinyu/cl/claude/NC_pin/ /home/chenxinyu/cl/claude/NC_pin/crops/ /home/chenxinyu/cl/claude/NC_pin/output/
```

Expected：
- `test_nc_pin.py` 存在
- `crops/dcu_crop.png` 存在
- `output/` 下四个文件：`dcu_bbox.json`, `pdf_result.txt`, `png_full_result.txt`, `png_crop_result.txt`

- [ ] **Step 2: 三路输出一并扫一眼**

Run:
```bash
echo "=== pdf_result.txt (head 20) ==="
head -20 /home/chenxinyu/cl/claude/NC_pin/output/pdf_result.txt
echo "=== png_full_result.txt (head 20) ==="
head -20 /home/chenxinyu/cl/claude/NC_pin/output/png_full_result.txt
echo "=== png_crop_result.txt (head 20) ==="
head -20 /home/chenxinyu/cl/claude/NC_pin/output/png_crop_result.txt
echo "=== 行数对比 ==="
wc -l /home/chenxinyu/cl/claude/NC_pin/output/*.txt
```

Expected：
- 三个文件都不空
- 每行符合 `<pin> <接线pin|空pin> ...` 格式
- 行数差异：通常裁剪路 ≥ 全图路 ≥ PDF 路（视野越聚焦识别越全；PDF 直接喂文档时 Claude 看到的可能是缩略图）

- [ ] **Step 3: 把现象总结给用户**

把以下信息整理后报告给用户（不要写到文件里）：
- 三路 pin 数量、空 pin 比例
- bbox 是否合理、padding 是否够（贴一张 `dcu_crop.png` 让用户看）
- 三路明显不一致的 pin（如全图路认为是空、裁剪路认为是接线 —— 这就是测试程序的核心价值，能暴露视野对模型判断的影响）
- 是否需要调 `BBOX_PADDING_PX` 重跑

不需要写新的 markdown 文档；本计划走完即结束。

---

## Self-Review

- **Spec coverage**: 目录结构 (Task 1) / bbox 调用 + JSON 落盘 (Task 2) / padding 裁剪 (Task 3) / 三路 prompt + 调用函数 (Task 4) / PNG 全图 (Task 5) / PNG 裁剪 + 坐标平移 (Task 6) / PDF + pt→px (Task 7) / 收尾 (Task 8)。Spec 中 §4 输入、§5.1~5.4 流程、§6 prompt、§7 依赖、§8 既有约束、§9 错误处理（bbox 失败直接 raise；padding clamp；不解析格式错的行）、§10 YAGNI 全覆盖。
- **Placeholder 扫描**：所有代码块都是可执行内容，无 TBD/TODO/「类似 Task N」之类。
- **类型/命名一致性**：`bbox` 用 `dict[str,int]`；`bbox_padded` 在 Task 3 引入，在 Task 6 `shift_coords(png_crop_text, bbox_padded["x1"], bbox_padded["y1"])` 使用，名称一致；`route` 在 `COORD_DESC` 与 `classify_pins` 中三个键完全相同 (`"pdf"`, `"png_full"`, `"png_crop"`)；`PIN_LINE_RE` 在 Task 6 定义、Task 7 复用。
- **Git**: 本仓不是 git，已在 header 显式声明跳过 commit；任务里没有 `git add/commit` 指令。
