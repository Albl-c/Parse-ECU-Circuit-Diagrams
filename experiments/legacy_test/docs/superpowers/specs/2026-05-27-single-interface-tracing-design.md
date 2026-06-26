# 单接口追线实验 · 设计文档

- **日期**：2026-05-27
- **目录**：`sigle_interface/`（用户已建空目录，沿用原命名不修拼写）
- **目的**：把"识别 + 追线"任务从全图一次性输出，拆成"按接口逐个追线"，看模型在单接口聚焦下的追线质量是否优于一次出全图。

---

## 1. 背景

主链路 `pdf_processor/cropped_image/` + 各版本 prompt（v1..v13）让模型一次性识别整张 ECU 图上的**所有** interface 和 pin 接线。v12/v13 多次实验显示问题：

- **多 pin 合并易错**：删了"用下划线合并"约束就全拆，加了又乱合（参考 v12/v13 对 `8_(2024-020) MD90 P-Fit Wiring_Value 1_A9.png` 的输出）
- **interface 归属易错**：`FC door sensor` 被错挂到 `Heater *2`
- **pin 编号离谱**：`Ext. door sensor` 列出 `X309_1_2_3_4_5`，组内实际只有 8 个 pin
- **稳定性差**：同一 prompt 跑两次差异巨大（9 条 vs 6 条）

猜测原因：一次性处理整张图，模型注意力被多个 interface 分散，追线时易混淆相邻 connector 的线和设备。

**实验思路**：每次只让模型聚焦**一个**接口，提示词三个定位输入（边线 / 序号 / 接口名），看追线质量是否提升。

---

## 2. 目录与文件布局

```
sigle_interface/                          # 实验目录（自含）
├── prompts/
│   └── v1/
│       ├── prompt.md                     # 模板，含 {SIDE} {N} {INTERFACE} 三个占位符
│       └── meta.yaml                     # 标准元信息（name/date/base/author/notes/changes/output_schema/normalize）
├── run.py                                # CLI 入口
└── output/                               # 识别结果 sidecar
    └── <image_stem>.<side>_<N>.result.json

# 复用（不动）
pdf_processor/cropped_image/image/        # 原图来源
pdf_processor/cropped_image/image_masked/ # 遮挡图来源（--masked 时）
l2_tester/api_client.py                   # Qwen API 客户端
l2_tester/analyzer.py                     # L2Analyzer.test_image
config/settings.py                        # 模型/API 配置
```

**不复用** `prompts/loader.py`（主链路在 `prompts/vN/`，本实验 prompt 在 `sigle_interface/prompts/vN/`，路径不同）。`run.py` 写一个 ~5 行的 mini loader。

---

## 3. 输入契约

### 3.1 CLI 参数

| 参数 | 取值 | 说明 |
|---|---|---|
| `--image <name>` | 必填，字符串 | `pdf_processor/cropped_image/image/` 下的 png 文件名 |
| `--side {left,bottom}` | 必填 | `left` = ECU 左边线；`bottom` = ECU 下边线 |
| `--n <int>` | 必填，≥1 | 该边线从上往下（左边线）/从左往右（下边线）数第几个接口 |
| `--interface <name>` | 必填，字符串 | 该接口的功能组名（如 `"Illumination"`、`"Ext. door sensor"`），帮模型定位 |
| `--prompt <version>` | 默认 `v1` | `sigle_interface/prompts/<version>` 目录名 |
| `--masked` | flag | 读 `image_masked/` 下同名遮挡图代替原图 |

### 3.2 N 的计数规则

- **所有接口一起数**，不管是否空闲、不管是否 D_bus
- 按物理位置从上往下（左边线）/从左往右（下边线）排序
- 1-based

### 3.3 模型输入信息（prompt 头部）

prompt.md 头部含三件套：边线方向 + 序号 + 接口名，模型仅靠这三个信息定位待追线的接口。

---

## 4. prompt 模板

`sigle_interface/prompts/v1/prompt.md` 结构（精简版，去掉了主 prompt 里"扫描全图所有 interface"那段，聚焦单接口）：

```markdown
请追线分析 ECU 上面 {SIDE} 从上往下（或从左往右）数第 {N} 个接口的接线情况。
该接口的功能组名（interface）是 {INTERFACE}。

**任务说明**：

只对**第 {N} 个接口**输出接线记录，其它接口一律忽略。
该接口的每一个**有外部接线的 pin 脚**输出一条记录，包含 5 个字段：

1. `ecu_type`：留空字符串 `""`
2. `interface`：照填 `{INTERFACE}`
3. `device_type`：外部设备旁的文字，原样摘录，含电气规格括号
4. `connector`：`X{连接器号}_{pin 表达}`，pin 升序下划线连接
5. `index`：留空字符串 `""`

**组内 pin 脚编号规则**：

1. 一组 pin 脚中有一个 pin 标注数字 "1"，是基准 pin
2. 远离 pin 1 方向，pin 编号 +1（**未接线的 pin 也算入序列**）
3. ECU 左边线上的 pin 组：最上面是 pin 1
4. ECU 下边线上的 pin 组：最左边是 pin 1

**注意**：

1. 如果思考较长仍追不出某根 pin，放弃并在 `notes` 里说明
2. 一个 pin 脚只连一个外设，但一个外设可能占多个 pin（按升序下划线合并到 `connector`）
3. 如果该接口是 D_bus 接口（CAN/LIN/FlexRay/Ethernet 等总线）或完全空闲，输出 `{"interfaces": [], "notes": "<原因>"}`

**输出格式**（保留主链路 schema，便于 L2Analyzer 校验直接复用）：

```json
{
  "interfaces": [
    {
      "ecu_type": "",
      "interface": "{INTERFACE}",
      "device_type": "...",
      "connector": "X???_n",
      "index": ""
    }
  ],
  "notes": ""
}
```
```

**占位符替换**：`run.py` 用 `str.replace("{SIDE}", ...)` 三次（不用 `.format()`，否则 JSON 示例里的 `{` `}` 会被吃）。`{SIDE}` 替换值：`left` → `"左边线"`，`bottom` → `"下边线"`。

---

## 5. run.py 结构

```python
# sigle_interface/run.py（伪代码骨架）

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from l2_tester.api_client import QwenVisionAPI
from l2_tester.analyzer import L2Analyzer

HERE = Path(__file__).parent
PROMPTS_DIR = HERE / "prompts"
OUTPUT_DIR = HERE / "output"
IMAGE_DIR = ROOT / "pdf_processor" / "cropped_image" / "image"
MASKED_IMAGE_DIR = ROOT / "pdf_processor" / "cropped_image" / "image_masked"


def load_template(version: str) -> str:
    p = PROMPTS_DIR / version / "prompt.md"
    if not p.exists():
        raise FileNotFoundError(f"prompt 模板不存在: {p}")
    return p.read_text(encoding="utf-8")


def render(template: str, side: str, n: int, interface: str) -> str:
    side_zh = "左边线" if side == "left" else "下边线"
    return (template
            .replace("{SIDE}", side_zh)
            .replace("{N}", str(n))
            .replace("{INTERFACE}", interface))


def run_one(image_path, version, side, n, interface, masked):
    prompt_text = render(load_template(version), side, n, interface)
    analyzer = L2Analyzer(
        api_client=QwenVisionAPI(),
        prompt=prompt_text,
        prompt_version=f"single_{version}",
    )
    r = analyzer.test_image(image_path)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    sidecar = OUTPUT_DIR / f"{image_path.stem}.{side}_{n}.result.json"
    payload = {
        "image": image_path.name,
        "image_source": "masked" if masked else "raw",
        "side": side,
        "n": n,
        "interface_name": interface,
        "prompt_version": f"single_{version}",
        "model": getattr(settings, "QWEN_MODEL", None),
        "ran_at": datetime.now().isoformat(timespec="seconds"),
        "elapsed_seconds": r.get("elapsed_time"),
        "api_success": r.get("api_success"),
        "json_valid": r.get("json_valid"),
        "structure_valid": r.get("structure_valid"),
        "overall_success": r.get("overall_success"),
        "api_error": r.get("api_error"),
        "validation_error": r.get("validation_error"),
        "parsed_data": r.get("parsed_data"),
        "raw_response": r.get("raw_response"),
        "reasoning": r.get("reasoning"),
    }
    sidecar.write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                       encoding="utf-8")
    # 终端打印 parsed_data + reasoning 长度
    ...


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--side", choices=["left", "bottom"], required=True)
    ap.add_argument("--n", type=int, required=True)
    ap.add_argument("--interface", required=True)
    ap.add_argument("--prompt", default="v1")
    ap.add_argument("--masked", action="store_true")
    args = ap.parse_args()

    src_dir = MASKED_IMAGE_DIR if args.masked else IMAGE_DIR
    img = src_dir / args.image
    if not img.exists():
        print(f"图不存在: {img}", file=sys.stderr)
        sys.exit(3)
    if args.n < 1:
        ap.error("--n 必须 ≥ 1")

    run_one(img, args.prompt, args.side, args.n, args.interface, args.masked)
```

---

## 6. 输出契约

### 6.1 文件名

`sigle_interface/output/<image_stem>.<side>_<N>.result.json`

例：
- `8_(2024-020) MD90 P-Fit Wiring_Value 1_A9.left_4.result.json`
- `9_Ext. door sensor.left_1.result.json`

**接口名不进文件名**——含空格/斜杠（如 `"Ext. door sensor"`），文件系统不友好。接口名记在 sidecar 的 `interface_name` 字段。

### 6.2 sidecar JSON 字段

| 字段 | 说明 |
|---|---|
| `image` | 输入图文件名 |
| `image_source` | `"raw"` / `"masked"` |
| `side` | `"left"` / `"bottom"` |
| `n` | 接口序号 |
| `interface_name` | 输入的接口名 |
| `prompt_version` | `"single_v1"` 之类 |
| `model` / `ran_at` / `elapsed_seconds` | 元信息 |
| `api_success` / `json_valid` / `structure_valid` / `overall_success` | L2Analyzer 校验结果 |
| `api_error` / `validation_error` | 错误信息（成功时为 null） |
| `parsed_data` | 解析后的 JSON（`{"interfaces":[...],"notes":"..."}`） |
| `raw_response` | 模型原始响应 |
| `reasoning` | 模型思考过程 |

### 6.3 parsed_data 结构

复用主链路 schema，便于 L2Analyzer 的 `structure_valid` 校验直接通过：

```json
{
  "interfaces": [
    {
      "ecu_type": "",
      "interface": "Ext. door sensor",
      "device_type": "RC door switch L",
      "connector": "X309_2_3",
      "index": ""
    }
  ],
  "notes": ""
}
```

- 该接口完全空闲 / 是 D_bus → `interfaces: []`，`notes` 写原因
- `ecu_type` 留空字符串 `""`（用户决定不让模型识别 ECU 类型）
- `interface` 照填输入的 `{INTERFACE}`（虽然 redundant，但保 schema 兼容）

---

## 7. 错误处理

| 场景 | 行为 |
|---|---|
| `--image` 文件不存在 | 退码 3 + stderr 报错 |
| `--n < 1` | argparse 拦截 |
| `--side` 非 left/bottom | argparse choices 拦截 |
| prompt 模板不存在 | `FileNotFoundError` |
| L2Analyzer API 失败 | 照样写 sidecar，记录 `api_error`，退码 0（实验脚本失败也留痕） |
| JSON / structure 校验失败 | 同上，写 `validation_error` |

---

## 8. 复用与改动清单

**复用（零改动）**：
- `l2_tester/api_client.py`：QwenVisionAPI
- `l2_tester/analyzer.py`：L2Analyzer（构造时传入自定义 prompt 文本和 prompt_version 字符串）
- `config/settings.py`：模型/API 配置
- `pdf_processor/cropped_image/image/`、`image_masked/`：图片来源

**新增**：
- `sigle_interface/prompts/v1/prompt.md`
- `sigle_interface/prompts/v1/meta.yaml`
- `sigle_interface/run.py`
- `sigle_interface/output/`（运行时自动创建）

**不动**：
- 前端：本次不接入 `/crops`，结果只看 sidecar JSON 和终端输出
- 主链路 prompts/loader.py、cropped_image/test_recognize.py 不动
- 不写自动化测试（实验脚本，输出对错肉眼看）

---

## 9. 验收

跑一次代表性命令应能：

```bash
python sigle_interface/run.py \
  --image "8_(2024-020) MD90 P-Fit Wiring_Value 1_A9.png" \
  --side left --n 4 \
  --interface "Ext. door sensor" \
  --masked
```

预期：
1. 终端打印 parsed_data + reasoning 长度
2. 落 `sigle_interface/output/8_(2024-020) MD90 P-Fit Wiring_Value 1_A9.left_4.result.json`
3. parsed_data.interfaces 里每条记录 `interface == "Ext. door sensor"`、`ecu_type == ""`
4. reasoning 字段非空，能看到模型在该接口上的具体追线思路

---

## 10. 不做（YAGNI）

- ❌ 前端展示（先 CLI/JSON 看效果，效果可靠再接前端）
- ❌ 批量跑（一次一个 image+side+N，先跑通单条；批量等后续需要再加）
- ❌ 自动 N 枚举（模型识别全图所有接口数量然后 1..max 跑一遍——大改动，与本实验"单接口聚焦"目的不冲突但额外工作量）
- ❌ render() 单元测试（3 行 replace，肉眼可见正确性）
- ❌ 跨边线一次跑（一次只一个 side）
- ❌ 用户输入 ECU 类型（用户明说"ECU type 就不管了"）

---

## 11. Open questions（待用户审阅时确认）

1. **第 N 个接口恰好是 D_bus / 完全空闲**：本 spec 默认让模型返回 `{"interfaces": [], "notes": "<原因>"}`，即"不输出该接口的记录、只在 notes 说明"。
   - 备选 A：照实追线，D_bus 总线线也输出（实验性，看模型能否分辨）
   - 备选 B（当前选择）：返回空 interfaces + notes 说明
   - 如果倾向备选 A，把第 4 节 prompt 模板里"注意"第 3 条删掉即可

## 12. 后续可能扩展

实验跑出效果后可以考虑：

- 把单接口结果聚合回 `{"interfaces":[...]}` 全图视图，前端 `/single` 页面展示
- 批量遍历：给一张图，自动按 side+N 跑所有接口，结果合并
- 与主链路 v13 同图对比，输出 diff 报告
