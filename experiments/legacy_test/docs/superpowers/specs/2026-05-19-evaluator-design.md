# 真值加载 + 评估器 — 设计文档（Spec A）

> 状态：待用户审阅
> 上游：`docs/superpowers/specs/2026-05-19-l2-refactor-design.md`（L2 链路重构）
> 下游：Spec B（前端展示 + 半自动 LLM 提议）—— 本 spec 完成后另起

---

## 1. 范围与目标

**做什么**：把"模型输出能不能对得上人工真值"这件事变成一个数字（F1）和一份结构化诊断 JSON，作为后续提示词精炼循环的客观信号。

**5 件交付物**（按依赖顺序）：

1. `ground_truth/source.xlsx`（**人工标注真值表**，用户手动放入，本 spec 不实现内容）
2. `ground_truth/loader.py`（**真值加载器**）—— 读 Excel → 输出每图一份 `ground_truth/truth/<image_stem>.json`
3. `prompts/v2/`（**新提示词版本**）—— 要求模型输出字段名为 Excel 大写列名、Index 留空
4. `l2_tester/analyzer.py`（**L2 单图测试器**）—— `_validate_json_structure`（JSON 结构校验函数）里 5 个字段名从小写改成大写
5. `evaluator/scorer.py`（**打分器**）—— 输入 `result/results_v2_*.json` + `ground_truth/truth/`，输出 `result/eval_v2_*.json`，并打印 F1

**不做什么**（推到 Spec B）：

- 前端展示页（每轮对比可视化）
- LLM 提议下一版 prompt
- 多轮调度 / 自动循环
- v1 与 v2 的横向对比报表

---

## 2. 数据流

```
[人工] ground_truth/source.xlsx
            │
            ▼ ground_truth/loader.py
            │  （扫 pdf_processor/archived/*.png → 取文件名第一个 _ 前的数字 N → 找 Excel 中 sheet 名 = N）
            ▼
ground_truth/truth/N_<basename>.json   × 19   （每图一份真值，结构与模型 prompt v2 应输出的 JSON 一致）

            pdf_processor/archived/N_<basename>.png   × 19   （runner 默认扫描目录）
                            │
                            ▼  python -m l2_tester.runner --prompt v2
                            ▼
            result/results_v2_<timestamp>.json
                            │
                            ▼  python -m evaluator.scorer  （拿 image stem 互找真值）
                            ▼
result/eval_v2_<timestamp>.json   +   终端打印 "[evaluator] v2 | images=19 | P=… R=… F1=…"
```

### 2.1 路径与命名约定（**整套 Spec A 的硬约束**）

| 物件 | 路径 | 命名 |
|---|---|---|
| 源 PDF | `pdfs/archived/`（**新建顶层目录**，存待转 PDF） | `N_<basename>.pdf` |
| 转出 PNG（模型读图） | `pdf_processor/archived/`（不变） | `N_<basename>.png` |
| 真值 JSON（每图一份） | `ground_truth/truth/` | `N_<basename>.json`（**主名与 PNG 一致**） |
| Excel 真值源 | `ground_truth/source.xlsx` | — |
| 模型批量输出 | `result/` | `results_v2_<ts>.json` |
| 评估结果 | `result/` | `eval_v2_<ts>.json` |

**N** 是 sheet 编号（字符串形式，如 `"1"`、`"6"`），从图文件名第一个 `_` 之前切出。Excel 中对应 sheet 的标签名必须等于该字符串。

**注**：`pdf_processor/convert_archived.py`（**批量 PDF→PNG 转换脚本**）的源路径要从老位置改到 `pdfs/archived/` —— 这是一次性数据准备工作，**不在 Spec A 实施范围内**；用户在执行 Spec A 之前手动完成、保证 `pdf_processor/archived/` 下的 PNG 文件名均带 `N_` 前缀。

---

## 3. 真值 JSON 结构

每张图对应一份文件 `ground_truth/truth/<image_stem>.json`。结构刻意做成"与模型 prompt v2 应输出的 JSON 完全一致"，让评估器对比时不必做字段名转换。

```json
{
  "image": "1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.png",
  "sheet": "1",
  "interfaces": [
    {
      "ECU_Type": "DCU",
      "Interface": "Heater",
      "Device_Type": "Double Flap Heater (12V, 2W)",
      "Connector": "X305_3_4",
      "Index": ""
    },
    {
      "ECU_Type": "DCU",
      "Interface": "Illumination",
      "Device_Type": "FC light L (350mA, 1W)",
      "Connector": "X304_3",
      "Index": ""
    }
  ]
}
```

**字段说明**：

- `image / sheet`：元信息，**不参与打分**，只方便人/前端检索
- `interfaces[]`：打分对象；每条 5 字段，字段名与 prompt v2 要求的输出**完全一致**
- `Index`：当前阶段固定空字符串 `""`，本 spec 评估器不比对此字段

---

## 4. Excel 解析规则（loader）

| 情况 | 规则 |
|---|---|
| sheet 列顺序 | 必须 `A=ECU_Type / B=Interface / C=Device_Type / D=Connector / E=Index`，loader 按首行表头校验；缺列或顺序错则**报错并退出**（不容错） |
| 空行（如 sheet 6 中 13/14/15 行） | **遇到第一行 ECU_Type 为空就停**（不继续往下读，避免把表尾噪声当数据） |
| 单元格内换行 | **原样保留**（不替换 `\n` → 空格）—— 归一化推迟到打分时由 scorer 处理，loader 不应擅自修改原始文本 |
| 首尾空格 | **原样保留**（同上） |
| sheet 不存在（PNG 有 N 但 Excel 没 sheet "N"） | 报警告到 stderr，对应 truth JSON **不生成** |
| Excel 多了 sheet（Excel 有 sheet "N" 但 PNG 没对应文件） | 报警告，**跳过该 sheet**（PNG 目录是真值生成的主驱动） |
| 同一 N 在 PNG 目录里命中多张图 | **报错并退出**（语义不明） |

### 4.1 CLI

```bash
python -m ground_truth.loader                       # 默认：从 ground_truth/source.xlsx 全量生成
python -m ground_truth.loader --sheet 6             # 只生成第 6 号 sheet 的 truth JSON
python -m ground_truth.loader --excel path/x.xlsx   # 用别的 Excel
```

### 4.2 依赖

需要在 `requirements.txt` 追加 `openpyxl>=3.1`（读 .xlsx，比 pandas 轻）。

---

## 5. 评估器 `evaluator/scorer.py`

### 5.1 字段归一化（仅在打分时使用）

所有字段（5 个一视同仁）：

```python
def norm(s: str) -> str:
    # strip 首尾空白；内部任意连续空白（含 \n、\t、多空格）压成 1 个空格
    return " ".join(s.split())
```

例：

- `"Double Flap Heater\n(12V, 2W)"` → `"Double Flap Heater (12V, 2W)"`
- `" X305_3_4 "` → `"X305_3_4"`
- 大小写**不**改（保留"大小写敏感"约定）

归一化**只用于打分比较**，**不写回真值 JSON**（loader 写入的仍是原始文本）。

### 5.2 匹配与计分（每图独立算一遍）

匹配键 = `Connector`（归一化后）。

```
1. truth_map = {norm(t.Connector): t for t in truth.interfaces}
   pred_map  = {norm(p.Connector): p for p in pred.interfaces}

2. matched = truth_map.keys() ∩ pred_map.keys()
   missing = truth_map.keys() - pred_map.keys()   # FN（真值有，模型没出）
   extra   = pred_map.keys()  - truth_map.keys()  # FP（模型出，真值没有）

3. tp = len(matched);  fp = len(extra);  fn = len(missing)
   precision = tp / (tp+fp)  if (tp+fp) > 0 else 0.0
   recall    = tp / (tp+fn)  if (tp+fn) > 0 else 0.0
   f1        = 2*P*R / (P+R) if (P+R)    > 0 else 0.0

4. 对 matched 里每个 Connector，再逐字段比 ECU_Type / Interface / Device_Type（Index 跳过）：
   diff = [{"field": f, "truth": t[f], "pred": p[f]}
           for f in ["ECU_Type", "Interface", "Device_Type"]
           if norm(t[f]) != norm(p[f])]
```

**约定**：

- 字段不一致**不影响 P/R/F1**（只要 Connector 匹配上就是 TP），只进 `field_mismatches` 列表
- 同一 Connector 在模型输出里出现两次：scorer 取**第一条**用于字段比对、其它视为 extra；同时在 stderr 打 warning

### 5.3 单图评估输出

```json
{
  "image": "1_(2024-020)...A11.png",
  "sheet": "1",
  "prompt_version": "v2",
  "metrics": {
    "tp": 10, "fp": 1, "fn": 2,
    "precision": 0.909, "recall": 0.833, "f1": 0.870
  },
  "missing": [
    { "Connector": "X310_1_2",
      "truth_row": { "ECU_Type": "DCU", "Interface": "Heater",
                     "Device_Type": "Flip mullion heater (12V, 6W)",
                     "Connector": "X310_1_2", "Index": "" } }
  ],
  "extra": [
    { "Connector": "X999_1",
      "pred_row": { "ECU_Type": "DCU", "Interface": "Unknown",
                    "Device_Type": "...", "Connector": "X999_1", "Index": "" } }
  ],
  "field_mismatches": [
    { "Connector": "X305_3_4",
      "diffs": [
        { "field": "Device_Type",
          "truth": "Double Flap Heater (12V, 2W)",
          "pred":  "Double Flap Heater (12W, 2W)" }
      ] }
  ]
}
```

### 5.4 批量评估输出

`result/eval_v2_<ts>.json`：

```json
{
  "prompt_version": "v2",
  "source_results": "result/results_v2_20260519_073012.json",
  "overall": {
    "tp": 178, "fp": 12, "fn": 24,
    "precision": 0.937, "recall": 0.881, "f1": 0.908,
    "per_image_f1_mean": 0.901
  },
  "per_image": [ /* §5.3 的对象 × 19 */ ]
}
```

**overall 计算**：

- `tp / fp / fn` = 所有图的对应值之和（micro 视图）
- `precision / recall / f1` 由上面之和重新计算（不是单图 F1 的平均）
- `per_image_f1_mean` 单独给出（macro 视图，便于看图与图之间是否均衡）

终端只打印一行：

```
[evaluator] v2 | images=19 | P=0.937 R=0.881 F1=0.908 | full: result/eval_v2_<ts>.json
```

### 5.5 CLI

```bash
python -m evaluator.scorer                                        # 默认：扫 result/，取最新 results_*.json
python -m evaluator.scorer result/results_v2_20260519_073012.json # 指定输入文件
python -m evaluator.scorer --truth-dir ground_truth/truth/        # 真值目录，默认即此
```

### 5.6 错误处理

| 情况 | 行为 |
|---|---|
| 模型输出某条记录里缺字段（即使 prompt v2 要求齐全） | 当作字段值 = `""` 处理，进 `field_mismatches` |
| 模型输出整体 JSON 解析失败 / 不含 `interfaces` 数组 | 该图全部条目记为 FN，输出 metrics 全 0、`missing` 列出真值所有条目 |
| 找不到某图对应的真值 JSON | 该图**跳过**（不计入 overall），并在 stderr 打 warning；`per_image` 里**不包含**该图 |
| 真值 JSON 解析失败 | scorer 退出码 1，报错指明哪份文件 |

---

## 6. prompt v2 + analyzer.py 改动

### 6.1 `prompts/v2/prompt.md`（**新增提示词版本**）

基于 v1 改动 **3 处**，其它正文（任务描述、示例、约束）保持等价含义不动：

| 改动 | 旧（v1） | 新（v2） |
|---|---|---|
| 字段名大小写 | `ecu_type`, `interface`, `connected_device`, `connector`, `index` | `ECU_Type`, `Interface`, `Device_Type`, `Connector`, `Index` |
| `connected_device` 重命名 | `connected_device` | `Device_Type` |
| Index 字段约束 | 要求填具体值 | "Index 字段值统一填空字符串 `\"\"`，本版本不参与评估" |

实现期由实现者基于 `prompts/v1/prompt.md` 全文做 search-replace + 加一句关于 Index 的说明，得到 `prompts/v2/prompt.md`。

### 6.2 `prompts/v2/meta.yaml`

```yaml
name: v2
date: 2026-05-19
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
```

### 6.3 `l2_tester/analyzer.py` 改动

`_validate_json_structure`（**JSON 结构校验函数**）里 1 行：

```python
# 旧
required_fields = ['ecu_type', 'interface', 'connected_device', 'connector', 'index']
# 新
required_fields = ['ECU_Type', 'Interface', 'Device_Type', 'Connector', 'Index']
```

**仅这一行改动**。其它（API 调用、JSON 提取、save_results）零改动。

**向后兼容性放弃**：v1 跑出来的旧 `result/results_v1_*.json` 在新校验下会全部失败 —— 不修补，因为本次目的就是切换字段命名。如需复跑 v1 旧文件，可临时切回上一个 commit。

---

## 7. 验收脚本

Spec A 完成后必须全部 pass：

### 7.1 真值加载

```bash
python -m ground_truth.loader
ls ground_truth/truth/ | wc -l   # 期望 = pdf_processor/archived/ 下 PNG 数量
```

### 7.2 任取一张 truth JSON 结构对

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

### 7.3 v2 批量跑通

```bash
python -m l2_tester.runner --prompt v2
# 期望末尾出现：完整结果: result/results_v2_<ts>.json
# 注：失败图数不影响 Spec A 验收，只要流程跑完
```

### 7.4 评估器端到端

```bash
python -m evaluator.scorer
# 期望末尾打印：[evaluator] v2 | images=19 | P=... R=... F1=... | full: result/eval_v2_<ts>.json
```

### 7.5 评估输出结构对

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

### 7.6 错误样本

手造一个 truth-pred 不一致的 case（去掉真值一条、加一条假的、改一个 Device_Type），评估器要在 `missing / extra / field_mismatches` 各报至少一条。

```bash
# 步骤示例（假设挑 image = 1_xxx.png）：
# 1. mkdir /tmp/mock_truth /tmp/mock_pred
# 2. cp ground_truth/truth/1_xxx.json /tmp/mock_truth/1_xxx.json   # 真值文件名必须与图 stem 一致
# 3. 手工编辑 /tmp/mock_truth/1_xxx.json，删 1 条（造 missing）、改某条 Device_Type（造 field mismatch）
# 4. 从 result/results_v2_<ts>.json 抽出 image=1_xxx.png 的那条 record，写入 /tmp/mock_pred/results_mock.json
#    并手工加一条假记录（造 extra）
# 5. python -m evaluator.scorer /tmp/mock_pred/results_mock.json --truth-dir /tmp/mock_truth/
# 6. 检查输出 eval_*.json 的 missing / extra / field_mismatches 各 ≥ 1 条
```

---

## 8. 风险与回退

- **风险 1**：用户手工标注 Excel 时 Connector 写错（如 `X305_3_4` 误打成 `X305_34`）—— 评估器会无情判 FN+FP。**缓解**：本 spec 不做拼写纠正；Spec B 前端会高亮这种"看起来很像"的对，方便人工修正真值。
- **风险 2**：prompt v2 改字段名后模型输出格式不稳定（如同时混用大小写）—— `_validate_json_structure` 在 structure_valid 阶段就会拒绝，runner 报失败。**缓解**：prompt v2 实现期加测一张图，确保格式稳定再进 14 验收。
- **风险 3**：Excel 单元格不可见字符（如全角空格、不间断空格 `\xa0`）`norm()` 没覆盖到 —— 实测后再补；本 spec 不预先支持。
- **回退**：Spec A 全部改动在独立 git 分支或 commit 序列上，任意一步失败可 `git reset --hard` 回到 spec 开始前。

---

## 9. 不变量（Spec A 边界）

以下事项**本 spec 明确不动**，留给 Spec B 或后续：

- `l2_tester/analyzer.py` 除字段名常量外其它逻辑（API 调用、JSON 提取、stream 模式、timeout、save_results）零改动
- `l2_tester/runner.py`、`l2_tester/api_client.py`、`l2_tester/profile_time.py` 完全不动
- `prompts/v1/` 保留不动（历史可复现）
- `analysis/` 三个模块（summarizer / visualizer / json_to_dsv）完全不动
- `config/settings.py` 完全不动
- `main.py` 不加 --eval 阶段（推到 Spec B）
- 前端、LLM 提议器、多轮调度全部推到 Spec B
