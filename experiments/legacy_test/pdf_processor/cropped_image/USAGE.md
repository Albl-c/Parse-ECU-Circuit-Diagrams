# 裁剪 + 识别测试 使用说明

本目录用途：手动裁剪原图、对裁块跑识别看效果。配套主链路（`docs/USAGE.md` 里的 loop 流程），属于"针对单图局部精细调试"的旁路工具。

## 0. 公共前提

所有命令前先激活 venv：

```bash
cd /home/chenxinyu/cl/test
source venv/bin/activate
```

## 1. 裁剪原图

**脚本：** `pdf_processor/cropped_image/crop.py`

**改两处：**

- `SOURCE` — 指向要裁的原图路径
- `CROPS` — 字典，每行 `'输出文件名(不带后缀)': (left, top, right, bottom)`

**坐标含义**（PIL 约定）：

- 原点 `(0, 0)` 在图片**左上角**，x 向右、y 向下递增
- `(left, top, right, bottom)`：
    - `left` / `top` — 区域**左上角**像素坐标（包含）
    - `right` / `bottom` — 区域**右下角的下一格**（不包含，类似 Python 切片）
- 宽度 = `right - left`，高度 = `bottom - top`，**全部整数像素**
- 取值范围受原图尺寸约束（sheet 1 是 6600 × 5100）

**运行：**

```bash
python pdf_processor/cropped_image/crop.py
```

产物 PNG 落在本目录，跟脚本同级。`crop.py` 内部用 `Image.crop()`，**无任何插值/缩放，像素无损**。

## 2. 测试裁剪图的识别效果（ad-hoc，不写文件）

**脚本：** `pdf_processor/cropped_image/test_recognize.py`

```bash
# 跑指定图，prompt 用最新版本（自动取 prompts/ 字典序最大的版本）
python pdf_processor/cropped_image/test_recognize.py 1_Illumination.png

# 显式指定 prompt 版本
python pdf_processor/cropped_image/test_recognize.py 1_Illumination.png --prompt v9
python pdf_processor/cropped_image/test_recognize.py 1_Illumination.png --prompt v10

# 不传图名 → 跑本目录所有 *.png（批量看每个裁块的识别）
python pdf_processor/cropped_image/test_recognize.py
python pdf_processor/cropped_image/test_recognize.py --prompt v9
```

**输出：** 每张图打印 **耗时 / usage（如果服务端返回） / 解析后 JSON 的记录数 / 完整 JSON**。

**特点：** 直接调 API，**不写 `result/`、不算分、不动主链路**。专门用来快速验证裁块识别质量。

## 3. 走完整链路（loop，跑分 + 落档）

针对 `pdf_processor/archived/` 里的 11 张完整图（不针对本目录的裁块）：

```bash
# 跑推理 + 算分一体（最常用）
python -m loop round --prompt v10               # 全 11 张
python -m loop round --prompt v10 --only 1      # 只跑 sheet 1
python -m loop round --prompt v10 --only 1,3,5  # 跑指定几张

# 拆开跑
python -m loop run    --prompt v10 --only 1     # 只推理，不算分
python -m loop score  --prompt v10              # 给最新 run 算分
python -m loop score  --prompt v10 --run 20260525_080741   # 指定 run

# 启前端浏览器看 diff
python -m loop serve                # 默认端口 5500
python -m loop serve --port 8080    # 端口冲突时换

# Claude 出下一版 prompt 草稿
python -m loop refine --prompt v10
python -m loop refine --prompt v10 --model opus    # 默认 sonnet

# GT（ground_truth/source.xlsx）变更后重 build
python -m loop gt-build
```

**约定：**

- `--prompt` 不传 → 自动取最新版本
- `--only` 逗号分隔 sheet ID
- `--run` 不传 → 该版本最新 run

详细字段映射、prompt 迭代闭环、调试 FAQ 见 `docs/USAGE.md`。

## 三套工具分工

| 工具 | 跑什么 | 写不写文件 | 算不算分 | 用途 |
|---|---|---|---|---|
| `crop.py` | 无（仅裁图） | 写 PNG 到本目录 | – | 准备测试素材 |
| `test_recognize.py` | 本目录裁块 | 不写，直接打印 | 不算 | 快速验证裁块识别效果 |
| `loop round/run/score` | `archived/` 全图 | 写 `result/vN/<run_id>/` | 算 | 正式跑分迭代 |
