# 裁块白矩形遮挡（mask）方案设计

> Spec 日期：2026-05-27
> 作者：chenxinyu
> 状态：草案，待 review

## 1. 背景与动机

`pdf_processor/cropped_image/image/`（裁块源图目录）下的图虽然已经从整张接线图里抠出，但边缘仍残留**无关元素**：相邻 interface 的导线半截、图例 legend、修订记录、二维码、装配尺寸标注等。

人观察 9_Ext. door sensor.png 在 v11.2 跑出的 reasoning（28 万字），失败模式以**推理类**为主（pin 方向 + 多 pin 合并），但视觉噪声不是零成本——更干净的图能让模型把"思考预算"花在该花的地方。

直接动 prompt 已经迭到 v11.2，边际收益开始下降。本方案不动 prompt，从**输入预处理**侧切入：让用户给出无关区域的像素坐标，程序用白矩形覆盖，再喂给模型。落地后可与原图做 A/B，判断遮挡是否真有提升。

## 2. 目标与非目标

**目标**
- 用户能用坐标（CLI 现给 或 JSON 文件持久化）指定要遮挡的矩形区域
- 程序在原图上画白色不透明矩形，输出到独立目录 `image_masked/`（遮挡后裁块图目录），原图不动
- `test_recognize.py`（裁块识别脚本）能用 `--masked` 开关切到遮挡图作输入
- `/crops`（裁块预览页）能在原图和遮挡后图之间切换查看
- sidecar JSON 记录 `image_source`，能反查这次跑用的是哪种输入

**非目标（YAGNI）**
- 非白色填充、半透明遮挡
- 圆形/多边形 ROI
- 前端框选取坐标（一期靠图像查看器人工读坐标）
- 自动模板匹配定位无关区
- 遮挡前后 diff 可视化
- 与历史 sidecar 自动比对的"遮挡是否带来提升"评估流程（手工 A/B 即可）

## 3. 目录与文件布局

```
pdf_processor/cropped_image/
  image/                          # 裁块源图（原图，不动）
  image_masked/                   # ★ 新增：遮挡后 PNG，同名
  mask_specs/                     # ★ 新增：遮挡坐标 JSON，同名 .json
    9_Ext. door sensor.json
  output/                         # 识别 sidecar (.result.json)，已存在
  crop.py                         # PDF→裁块脚本，已存在
  mask.py                         # ★ 新增：白矩形遮挡处理器
  test_recognize.py               # 改：加 --masked 开关 + sidecar 多写 image_source
```

`image_masked/` 与 `mask_specs/` 由 `mask.py`（白矩形遮挡处理器）自动创建。

## 4. 坐标 JSON 格式

每张图一个 `mask_specs/<image_basename>.json`：

```json
{
  "image": "9_Ext. door sensor.png",
  "image_size": [1024, 768],
  "rects": [
    {"x1": 0,   "y1": 0,   "x2": 200,  "y2": 150, "note": "左上图例"},
    {"x1": 800, "y1": 600, "x2": 1024, "y2": 768, "note": "二维码"}
  ]
}
```

- 坐标系：**像素绝对值，原点左上**（与 PIL、与常见图像查看器一致）
- `(x1,y1)` = 左上，`(x2,y2)` = 右下；要求 `x1 < x2` 且 `y1 < y2`
- 越界自动 clip 到图边并打 warning（不抛错）
- `image_size`：可选字段，`mask.py` 写盘时由程序回填
- `note`：可选，纯人读备注
- 矩形允许重叠

## 5. mask.py（白矩形遮挡处理器）CLI

```bash
# A. 用 mask_specs/<name>.json 跑（最常用）
python pdf_processor/cropped_image/mask.py "9_Ext. door sensor.png"
#   → 读 mask_specs/9_Ext. door sensor.json
#   → 写 image_masked/9_Ext. door sensor.png

# B. CLI 直接传坐标，跑完落盘 + 同步保存到 JSON
python pdf_processor/cropped_image/mask.py "9_Ext. door sensor.png" \
    --rect 0,0,200,150 --rect 800,600,1024,768 --save-spec

# C. CLI 传坐标但不持久化坐标（默认行为，只落 image_masked/，适合试遮挡效果）
python pdf_processor/cropped_image/mask.py "9_Ext. door sensor.png" \
    --rect 0,0,200,150

# D. 批量：对 image/ 下所有有 spec 的图一次性出 image_masked/
python pdf_processor/cropped_image/mask.py --all

# E. 查图尺寸（不动文件，帮你心算坐标）
python pdf_processor/cropped_image/mask.py "9_Ext. door sensor.png" --show-size
```

**优先级与默认行为**
- 同时给了 `--rect` 和 spec 文件 → 用 `--rect`（命令行优先）
- 只给图名 → 必须 spec 存在，否则报错"spec 不存在，先 --rect 或 --save-spec"
- 带 `--rect` 时默认只落 `image_masked/`；加 `--save-spec` 才同时写 `mask_specs/<name>.json`
- 不带 `--rect`（走已有 spec）时 `--save-spec` 无意义，应忽略

**输出**
- `image_masked/<name>.png`：PIL `RGB` 模式，PNG 编码（原图若 RGBA 自动转 RGB 再画，避免透明背景把白块掩没）
- `mask_specs/<name>.json`（仅 `--save-spec`）

**退出码**
- 0 = OK；2 = 参数错（spec 缺、矩形语法错）；3 = 文件错（图不存在）

## 6. test_recognize.py（裁块识别脚本）改动

新增一个 `--masked` 布尔开关。

| 调用 | 读图位置 | 缺图行为 |
|---|---|---|
| `test_recognize.py "9_Ext. door sensor.png" --prompt v11.2` | `image/` | 报错（与现状一致） |
| `test_recognize.py "9_Ext. door sensor.png" --prompt v11.2 --masked` | `image_masked/` | 报错并提示「先跑 `python mask.py "<name>"`」|
| `test_recognize.py --masked --prompt v11.2`（批量） | 遍历 `image_masked/` 下所有 *.png | 空目录给提示 |

sidecar JSON `output/<name>.result.json` 多写两个字段：

```json
"image_source": "raw" | "masked",
"mask_spec": "pdf_processor/cropped_image/mask_specs/9_Ext. door sensor.json"
```

`image_source=raw` 时 `mask_spec` 为 `null`。

## 7. 前端 `/crops`（裁块预览页）改动

### 7.1 后端

`frontend/app.py`（Flask 应用入口）：

- 新常量 `CROPS_MASKED_IMAGE_DIR = PROJECT_ROOT / "pdf_processor" / "cropped_image" / "image_masked"`
- `/api/crops` 返回的每个 item 加两个字段：
  - `masked_image_url`: 若 `image_masked/<name>.png` 存在 → `/crops/image_masked/<name>.png`；否则 `null`
  - `mask_rect_count`: int（同名 `mask_specs/<name>.json` 里 rects 数量；spec 不存在 → 0；前端按钮 hover 时提示"已遮挡 N 个矩形"）
- 新路由 `/crops/image_masked/<filename>`：等价于 `/crops/image/<filename>`，源目录换成 `image_masked/`

### 7.2 前端

`frontend/templates/crops.html`（裁块预览模板）：

- 卡片图像区域上方加一个 segmented control「原图 ｜ 遮挡后」
- 默认展示：若 sidecar 的 `image_source == "masked"` 默认选「遮挡后」；否则选「原图」
- 「遮挡后」按钮在 `masked_image_url == null` 时置灰 + title 提示"未跑 mask"
- lightbox 跟随当前选中的图

### 7.3 不做

- 原图叠加红框预览矩形（要等前端框选时一起做）
- "遮挡前后并排"视图（先靠 toggle 切，省 layout 改造）

## 8. 风险与边界

| 风险 | 处理 |
|---|---|
| 坐标越界 | 自动 clip 到 `[0, W]/[0, H]` 并打 warning |
| `x1>=x2` 或 `y1>=y2` | 报错退出（参数错） |
| RGBA 透明图 | 转 RGB 后再画（白底兼容） |
| `image/` 改了，`image_masked/` 还旧 | 第一版不兜底；sidecar 已记 `image_source` 与 spec 路径，靠 git/mtime 自查 |
| 找不到坐标 | 一期靠 `mask.py --show-size` + 图像查看器手读；二期再做前端框选 |
| 遮挡矩形切到目标导线 | 不在程序层兜底；靠人目测 + A/B 跑结果 |
| 矩形过多导致目标信息也被覆盖 | 不限制矩形数；后果让 A/B 自证 |

## 9. 测试计划

放在 `tests/`（项目测试目录）下：

- `tests/test_mask.py`（遮挡处理器单测）
  - 单矩形 + 多矩形覆盖像素值 = 白 (255,255,255)
  - 越界 clip：传 `(-10, -10, W+10, H+10)` 应等价于覆盖整张图
  - `x1>=x2` 报错
  - RGBA 输入 → RGB 输出
  - CLI 模式：`--rect ... --save-spec` 同时落 image_masked/ 与 mask_specs/
  - CLI 模式：`--rect ...`（默认）只落 image_masked/，不落 spec
  - JSON 模式：spec 缺失报错
- `tests/test_frontend.py`（前端测试）扩展：
  - `/api/crops` 返回字段含 `masked_image_url`
  - `/crops/image_masked/<name>` 200/404 路径

`test_recognize.py` 的改动属于薄改动，不补 unit test，靠手工 A/B 验证。

## 10. 验收

- [ ] 手工准备 `9_Ext. door sensor.json` 坐标文件，跑 `mask.py` 出 `image_masked/9_Ext. door sensor.png`
- [ ] `test_recognize.py "9_Ext. door sensor.png" --prompt v11.2 --masked` 跑通，sidecar `image_source=masked`
- [ ] 浏览器开 `/crops`，左侧选 9_Ext. door sensor，segmented control 能切「原图｜遮挡后」
- [ ] `tests/test_mask.py` 与 `tests/test_frontend.py` 全绿
- [ ] 9_Ext. door sensor 各跑 3 次原图、3 次遮挡图，对比 5 条 interface 的 connector pin 列稳定性（这步是验证遮挡是否真有用，结果走人工 review，不阻塞验收）

## 11. 不在本 spec 范围

- 前端框选取坐标
- 遮挡前后自动 diff / 自动评估
- 把 mask 步骤嵌入 `loop round` 全流程（先单图手工跑通再说）
