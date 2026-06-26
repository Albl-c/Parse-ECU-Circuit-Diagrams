"""compute() — pure function: per-PDF ECU bucket counts → ConfidenceState.

No I/O, no clock access (generated_at is passed in by caller).
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from core.confidence.state import (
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
