# Module-Level Confidence (v1) — Design

- 日期：2026-06-24
- 分支：`feature/module-confidence`
- 状态：design,待 review 后进 writing-plans

## 1. 目标与范围

### 1.1 目标
为 DCU Extract 流水线的每个 ECU 模块（DCU / HEU/FC / HEU/RC / PuMu / MD90 / IWS）产出**两个置信度指标**,供 API 客户端在拿到 `/extract` 结果时,能判断该模块输出可信几成。

- `precision = match / (match + diff)` —— 不带漏检的可信度
- `strict    = match / (match + diff + missed)` —— 带漏检的可信度

两个指标都基于已有测试数据(最新一轮 `out/run_*` + `test/groundtruth/`)与 `compare_to_truth.py` 桶计数,**v1 一次性算出基线快照**,不实时算,不增量更新。

### 1.2 范围（v1）

**做**：
- 新增独立子包 `dcu_wiring_extract/confidence/`：纯算 + 落盘
- 新增 API 只读端点 `GET /confidence`：返当前基线 JSON
- 基线产物 `baseline.json` 入 git,版本 = commit hash

**不做**（v2 留口,见 §8）：
- 不做增量更新 / 不挂 CI / 不自动刷新基线
- 不动 `/extract` 响应、不内嵌置信度
- 不区分 pipeline 阶段、不区分 connector / pin 粒度
- 不算 `test_extra` 幻觉率

### 1.3 成功标准
- `python -m dcu_wiring_extract.confidence.aggregate` 一条命令能从 `out/run_20260622_080453_reliab32` 与 `test/groundtruth/` 算出 baseline.json
- 客户端 `curl /confidence` 拿到所有 ECU 模块的 precision / strict / 样本数
- 单测覆盖 calculator 纯函数所有边界 + API endpoint 的 200/503

## 2. 架构

### 2.1 文件布局
```
dcu_wiring_extract/
└── confidence/                   # 纯算 / 纯文件,零 web 依赖
    ├── __init__.py
    ├── state.py                  # ConfidenceState / EcuConfidence dataclass + save/load
    ├── calculator.py             # compute(per_pdf_compare) → ConfidenceState  (pure)
    ├── aggregate.py              # CLI: 扫 run_dir + gt_dir → 写 baseline.json
    └── baseline.json             # 落盘产物,入 git

dcu_extract_api/
└── routes/
    └── confidence.py             # GET /confidence: 读 baseline.json 原样回
```

### 2.2 数据流（v1 一次性）
```
out/<latest_run>/*.json   ┐
                          ├──→ aggregate.py ──→ calculator.compute()
test/groundtruth/*.json   ┘                            │
                                                       ▼
                                  dcu_wiring_extract/confidence/baseline.json
                                                       │
                                                       ▼
                                       GET /confidence ──→ 客户端
```

### 2.3 边界约束
- `confidence/` **不 import** `dcu_extract_api`——纯计算库,可 CLI 单跑、可单测
- `dcu_extract_api/routes/confidence.py` 只读 `baseline.json`,**无计算副作用**
- `calculator.compute()` 是**纯函数**,不取系统时间(`generated_at` 由 CLI 层传入),保证可重放
- `confidence/` 不修改 `compare_to_truth.py`,通过 adapter 层(aggregate.py)消费其输出

## 3. 数据模型

### 3.1 `state.py` —— dataclass

```python
@dataclass(frozen=True)
class EcuConfidence:
    ecu: str              # "DCU" / "HEU/FC" / "HEU/RC" / "PuMu" / "MD90" / "IWS"
    match: int            # bucket=match 累计
    diff: int             # bucket=diff_value 累计
    missed: int           # bucket=test_missed 累计
    precision: float      # match / (match + diff)         —— 不带漏检
    strict: float         # match / (match + diff + missed) —— 带漏检
    n_samples: int        # = match + diff + missed   (GT 侧应输出总数)

@dataclass(frozen=True)
class ConfidenceState:
    schema_version: str            # "1"
    baseline_run_id: str           # 如 "20260622_080453_reliab32"
    n_pdfs: int                    # 11
    pdf_stems: list[str]           # 11 个 PDF 的 stem 列表
    ecu_confidence: list[EcuConfidence]
    generated_at: str              # ISO 时间,外部传入

    def save(self, path: Path) -> None: ...
    @classmethod
    def load(cls, path: Path) -> "ConfidenceState": ...
```

**为什么存原始 match/diff/missed 三个计数,而不只是 ratio**：
- v2 增量更新就是三个数累加 → 比例必须能从原始数重算
- 客户看 precision=0.90 顺手能看 n_samples=169,判数据量

**ECU 标识规则**：沿用 eval triple key 的 `ecu_kw + side`，HEU 拆 FC/RC（与 `compare_to_truth.py` 一致），其他 side 为空就只写 ecu。

### 3.2 `baseline.json` schema

```json
{
  "schema_version": "1",
  "baseline_run_id": "20260622_080453_reliab32",
  "n_pdfs": 11,
  "pdf_stems": ["1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11", "..."],
  "generated_at": "2026-06-24T15:30:00",
  "ecu_confidence": [
    {
      "ecu": "DCU",
      "match": 146, "diff": 16, "missed": 7,
      "precision": 0.901, "strict": 0.864, "n_samples": 169
    },
    {
      "ecu": "HEU/FC",
      "match": 78, "diff": 4, "missed": 2,
      "precision": 0.951, "strict": 0.929, "n_samples": 84
    }
  ]
}
```

字段细节：
- `precision` / `strict` 浮点保留 3 位
- `n_samples` 是冗余字段(= match+diff+missed),给客户一眼看数据量
- 浮点数值非 NaN（异常 ECU 跳过,不入列表）

### 3.3 异常 ECU 行为

| 场景 | match | diff | missed | 行为 |
|---|:-:|:-:|:-:|---|
| GT 完全没该 ECU | 0 | 0 | 0 | 不入 `ecu_confidence` 列表（denom_s==0） |
| 全 match | >0 | 0 | 0 | precision = strict = 1.0,正常入 |
| 全 missed（管道一条没跑出来） | 0 | 0 | >0 | **precision = 0.0**,strict = 0.0,正常入 + log warning（让客户看到该 ECU 输出空,而非假装没事） |
| 有错有漏 | >0 | >0 | >0 | 正常算 |

## 4. 算法

### 4.1 calculator.compute（纯函数）

```python
def compute(
    per_pdf_compare: list[CompareResult],
    *,
    baseline_run_id: str,
    pdf_stems: list[str],
    generated_at: str,
) -> ConfidenceState:
    """聚合多 PDF compare 结果 → ConfidenceState,按 ECU 横跨所有 PDF 累加。"""
```

### 4.2 calculator 内部类型（与 compare_to_truth 解耦）

```python
@dataclass
class CompareResult:
    pdf_stem: str
    per_ecu: dict[str, dict[str, int]]   # ecu_id → bucket → count
```

`ecu_id` 形如 `"DCU"` / `"HEU/FC"` / `"HEU/RC"` / `"PuMu"` / `"MD90"` / `"IWS/FC"` 等(side 非空就拼 `/<side>`)。bucket key 是 `"match"` / `"diff_value"` / `"test_missed"` / `"test_extra"` / `"both_empty"` 这五个 string 之一。

calculator **不依赖** `compare_to_truth.py` 任何类型,单测可直接构造假 CompareResult。

### 4.3 聚合伪代码

```python
def compute(per_pdf_compare, *, baseline_run_id, pdf_stems, generated_at):
    counters = defaultdict(lambda: {"match": 0, "diff": 0, "missed": 0})
    for cr in per_pdf_compare:
        for ecu_id, buckets in cr.per_ecu.items():
            counters[ecu_id]["match"]  += buckets.get("match", 0)
            counters[ecu_id]["diff"]   += buckets.get("diff_value", 0)
            counters[ecu_id]["missed"] += buckets.get("test_missed", 0)
            # test_extra / both_empty 不计 —— 见 §4.4

    ecu_list = []
    for ecu, c in sorted(counters.items()):
        denom_p = c["match"] + c["diff"]
        denom_s = denom_p + c["missed"]
        if denom_s == 0:
            continue
        ecu_list.append(EcuConfidence(
            ecu=ecu,
            match=c["match"], diff=c["diff"], missed=c["missed"],
            precision=round(c["match"] / denom_p, 3) if denom_p else 0.0,
            strict=round(c["match"] / denom_s, 3),
            n_samples=denom_s,
        ))

    return ConfidenceState(
        schema_version="1",
        baseline_run_id=baseline_run_id,
        n_pdfs=len(pdf_stems),
        pdf_stems=pdf_stems,
        ecu_confidence=ecu_list,
        generated_at=generated_at,
    )
```

### 4.4 桶去留决策

| bucket | match | diff | missed | 理由 |
|---|:-:|:-:|:-:|---|
| `match` | ✓ |  |  | 预测对 |
| `diff_value` |  | ✓ |  | 预测错(值不对) |
| `test_missed` |  |  | ✓ | GT 有、预测没——strict 才扣 |
| `test_extra` | × | × | × | 预测有、GT 没——语义和 diff 不同,v1 保守不计,留 v2 的 hallucination_rate |
| `both_empty` | × | × | × | 两边都空,无信息量 |

### 4.5 calculator ↔ compare_to_truth adapter

**现实修正**（writing-plans 阶段核实）：

- `compare(pipeline_dir, truth_dir)` 接的是 **两个目录路径**,不是 dict
- 返回值**没有 `rows` 字段**,只有 `totals` / `per_pdf` / `per_rule` 等聚合和几个明细列表
- 现有聚合**没有 per-ECU 维度**

**采用方案**：动 `compare_to_truth.py` **加一个 `per_ecu` 累加字段**（纯加字段,不动现有 caller）：

```python
# compare_to_truth.py 内部已有循环里再加一行累加：
per_ecu = defaultdict(lambda: {"match":0,"diff_value":0,"test_missed":0,
                               "test_extra":0,"both_empty":0})
# ... 现有循环里：
ecu_id = (ecu_kw + "/" + side) if side else ecu_kw  # "DCU" / "HEU/FC" 等
per_ecu[ecu_id][bucket] += 1
# 返回 dict 加 "per_ecu": dict(per_ecu)
```

CompareResult 简化（不再走 row-level adapter）：

```python
@dataclass
class CompareResult:
    pdf_stem: str
    per_ecu: dict[str, dict[str, int]]   # ecu_id → bucket → count
```

aggregate.py adapter:

```python
def build_compare_results(run_dir: Path, gt_dir: Path) -> list[CompareResult]:
    # compare() 本身就跑整个 run_dir,一次返回所有 PDF 聚合
    # 但当前 compare 只返聚合后 totals,不返 per-pdf 的 per_ecu
    # 实施时再加 per_pdf_per_ecu 字段（也是纯加字段）
    raw = compare(pipeline_dir=run_dir, truth_dir=gt_dir)
    return [CompareResult(pdf_stem=stem, per_ecu=per_ecu)
            for stem, per_ecu in raw["per_pdf_per_ecu"].items()]
```

calculator 内部循环相应简化为 `for ecu_id, buckets in cr.per_ecu.items()` 直接读 5 个 bucket 计数。

### 4.6 失败模式

| 情形 | 行为 |
|---|---|
| `run_dir` 为空 / 不存在 | aggregate 报错退出（exit 2）,不写空 baseline |
| 某 PDF 找不到对应 GT | log warning,跳过该 PDF |
| 某 PDF compare 抛异常 | log error,跳过该 PDF |
| 全部 PDF 都跳过(rows=0) | aggregate 报错退出,不写 baseline |

## 5. CLI 入口（aggregate.py）

### 5.1 用法

```bash
# 默认：扫 dcu_wiring_extract/out/ 最新 run + dcu_wiring_extract/pdf/gt/ → 写默认 baseline.json
python -m dcu_wiring_extract.confidence.aggregate

# 显式指定
python -m dcu_wiring_extract.confidence.aggregate \
    --run dcu_wiring_extract/out/run_20260622_080453_reliab32 \
    --gt  dcu_wiring_extract/pdf/gt \
    --out dcu_wiring_extract/confidence/baseline.json
```

**stem ↔ index 对齐**：pipeline 输出 `<index>_<pdfname>.json`,GT 是 `<index>.json`。aggregate 用 `re.match(r"^(\d+)_", filename)` 抽 index 做对齐;`pdf_stem` 取完整 `<index>_<pdfname>` 写入 `pdf_stems` 列表(给客户审计),join 时按 index 配对。

### 5.2 行为

1. 不传 `--run` → 自动取 `out/` 下 mtime 最新的 `run_*` 目录（沿用现有 e2e 习惯）
2. 调 `build_compare_results(run_dir, gt_dir)`
3. 调 `calculator.compute(...)`,`generated_at = datetime.now(UTC).isoformat()`（CLI 层取时间）
4. `state.save(out_path)` 写 JSON
5. stdout 打印人读表：

```
[confidence] baseline_run_id = 20260622_080453_reliab32
[confidence] n_pdfs = 11
ECU         match  diff  missed  precision  strict  n_samples
DCU           146    16       7      0.901   0.864        169
HEU/FC         78     4       2      0.951   0.929         84
HEU/RC         75     5       2      0.938   0.915         82
PuMu           49     5       2      0.907   0.875         56
MD90           36     1       1      0.973   0.947         38
IWS            20     3       1      0.870   0.833         24
[confidence] written: dcu_wiring_extract/confidence/baseline.json
```

格式化用 stdlib,不引新依赖。

### 5.3 何时跑
人工——出新一轮 run、想刷基线时手动跑一次,提 commit。v1 不挂任何自动 hook。

## 6. API 端点

### 6.1 `GET /confidence`

现有 API 是单文件 `dcu_extract_api/routes.py`,沿用同一文件、同一 router,加 endpoint:

```python
# 在 dcu_extract_api/routes.py 加：
import json
from pathlib import Path
from fastapi import HTTPException

BASELINE_PATH = Path(__file__).resolve().parent.parent \
    / "dcu_wiring_extract/confidence/baseline.json"

@router.get("/confidence", response_model=None)
def get_confidence():
    if not BASELINE_PATH.exists():
        raise HTTPException(503, "confidence baseline not yet built")
    return json.loads(BASELINE_PATH.read_text())
```

无需改 `main.py`——`router` 已经被 include。

### 6.2 行为

| 状态 | 何时 |
|---|---|
| 200 | 正常返 baseline.json 内容 |
| 503 | baseline.json 不存在（仓库刚 clone 还没跑过 aggregate） |

- 无认证、无缓存头、无版本协商
- 响应体 = baseline.json 原样,不包 envelope
- `response_model=None` 显式声明,避开 FastAPI 兜底校验

### 6.3 客户端调用示例

```bash
curl http://api-host/confidence | jq '.ecu_confidence[] | {ecu, precision, strict}'
```

```python
import httpx
r = httpx.get("http://api-host/confidence").json()
dcu_strict = next(e for e in r["ecu_confidence"] if e["ecu"] == "DCU")["strict"]
```

文档侧加一节进 `docs/dcu_extract_api_client_guide.md`：
- 调一次拿一次（无缓存,但内容只随基线 commit 换）
- 字段语义、`schema_version` 升级策略（v1→v2 增字段不破坏现有 reader,符合 [[project_dcu_extract_api]] forward-compat 契约）
- 503 含义 = 后端还没产出基线,不等于 ECU 不可用

## 7. 测试

### 7.1 单元（pure,快）
- `tests/confidence/test_calculator.py`
  - 构造 CompareResult 列表,验 precision/strict 计算正确
  - 空输入 → 空 ECU 列表
  - 某 ECU 三桶全 0（GT 无样本）→ 跳过,不入列表
  - 某 ECU 只有 missed（全漏检）→ precision=0.0,strict=0.0,**仍入**列表（§3.3）
  - 某 ECU 只有 match → precision=strict=1.0
  - `test_extra` / `both_empty` 不进任何分母
  - 跨 PDF 同一 ECU 累加正确
- `tests/confidence/test_state.py`
  - save → load round-trip 字段不变
  - schema_version="1" 落盘可读

### 7.2 集成（实数据,慢,可选）
- `tests/confidence/test_aggregate_integration.py`
  - 指向 `out/run_20260622_080453_reliab32` 真跑一次
  - 验产物字段齐、ECU 数 ≥ 5、所有 ratio ∈ [0, 1]
  - 标 `@pytest.mark.slow`,CI 默认不跑

### 7.3 API（FastAPI TestClient,快）
- `dcu_extract_api/tests/integration/test_confidence_endpoint.py`
  - 复用现有 `app_client` fixture 模式（monkeypatch env + fakeredis + TestClient）
  - 写临时 baseline.json,monkeypatch `BASELINE_PATH` → GET /confidence 返 200 + 内容相等
  - 删 baseline → 503

## 8. v2 留口（不实现,仅证明 v1 不挡路）

| v2 需求 | v1 已留口 |
|---|---|
| 每次 `/extract` 完成自动累加 baseline | calculator 是纯函数 + state 存原始计数,加 `update.py: state += new_counts` 即可 |
| `POST /confidence/update` trigger | 在 `routes/confidence.py` 同文件加路由,不动 GET |
| 改 `aggregate.py` 接增量输入 | calculator 签名不动,只动 aggregate 的 build 阶段 |
| `test_extra` 幻觉率 | EcuConfidence 加 `extra` 字段 + `hallucination_rate`,schema_version → "2"; v1 reader 见多字段不破坏 |

## 9. v1 不做（边界明示,避免误解）
- 不做 `POST /confidence/update`
- 不做增量累加（`state += counts`）
- 不挂 CI / 自动 hook
- 不内嵌进 `/extract` 响应
- 不区分 pipeline 阶段
- 不区分 connector / pin 粒度
- 不算 `test_extra` 幻觉率

## 10. 实施顺序（给 writing-plans 的提示）

1. `state.py` + 单测
2. `calculator.py` + 单测（含 §4.4 桶决策的边界）
3. `aggregate.py` + adapter（含 build_compare_results）
4. CLI 跑一次,产出 baseline.json,目检
5. `routes/confidence.py` + API 单测
6. `main.py` 注册路由
7. 客户端文档 + commit baseline.json
