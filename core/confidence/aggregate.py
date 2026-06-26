"""CLI: scan latest pipeline run + GT → write baseline.json.

Usage:
    python -m core.confidence.aggregate
    python -m core.confidence.aggregate \
        --run core/out/run_20260622_080453_reliab32 \
        --gt  core/pdf/gt \
        --out core/confidence/baseline.json
"""
from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime, timezone
from pathlib import Path

from core.confidence.calculator import CompareResult, compute
from core.pipeline.eval.compare_to_truth import compare


REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT_ROOT = REPO_ROOT / "data" / "outputs" / "out"
DEFAULT_GT = REPO_ROOT / "data" / "inputs" / "pdf" / "gt"
DEFAULT_BASELINE = REPO_ROOT / "core" / "confidence" / "baseline.json"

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
                   help="run dir; default = latest under core/out/")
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
