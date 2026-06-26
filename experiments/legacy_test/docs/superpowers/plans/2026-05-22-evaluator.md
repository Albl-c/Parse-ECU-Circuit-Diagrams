# 真值加载 + 评估器（Spec A） — 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 按 spec `docs/superpowers/specs/2026-05-19-evaluator-design.md` 把 Spec A 的 5 件交付物全部实现：真值 Excel 加载器、prompts/v2、analyzer 字段名升级、evaluator 打分器，最终 `python -m evaluator.scorer` 能对 v2 批量输出打出 P/R/F1。

**Architecture:** 数据流 — Excel → loader → `ground_truth/truth/*.json`；PNG → runner（v2 prompt） → `result/results_v2_*.json`；两者按 image stem 互找 → scorer → `result/eval_v2_*.json` + 终端一行 F1。每步先写"运行+对照"验证（项目无 pytest，沿用 Plan #1 风格），每 Task 末尾 git commit。

**Tech Stack:** Python 3.12，openpyxl（新增，读 .xlsx），其它沿用既有依赖。

**全程工作目录：** `/home/chenxinyu/cl/test`，所有相对路径以此为根。

**前置依赖：** Spec #1（L2 重构）已完成，tag `refactor-l2-only` 落在 master。本计划在 `refactor-l2-only` 之上拉新分支。

---

## 🧑 人工前置任务总览（实施前必须完成）

下面 3 件事**实施者无法代办**，必须由用户手动准备，准备好之前 Task 1–4 不能开始：

| ID | 内容 | 验收 |
|---|---|---|
| **H1** | 在 `pdfs/` 下新建顶层目录 `pdfs/archived/`，把原 `pdfs/MD90 P-fit/archived/*.pdf` 复制/移动进去，**并把每个 PDF 重命名为 `N_<basename>.pdf`**（`N` 是该图在 Excel 中对应的 sheet 编号，如 `1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.pdf`）。同一 N 只能对应一个 PDF。 | `ls pdfs/archived/*.pdf` 全部以 `数字_` 开头；编号与 H3 中 Excel sheet 标签一一对应 |
| **H2** | 修改 `pdf_processor/convert_archived.py` 的源目录从 `settings.PDFS_DIR / "MD90 P-fit" / "archived"` 改为 `settings.PDFS_DIR / "archived"`，然后重跑 `python pdf_processor/convert_archived.py`，确保 `pdf_processor/archived/` 下的 PNG 全部带 `N_` 前缀。**实施者可代写代码改动**，但**必须由用户拍板是否覆盖既有目录**（覆盖前用 `git status` 确认无未提交产物） | `ls pdf_processor/archived/*.png` 全部以 `数字_` 开头；总数与 H1 PDF 数一致 |
| **H3** | 把人工标注表放到 `ground_truth/source.xlsx`。要求：每个 sheet 标签 = 该图编号字符串（如 `"1"`、`"6"`），sheet 内首行表头**严格**为 `ECU_Type / Interface / Device_Type / Connector / Index`，从第 2 行起为数据，遇 ECU_Type 为空即视为表尾。 | `ls ground_truth/source.xlsx` 文件存在；§Task 6 验证脚本可成功打开第一个 sheet |

> 实施者每次开始 Task 1 之前都要先 `ls` 校验 H1/H2/H3 三个产物存在，缺失则停下让用户补齐。

---

## Task 0: 拉分支 + 安装依赖

**目的：** 隔离 Spec A 改动到独立分支；预安装 openpyxl，避免 Task 中第一次 import 出错。

**Files:**
- Modify: `requirements.txt`（追加一行）

- [ ] **Step 1: 校验 H1/H2/H3 已就位**

```bash
cd /home/chenxinyu/cl/test
ls pdfs/archived/*.pdf | head -3
ls pdf_processor/archived/*.png | head -3
ls -la ground_truth/source.xlsx
```

Expected: 三条命令都打印至少 1 行，且 PDF/PNG 文件名均以 `数字_` 开头。**若任一缺失，停止执行并通知用户补 H1/H2/H3，本计划不能继续。**

- [ ] **Step 2: 从 refactor-l2-only 拉新分支**

```bash
git checkout refactor-l2-only
git checkout -b spec-a-evaluator
git branch --show-current
```

Expected: 输出 `spec-a-evaluator`。

- [ ] **Step 3: 追加 openpyxl 到 requirements.txt 并安装**

```bash
grep -q "^openpyxl" requirements.txt || echo "openpyxl>=3.1" >> requirements.txt
source venv/bin/activate
pip install "openpyxl>=3.1"
python -c "import openpyxl; print('openpyxl', openpyxl.__version__)"
```

Expected: 打印 `openpyxl 3.x.x`。

- [ ] **Step 4: 提交**

```bash
git add requirements.txt
git commit -m "chore(deps): add openpyxl for Excel ground truth loader"
```

---

## Task 1: 改 analyzer.py 字段名常量（1 行 + 验证）

**目的：** spec §6.3 唯一改动 — 把 `_validate_json_structure` 里的字段名从小写换成大写。优先在 prompts/v2 创建之前改，单跑一次 v1 即可验证"字段升级会让旧 prompt 全部失败"，确认改动生效后再继续。

**Files:**
- Modify: `l2_tester/analyzer.py:80`

- [ ] **Step 1: 用 Edit 工具替换字段名常量**

Old (`l2_tester/analyzer.py` 第 80 行):

```python
            required_fields = ['ecu_type', 'interface', 'connected_device', 'connector', 'index']
```

New:

```python
            required_fields = ['ECU_Type', 'Interface', 'Device_Type', 'Connector', 'Index']
```

- [ ] **Step 2: 验证改动生效（取一张图跑 v1 — 期望 structure_valid=False）**

```bash
cd /home/chenxinyu/cl/test
ONE=$(ls pdf_processor/archived/*.png | head -1)
python - <<PY
from l2_tester.analyzer import L2Analyzer
from prompts.loader import load_prompt
a = L2Analyzer(prompt=load_prompt("v1"))
r = a.test_image("$ONE")
print("api_success =", r["api_success"])
print("json_valid  =", r["json_valid"])
print("structure_valid =", r["structure_valid"])
print("validation_error =", r["validation_error"])
PY
```

Expected:
- `api_success = True`
- `json_valid  = True`
- `structure_valid = False`
- `validation_error` 文本里包含小写字段名（v1 prompt 输出的是 `ecu_type`），证明新校验在执行。

若 `structure_valid = True`，说明字段名常量没改成功，停止排查。

- [ ] **Step 3: 提交**

```bash
git add l2_tester/analyzer.py
git commit -m "feat(l2_tester): require Excel-style PascalCase fields in JSON validator"
```

---

## Task 2: 创建 prompts/v2/

**目的：** spec §6.1 — 基于 v1 改 3 处（字段名大小写 + connected_device→Device_Type + Index 留空），其它正文等价含义不动。

**Files:**
- Create: `prompts/v2/prompt.md`
- Create: `prompts/v2/meta.yaml`

- [ ] **Step 1: 用 v1 复制作起点**

```bash
cd /home/chenxinyu/cl/test
mkdir -p prompts/v2
cp prompts/v1/prompt.md prompts/v2/prompt.md
```

- [ ] **Step 2: 字段名 search-replace（5 处）**

按下面 5 组 old/new，逐组用 Edit 工具的 `replace_all=true` 在 `prompts/v2/prompt.md` 上替换：

| Old | New |
|---|---|
| `ecu_type` | `ECU_Type` |
| `interface` | `Interface` |
| `connected_device` | `Device_Type` |
| `connector` | `Connector` |
| `index` | `Index` |

⚠️ 注意顺序：先做 `connected_device → Device_Type`，再做 `interface → Interface`、`connector → Connector`、`index → Index`，避免 `interface` 之类小写出现在 `connected_device` 里被误改两次。`ecu_type → ECU_Type` 可第一个做。

⚠️ 不要 search-replace 中文正文里的 "interface"、"index" 这类英文单词在中文句中是字段引用，本来就该替换；但要确认替换后中文语义仍然成立（spec 不要求中文段重写，等价含义即可）。

- [ ] **Step 3: 在 prompt 末尾追加 Index 留空的规则**

打开 `prompts/v2/prompt.md`，在"输出规则"列表末尾（即"确保JSON格式正确，可被解析"这一行之后、"**输出格式**"之前）追加一行：

```
- Index 字段统一填空字符串 `""`，本版本不参与评估
```

用 Edit 工具定位 `- 确保JSON格式正确，可被解析\n\n**输出格式**`，替换为：

```
- 确保JSON格式正确，可被解析
- Index 字段统一填空字符串 `""`，本版本不参与评估

**输出格式**
```

- [ ] **Step 4: 修正示例 JSON 中 Index 的值**

`prompts/v2/prompt.md` 中"**输出格式**"代码块里 3 条示例的 `"Index": "1"` / `"Index": "2"` / `"Index": "1"` 全部改为 `"Index": ""`。

用 Edit 工具，old:

```
      "Connector": "X307",
      "Index": "1"
```

new:

```
      "Connector": "X307",
      "Index": ""
```

（`replace_all=true`，三处都改。）然后再针对剩下的 `"Index": "2"` 做同样的替换（值改为 `""`）。

- [ ] **Step 5: 写 prompts/v2/meta.yaml**

```bash
cat > prompts/v2/meta.yaml <<'EOF'
name: v2
date: 2026-05-22
base: v1
author: chenxinyu
notes: |
  在 v1 基础上调整 5 个字段名为 Excel 大写形式，
  并要求 Index 留空。本版本是 evaluator 接入后的第一版可比 baseline。
changes:
  - rename: ecu_type → ECU_Type
  - rename: interface → Interface
  - rename: connected_device → Device_Type
  - rename: connector → Connector
  - rename: index → Index
  - rule: Index 字段固定填 ""
EOF
```

- [ ] **Step 6: 验证 loader 能读到 v2**

```bash
python - <<'PY'
from prompts.loader import load_prompt, load_meta, list_versions
p = load_prompt("v2")
m = load_meta("v2")
assert "ECU_Type" in p and "Device_Type" in p and "Index" in p, "v2 prompt 未含期望字段名"
assert "ecu_type" not in p and "connected_device" not in p, "v2 prompt 仍残留旧字段名"
assert m["base"] == "v1"
assert "v2" in list_versions()
print("OK len(v2)=", len(p), "versions=", list_versions())
PY
```

Expected: `OK len(v2)= <数字> versions= ['v1', 'v2']`。

- [ ] **Step 7: 烟囱测试 — 单张图跑 v2 确认模型按新字段名输出**

```bash
ONE=$(ls pdf_processor/archived/*.png | head -1)
python -m l2_tester.runner --image "$ONE" --prompt v2 2>&1 | tail -10
```

Expected: 末尾出现 `通过率: 1/1` 或 `0/1`；若 0/1 但 `validation_error` 不再是字段名报错（而是数据问题），也算通过；若 `validation_error` 又出现 `ecu_type` 字样，说明模型还在按 v1 输出 — 退回 Step 2/3 检查 prompts/v2/prompt.md 是否真的改完整。

- [ ] **Step 8: 提交**

```bash
git add prompts/v2/
git commit -m "feat(prompts): add v2 with PascalCase fields and Index=\"\" rule"
```

---

## Task 3: 写 ground_truth/loader.py（核心解析函数）

**目的：** spec §4 — 把 Excel 转成每图一份 JSON。本 Task 只写**纯函数**部分（不接 CLI），让逻辑独立可手测。

**Files:**
- Create: `ground_truth/__init__.py`
- Create: `ground_truth/loader.py`

- [ ] **Step 1: 写 __init__.py（空）**

```bash
cd /home/chenxinyu/cl/test
: > ground_truth/__init__.py
```

- [ ] **Step 2: 写 ground_truth/loader.py（先写函数 + main 占位）**

```bash
cat > ground_truth/loader.py <<'EOF'
"""Excel → truth JSON 加载器。

读取 ground_truth/source.xlsx，扫描 pdf_processor/archived/*.png，
按图文件名首段数字 N 找到 Excel 中标签为 "N" 的 sheet，
按列 A/B/C/D/E = ECU_Type/Interface/Device_Type/Connector/Index 解析行，
为每张图输出一份 ground_truth/truth/<image_stem>.json。
"""
import argparse
import json
import sys
from pathlib import Path
from typing import Iterable

import openpyxl

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402

REQUIRED_HEADER = ["ECU_Type", "Interface", "Device_Type", "Connector", "Index"]
TRUTH_DIR = ROOT / "ground_truth" / "truth"
DEFAULT_EXCEL = ROOT / "ground_truth" / "source.xlsx"
DEFAULT_IMAGE_DIR = settings.PDF_PROCESSOR_DIR / "archived"


def extract_sheet_id(image_path: Path) -> str:
    """从文件名首段（第一个 '_' 之前）取数字字符串。"""
    stem = image_path.stem
    head = stem.split("_", 1)[0]
    if not head.isdigit():
        raise ValueError(f"图像文件名首段不是数字，无法定位 sheet: {image_path.name}")
    return head


def scan_images(image_dir: Path) -> dict[str, Path]:
    """扫描 image_dir 下的 PNG，返回 {sheet_id: image_path}。
    若同一 sheet_id 命中多张图，立刻报错退出。"""
    mapping: dict[str, Path] = {}
    for img in sorted(image_dir.glob("*.png")):
        sid = extract_sheet_id(img)
        if sid in mapping:
            raise RuntimeError(
                f"同一 sheet_id={sid} 命中多张图：{mapping[sid].name} 与 {img.name}"
            )
        mapping[sid] = img
    return mapping


def validate_header(row: Iterable) -> None:
    """首行表头必须严格等于 REQUIRED_HEADER。"""
    actual = [str(c).strip() if c is not None else "" for c in row]
    if actual[:5] != REQUIRED_HEADER:
        raise ValueError(
            f"Excel 表头不符合约定。期望 {REQUIRED_HEADER}，实际 {actual[:5]}"
        )


def parse_sheet(ws) -> list[dict]:
    """解析一个 worksheet，返回 interfaces 列表。
    遇到第一行 ECU_Type 为空就停（不读后续行）。
    字符串原样保留（不 strip、不替换换行）。"""
    rows = ws.iter_rows(values_only=True)
    header = next(rows, None)
    if header is None:
        raise ValueError(f"sheet {ws.title!r} 为空")
    validate_header(header)

    interfaces: list[dict] = []
    for row in rows:
        ecu = row[0] if len(row) > 0 else None
        if ecu is None or (isinstance(ecu, str) and ecu == ""):
            break
        rec = {
            "ECU_Type":    "" if row[0] is None else str(row[0]),
            "Interface":   "" if len(row) <= 1 or row[1] is None else str(row[1]),
            "Device_Type": "" if len(row) <= 2 or row[2] is None else str(row[2]),
            "Connector":   "" if len(row) <= 3 or row[3] is None else str(row[3]),
            "Index":       "" if len(row) <= 4 or row[4] is None else str(row[4]),
        }
        interfaces.append(rec)
    return interfaces


def build_truth(image_path: Path, sheet_id: str, interfaces: list[dict]) -> dict:
    """组装一份 truth JSON 的内容。"""
    return {
        "image": image_path.name,
        "sheet": sheet_id,
        "interfaces": interfaces,
    }


def load_all(excel_path: Path, image_dir: Path, out_dir: Path,
             only_sheet: str | None = None) -> dict[str, Path]:
    """主入口：读 Excel，扫图，逐 sheet 写出 truth JSON。
    返回 {sheet_id: 写出的 JSON 路径}。"""
    if not excel_path.exists():
        raise FileNotFoundError(f"Excel 不存在: {excel_path}")
    if not image_dir.exists():
        raise FileNotFoundError(f"图像目录不存在: {image_dir}")

    out_dir.mkdir(parents=True, exist_ok=True)

    img_map = scan_images(image_dir)
    wb = openpyxl.load_workbook(excel_path, data_only=True, read_only=True)

    written: dict[str, Path] = {}
    excel_sheets = set(wb.sheetnames)
    image_sheets = set(img_map.keys())

    # 警告：Excel 多了的 sheet
    for sid in sorted(excel_sheets - image_sheets):
        print(f"[loader] WARN: Excel 有 sheet {sid!r} 但 PNG 目录无对应文件，跳过",
              file=sys.stderr)

    # 警告：PNG 多了的图
    for sid in sorted(image_sheets - excel_sheets):
        print(f"[loader] WARN: 图 {img_map[sid].name} 在 Excel 中无 sheet {sid!r}，跳过",
              file=sys.stderr)

    for sid in sorted(image_sheets & excel_sheets):
        if only_sheet is not None and sid != only_sheet:
            continue
        ws = wb[sid]
        interfaces = parse_sheet(ws)
        img = img_map[sid]
        truth = build_truth(img, sid, interfaces)
        out_path = out_dir / f"{img.stem}.json"
        out_path.write_text(json.dumps(truth, ensure_ascii=False, indent=2), encoding="utf-8")
        written[sid] = out_path
        print(f"[loader] wrote sheet={sid} → {out_path.name} ({len(interfaces)} 条)")

    wb.close()
    return written


def main():
    p = argparse.ArgumentParser(description="Excel → truth JSON 加载器")
    p.add_argument("--excel", type=Path, default=DEFAULT_EXCEL)
    p.add_argument("--image-dir", type=Path, default=DEFAULT_IMAGE_DIR)
    p.add_argument("--out-dir", type=Path, default=TRUTH_DIR)
    p.add_argument("--sheet", type=str, default=None,
                   help="只处理指定 sheet（默认全量）")
    args = p.parse_args()

    written = load_all(args.excel, args.image_dir, args.out_dir, only_sheet=args.sheet)
    print(f"\n[loader] done. {len(written)} 个 truth JSON 写入 {args.out_dir}")


if __name__ == "__main__":
    main()
EOF
```

- [ ] **Step 3: import + 烟囱测试（不依赖真 Excel）**

```bash
python - <<'PY'
from pathlib import Path
from ground_truth.loader import extract_sheet_id, scan_images, validate_header, parse_sheet, build_truth

# 1) extract_sheet_id
assert extract_sheet_id(Path("1_(2024-020) MD90 P-Fit_A11.png")) == "1"
assert extract_sheet_id(Path("12_foo_bar.png")) == "12"
try:
    extract_sheet_id(Path("noprefix_foo.png"))
    print("ERROR: 应抛 ValueError"); raise SystemExit(1)
except ValueError:
    pass

# 2) validate_header
validate_header(["ECU_Type", "Interface", "Device_Type", "Connector", "Index"])
try:
    validate_header(["wrong", "header"])
    print("ERROR: 应抛 ValueError"); raise SystemExit(1)
except ValueError:
    pass

# 3) scan_images：当前目录 PNG 全部带数字_前缀，否则会抛错
imgs = scan_images(Path("pdf_processor/archived"))
print("scan_images ok, count =", len(imgs))
print("sample keys:", sorted(imgs.keys())[:5])
PY
```

Expected: `scan_images ok, count = <19 左右>`，5 个样例 key 全为数字字符串。**若 scan_images 抛错说明 H2 未做完整（PNG 未带 N_ 前缀），停止并通知用户。**

- [ ] **Step 4: 提交**

```bash
git add ground_truth/__init__.py ground_truth/loader.py
git commit -m "feat(ground_truth): add Excel-to-truth-JSON loader"
```

---

## Task 4: 跑 loader 生成所有 truth JSON

**目的：** 把 H3 的 Excel 转出真值，作为 evaluator 的输入。

**Files:**
- Create: `ground_truth/truth/<image_stem>.json` × N（自动产物）

- [ ] **Step 1: 跑 loader（全量）**

```bash
cd /home/chenxinyu/cl/test
python -m ground_truth.loader 2>&1 | tail -30
```

Expected: 依次打印每个 sheet 的 `wrote sheet=N → <stem>.json (X 条)`，末尾 `done. <N> 个 truth JSON 写入 .../ground_truth/truth`。若有 WARN 行说明 Excel/PNG 数量不一致，记录下来给用户确认；只要至少 1 个 truth JSON 写出即可继续。

- [ ] **Step 2: 校验产物数量与 PNG 数量一致**

```bash
PNG_N=$(ls pdf_processor/archived/*.png | wc -l)
TRUTH_N=$(ls ground_truth/truth/*.json | wc -l)
echo "PNG=$PNG_N  TRUTH=$TRUTH_N"
test "$PNG_N" -ge "$TRUTH_N" && echo "OK: TRUTH ≤ PNG（允许 Excel 缺 sheet）"
```

Expected: `OK: TRUTH ≤ PNG`。若 `TRUTH > PNG` 说明命名/扫描有 bug，停止。

- [ ] **Step 3: 取一张 truth JSON 验证结构**

```bash
python - <<'PY'
import json, glob
f = sorted(glob.glob("ground_truth/truth/*.json"))[0]
d = json.load(open(f))
assert "image" in d and "sheet" in d and "interfaces" in d
assert isinstance(d["interfaces"], list) and len(d["interfaces"]) >= 1, f"interfaces 为空: {f}"
row = d["interfaces"][0]
expected_keys = {"ECU_Type","Interface","Device_Type","Connector","Index"}
assert set(row.keys()) == expected_keys, f"键不齐: {row.keys()}"
print("OK", f, len(d["interfaces"]), "条")
PY
```

Expected: `OK <path> <数字> 条`。

- [ ] **Step 4: 提交（truth/ 是数据产物，按项目惯例随源码一起入库）**

```bash
git add ground_truth/truth/
git commit -m "data(ground_truth): generate truth JSON from source.xlsx"
```

---

## Task 5: 写 evaluator/scorer.py — norm + 单图打分

**目的：** spec §5.1–5.3。本 Task 只实现纯函数 `norm()` 和 `score_one_image()`，验证逻辑正确后再接 CLI。

**Files:**
- Create: `evaluator/__init__.py`
- Create: `evaluator/scorer.py`

- [ ] **Step 1: 写 __init__.py（空）**

```bash
cd /home/chenxinyu/cl/test
: > evaluator/__init__.py
```

- [ ] **Step 2: 写 evaluator/scorer.py（先 norm + score_one_image，main 留 TODO 占位）**

```bash
cat > evaluator/scorer.py <<'EOF'
"""模型输出 vs 人工真值打分器。

匹配键 = Connector（归一化后）；TP/FP/FN 用 set 运算算出。
对 matched 的 Connector 再逐字段对 ECU_Type/Interface/Device_Type，
不一致只进 field_mismatches，不影响 P/R/F1。Index 字段跳过。
"""
import argparse
import json
import sys
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402

DEFAULT_TRUTH_DIR = ROOT / "ground_truth" / "truth"
DEFAULT_RESULTS_DIR = settings.TEST_RESULTS_DIR


def norm(s: object) -> str:
    """strip + 连续空白压成 1 个空格。大小写保留。None 视为空串。"""
    if s is None:
        return ""
    return " ".join(str(s).split())


def _index_by_connector(rows: list[dict]) -> dict[str, dict]:
    """按 norm(Connector) 建索引。重复 Connector 取第一条，余下打 warning 后丢弃。"""
    out: dict[str, dict] = {}
    for r in rows:
        key = norm(r.get("Connector"))
        if not key:
            continue
        if key in out:
            print(f"[scorer] WARN: 重复 Connector={key!r}，保留第一条", file=sys.stderr)
            continue
        out[key] = r
    return out


def score_one_image(truth: dict, pred: dict, prompt_version: str) -> dict:
    """对一张图算 P/R/F1 + diff 列表。
    truth: ground_truth/truth/*.json 的内容
    pred: results JSON 中单条 record 的 'parsed_data'（可能是 None / 缺字段）
    """
    image = truth.get("image", "")
    sheet = truth.get("sheet", "")
    truth_rows = truth.get("interfaces") or []

    if not isinstance(pred, dict) or not isinstance(pred.get("interfaces"), list):
        # spec §5.6：JSON 解析失败 / 无 interfaces → 全部 FN
        truth_map = _index_by_connector(truth_rows)
        fn = len(truth_map)
        return {
            "image": image,
            "sheet": sheet,
            "prompt_version": prompt_version,
            "metrics": {
                "tp": 0, "fp": 0, "fn": fn,
                "precision": 0.0, "recall": 0.0, "f1": 0.0,
            },
            "missing": [{"Connector": k, "truth_row": v} for k, v in truth_map.items()],
            "extra": [],
            "field_mismatches": [],
        }

    pred_rows = pred["interfaces"]

    truth_map = _index_by_connector(truth_rows)
    pred_map = _index_by_connector(pred_rows)

    truth_keys = set(truth_map.keys())
    pred_keys = set(pred_map.keys())

    matched = truth_keys & pred_keys
    missing_keys = truth_keys - pred_keys
    extra_keys = pred_keys - truth_keys

    tp = len(matched)
    fp = len(extra_keys)
    fn = len(missing_keys)

    p = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    r = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * p * r / (p + r)) if (p + r) > 0 else 0.0

    field_mismatches = []
    for k in sorted(matched):
        t_row = truth_map[k]
        p_row = pred_map[k]
        diffs = []
        for field in ("ECU_Type", "Interface", "Device_Type"):
            if norm(t_row.get(field)) != norm(p_row.get(field)):
                diffs.append({
                    "field": field,
                    "truth": t_row.get(field, ""),
                    "pred": p_row.get(field, ""),
                })
        if diffs:
            field_mismatches.append({"Connector": k, "diffs": diffs})

    return {
        "image": image,
        "sheet": sheet,
        "prompt_version": prompt_version,
        "metrics": {
            "tp": tp, "fp": fp, "fn": fn,
            "precision": round(p, 6),
            "recall": round(r, 6),
            "f1": round(f1, 6),
        },
        "missing": [{"Connector": k, "truth_row": truth_map[k]} for k in sorted(missing_keys)],
        "extra":   [{"Connector": k, "pred_row":  pred_map[k]}  for k in sorted(extra_keys)],
        "field_mismatches": field_mismatches,
    }


def main():
    print("TODO: implement in next task", file=sys.stderr)
    sys.exit(2)


if __name__ == "__main__":
    main()
EOF
```

- [ ] **Step 3: 单元验证 — norm + 三类匹配情况**

```bash
python - <<'PY'
from evaluator.scorer import norm, score_one_image

# 1) norm
assert norm("  X305_3_4  ") == "X305_3_4"
assert norm("Double Flap Heater\n(12V, 2W)") == "Double Flap Heater (12V, 2W)"
assert norm(None) == ""
assert norm(123) == "123"

# 2) 全对（TP=2, FP=0, FN=0, F1=1.0）
truth = {"image":"x.png","sheet":"1","interfaces":[
    {"ECU_Type":"DCU","Interface":"Heater","Device_Type":"H1","Connector":"X1","Index":""},
    {"ECU_Type":"DCU","Interface":"Light", "Device_Type":"L1","Connector":"X2","Index":""},
]}
pred = {"interfaces":[
    {"ECU_Type":"DCU","Interface":"Heater","Device_Type":"H1","Connector":"X1","Index":""},
    {"ECU_Type":"DCU","Interface":"Light", "Device_Type":"L1","Connector":"X2","Index":""},
]}
r = score_one_image(truth, pred, "v2")
m = r["metrics"]
assert (m["tp"],m["fp"],m["fn"]) == (2,0,0), m
assert m["f1"] == 1.0
assert r["field_mismatches"] == []

# 3) missing + extra + field_mismatch 各一
pred2 = {"interfaces":[
    {"ECU_Type":"DCU","Interface":"Heater","Device_Type":"H_WRONG","Connector":"X1","Index":""},
    {"ECU_Type":"DCU","Interface":"Fake",  "Device_Type":"F1","Connector":"X999","Index":""},
]}
r = score_one_image(truth, pred2, "v2")
m = r["metrics"]
assert (m["tp"],m["fp"],m["fn"]) == (1,1,1), m
assert len(r["missing"]) == 1 and r["missing"][0]["Connector"] == "X2"
assert len(r["extra"]) == 1 and r["extra"][0]["Connector"] == "X999"
assert len(r["field_mismatches"]) == 1
assert r["field_mismatches"][0]["diffs"][0]["field"] == "Device_Type"

# 4) pred 全坏（None / 无 interfaces）
r = score_one_image(truth, None, "v2")
m = r["metrics"]
assert (m["tp"],m["fp"],m["fn"]) == (0,0,2), m
assert m["f1"] == 0.0

print("OK all single-image scoring assertions passed")
PY
```

Expected: `OK all single-image scoring assertions passed`。任一断言失败立即停止，回头查 scorer 逻辑。

- [ ] **Step 4: 提交**

```bash
git add evaluator/__init__.py evaluator/scorer.py
git commit -m "feat(evaluator): add norm() and per-image P/R/F1 scorer"
```

---

## Task 6: 给 scorer.py 加批量入口 + CLI

**目的：** spec §5.4–5.5。读 `result/results_v2_*.json`，对每条 record 查找对应 truth JSON，聚合成 `result/eval_v2_*.json`，并打印一行 F1。

**Files:**
- Modify: `evaluator/scorer.py`（替换 `main()`）

- [ ] **Step 1: 把 scorer.py 末尾的 main 替换为真实实现**

Old（`evaluator/scorer.py` 末尾）:

```python
def main():
    print("TODO: implement in next task", file=sys.stderr)
    sys.exit(2)


if __name__ == "__main__":
    main()
```

New:

```python
def _latest_results(results_dir: Path) -> Optional[Path]:
    files = sorted(results_dir.glob("results_*.json"))
    return files[-1] if files else None


def _load_truth_dir(truth_dir: Path) -> dict[str, dict]:
    """{image_stem: truth_dict}。解析失败时 exit 1 并指明哪份文件（spec §5.6）。"""
    out: dict[str, dict] = {}
    for f in sorted(truth_dir.glob("*.json")):
        try:
            out[f.stem] = json.loads(f.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            print(f"[scorer] truth JSON 解析失败: {f} ({e})", file=sys.stderr)
            sys.exit(1)
    return out


def evaluate(results_path: Path, truth_dir: Path) -> dict:
    records = json.loads(results_path.read_text(encoding="utf-8"))
    truth_by_stem = _load_truth_dir(truth_dir)
    prompt_version = next(
        (r.get("prompt_version") for r in records if r.get("prompt_version")),
        "unknown",
    )

    per_image: list[dict] = []
    sum_tp = sum_fp = sum_fn = 0
    f1_list: list[float] = []

    for rec in records:
        image_name = rec.get("image", "")
        stem = Path(image_name).stem
        truth = truth_by_stem.get(stem)
        if truth is None:
            print(f"[scorer] WARN: 图 {image_name} 无对应 truth，跳过", file=sys.stderr)
            continue
        pred = rec.get("parsed_data")
        ev = score_one_image(truth, pred, prompt_version)
        per_image.append(ev)
        m = ev["metrics"]
        sum_tp += m["tp"]; sum_fp += m["fp"]; sum_fn += m["fn"]
        f1_list.append(m["f1"])

    p = sum_tp / (sum_tp + sum_fp) if (sum_tp + sum_fp) > 0 else 0.0
    r = sum_tp / (sum_tp + sum_fn) if (sum_tp + sum_fn) > 0 else 0.0
    f1 = (2 * p * r / (p + r)) if (p + r) > 0 else 0.0
    per_image_f1_mean = sum(f1_list) / len(f1_list) if f1_list else 0.0

    return {
        "prompt_version": prompt_version,
        "source_results": str(results_path),
        "overall": {
            "tp": sum_tp, "fp": sum_fp, "fn": sum_fn,
            "precision": round(p, 6),
            "recall": round(r, 6),
            "f1": round(f1, 6),
            "per_image_f1_mean": round(per_image_f1_mean, 6),
        },
        "per_image": per_image,
    }


def main():
    p = argparse.ArgumentParser(description="L2 输出 vs 真值打分器")
    p.add_argument("results", nargs="?", type=Path, default=None,
                   help="results_*.json 路径（默认取 result/ 下最新一个）")
    p.add_argument("--truth-dir", type=Path, default=DEFAULT_TRUTH_DIR)
    p.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS_DIR,
                   help="无 results 参数时用此目录找最新")
    args = p.parse_args()

    results_path = args.results or _latest_results(args.results_dir)
    if results_path is None:
        print(f"[scorer] 找不到 results_*.json：{args.results_dir}", file=sys.stderr)
        sys.exit(2)
    if not results_path.exists():
        print(f"[scorer] 文件不存在：{results_path}", file=sys.stderr)
        sys.exit(2)

    report = evaluate(results_path, args.truth_dir)
    pv = report["prompt_version"]

    # 输出文件名按 source results 的 prompt 版本 + 当前时间
    from datetime import datetime
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = DEFAULT_RESULTS_DIR / f"eval_{pv}_{ts}.json"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    o = report["overall"]
    print(
        f"[evaluator] {pv} | images={len(report['per_image'])} | "
        f"P={o['precision']:.3f} R={o['recall']:.3f} F1={o['f1']:.3f} | "
        f"full: {out_path}"
    )


if __name__ == "__main__":
    main()
```

用 Edit 工具：old_string 是上面 "Old" 块，new_string 是 "New" 块。

- [ ] **Step 2: 验证 — 用 Task 4 的 truth JSON + 任意一份 v1 旧结果跑（如果有），否则跳到 Step 3**

```bash
# 如果还有旧的 v1 results，可以先用它跑（v1 旧结构在 PascalCase 校验下会全部失败，
# parsed_data 字段缺失或全是小写 key — 对 scorer 来说会全 FN，但 main 流程能跑通）
if ls result/results_v1_*.json 1>/dev/null 2>&1; then
    python -m evaluator.scorer "$(ls -t result/results_v1_*.json | head -1)" 2>&1 | tail -5
else
    echo "无 v1 旧结果，跳过 dry-run"
fi
```

Expected（若有 v1 文件）: 末尾出现 `[evaluator] v1 | images=... | P=... R=... F1=... | full: result/eval_v1_<ts>.json`。无报错即可，数值高低不重要。

- [ ] **Step 3: 提交**

```bash
git add evaluator/scorer.py
git commit -m "feat(evaluator): add batch evaluate() + CLI"
```

---

## Task 7: 跑 v2 批量 → 跑 scorer → 端到端验收

**目的：** spec §7 — 把 5 件交付物串起来跑一遍，对照 spec 7.1–7.6 全部 pass。

- [ ] **Step 1: 验收 7.1 — loader 全量产物**

```bash
cd /home/chenxinyu/cl/test
TRUTH_N=$(ls ground_truth/truth/*.json | wc -l)
PNG_N=$(ls pdf_processor/archived/*.png | wc -l)
echo "truth=$TRUTH_N  png=$PNG_N"
test "$TRUTH_N" -ge 1
```

Expected: `truth=<N>  png=<M>`，N≥1，N≤M。

- [ ] **Step 2: 验收 7.2 — 任取一张 truth 结构对**

```bash
python -c "
import json, glob
f = sorted(glob.glob('ground_truth/truth/*.json'))[0]
d = json.load(open(f))
assert 'interfaces' in d and isinstance(d['interfaces'], list)
row = d['interfaces'][0]
assert set(row.keys()) == {'ECU_Type','Interface','Device_Type','Connector','Index'}
print('OK', f, len(d['interfaces']), '条')
"
```

Expected: `OK <path> <N> 条`。

- [ ] **Step 3: 验收 7.3 — v2 批量跑通**

```bash
python -m l2_tester.runner --prompt v2 2>&1 | tail -10
```

Expected: 末尾出现 `通过率: N/M, 总耗时...` 和 `完整结果: .../result/results_v2_<ts>.json`。**注：N 可以小（包括 0），spec 只要求流程跑完。** ⚠️ 这一步会消耗实际 API 配额，约 15–60 分钟。

- [ ] **Step 4: 验收 7.4 — 评估器端到端**

```bash
python -m evaluator.scorer 2>&1 | tail -3
```

Expected: 末尾打印 `[evaluator] v2 | images=<N> | P=... R=... F1=... | full: result/eval_v2_<ts>.json`。

- [ ] **Step 5: 验收 7.5 — eval JSON 结构对**

```bash
python -c "
import json, glob
f = sorted(glob.glob('result/eval_v2_*.json'))[-1]
d = json.load(open(f))
assert 'overall' in d and 'per_image' in d
assert all('metrics' in p for p in d['per_image'])
assert {'tp','fp','fn','precision','recall','f1'} <= set(d['overall'].keys())
print('OK F1 =', d['overall']['f1'])
"
```

Expected: `OK F1 = <数字>`。

- [ ] **Step 6: 验收 7.6 — 手造错误样本端到端**

挑一张已成功的 truth + pred 做 mock：

```bash
mkdir -p /tmp/mock_truth /tmp/mock_pred

# 1) 取第一份 truth 复制到 mock，并故意去掉最后一条 + 改一条 Device_Type
python - <<'PY'
import json, glob, shutil
from pathlib import Path
src = sorted(glob.glob("ground_truth/truth/*.json"))[0]
dst = Path("/tmp/mock_truth") / Path(src).name
d = json.loads(Path(src).read_text())
assert len(d["interfaces"]) >= 2, "truth 太短，挑另一份手工实施"
# 故意删一条（造 FN / missing）
d["interfaces"].pop()
# 故意改一条字段（造 field_mismatch）
d["interfaces"][0]["Device_Type"] = "ORIGINAL_TRUTH_VALUE_FOR_DIFF"
dst.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
print("mock truth:", dst, "interfaces=", len(d["interfaces"]))
PY

# 2) 从最新 v2 results 抽出对应图的那条记录，并伪造一条 extra connector
python - <<'PY'
import json, glob
from pathlib import Path
truth_stem = sorted(Path("/tmp/mock_truth").glob("*.json"))[0].stem
res = sorted(glob.glob("result/results_v2_*.json"))[-1]
data = json.loads(Path(res).read_text())
rec = next((r for r in data if Path(r["image"]).stem == truth_stem), None)
assert rec is not None, f"未在 results_v2 中找到 image stem={truth_stem}"
# 强行往 parsed_data.interfaces 加一条假记录（造 FP / extra）
if rec.get("parsed_data") and isinstance(rec["parsed_data"].get("interfaces"), list):
    rec["parsed_data"]["interfaces"].append({
        "ECU_Type":"DCU","Interface":"FakeIface","Device_Type":"FakeDev",
        "Connector":"X_FAKE_999","Index":""
    })
Path("/tmp/mock_pred/results_mock.json").write_text(
    json.dumps([rec], ensure_ascii=False, indent=2), encoding="utf-8")
print("mock pred ready")
PY

# 3) 跑 scorer，期望 missing/extra/field_mismatches 各 ≥ 1
python -m evaluator.scorer /tmp/mock_pred/results_mock.json --truth-dir /tmp/mock_truth/ 2>&1 | tail -3
python - <<'PY'
import json, glob
f = sorted(glob.glob("result/eval_v2_*.json"))[-1]
d = json.load(open(f))
pi = d["per_image"][0]
print("missing=", len(pi["missing"]),
      "extra=", len(pi["extra"]),
      "field_mismatches=", len(pi["field_mismatches"]))
assert len(pi["missing"]) >= 1, "missing 应 ≥ 1"
assert len(pi["extra"]) >= 1, "extra 应 ≥ 1"
assert len(pi["field_mismatches"]) >= 1, "field_mismatches 应 ≥ 1"
print("OK 7.6 错误样本通过")
PY
```

Expected: 最后打印 `OK 7.6 错误样本通过`。

⚠️ Step 6 第 2 段要求 results_v2 里至少有一条 `overall_success=True`（即 parsed_data 完整）。**若 Step 3 出来 0/M 全失败，跳过 7.6，记入"未验证"待用户改 prompt v2 后补**。

- [ ] **Step 7: 打 tag**

```bash
git tag spec-a-evaluator
git log --oneline | head -10
```

Expected: 看到 `spec-a-evaluator` tag 与近 ~8 条 commit。

---

## 应急回退

任何 Task 出现不可修复错误：

```bash
cd /home/chenxinyu/cl/test
git reset --hard refactor-l2-only
git checkout refactor-l2-only
git branch -D spec-a-evaluator  # 如需丢弃分支
```

即可回到 Spec #1 完成后的状态。已生成的 `ground_truth/truth/*.json` 是数据产物，若需保留可单独 checkout：

```bash
git checkout spec-a-evaluator -- ground_truth/truth/
```
