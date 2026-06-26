# Module-Level Confidence (v1) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 给 DCU Extract 流水线的每个 ECU 模块（DCU / HEU/FC / HEU/RC / PuMu / MD90 / IWS）算两个置信度指标（precision 不带漏检、strict 带漏检）,落地为 `confidence/baseline.json`,通过 `GET /confidence` 端点暴露给客户。

**Architecture:**
- 新增独立纯算子包 `dcu_wiring_extract/confidence/`(state + calculator + aggregate CLI)
- 扩展 `compare_to_truth.py` 加 `per_ecu` 聚合字段（纯加字段,不破坏现有 caller）
- 现有单文件 router `dcu_extract_api/routes.py` 加 `GET /confidence` endpoint
- baseline.json 入 git,版本随 commit

**Tech Stack:** Python 3.11 (`/home/chenxinyu/cl/.venv/bin/python`),pytest, FastAPI + TestClient, fakeredis,dataclass + stdlib JSON。

**Spec:** `docs/superpowers/specs/2026-06-24-module-confidence-design.md`

---

## File Structure

| 文件 | 操作 | 责任 |
|---|---|---|
| `dcu_wiring_extract/pipeline/eval/compare_to_truth.py` | Modify | 加 `per_ecu` 全局聚合字段到 return dict |
| `dcu_wiring_extract/pipeline/tests/test_compare_per_ecu.py` | Create | 单测 per_ecu 字段 |
| `dcu_wiring_extract/confidence/__init__.py` | Create | 包标记 |
| `dcu_wiring_extract/confidence/state.py` | Create | `EcuConfidence` + `ConfidenceState` dataclass + save/load |
| `dcu_wiring_extract/confidence/calculator.py` | Create | `CompareResult` dataclass + `compute()` 纯函数 |
| `dcu_wiring_extract/confidence/aggregate.py` | Create | CLI 入口 + adapter（compare → CompareResult → compute → save） |
| `dcu_wiring_extract/confidence/baseline.json` | Create (by Task 4) | 落盘产物,入 git |
| `dcu_wiring_extract/confidence/tests/__init__.py` | Create | 测试包标记 |
| `dcu_wiring_extract/confidence/tests/test_state.py` | Create | save/load round-trip |
| `dcu_wiring_extract/confidence/tests/test_calculator.py` | Create | compute 单测（覆盖所有桶决策） |
| `dcu_extract_api/routes.py` | Modify | 加 `GET /confidence` endpoint |
| `dcu_extract_api/tests/integration/test_confidence_endpoint.py` | Create | 200/503 API 测试 |
| `docs/dcu_extract_api_client_guide.md` | Modify | 加 §`GET /confidence` 章节 |

---

## Task 1: 扩展 compare_to_truth.py 加 per_ecu 字段

**Files:**
- Modify: `dcu_wiring_extract/pipeline/eval/compare_to_truth.py`（在 `compare()` 内部循环里加累加 + return 加字段）
- Create: `dcu_wiring_extract/pipeline/tests/test_compare_per_ecu.py`

**Rationale:** 现有 `compare()` 返回 `totals` / `per_pdf` / `per_rule` 都没有按 ECU 维度的桶计数。在已有的双层循环里加一行累加即可,纯加字段,不影响任何现有 caller。

- [ ] **Step 1: 写失败的测试**

Create `dcu_wiring_extract/pipeline/tests/test_compare_per_ecu.py`:

```python
"""compare() 增量字段 per_ecu: ECU 维度的桶聚合（全局,跨所有 PDF）。"""
from pathlib import Path
import pytest
from dcu_wiring_extract.pipeline.eval.compare_to_truth import compare


RUN_DIR = Path("/home/chenxinyu/cl/dcu_wiring_extract/out/run_20260622_080453_reliab32")
GT_DIR = Path("/home/chenxinyu/cl/dcu_wiring_extract/pdf/gt")


@pytest.mark.skipif(not RUN_DIR.exists(), reason="baseline run not present")
def test_compare_returns_per_ecu_bucket_counts():
    raw = compare(pipeline_dir=RUN_DIR, truth_dir=GT_DIR)
    assert "per_ecu" in raw, f"missing per_ecu in compare return: {list(raw.keys())}"
    per_ecu = raw["per_ecu"]
    assert isinstance(per_ecu, dict) and len(per_ecu) > 0

    # DCU 必出现
    assert "DCU" in per_ecu, f"DCU missing from per_ecu: {list(per_ecu.keys())}"

    # HEU 必拆 FC/RC
    assert "HEU/FC" in per_ecu, f"HEU/FC missing: {list(per_ecu.keys())}"
    assert "HEU/RC" in per_ecu, f"HEU/RC missing: {list(per_ecu.keys())}"

    # 每个 ECU 必有完整 5 桶 key
    expected_buckets = {"match", "diff_value", "test_missed", "test_extra", "both_empty"}
    for ecu_id, buckets in per_ecu.items():
        assert set(buckets.keys()) == expected_buckets, \
            f"{ecu_id} buckets={list(buckets.keys())}"
        for bk, cnt in buckets.items():
            assert isinstance(cnt, int) and cnt >= 0, f"{ecu_id}/{bk}={cnt}"


@pytest.mark.skipif(not RUN_DIR.exists(), reason="baseline run not present")
def test_per_ecu_sum_matches_totals():
    """全 ECU 各桶求和 = 全局 totals 各桶 — 防止双计/漏计。"""
    raw = compare(pipeline_dir=RUN_DIR, truth_dir=GT_DIR)
    for bucket in ("match", "diff_value", "test_missed", "test_extra", "both_empty"):
        per_ecu_sum = sum(b[bucket] for b in raw["per_ecu"].values())
        assert per_ecu_sum == raw["totals"][bucket], \
            f"bucket={bucket} per_ecu_sum={per_ecu_sum} totals={raw['totals'][bucket]}"
```

- [ ] **Step 2: 跑测试验证它 fail**

```bash
cd /home/chenxinyu/cl
.venv/bin/python -m pytest dcu_wiring_extract/pipeline/tests/test_compare_per_ecu.py -v
```

Expected: FAIL with `KeyError: 'per_ecu'` or `AssertionError: missing per_ecu`

- [ ] **Step 3: 在 compare_to_truth.py 实现 per_ecu 累加**

打开 `dcu_wiring_extract/pipeline/eval/compare_to_truth.py`,找 `compare(pipeline_dir, truth_dir)` 函数（line ~175）。

**3a.** 在 `compare()` 函数顶部、与 `totals` / `per_pdf` 初始化并列处加：

```python
from collections import defaultdict
# ...（已有 totals / per_pdf 等初始化）
per_ecu: dict[str, dict[str, int]] = defaultdict(
    lambda: {"match": 0, "diff_value": 0, "test_missed": 0,
             "test_extra": 0, "both_empty": 0}
)
```

**3b.** 在已有的 bucket 决策循环里（line ~203 `for key in all_keys`,line ~247 `totals[bucket] += 1` 那段附近）加：

```python
# 已有：
# totals[bucket] += 1
# per_pdf[pdf_stem][bucket] += 1
# 紧邻这两行下方加（key 是 (ecu_kw, side, conn_norm) tuple，见 _canon_key line 53）：
ecu_kw, side, _ = key
ecu_id = f"{ecu_kw}/{side}" if side else ecu_kw
per_ecu[ecu_id][bucket] += 1
```

**3c.** 在 `compare()` return dict 里加字段（line ~266-281）:

```python
return {
    # ... 现有所有字段保持不变 ...
    "per_ecu": {k: dict(v) for k, v in per_ecu.items()},  # 解 defaultdict
}
```

- [ ] **Step 4: 跑测试验证 pass**

```bash
cd /home/chenxinyu/cl
.venv/bin/python -m pytest dcu_wiring_extract/pipeline/tests/test_compare_per_ecu.py -v
```

Expected: 2 passed

- [ ] **Step 5: 跑现有 compare 相关测试,确保没破坏 caller**

```bash
cd /home/chenxinyu/cl
.venv/bin/python -m pytest dcu_wiring_extract/pipeline/tests/ -v -k "compare or eval"
```

Expected: 全 pass（per_ecu 是纯加字段,现有测试不读它）

- [ ] **Step 6: Commit**

```bash
cd /home/chenxinyu/cl
git add dcu_wiring_extract/pipeline/eval/compare_to_truth.py \
        dcu_wiring_extract/pipeline/tests/test_compare_per_ecu.py
git commit -m "eval: 加 per_ecu 字段到 compare() 返回，按 ECU 维度统计桶计数"
```

---

## Task 2: state.py + 单测

**Files:**
- Create: `dcu_wiring_extract/confidence/__init__.py`
- Create: `dcu_wiring_extract/confidence/state.py`
- Create: `dcu_wiring_extract/confidence/tests/__init__.py`
- Create: `dcu_wiring_extract/confidence/tests/test_state.py`

- [ ] **Step 1: 创建包标记文件**

```bash
mkdir -p /home/chenxinyu/cl/dcu_wiring_extract/confidence/tests
touch /home/chenxinyu/cl/dcu_wiring_extract/confidence/__init__.py
touch /home/chenxinyu/cl/dcu_wiring_extract/confidence/tests/__init__.py
```

- [ ] **Step 2: 写失败的测试**

Create `dcu_wiring_extract/confidence/tests/test_state.py`:

```python
"""ConfidenceState save/load round-trip + 字段语义。"""
import json
from pathlib import Path
from dcu_wiring_extract.confidence.state import (
    ConfidenceState,
    EcuConfidence,
)


def _sample_state() -> ConfidenceState:
    return ConfidenceState(
        schema_version="1",
        baseline_run_id="20260622_080453_reliab32",
        n_pdfs=2,
        pdf_stems=["1_a", "2_b"],
        generated_at="2026-06-24T00:00:00",
        ecu_confidence=[
            EcuConfidence(ecu="DCU", match=10, diff=2, missed=1,
                          precision=0.833, strict=0.769, n_samples=13),
            EcuConfidence(ecu="HEU/FC", match=5, diff=0, missed=0,
                          precision=1.0, strict=1.0, n_samples=5),
        ],
    )


def test_save_load_roundtrip(tmp_path: Path):
    src = _sample_state()
    out = tmp_path / "baseline.json"
    src.save(out)
    loaded = ConfidenceState.load(out)
    assert loaded == src


def test_save_writes_valid_json(tmp_path: Path):
    src = _sample_state()
    out = tmp_path / "baseline.json"
    src.save(out)
    raw = json.loads(out.read_text())
    assert raw["schema_version"] == "1"
    assert raw["n_pdfs"] == 2
    assert raw["baseline_run_id"] == "20260622_080453_reliab32"
    assert len(raw["ecu_confidence"]) == 2
    dcu = next(e for e in raw["ecu_confidence"] if e["ecu"] == "DCU")
    assert dcu["match"] == 10 and dcu["n_samples"] == 13


def test_load_missing_file_raises(tmp_path: Path):
    import pytest
    with pytest.raises(FileNotFoundError):
        ConfidenceState.load(tmp_path / "nope.json")
```

- [ ] **Step 3: 跑测试验证 fail**

```bash
cd /home/chenxinyu/cl
.venv/bin/python -m pytest dcu_wiring_extract/confidence/tests/test_state.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'dcu_wiring_extract.confidence.state'`

- [ ] **Step 4: 写实现 `state.py`**

Create `dcu_wiring_extract/confidence/state.py`:

```python
"""ConfidenceState — module-level confidence baseline storage.

Pure dataclass + JSON save/load. No I/O during construction.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class EcuConfidence:
    ecu: str            # "DCU" / "HEU/FC" / "HEU/RC" / "PuMu" / "MD90" / "IWS"
    match: int          # bucket=match 累计
    diff: int           # bucket=diff_value 累计
    missed: int         # bucket=test_missed 累计
    precision: float    # match / (match + diff)
    strict: float       # match / (match + diff + missed)
    n_samples: int      # = match + diff + missed


@dataclass(frozen=True)
class ConfidenceState:
    schema_version: str
    baseline_run_id: str
    n_pdfs: int
    pdf_stems: list[str]
    generated_at: str
    ecu_confidence: list[EcuConfidence]

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": self.schema_version,
            "baseline_run_id": self.baseline_run_id,
            "n_pdfs": self.n_pdfs,
            "pdf_stems": list(self.pdf_stems),
            "generated_at": self.generated_at,
            "ecu_confidence": [asdict(e) for e in self.ecu_confidence],
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))

    @classmethod
    def load(cls, path: Path) -> "ConfidenceState":
        raw = json.loads(Path(path).read_text())
        return cls(
            schema_version=raw["schema_version"],
            baseline_run_id=raw["baseline_run_id"],
            n_pdfs=raw["n_pdfs"],
            pdf_stems=list(raw["pdf_stems"]),
            generated_at=raw["generated_at"],
            ecu_confidence=[EcuConfidence(**e) for e in raw["ecu_confidence"]],
        )
```

- [ ] **Step 5: 跑测试验证 pass**

```bash
cd /home/chenxinyu/cl
.venv/bin/python -m pytest dcu_wiring_extract/confidence/tests/test_state.py -v
```

Expected: 3 passed

- [ ] **Step 6: Commit**

```bash
cd /home/chenxinyu/cl
git add dcu_wiring_extract/confidence/__init__.py \
        dcu_wiring_extract/confidence/state.py \
        dcu_wiring_extract/confidence/tests/__init__.py \
        dcu_wiring_extract/confidence/tests/test_state.py
git commit -m "confidence: 加 ConfidenceState/EcuConfidence dataclass 和 save/load"
```

---

## Task 3: calculator.py + 单测

**Files:**
- Create: `dcu_wiring_extract/confidence/calculator.py`
- Create: `dcu_wiring_extract/confidence/tests/test_calculator.py`

- [ ] **Step 1: 写失败的测试**

Create `dcu_wiring_extract/confidence/tests/test_calculator.py`:

```python
"""calculator.compute — 桶决策 + ECU 跨 PDF 累加 + 异常分支。"""
from dcu_wiring_extract.confidence.calculator import (
    CompareResult,
    compute,
)


def _make(per_ecu: dict, stem: str = "x") -> CompareResult:
    full = {}
    for ecu, partial in per_ecu.items():
        full[ecu] = {"match": 0, "diff_value": 0, "test_missed": 0,
                     "test_extra": 0, "both_empty": 0}
        full[ecu].update(partial)
    return CompareResult(pdf_stem=stem, per_ecu=full)


def test_basic_precision_and_strict():
    crs = [_make({"DCU": {"match": 9, "diff_value": 1, "test_missed": 0}})]
    state = compute(crs, baseline_run_id="r1", pdf_stems=["x"], generated_at="t")
    dcu = next(e for e in state.ecu_confidence if e.ecu == "DCU")
    assert dcu.match == 9 and dcu.diff == 1 and dcu.missed == 0
    assert dcu.precision == 0.9 and dcu.strict == 0.9
    assert dcu.n_samples == 10


def test_strict_drops_with_missed():
    crs = [_make({"DCU": {"match": 9, "diff_value": 1, "test_missed": 5}})]
    state = compute(crs, baseline_run_id="r1", pdf_stems=["x"], generated_at="t")
    dcu = next(e for e in state.ecu_confidence if e.ecu == "DCU")
    assert dcu.precision == 0.9
    assert dcu.strict == 0.6  # 9 / (9+1+5)
    assert dcu.n_samples == 15


def test_extra_and_both_empty_excluded_from_denoms():
    crs = [_make({"DCU": {"match": 10, "diff_value": 0, "test_missed": 0,
                          "test_extra": 99, "both_empty": 77}})]
    state = compute(crs, baseline_run_id="r1", pdf_stems=["x"], generated_at="t")
    dcu = next(e for e in state.ecu_confidence if e.ecu == "DCU")
    assert dcu.precision == 1.0 and dcu.strict == 1.0
    assert dcu.n_samples == 10  # extra/both_empty 不进 denom


def test_empty_input_returns_empty_list():
    state = compute([], baseline_run_id="r1", pdf_stems=[], generated_at="t")
    assert state.ecu_confidence == []
    assert state.n_pdfs == 0


def test_ecu_with_zero_samples_is_dropped():
    """全 0 桶（GT 无样本）→ 不入 list（避免噪音）。"""
    crs = [_make({"DCU": {"match": 5, "diff_value": 1, "test_missed": 0},
                  "PuMu": {"match": 0, "diff_value": 0, "test_missed": 0,
                           "test_extra": 3, "both_empty": 2}})]
    state = compute(crs, baseline_run_id="r1", pdf_stems=["x"], generated_at="t")
    ecus = {e.ecu for e in state.ecu_confidence}
    assert "DCU" in ecus
    assert "PuMu" not in ecus


def test_all_missed_keeps_ecu_with_zero_scores():
    """全 missed: precision=0.0, strict=0.0, 仍入列表（让客户看到 strict=0 警示）。"""
    crs = [_make({"DCU": {"match": 0, "diff_value": 0, "test_missed": 7}})]
    state = compute(crs, baseline_run_id="r1", pdf_stems=["x"], generated_at="t")
    dcu = next(e for e in state.ecu_confidence if e.ecu == "DCU")
    assert dcu.precision == 0.0
    assert dcu.strict == 0.0
    assert dcu.n_samples == 7


def test_cross_pdf_accumulation():
    """同一 ECU 横跨多个 PDF 应累加。"""
    crs = [
        _make({"DCU": {"match": 5, "diff_value": 1, "test_missed": 0}}, stem="a"),
        _make({"DCU": {"match": 3, "diff_value": 1, "test_missed": 1}}, stem="b"),
    ]
    state = compute(crs, baseline_run_id="r1",
                    pdf_stems=["a", "b"], generated_at="t")
    dcu = next(e for e in state.ecu_confidence if e.ecu == "DCU")
    assert dcu.match == 8 and dcu.diff == 2 and dcu.missed == 1
    assert dcu.n_samples == 11


def test_state_metadata_passed_through():
    state = compute([], baseline_run_id="run-42",
                    pdf_stems=["a", "b", "c"], generated_at="2026-06-24T00:00:00")
    assert state.schema_version == "1"
    assert state.baseline_run_id == "run-42"
    assert state.n_pdfs == 3
    assert state.pdf_stems == ["a", "b", "c"]
    assert state.generated_at == "2026-06-24T00:00:00"
```

- [ ] **Step 2: 跑测试验证 fail**

```bash
cd /home/chenxinyu/cl
.venv/bin/python -m pytest dcu_wiring_extract/confidence/tests/test_calculator.py -v
```

Expected: FAIL with `ModuleNotFoundError: No module named 'dcu_wiring_extract.confidence.calculator'`

- [ ] **Step 3: 写实现 `calculator.py`**

Create `dcu_wiring_extract/confidence/calculator.py`:

```python
"""compute() — pure function: per-PDF ECU bucket counts → ConfidenceState.

No I/O, no clock access (generated_at is passed in by caller).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from dcu_wiring_extract.confidence.state import (
    ConfidenceState,
    EcuConfidence,
)


@dataclass
class CompareResult:
    pdf_stem: str
    per_ecu: dict[str, dict[str, int]]  # ecu_id → bucket → count


def compute(
    per_pdf_compare: list[CompareResult],
    *,
    baseline_run_id: str,
    pdf_stems: list[str],
    generated_at: str,
) -> ConfidenceState:
    counters: dict[str, dict[str, int]] = defaultdict(
        lambda: {"match": 0, "diff": 0, "missed": 0}
    )
    for cr in per_pdf_compare:
        for ecu_id, buckets in cr.per_ecu.items():
            counters[ecu_id]["match"]  += buckets.get("match", 0)
            counters[ecu_id]["diff"]   += buckets.get("diff_value", 0)
            counters[ecu_id]["missed"] += buckets.get("test_missed", 0)

    ecu_list: list[EcuConfidence] = []
    for ecu_id in sorted(counters.keys()):
        c = counters[ecu_id]
        denom_p = c["match"] + c["diff"]
        denom_s = denom_p + c["missed"]
        if denom_s == 0:
            continue  # GT 无样本，跳过该 ECU
        precision = round(c["match"] / denom_p, 3) if denom_p else 0.0
        strict = round(c["match"] / denom_s, 3)
        ecu_list.append(EcuConfidence(
            ecu=ecu_id,
            match=c["match"], diff=c["diff"], missed=c["missed"],
            precision=precision, strict=strict, n_samples=denom_s,
        ))

    return ConfidenceState(
        schema_version="1",
        baseline_run_id=baseline_run_id,
        n_pdfs=len(pdf_stems),
        pdf_stems=list(pdf_stems),
        generated_at=generated_at,
        ecu_confidence=ecu_list,
    )
```

- [ ] **Step 4: 跑测试验证 pass**

```bash
cd /home/chenxinyu/cl
.venv/bin/python -m pytest dcu_wiring_extract/confidence/tests/test_calculator.py -v
```

Expected: 8 passed

- [ ] **Step 5: Commit**

```bash
cd /home/chenxinyu/cl
git add dcu_wiring_extract/confidence/calculator.py \
        dcu_wiring_extract/confidence/tests/test_calculator.py
git commit -m "confidence: 加 calculator.compute 纯函数，按 ECU 聚合算 precision/strict"
```

---

## Task 4: aggregate.py CLI + 跑一次产 baseline.json

**Files:**
- Create: `dcu_wiring_extract/confidence/aggregate.py`
- Create (by run): `dcu_wiring_extract/confidence/baseline.json`

- [ ] **Step 1: 写 aggregate.py**

Create `dcu_wiring_extract/confidence/aggregate.py`:

```python
"""CLI: scan latest pipeline run + GT → write baseline.json.

Usage:
    python -m dcu_wiring_extract.confidence.aggregate
    python -m dcu_wiring_extract.confidence.aggregate \
        --run dcu_wiring_extract/out/run_20260622_080453_reliab32 \
        --gt  dcu_wiring_extract/pdf/gt \
        --out dcu_wiring_extract/confidence/baseline.json
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

from dcu_wiring_extract.confidence.calculator import CompareResult, compute
from dcu_wiring_extract.pipeline.eval.compare_to_truth import compare


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT_ROOT = REPO_ROOT / "dcu_wiring_extract" / "out"
DEFAULT_GT = REPO_ROOT / "test" / "ground_truth" / "truth_table"
DEFAULT_BASELINE = REPO_ROOT / "dcu_wiring_extract" / "confidence" / "baseline.json"

log = logging.getLogger("confidence.aggregate")


def _latest_run(out_root: Path) -> Path:
    candidates = sorted(
        (p for p in out_root.glob("run_*") if p.is_dir()),
        key=lambda p: p.stat().st_mtime,
    )
    if not candidates:
        raise SystemExit(f"[confidence] no run_* dir under {out_root}")
    return candidates[-1]


def _print_table(state) -> None:
    print(f"[confidence] baseline_run_id = {state.baseline_run_id}")
    print(f"[confidence] n_pdfs = {state.n_pdfs}")
    print(f"{'ECU':<10} {'match':>6} {'diff':>5} {'missed':>7} "
          f"{'precision':>10} {'strict':>7} {'n_samples':>10}")
    for e in state.ecu_confidence:
        print(f"{e.ecu:<10} {e.match:>6} {e.diff:>5} {e.missed:>7} "
              f"{e.precision:>10.3f} {e.strict:>7.3f} {e.n_samples:>10}")


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    p = argparse.ArgumentParser()
    p.add_argument("--run", type=Path, default=None,
                   help="run dir; default = latest under dcu_wiring_extract/out/")
    p.add_argument("--gt", type=Path, default=DEFAULT_GT)
    p.add_argument("--out", type=Path, default=DEFAULT_BASELINE)
    args = p.parse_args(argv)

    run_dir = args.run if args.run else _latest_run(DEFAULT_OUT_ROOT)
    if not run_dir.exists():
        print(f"[confidence] run dir not found: {run_dir}", file=sys.stderr)
        return 2
    if not args.gt.exists():
        print(f"[confidence] gt dir not found: {args.gt}", file=sys.stderr)
        return 2

    raw = compare(pipeline_dir=run_dir, truth_dir=args.gt)
    if not raw.get("per_ecu"):
        print("[confidence] compare returned empty per_ecu, abort",
              file=sys.stderr)
        return 2

    pdf_stems = sorted(raw["per_pdf"].keys())
    cr = CompareResult(pdf_stem="ALL", per_ecu=raw["per_ecu"])
    state = compute(
        [cr],
        baseline_run_id=run_dir.name.removeprefix("run_"),
        pdf_stems=pdf_stems,
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
    )

    if not state.ecu_confidence:
        print("[confidence] no ECU passed denom_s>0 filter, abort baseline write",
              file=sys.stderr)
        return 2

    state.save(args.out)
    _print_table(state)
    # spec §3.3: 全 missed 的 ECU 显示 warning (strict==0 等价信号)
    for e in state.ecu_confidence:
        if e.strict == 0.0:
            log.warning(
                f"[confidence] ECU {e.ecu!r} strict=0.0 "
                f"(missed={e.missed}, match=0) — pipeline produced nothing"
            )
    print(f"[confidence] written: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 2: 跑 aggregate（首次生成 baseline.json）**

```bash
cd /home/chenxinyu/cl
.venv/bin/python -m dcu_wiring_extract.confidence.aggregate
```

Expected stdout（数字以实际为准）：

```
[confidence] baseline_run_id = 20260622_080453_reliab32
[confidence] n_pdfs = 11
ECU         match  diff  missed  precision  strict  n_samples
DCU           146    16       7      0.901   0.864        169
HEU/FC         78     4       2      0.951   0.929         84
... ...
[confidence] written: /home/chenxinyu/cl/dcu_wiring_extract/confidence/baseline.json
```

如有 ECU 缺失（如 IWS）→ 检查 spec §3.3 异常分支是否符合预期；如全部 ECU 都没出 → 看 compare per_ecu 是否真返了数据。

- [ ] **Step 3: 目检 baseline.json**

```bash
cd /home/chenxinyu/cl
.venv/bin/python -c "
import json, sys
d = json.load(open('dcu_wiring_extract/confidence/baseline.json'))
assert d['schema_version'] == '1'
assert d['n_pdfs'] > 0
for e in d['ecu_confidence']:
    assert 0.0 <= e['precision'] <= 1.0
    assert 0.0 <= e['strict'] <= 1.0
    assert e['n_samples'] > 0
print('OK ECUs:', [e['ecu'] for e in d['ecu_confidence']])
"
```

Expected: `OK ECUs: ['DCU', 'HEU/FC', 'HEU/RC', 'MD90', 'PuMu', ...]`

- [ ] **Step 4: Commit aggregate.py + baseline.json**

```bash
cd /home/chenxinyu/cl
git add dcu_wiring_extract/confidence/aggregate.py \
        dcu_wiring_extract/confidence/baseline.json
git commit -m "confidence: 加 aggregate CLI 入口 + 首次基线（run_20260622_080453_reliab32）"
```

---

## Task 5: GET /confidence 端点 + API 单测

**Files:**
- Modify: `dcu_extract_api/routes.py`
- Create: `dcu_extract_api/tests/integration/test_confidence_endpoint.py`

- [ ] **Step 1: 写失败的测试**

Create `dcu_extract_api/tests/integration/test_confidence_endpoint.py`:

```python
"""GET /confidence — 200 reads baseline.json, 503 if not present."""
import json
from pathlib import Path
from unittest.mock import patch

import fakeredis
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "u"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "o"))
    monkeypatch.setenv("DCU_REDIS_URL", "redis://fake")
    monkeypatch.setattr(
        "dcu_extract_api.job_runner.run_job", lambda *a, **kw: None
    )
    fake = fakeredis.FakeRedis(decode_responses=True)
    with patch(
        "dcu_extract_api.main.redis_pkg.Redis.from_url", return_value=fake
    ):
        from dcu_extract_api.main import create_app
        app = create_app()
        with TestClient(app) as c:
            yield c


def _write_sample_baseline(path: Path) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": "1",
        "baseline_run_id": "test-run",
        "n_pdfs": 1,
        "pdf_stems": ["1_x"],
        "generated_at": "2026-06-24T00:00:00",
        "ecu_confidence": [
            {"ecu": "DCU", "match": 9, "diff": 1, "missed": 0,
             "precision": 0.9, "strict": 0.9, "n_samples": 10}
        ],
    }
    path.write_text(json.dumps(payload, indent=2))
    return payload


def test_confidence_returns_baseline_when_present(app_client, tmp_path, monkeypatch):
    fake_baseline = tmp_path / "baseline.json"
    payload = _write_sample_baseline(fake_baseline)
    monkeypatch.setattr("dcu_extract_api.routes.BASELINE_PATH", fake_baseline)

    r = app_client.get("/confidence")
    assert r.status_code == 200
    assert r.json() == payload


def test_confidence_returns_503_when_missing(app_client, tmp_path, monkeypatch):
    missing = tmp_path / "nope.json"
    monkeypatch.setattr("dcu_extract_api.routes.BASELINE_PATH", missing)

    r = app_client.get("/confidence")
    assert r.status_code == 503
    assert "baseline" in r.json().get("detail", "").lower()
```

- [ ] **Step 2: 跑测试验证 fail**

```bash
cd /home/chenxinyu/cl
.venv/bin/python -m pytest \
    dcu_extract_api/tests/integration/test_confidence_endpoint.py -v
```

Expected: FAIL with 404（端点未注册）或 AttributeError on `dcu_extract_api.routes.BASELINE_PATH`

- [ ] **Step 3: 在 routes.py 加端点**

Open `/home/chenxinyu/cl/dcu_extract_api/routes.py`。

**3a.** 在文件顶部 imports 区域加（如已有 json / Path / HTTPException 跳过）:

```python
import json
from pathlib import Path
from fastapi import HTTPException  # 如已 import 跳过
```

**3b.** 在 `router = APIRouter()` 那行附近（line ~26 之后）加：

```python
BASELINE_PATH = Path(__file__).resolve().parent.parent \
    / "dcu_wiring_extract" / "confidence" / "baseline.json"
```

**3c.** 在文件任意 endpoint 注册区域加：

```python
@router.get("/confidence", response_model=None)
def get_confidence():
    """Return module-level confidence baseline as JSON.

    503 if baseline.json not yet generated (run aggregate CLI first).
    """
    if not BASELINE_PATH.exists():
        raise HTTPException(
            status_code=503,
            detail="confidence baseline not yet built",
        )
    return json.loads(BASELINE_PATH.read_text())
```

- [ ] **Step 4: 跑测试验证 pass**

```bash
cd /home/chenxinyu/cl
.venv/bin/python -m pytest \
    dcu_extract_api/tests/integration/test_confidence_endpoint.py -v
```

Expected: 2 passed

- [ ] **Step 5: 跑全套 API 测试,确保没破坏现有端点**

```bash
cd /home/chenxinyu/cl
.venv/bin/python -m pytest dcu_extract_api/tests/ -v
```

Expected: 全 pass（仅加端点，无现有路由改动）

- [ ] **Step 6: Commit**

```bash
cd /home/chenxinyu/cl
git add dcu_extract_api/routes.py \
        dcu_extract_api/tests/integration/test_confidence_endpoint.py
git commit -m "api: 加 GET /confidence 端点，返 baseline.json 或 503"
```

---

## Task 6: 客户端文档章节

**Files:**
- Modify: `docs/dcu_extract_api_client_guide.md`

- [ ] **Step 1: 在 client guide 文末加 GET /confidence 章节**

打开 `docs/dcu_extract_api_client_guide.md`,在文末加：

```markdown
## GET /confidence — 模块置信度基线

### 用途
返回每个 ECU 模块的输出置信度基线，用于客户判断该模块结果可信几成。

### 请求
```
GET /confidence
```

### 响应

`200 OK`:

```json
{
  "schema_version": "1",
  "baseline_run_id": "20260622_080453_reliab32",
  "n_pdfs": 11,
  "pdf_stems": ["1_...", "2_...", "..."],
  "generated_at": "2026-06-24T15:30:00+00:00",
  "ecu_confidence": [
    {
      "ecu": "DCU",
      "match": 146, "diff": 16, "missed": 7,
      "precision": 0.901, "strict": 0.864, "n_samples": 169
    }
  ]
}
```

`503 Service Unavailable`:
- baseline 尚未生成（后端首次部署或刚 clone）
- 不代表 ECU 不可用; 是后端缺基线产物

### 字段语义
| 字段 | 说明 |
|---|---|
| `ecu` | ECU 模块标识。HEU 拆 FC/RC。 |
| `match` | 预测对的条数 |
| `diff` | 预测错的条数(值不对) |
| `missed` | GT 有但预测漏检的条数 |
| `precision` | `match / (match + diff)` — **不带漏检** 的可信度 |
| `strict` | `match / (match + diff + missed)` — **带漏检** 的可信度 |
| `n_samples` | 总样本数 = `match + diff + missed` |

### 版本兼容
`schema_version` 用于跨版本迁移。v1 → v2 仅会 **加字段**，不会破坏现有 reader（符合 client guide 全局 forward-compat 契约）。请勿在解析时开启 strict 模式拒绝未知字段。

### 刷新频率
基线随后端 commit 刷新，不实时更新。如需最新一轮 run 的置信度，通知后端跑 `python -m dcu_wiring_extract.confidence.aggregate`。
```

- [ ] **Step 2: PDF 同步（若客户文档要随后端 release）**

```bash
cd /home/chenxinyu/cl
.venv/bin/python tools/md2pdf.py docs/dcu_extract_api_client_guide.md
```

Expected: 同目录生成 `dcu_extract_api_client_guide.pdf`

- [ ] **Step 3: Commit**

```bash
cd /home/chenxinyu/cl
git add docs/dcu_extract_api_client_guide.md docs/dcu_extract_api_client_guide.pdf
git commit -m "docs: client guide 加 GET /confidence 章节"
```

---

## Final Verification

- [ ] **Step 1: 全测试 sweep**

```bash
cd /home/chenxinyu/cl
.venv/bin/python -m pytest \
    dcu_wiring_extract/pipeline/tests/test_compare_per_ecu.py \
    dcu_wiring_extract/confidence/tests/ \
    dcu_extract_api/tests/integration/test_confidence_endpoint.py \
    -v
```

Expected: 全 pass

- [ ] **Step 2: 端到端摸一把 endpoint**

```bash
cd /home/chenxinyu/cl
# 启 API（独立窗口或 background）
.venv/bin/python -m uvicorn dcu_extract_api.main:app --port 9100 &
sleep 2
curl -s http://localhost:9100/confidence | .venv/bin/python -m json.tool | head -40
# 关掉
pkill -f "uvicorn.*9100"
```

Expected: 输出 baseline.json 的 JSON 内容，包含至少 DCU + HEU/FC + HEU/RC 三个 ECU 行。

- [ ] **Step 3: git log 确认 6 个 commit 都在**

```bash
cd /home/chenxinyu/cl
git log --oneline -8
```

Expected: 看到本 plan 的 6 个 commit 顶在最上方。
