"""Compare pipeline JSON outputs with ground-truth truth_table JSONs."""
from __future__ import annotations

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path


_NORM_RE = re.compile(r"[\s,()（）\-]+")


def _norm(s) -> str:
    return _NORM_RE.sub("", str(s or "").lower())


# ECU coarse keywords (mirrors out/batch6_run/reconcile.py).
ECU_NORM_KEYS = ["DCU", "HEU", "PuMu", "UP", "IWS"]


def _ecu_kw(s: str) -> str:
    """Coarse ECU keyword (DCU/HEU/PuMu/UP/IWS); fallback to normalized text
    so unknown ECUs still group consistently across pipeline and GT."""
    s = (s or "").strip()
    for k in ECU_NORM_KEYS:
        if k.lower() in s.lower():
            return k
    return _norm(s)


# Sub-frame side: HEU/IWS split into FC/RC. GT may also use bare digits
# ("HEU CM 1"/"2") → 1↔FC, 2↔RC (observed across batch6 sheets).
_SIDE_DIGIT_MAP = {"1": "FC", "2": "RC"}


def _ecu_side(s: str) -> str:
    s = (s or "").strip()
    m = re.search(r"\(\s*(FC|RC)\s*\)", s, re.IGNORECASE)
    if m:
        return m.group(1).upper()
    m = re.search(r"\b(FC|RC)\b", s, re.IGNORECASE)
    if m:
        return m.group(1).upper()
    m = re.search(r"\b([12])\b", s)
    if m:
        return _SIDE_DIGIT_MAP[m.group(1)]
    return ""


def _row_key(ecu_type: str, connector: str) -> tuple[str, str, str]:
    """Triple key so HEU FC/RC sub-frames sharing a connector don't collapse."""
    return (_ecu_kw(ecu_type), _ecu_side(ecu_type), _norm(connector))


def _key_label(key: tuple[str, str, str]) -> str:
    """Human-readable label for report rows: `ecu|side|connector`."""
    ecu, side, conn = key
    return f"{ecu}|{side or '-'}|{conn}"


_DIGIT_RE = re.compile(r"(\d+)")


def _to_index(stem: str) -> str:
    """Extract the first digit run from any stem.

    Examples:
        '1_MD70 P_Fit AdV_Concept' -> '1'
        '13_(2024-020) MD90 P-Fit ...' -> '13'
        'Sheet1' -> '1'
        '1' -> '1'
        'foobar' -> 'foobar'  (no digits -> pass-through)
    """
    m = _DIGIT_RE.search(stem)
    return m.group(1) if m else stem


def _load_pipeline(out_dir: Path) -> dict[str, dict[tuple[str, str, str], dict]]:
    out: dict = defaultdict(dict)
    for p in out_dir.glob("*.json"):
        try:
            data = json.loads(p.read_text())
        except json.JSONDecodeError:
            continue
        if "interfaces" not in data:
            continue
        for r in data["interfaces"]:
            ecu = r.get("ecu_type") or ""
            key = _row_key(ecu, r.get("connector"))
            out[p.stem][key] = {
                "ECU_Type": ecu,
                "Device_Type": r.get("device_type") or "",
            }
    return out


_MERGED_CONN_RE = re.compile(r"^\s*(X\d{3})_(\d+)_(\d+)\s*$", re.I)


def _expand_merged_connector(conn: str) -> list[str]:
    """`X310_3_4` -> ['X310_3', 'X310_4']; otherwise [conn]."""
    m = _MERGED_CONN_RE.match(conn or "")
    if not m:
        return [conn]
    base, a, b = m.group(1), m.group(2), m.group(3)
    return [f"{base}_{a}", f"{base}_{b}"]


def _load_gt(truth_dir: Path) -> dict[str, dict[tuple[str, str, str], dict]]:
    out: dict = defaultdict(dict)
    for p in truth_dir.glob("*.json"):
        data = json.loads(p.read_text())
        for row in data.get("rows", []):
            ecu = row.get("ECU_Type") or ""
            payload = {
                "ECU_Type": ecu,
                "Device_Type": row.get("Device_Type") or "",
            }
            for conn in _expand_merged_connector(row.get("Connector") or ""):
                out[p.stem][_row_key(ecu, conn)] = payload
    return out


def _trace_key(d: dict) -> tuple[str, tuple[str, str, str]]:
    """(pdf, (ecu_kw, side, _norm(connector))).

    Old traces without ecu_keyword/ecu_display degrade to ('', '', conn) which
    is fine for back-compat lookups against the same loader's GT/pl entries
    only if they too lack ecu info — current compare() always populates ecu,
    so back-compat is handled via the secondary `_load_trace_by_conn` index.
    """
    ecu = d.get("ecu_display") or d.get("ecu_keyword") or ""
    return d["pdf"], _row_key(ecu, d.get("pin_id"))


def _load_trace_rule_buckets(
    out_dir: Path,
) -> dict[tuple[str, tuple[str, str, str]], list[str]]:
    out: dict = {}
    trace_dir = out_dir / "trace"
    if not trace_dir.exists():
        return out
    for p in trace_dir.glob("*.json"):
        d = json.loads(p.read_text())
        out[_trace_key(d)] = d["l2"]["triggered_rules"]
    return out


def _load_trace_index(
    out_dir: Path,
) -> tuple[dict[tuple[str, tuple[str, str, str]], dict],
           dict[tuple[str, str], dict]]:
    """Return two indices:
      primary: keyed by (pdf, (ecu_kw, side, connector)) — used when the
        trace JSON carries ecu_display/ecu_keyword (post-fix runs).
      by_conn: keyed by (pdf, _norm(connector)) — fallback for legacy
        traces written before l4_persist embedded ecu fields.
    """
    primary: dict = {}
    by_conn: dict = {}
    trace_dir = out_dir / "trace"
    if not trace_dir.exists():
        return primary, by_conn
    for p in trace_dir.glob("*.json"):
        d = json.loads(p.read_text())
        primary[_trace_key(d)] = d
        by_conn.setdefault((d["pdf"], _norm(d.get("pin_id"))), d)
    return primary, by_conn


XCODE_RE = re.compile(r"X\d{3}")


def compare(pipeline_dir: Path, truth_dir: Path) -> dict:
    pl = _load_pipeline(pipeline_dir)
    gt = _load_gt(truth_dir)
    rules_by_pin = _load_trace_rule_buckets(pipeline_dir)
    traces, traces_by_conn = _load_trace_index(pipeline_dir)

    totals = Counter()
    per_pdf = defaultdict(Counter)
    per_rule = defaultdict(Counter)
    per_ecu: dict[str, dict[str, int]] = defaultdict(
        lambda: {"match": 0, "diff_value": 0, "test_missed": 0,
                 "test_extra": 0, "both_empty": 0}
    )
    # error breakdown
    test_missed_l0 = []          # GT 有，且 trace 不存在 → L0 真没发现
    test_missed_pipeline = []    # GT 有，且 trace 存在但 v13 JSON 无 row → L1/L3 判 empty/budget_fallback
    test_missed_pipeline_by_src = Counter()
    diff_xcode_echo = []         # diff_value 且 pipeline 输出含 X\d{3} 代号回显
    diff_other = []
    test_extra_list = []
    gt_total_nonempty = 0

    # Re-key GT by normalized index so we can look up by pipeline's _to_index(stem).
    gt_by_idx: dict[str, dict[tuple[str, str, str], dict]] = defaultdict(dict)
    for gt_stem, rows in gt.items():
        gt_by_idx[_to_index(gt_stem)].update(rows)

    CMP_FIELDS = ("ECU_Type", "Device_Type")

    for pdf_stem, pl_rows in pl.items():
        gt_rows = gt_by_idx.get(_to_index(pdf_stem), {})
        all_keys = set(pl_rows) | set(gt_rows)
        for key in all_keys:
            pl_val = pl_rows.get(key)
            gt_val = gt_rows.get(key)
            pl_has = pl_val is not None and any(pl_val.get(f) for f in CMP_FIELDS)
            gt_has = gt_val is not None and any(gt_val.get(f) for f in CMP_FIELDS)
            if pl_has and gt_has:
                matched = all(
                    _norm(pl_val.get(f)) == _norm(gt_val.get(f))
                    for f in CMP_FIELDS
                )
                if matched:
                    bucket = "match"
                else:
                    bucket = "diff_value"
                    pl_dev = pl_val.get("Device_Type", "")
                    gt_dev = gt_val.get("Device_Type", "")
                    rec = (pdf_stem, key, pl_dev, gt_dev)
                    if XCODE_RE.search(pl_dev):
                        diff_xcode_echo.append(rec)
                    else:
                        diff_other.append(rec)
            elif gt_has and not pl_has:
                bucket = "test_missed"
                gt_dev = gt_val.get("Device_Type", "")
                tr = traces.get((pdf_stem, key))
                # Legacy traces (pre-l4_persist ecu fields) only index by
                # connector; fall back so we don't mis-classify L1/L3 misses
                # as L0 misses just because the trace JSON lacks ecu fields.
                if tr is None:
                    tr = traces_by_conn.get((pdf_stem, key[2]))
                if tr is None:
                    test_missed_l0.append((pdf_stem, key, gt_dev))
                else:
                    test_missed_pipeline.append((pdf_stem, key, gt_dev, tr))
                    test_missed_pipeline_by_src[
                        tr["final_verdict"]["source"]
                    ] += 1
            elif pl_has and not gt_has:
                bucket = "test_extra"
                test_extra_list.append(
                    (pdf_stem, key, pl_val.get("Device_Type", ""))
                )
            else:
                bucket = "both_empty"
            totals[bucket] += 1
            per_pdf[pdf_stem][bucket] += 1
            ecu_kw, side, _ = key
            ecu_id = f"{ecu_kw}/{side}" if side else ecu_kw
            per_ecu[ecu_id][bucket] += 1
            for rid in rules_by_pin.get((pdf_stem, key), []):
                per_rule[rid][bucket] += 1
            if not rules_by_pin.get((pdf_stem, key)):
                # Legacy trace rule lookup (no ecu in trace) — connector-only.
                tr_legacy = traces_by_conn.get((pdf_stem, key[2]))
                if tr_legacy is not None:
                    for rid in tr_legacy.get("l2", {}).get("triggered_rules", []):
                        per_rule[rid][bucket] += 1
        gt_total_nonempty += sum(
            1 for v in gt_rows.values() if v.get("Device_Type")
        )

    hit_rate = (totals["match"] /
                max(1, totals["match"] + totals["diff_value"]))
    strict_accuracy = totals["match"] / max(1, gt_total_nonempty)
    miss_rate_l0 = len(test_missed_l0) / max(1, gt_total_nonempty)
    miss_rate_pipeline = len(test_missed_pipeline) / max(1, gt_total_nonempty)
    return {
        "totals": dict(totals),
        "per_pdf": {k: dict(v) for k, v in per_pdf.items()},
        "per_rule": {k: dict(v) for k, v in per_rule.items()},
        "device_hit_rate": hit_rate,
        "strict_accuracy": strict_accuracy,
        "gt_total_nonempty": gt_total_nonempty,
        "miss_rate_l0": miss_rate_l0,
        "miss_rate_pipeline": miss_rate_pipeline,
        "test_missed_l0": test_missed_l0,
        "test_missed_pipeline": test_missed_pipeline,
        "test_missed_pipeline_by_src": dict(test_missed_pipeline_by_src),
        "diff_xcode_echo": diff_xcode_echo,
        "diff_other": diff_other,
        "test_extra_list": test_extra_list,
        "per_ecu": {k: dict(v) for k, v in per_ecu.items()},
    }


def render_md(report: dict) -> str:
    lines = ["# Agent v1 vs Truth Table", "", "## Totals", ""]
    lines.append("| Bucket | Count |")
    lines.append("|---|---:|")
    for k in ("match", "diff_value", "test_missed", "test_extra", "both_empty"):
        lines.append(f"| {k} | {report['totals'].get(k, 0)} |")
    lines.append("")
    lines.append(f"**device_type hit rate** = "
                 f"`match / (match+diff_value)` = "
                 f"`{report['device_hit_rate']:.1%}`")
    lines.append("")
    lines.append(f"**strict accuracy** = "
                 f"`match / GT_total_nonempty` = "
                 f"`{report['totals'].get('match',0)} / {report['gt_total_nonempty']}` = "
                 f"`{report['strict_accuracy']:.1%}`")
    lines.append("")
    lines.append(f"**L0 miss rate** = "
                 f"`test_missed_l0 / GT_total_nonempty` = "
                 f"`{len(report['test_missed_l0'])} / {report['gt_total_nonempty']}` = "
                 f"`{report['miss_rate_l0']:.1%}`")
    lines.append("")
    lines.append(f"**pipeline empty rate** = "
                 f"`test_missed_pipeline / GT_total_nonempty` = "
                 f"`{len(report['test_missed_pipeline'])} / {report['gt_total_nonempty']}` = "
                 f"`{report['miss_rate_pipeline']:.1%}`")

    lines += ["", "## Error Breakdown", ""]
    lines.append("### test_missed 拆分（GT 有但 pipeline 没给器件名）")
    lines.append("")
    lines.append(f"- **(a) L0 漏发现**（trace 不存在 → 从未入 worklist）: **{len(report['test_missed_l0'])}**")
    lines.append(f"- **(b) pipeline 判 empty**（trace 存在但 v13 JSON 无 row → L1/L3 verdict.connected=False 或 device_type=None）: **{len(report['test_missed_pipeline'])}**")
    if report['test_missed_pipeline_by_src']:
        srcs = ", ".join(f"{k}={v}" for k, v in sorted(report['test_missed_pipeline_by_src'].items()))
        lines.append(f"  - 按 `final_verdict.source`: {srcs}")
    lines.append("")
    lines.append("### diff_value 拆分（双方非空但 device_type 不一致）")
    lines.append("")
    lines.append(f"- **含 X 代号回显**（pipeline 输出含 `X\\d{{3}}`）: **{len(report['diff_xcode_echo'])}**")
    lines.append(f"- **其他**（写法 / 器件名差异）: **{len(report['diff_other'])}**")

    if report['test_missed_l0']:
        lines += ["", "### L0 漏发现明细（trace 不存在）",
                  "", "| PDF | ECU|side|Connector | GT device_type |",
                  "|---|---|---|"]
        for pdf, key, gt_d in sorted(report['test_missed_l0']):
            lines.append(f"| {pdf} | {_key_label(key)} | {gt_d} |")

    if report['test_missed_pipeline']:
        lines += ["", "### pipeline 判 empty 明细（trace 存在但 v13 JSON 无 row）",
                  "", "| PDF | ECU|side|Connector | source | L1 device_type | GT device_type |",
                  "|---|---|---|---|---|"]
        for pdf, key, gt_d, tr in sorted(
            report['test_missed_pipeline'],
            key=lambda x: (x[0], x[1])
        ):
            src = tr["final_verdict"]["source"]
            l1d = tr["l1"]["result"].get("device_type") or "(none)"
            lines.append(f"| {pdf} | {_key_label(key)} | {src} | {l1d} | {gt_d} |")

    if report['test_extra_list']:
        lines += ["", "### test_extra 明细（pipeline 给出但 GT 为空）", "",
                  "| PDF | ECU|side|Connector | pipeline device_type |",
                  "|---|---|---|"]
        for pdf, key, pl_d in sorted(report['test_extra_list']):
            lines.append(f"| {pdf} | {_key_label(key)} | {pl_d} |")

    lines += ["", "## Per PDF", "",
              "| PDF | match | diff_value | test_missed | test_extra | both_empty |",
              "|---|---:|---:|---:|---:|---:|"]
    for pdf, c in sorted(report["per_pdf"].items()):
        lines.append(f"| {pdf} | {c.get('match',0)} | {c.get('diff_value',0)} | "
                     f"{c.get('test_missed',0)} | {c.get('test_extra',0)} | "
                     f"{c.get('both_empty',0)} |")

    lines += ["", "## Per Rule (counts only for pins where rule triggered)", "",
              "| Rule | match | diff_value | test_missed | test_extra | both_empty |",
              "|---|---:|---:|---:|---:|---:|"]
    for rid, c in sorted(report["per_rule"].items()):
        lines.append(f"| {rid} | {c.get('match',0)} | {c.get('diff_value',0)} | "
                     f"{c.get('test_missed',0)} | {c.get('test_extra',0)} | "
                     f"{c.get('both_empty',0)} |")
    return "\n".join(lines) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pipeline-out", required=True,
                    help="dir containing <pdf>.json + trace/")
    ap.add_argument("--truth-dir", required=True,
                    help="test/ground_truth/truth_table/")
    ap.add_argument("--report", required=True, help="output .md path")
    args = ap.parse_args()

    rep = compare(Path(args.pipeline_out), Path(args.truth_dir))
    md = render_md(rep)
    Path(args.report).write_text(md)
    print(md)


if __name__ == "__main__":
    main()
