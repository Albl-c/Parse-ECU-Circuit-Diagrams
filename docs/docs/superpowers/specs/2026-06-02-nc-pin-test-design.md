# NC_pin 分类测试程序 设计

**日期**: 2026-06-02
**目标**: 测试 Claude Opus 4.7（litellm 网关）对 DCU 模块 pin 的二分类能力 —— 区分"接线 pin"和"空 pin（NC）"，并要求模型同时给出 pin 坐标，便于后续追线。

## 1. 背景

`cl/claude/test_claude_dcu_pins.py` 已经做过一次类似实验：让 Claude 输出两段 markdown 表格（"有接线的 pin" / "空 pin"），不带坐标。

本次的差异：
- 输出**带坐标**，每行一 pin（不再用表格）；
- 在原图、PDF、**裁剪图**三路输入分别跑一遍，对比模型在不同视野下的表现；
- 裁剪用模型自报的 DCU bbox，**带 padding**，保留 pin 外侧导线（否则"接线"就无从判断）。

## 2. 范围

- **In scope**: 一个独立的测试脚本 + 一个输入样本（MD90 P-Fit）+ 三路结果文件。
- **Out of scope**: 不做评测打分、不做追线、不批量跑其他型号。

## 3. 目录结构

```
/home/chenxinyu/cl/claude/NC_pin/
├── test_nc_pin.py          主程序
├── crops/
│   └── dcu_crop.png        模型 bbox + padding 裁出的 DCU 区域
└── output/
    ├── dcu_bbox.json       第 1 次调用返回的 bbox + padding 后 bbox + 图/PDF 尺寸
    ├── pdf_result.txt      PDF 输入：每行 pin + pt 坐标 + 像素坐标
    ├── png_full_result.txt 原图 PNG：每行 pin + 像素坐标
    └── png_crop_result.txt 裁剪 PNG：每行 pin + 像素坐标（已换算回原图）
```

## 4. 输入

复用 `cl/claude/` 下已存在的样本：
- PDF: `1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.pdf`
- PNG: `1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.png`

两份文件名同 stem，PNG 假定来自 PDF 同 DPI 渲染（脚本不重新渲染）。

## 5. 流程

### 5.1 Bbox 调用
- 把 PNG 发给 Claude，要求返回 DCU 模块的像素 bbox `{x1, y1, x2, y2}`（JSON）。
- 落盘到 `output/dcu_bbox.json`，同时记录 PNG 宽高、PDF 第一页 pt 宽高、`scale = png_w / pdf_w_pt`。

### 5.2 Padding + 裁剪 ★关键约束
- 在 bbox 四周扩 padding 后再裁剪。padding 默认 **300 px**（约对应 PNG 横向 5%~8%），脚本里设常量 `BBOX_PADDING_PX`，方便调整。
- 扩 padding 后必须 clamp 到 `[0, png_w] × [0, png_h]`。
- 原因：DCU 边框外紧贴的就是导线。若按模型给的"紧贴边框" bbox 裁剪，导线会被裁掉，模型无法再判断 pin 是否接线，三路里"裁剪路"就退化成只能看 pin 位置不能看接线，丧失测试意义。
- padding 后的 bbox 也写入 `dcu_bbox.json`（字段 `bbox_padded`），便于后续坐标平移和复盘。

### 5.3 三路分类调用
同一 prompt 模板，按输入类型变体。**所有调用都不传 temperature**（Opus 4.7 在 litellm 网关上禁用）。

| 路径 | 输入 content block | prompt 要求的坐标 | 写入文件 | 写入前的坐标处理 |
|---|---|---|---|---|
| PDF | `document` (base64 PDF) | PDF 页面 pt 坐标 `(x, y)` | `pdf_result.txt` | 脚本按 scale 把 pt 转像素，两组都写 |
| PNG 全图 | `image` (base64 原 PNG) | 原图像素坐标 `(x, y)` | `png_full_result.txt` | 直接写 |
| PNG 裁剪 | `image` (base64 `crops/dcu_crop.png`) | 裁剪图内像素坐标 `(x, y)` | `png_crop_result.txt` | 脚本加 `(bbox_padded.x1, bbox_padded.y1)` 换回原图 |

### 5.4 输出格式
每行一 pin，固定顺序：`<connector_pin> <类型> <坐标>`。

PDF 路：
```
X304_1 接线pin pdf=(412.5, 188.3) px=(4302, 1320)
X310_3 空pin   pdf=(488.0, 305.4) px=(4789, 2138)
```

PNG 全图 / 裁剪路：
```
X304_1 接线pin (4302, 1320)
X310_3 空pin   (4789, 2138)
```

约束：
- 类型只有两个值：`接线pin` / `空pin`。
- 坐标 = pin 中心点估计。
- 看不清的 pin **跳过**比乱猜好（写进 prompt）。
- 顺序按连接器编号、再按 pin 序号升序。

## 6. Prompt 设计

### 6.1 Bbox prompt（PNG 全图，单次）
> "这是一张 ECU wiring diagram。请只识别右上方 DCU 模块的边框，返回一个 JSON 对象 `{\"x1\": int, \"y1\": int, \"x2\": int, \"y2\": int}`，坐标是原图像素，对应 DCU 模块**边框本身**（不要包含外侧导线）。除 JSON 外不要输出任何内容。"

### 6.2 分类 prompt（三路共用核心，按路径替换坐标说明）
> "这是一张 ECU wiring diagram。只看 DCU 模块的 pin 脚（如 X304_1、X305_3 …）。
> 对每个能看清的 pin，判断它的边框外侧是否有横向导线引出：
> - 有 → `接线pin`
> - 没有 / 边框外侧是空白 → `空pin`
>
> 严格按下面格式输出，每行一个 pin，不要表格、不要解释：
> `<connector_pin> <接线pin|空pin> (<x>, <y>)`
>
> 坐标说明：**{坐标说明}**
> 顺序：先按 connector 编号升序，再按 pin 序号升序。
> 看不清的 pin 请直接跳过。"

`{坐标说明}` 三路分别为：
- PDF 路：`PDF 第 1 页的 pt 坐标（1pt = 1/72 inch），原点在左上角。`
- PNG 全图：`原图像素坐标，原点在左上角。`
- PNG 裁剪：`这张裁剪图内的像素坐标，原点在裁剪图左上角。`

## 7. 关键依赖

| 包 | 用途 |
|---|---|
| `anthropic` | API 调用（已装于 `cl/claude/venv`） |
| `PyMuPDF` (fitz) | 读 PDF 第一页 pt 宽高 |
| `Pillow` | 裁剪 PNG |

## 8. 复用既有约束（来自 `project_cl_claude_api` 记忆）

- `BASE_URL = "https://litellm.bsh-gcp.cloud"`
- `MODEL = "claude-opus-4-7"`
- **不传 temperature**（litellm 网关禁用，传了会 400）
- token 来源：环境变量 `ANTHROPIC_AUTH_TOKEN`，没有则 `getpass` 提示

## 9. 错误处理

- bbox 调用失败或返回非 JSON：脚本报错并退出，不继续后续两路裁剪相关流程；PDF 路 + PNG 全图路仍可单独跑。
- padding 后越界：clamp 到图像范围，不报错。
- 分类调用返回里有不符合格式的行：原样写入文件，不做严格解析（这是测试程序，目的是看模型输出质量，不是评分）。
- 每路调用打印 `input_tokens / output_tokens`，便于评估开销。

## 10. 不做的事 (YAGNI)

- 不做 pin 真值对比 / 准确率打分（后续如果要做，再起独立项目）。
- 不画标注图（pin_crops 那种），只保留裁剪图本身。
- 不批量跑多张图，单样本验证流程。
- 不做重试 / 限流，调用失败直接报错。
