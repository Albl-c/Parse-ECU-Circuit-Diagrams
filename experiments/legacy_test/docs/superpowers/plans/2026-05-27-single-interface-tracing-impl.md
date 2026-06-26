# 单接口追线实验 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在 `sigle_interface/`（单接口追线实验目录）下新增一套自含的 prompt + CLI 入口，让模型一次只追一个接口（按"边线 + 序号 + 接口名"定位），把结果落 sidecar JSON。

**Architecture:** `sigle_interface/prompts/v1/`（实验 prompt 模板，含 `{SIDE}` `{N}` `{INTERFACE}` 占位符）；`sigle_interface/run.py`（CLI 入口，做模板渲染 + 调 `L2Analyzer` 复用主链路图像分析 + sidecar 落盘）；`sigle_interface/output/`（运行时自动建）。L2Analyzer 的 `prompt_version` 字段同时绑定 schema 查表（`prompts/<v>/meta.yaml`），单接口实验 schema 与主链路 v13 完全一致，所以传 `"v13"` 复用 schema，sidecar 自己单独记 `"single_v1"` 作为实验身份标识。

**Tech Stack:** Python 3.10+；argparse；现有 `l2_tester.api_client.QwenVisionAPI`（Qwen 视觉 API 客户端）/`l2_tester.analyzer.L2Analyzer`（L2 单图分析器）；`config/settings.py`（API/模型配置）。

参考 spec：`docs/superpowers/specs/2026-05-27-single-interface-tracing-design.md`（单接口追线实验设计稿）。

---

## 文件结构

**新建：**
- `sigle_interface/__init__.py`（空文件，标记包；只为防止未来误 import 报错）
- `sigle_interface/prompts/v1/prompt.md`（实验提示词模板）
- `sigle_interface/prompts/v1/meta.yaml`（实验提示词元信息）
- `sigle_interface/run.py`（CLI 入口）

**不动：**
- `l2_tester/api_client.py`（Qwen API 客户端）
- `l2_tester/analyzer.py`（L2 单图分析器）
- `prompts/v13/`（主链路 v13 提示词，本实验借其 meta 做 schema 校验）
- `pdf_processor/cropped_image/image/` 与 `image_masked/`（图片来源目录）
- `config/settings.py`（配置）

**说明 spec 偏离：**
- spec §5 写的 `prompt_version=f"single_{version}"` 会触发 `L2Analyzer` 去读 `prompts/single_v1/meta.yaml`（不存在 → FileNotFoundError）。本计划改为给 L2Analyzer 传 `prompt_version="v13"`（复用现有 schema），sidecar JSON 的 `prompt_version` 字段照常写 `"single_v1"`。两个 `prompt_version` 是两件事：一个是 L2Analyzer 内部 schema 查表 key，一个是实验身份。

---

## Task 1：实验 prompt 模板 + 元信息

**Files:**
- Create: `sigle_interface/__init__.py`
- Create: `sigle_interface/prompts/v1/prompt.md`
- Create: `sigle_interface/prompts/v1/meta.yaml`

- [ ] **Step 1：建空 `__init__.py`**

```bash
mkdir -p sigle_interface/prompts/v1 sigle_interface/output
touch sigle_interface/__init__.py
```

- [ ] **Step 2：写 `sigle_interface/prompts/v1/prompt.md`（提示词模板，含 3 个占位符）**

```markdown
请追线分析 ECU 上面 {SIDE} 从上往下（或从左往右）数第 {N} 个接口的接线情况。
该接口的功能组名（interface）是 {INTERFACE}。

---

**任务说明**：

只对**第 {N} 个接口**输出接线记录，其它接口一律忽略。
该接口的每一个**有外部接线的 pin 脚**输出一条记录，包含下面 5 个字段。

1. `ecu_type`：留空字符串 `""`（本实验不识别 ECU 类型）
2. `interface`：照填 `{INTERFACE}`
3. `device_type`：位于 ECU 外部、该 pin 所连设备旁的文字，**原样摘录**，一般含名称（如 `RC top light primary light`）以及电气信息（如 `TL17, 700mA, 6W`），电气信息写在括号里附在名称后面。完整结果如：`RC top light primary light (TL17, 700mA, 6W)`。
4. `connector`：具体的 pin 脚编号，一般含 pin 脚组名（如 `X304`）与具体 pin 在组内的编号（如 `_3`）。若一个 device 占多个 pin，**按 pin 编号升序用下划线连接**，例：`X304_2_3`。
5. `index`：占位字段，始终保留空字符串 `""`。

---

**组内 pin 脚编号规则**：

1. 一组 pin 脚中会存在一个 pin **标注有编号数字 "1"**（在 pin 脚标签内部）。其余 pin 按照 pin 1 确定自己的编号，**远离 pin 1 的方向，pin 脚编号依次加 1**（**未接线的 pin 也要计入序列**）。
2. ECU **左边线**上的 pin 组：**最上面**的 pin 是 pin 1。
3. ECU **下边线**上的 pin 组：**最左边**的 pin 是 pin 1。

---

**注意**：

1. 如果思考较长仍追不出某根 pin，放弃并在 `notes` 里说明原因。
2. 一个 pin 脚只会连接一个外设，但一个外设可以连接多个 pin 脚。
3. 如果第 {N} 个接口是 D_bus 接口（CAN/LIN/FlexRay/Ethernet 等总线）或完全空闲（无外部接线），**直接输出 `{"interfaces": [], "notes": "<原因>"}`**，不追线。

---

**输出格式**：

```json
{
  "interfaces": [
    {
      "ecu_type": "",
      "interface": "{INTERFACE}",
      "device_type": "Hygiene icon light (350mA, 1W)",
      "connector": "X304_7",
      "index": ""
    },
    {
      "ecu_type": "",
      "interface": "{INTERFACE}",
      "device_type": "RC door switch L",
      "connector": "X309_2_3",
      "index": ""
    }
  ],
  "notes": ""
}
```

确认充分理解上述规则后，识别并提取信息，完成任务。
```

- [ ] **Step 3：写 `sigle_interface/prompts/v1/meta.yaml`（实验元信息）**

```yaml
name: single_v1
date: '2026-05-27'
base: v13
author: chenxinyu
notes: |
  单接口追线实验 v1。把 v13 一次性扫整张图改为"每次只追一个接口"。
  prompt 头部三件套（边线 / 序号 / 接口名）由 sigle_interface/run.py
  按 CLI 参数填入。

  关键差异（相对 v13）：
    - 任务只输出第 N 个接口的记录
    - ecu_type 留空（不让模型识别 ECU 类型）
    - interface 字段照填用户给的 {INTERFACE}
    - D_bus / 空闲接口直接返回 interfaces:[] + notes，不追线

changes:
  - 新增"按边线 + 序号定位单接口"的任务说明，替代 v13 的"找所有有线 interface"
  - 输出字段 ecu_type 固定空字符串
  - 注意条新增：D_bus / 空闲接口跳过返回 interfaces:[]
  - 删除 v13 的"先确定 ecu_type"步骤

output_schema:
  ecu_type: ECU_Type
  interface: Interface
  device_type: Device_Type
  connector: Connector
  index: Index

normalize:
  trim: true
  collapse_ws: true
  strip_parens: false
  case_insensitive: true
```

- [ ] **Step 4：肉眼验证占位符与字段都没漏**

Run:
```bash
grep -c '{SIDE}\|{N}\|{INTERFACE}' sigle_interface/prompts/v1/prompt.md
```
Expected: 至少 3（`{SIDE}` ×1，`{N}` ×3，`{INTERFACE}` ×4 左右，总数 ≥ 3 即可，重点是都存在）。

```bash
python -c "import yaml; yaml.safe_load(open('sigle_interface/prompts/v1/meta.yaml'))"
```
Expected: 无输出（yaml 合法）。

- [ ] **Step 5：commit**

```bash
git add sigle_interface/__init__.py sigle_interface/prompts/v1/prompt.md sigle_interface/prompts/v1/meta.yaml
git commit -m "feat(sigle_interface): v1 单接口追线 prompt + meta"
```

---

## Task 2：run.py（CLI 入口 + 模板渲染 + L2Analyzer 复用 + sidecar 落盘）

**Files:**
- Create: `sigle_interface/run.py`

- [ ] **Step 1：写 `sigle_interface/run.py` 全文**

```python
"""单接口追线实验入口（sigle_interface 实验目录的 CLI）。

用法：
    python sigle_interface/run.py \\
        --image "8_(2024-020) MD90 P-Fit Wiring_Value 1_A9.png" \\
        --side left --n 4 \\
        --interface "Ext. door sensor" \\
        --masked

仅做三件事：
1. 加载 sigle_interface/prompts/<version>/prompt.md，按 CLI 渲染占位符
2. 调 l2_tester.analyzer.L2Analyzer.test_image 跑单图识别
   （L2Analyzer 的 prompt_version 字段同时绑定 schema 查表，
    本实验 schema 与主链路 v13 完全一致，所以传 "v13" 复用 schema；
    sidecar 自己另记 "single_v1" 作为实验身份）
3. 把结果落 sigle_interface/output/<image_stem>.<side>_<N>.result.json
"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402
from l2_tester.analyzer import L2Analyzer  # noqa: E402
from l2_tester.api_client import QwenVisionAPI  # noqa: E402

PROMPTS_DIR = HERE / "prompts"
OUTPUT_DIR = HERE / "output"
IMAGE_DIR = ROOT / "pdf_processor" / "cropped_image" / "image"
MASKED_IMAGE_DIR = ROOT / "pdf_processor" / "cropped_image" / "image_masked"

SCHEMA_REUSE_VERSION = "v13"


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


def run_one(image_path: Path, version: str, side: str, n: int,
            interface: str, masked: bool) -> Path:
    prompt_text = render(load_template(version), side, n, interface)

    analyzer = L2Analyzer(
        api_client=QwenVisionAPI(),
        prompt=prompt_text,
        prompt_version=SCHEMA_REUSE_VERSION,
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
    sidecar.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"[sigle_interface] sidecar: {sidecar}")
    print(f"[sigle_interface] overall_success={r.get('overall_success')} "
          f"json_valid={r.get('json_valid')} "
          f"structure_valid={r.get('structure_valid')}")
    parsed = r.get("parsed_data") or {}
    items = parsed.get("interfaces") or []
    print(f"[sigle_interface] interfaces 条数: {len(items)}")
    for i, item in enumerate(items, 1):
        print(f"  {i}. {item.get('connector')} -> {item.get('device_type')}")
    notes = parsed.get("notes") or ""
    if notes:
        print(f"[sigle_interface] notes: {notes}")
    reasoning = r.get("reasoning") or ""
    print(f"[sigle_interface] reasoning 长度: {len(reasoning)}")

    return sidecar


def main() -> None:
    ap = argparse.ArgumentParser(
        description="单接口追线实验：一次只追 ECU 一个接口"
    )
    ap.add_argument("--image", required=True,
                    help="pdf_processor/cropped_image/image/ 下的 png 文件名")
    ap.add_argument("--side", choices=["left", "bottom"], required=True,
                    help="left=ECU 左边线，bottom=ECU 下边线")
    ap.add_argument("--n", type=int, required=True,
                    help="该边线上从上/从左数第几个接口（1-based，所有接口一起数）")
    ap.add_argument("--interface", required=True,
                    help="该接口的功能组名（如 'Illumination'）")
    ap.add_argument("--prompt", default="v1",
                    help="sigle_interface/prompts/<version> 目录名，默认 v1")
    ap.add_argument("--masked", action="store_true",
                    help="读 image_masked/ 下同名遮挡图代替原图")
    args = ap.parse_args()

    if args.n < 1:
        ap.error("--n 必须 ≥ 1")

    src_dir = MASKED_IMAGE_DIR if args.masked else IMAGE_DIR
    img = src_dir / args.image
    if not img.exists():
        print(f"图不存在: {img}", file=sys.stderr)
        sys.exit(3)

    run_one(img, args.prompt, args.side, args.n, args.interface, args.masked)


if __name__ == "__main__":
    main()
```

- [ ] **Step 2：静态检查（语法 + import）**

Run:
```bash
source venv/bin/activate && python -c "import ast; ast.parse(open('sigle_interface/run.py').read())"
```
Expected: 无输出（语法 OK）。

Run:
```bash
source venv/bin/activate && python sigle_interface/run.py --help
```
Expected: argparse 打印 usage，列出 `--image --side --n --interface --prompt --masked` 六个参数。

- [ ] **Step 3：负面路径校验（不传 `--image` 应报错）**

Run:
```bash
source venv/bin/activate && python sigle_interface/run.py --side left --n 1 --interface "Foo" 2>&1 | head -3
```
Expected: 包含 `the following arguments are required: --image`。

Run（图不存在）：
```bash
source venv/bin/activate && python sigle_interface/run.py --image not_exist.png --side left --n 1 --interface "Foo"; echo "exit=$?"
```
Expected: stderr 打印 `图不存在: ...`，`exit=3`。

- [ ] **Step 4：commit**

```bash
git add sigle_interface/run.py
git commit -m "feat(sigle_interface): run.py CLI 入口 + 单接口追线渲染落盘"
```

---

## Task 3：端到端验证（用已有遮挡图跑一次）

**Files:**
- 无修改；只跑命令 + 看输出。

- [ ] **Step 1：跑 spec §9 的样例命令**

Run:
```bash
source venv/bin/activate && python sigle_interface/run.py \
  --image "8_(2024-020) MD90 P-Fit Wiring_Value 1_A9.png" \
  --side left --n 4 \
  --interface "Ext. door sensor" \
  --masked
```

Expected：
- 终端打印 `[sigle_interface] sidecar: .../8_(2024-020) MD90 P-Fit Wiring_Value 1_A9.left_4.result.json`
- 终端打印 `overall_success=True json_valid=True structure_valid=True`（API 通即应当 True；若 API 失败也允许，看 step 2 判读）
- 终端打印 `interfaces 条数: <整数>` 和每条 `connector -> device_type`
- 终端打印 `reasoning 长度: <非零整数>`

- [ ] **Step 2：检查 sidecar 文件结构**

Run:
```bash
python -c "
import json
p = 'sigle_interface/output/8_(2024-020) MD90 P-Fit Wiring_Value 1_A9.left_4.result.json'
d = json.load(open(p))
print('keys:', sorted(d.keys()))
print('image_source:', d['image_source'])
print('side/n/interface_name:', d['side'], d['n'], d['interface_name'])
print('prompt_version:', d['prompt_version'])
print('parsed_data is dict:', isinstance(d.get('parsed_data'), dict))
print('reasoning len:', len(d.get('reasoning') or ''))
items = (d.get('parsed_data') or {}).get('interfaces') or []
print('items count:', len(items))
for it in items[:3]:
    print('  iface:', it.get('interface'), '| ecu:', repr(it.get('ecu_type')),
          '| conn:', it.get('connector'))
"
```

Expected：
- `keys` 至少包含：`api_success, image, image_source, interface_name, n, parsed_data, prompt_version, raw_response, reasoning, side, structure_valid`
- `image_source: masked`
- `side/n/interface_name: left 4 Ext. door sensor`
- `prompt_version: single_v1`
- 每条 `iface` == `Ext. door sensor`，`ecu` == `''`，`conn` 形如 `X???_n` 或 `X???_n_m`

- [ ] **Step 3：若 step 1 失败**

按错误信息分类处理：
- `api_error` 非空（API 网络/鉴权问题）→ 检查 `.env` 是否配齐 `DASHSCOPE_API_KEY`，重试
- `json_valid=False` → 看 `raw_response`，确认模型是否被遮挡区域影响放弃输出 JSON；可换 `--masked` 去掉跑原图验证脚本本身没问题
- `structure_valid=False` → 看 `validation_error`，确认 prompt 输出的 JSON 字段全
- 文件路径有空格导致 shell 出错 → 确认 `--image` 参数加了双引号

修复后回到 step 1 重跑。

- [ ] **Step 4：不 commit 输出 sidecar**

`sigle_interface/output/` 是实验产物目录，不应提交。仅手动确认是否需要在仓库根 `.gitignore` 追加一行 `sigle_interface/output/`：

Run:
```bash
grep -F "sigle_interface/output/" .gitignore 2>/dev/null || echo "未在 .gitignore"
```

如果输出 `未在 .gitignore`，追加：

```bash
printf "\n# 单接口追线实验产物\nsigle_interface/output/\n" >> .gitignore
git add .gitignore
git commit -m "chore(gitignore): 忽略 sigle_interface/output/ 实验产物"
```

否则跳过。

---

## 完成判据

- ✅ `sigle_interface/prompts/v1/prompt.md` 与 `meta.yaml` 已提交
- ✅ `sigle_interface/run.py` 已提交，`--help` 可正常打印
- ✅ 跑 spec §9 样例命令能落 `sigle_interface/output/8_(2024-020) MD90 P-Fit Wiring_Value 1_A9.left_4.result.json`，且 `parsed_data.interfaces` 里所有记录 `interface == "Ext. door sensor"`，`ecu_type == ""`
- ✅ sidecar 的 `reasoning` 字段非空，能看到模型在该接口上的追线思路
