"""L4: persist all artifacts (summary.csv, per-pin trace, per-pdf v13 JSON)."""
from __future__ import annotations

import csv
import json
import logging
from pathlib import Path

from core.pipeline.types import L1Result, PinTask, Verdict

log = logging.getLogger(__name__)

_polarion_lookup = None


def _polarion_index(ecu_display, connector, interface=None, device_type=None):
    """Resolve the polarion device index for (ecu, connector[, interface[, device_type]]);
    '' on failure.

    `interface` disambiguates pins shared across multiple polarion
    sub-sections (e.g. X310 B1 under both Vacuum Pump and Heater Unit).
    `device_type` disambiguates pins shared across multiple device-class
    groups within one sub-section (e.g. DCU X304 B1 under LED 350 mA vs
    LED 700 mA — matched via the '350mA' / '700mA' token inside the
    verdict's device_type string).

    Lazy-imports the mapping package. Misses (no row in the polarion table)
    are logged at DEBUG — the pipeline routinely hits 80+ misses per run
    because the polarion sheet doesn't cover every connector. Only actual
    exceptions raised by the lookup path are logged at WARNING.
    """
    global _polarion_lookup
    if _polarion_lookup is None:
        try:
            from core.mapping import lookup as fn
            _polarion_lookup = fn
        except Exception as e:
            log.debug("polarion mapping unavailable: %s", e)
            _polarion_lookup = lambda *a, **k: ""
    try:
        return _polarion_lookup(ecu_display, connector, interface, device_type)
    except Exception as e:
        log.warning("polarion lookup raised for %s/%s/%s/%s: %s",
                    ecu_display, connector, interface, device_type, e)
        return ""


SUMMARY_HEADER = ["pdf", "interface", "connector", "device_type", "source", "status"]


def _safe_conn(c: str) -> str:
    return c.replace("/", "_").replace(" ", "_")


def _side_tag(ecu_display: str) -> str:
    """Extract sub-frame side ('FC'/'RC'/'') from ecu_display.

    HEU/IWS schematics split into FC/RC sub-frames sharing connector ids
    (e.g. both sides own X205_1). Embed the side in the trace filename so
    the two sides do not overwrite each other on disk.
    """
    import re as _re
    m = _re.search(r"\(\s*(FC|RC)\s*\)", ecu_display or "", _re.IGNORECASE)
    return m.group(1).upper() if m else ""


def append_summary_row(csv_path: Path, task: PinTask, verdict: Verdict,
                       status: str) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    new = not csv_path.exists()
    with csv_path.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(SUMMARY_HEADER)
        w.writerow([task.pdf_stem, task.interface, task.connector,
                    verdict.device_type or "", verdict.source, status])


def write_trace(*, out_dir: Path, task: PinTask, l1: L1Result,
                triggered_rules: list[str], l3_turns: list,
                verdict: Verdict) -> Path:
    trace_dir = out_dir / "trace"
    trace_dir.mkdir(parents=True, exist_ok=True)
    side = _side_tag(task.ecu_display)
    ecu_kw = task.ecu_keyword or "ECU"
    name_parts = [task.pdf_stem, ecu_kw]
    if side:
        name_parts.append(side)
    name_parts.append(_safe_conn(task.connector))
    out = trace_dir / ("__".join(name_parts) + ".json")
    payload = {
        "pdf": task.pdf_stem,
        "pin_id": task.connector,
        "interface": task.interface,
        "ecu_keyword": task.ecu_keyword,
        "ecu_display": task.ecu_display,
        "l0_discovery": {
            "anchor_xy_pdf": list(task.anchor_xy_pdf),
            "pin_label_text": task.pin_label_text,
            "warnings": task.l0_warnings,
        },
        "l1": {
            "result": {"device_type": l1.device_type,
                       "terminal": l1.terminal,
                       "confidence": l1.confidence,
                       "opus_error": l1.opus_error},
            "metrics": l1.metrics,
            "artifacts": [str(l1.crop_path)] if l1.crop_path else [],
        },
        "l2": {
            "triggered_rules": triggered_rules,
            "escalated": bool(triggered_rules),
        },
        "l3": {
            "turns": l3_turns,
        },
        "final_verdict": {
            "device_type": verdict.device_type,
            "source": verdict.source,
            "connected": verdict.connected,
            "reason": verdict.reason,
        },
    }
    out.write_text(json.dumps(payload, indent=2, ensure_ascii=False))
    return out


def write_pdf_json(out_dir: Path, pdf_stem: str,
                   verdicts: list[tuple[PinTask, Verdict]]) -> Path:
    rows = []
    for task, v in verdicts:
        if not v.connected or not v.device_type:
            continue
        rows.append({
            "ecu_type": task.ecu_display,
            "interface": task.interface,
            "device_type": v.device_type,
            "connector": task.connector,
            "index": _polarion_index(task.ecu_display, task.connector,
                                     task.interface, v.device_type),
        })
    out = out_dir / f"{pdf_stem}.json"
    out.write_text(json.dumps({"interfaces": rows}, indent=2, ensure_ascii=False))
    return out
