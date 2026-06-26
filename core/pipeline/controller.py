"""run_pipeline: L0 → for each PinTask {L1, L2, L3?, L4} → aggregate."""
from __future__ import annotations

import concurrent.futures
import contextvars
import copy
import logging
import os
from pathlib import Path
from typing import Optional


PIN_CONCURRENCY: contextvars.ContextVar[int] = contextvars.ContextVar(
    "DCU_PIN_CONCURRENCY", default=8,
)

import fitz
from PIL import Image

from core.pipeline.l0_discovery import DBUS_RE, discover
from core.pipeline.l1_baseline import run_l1
from core.pipeline.l2_engine import evaluate
from core.pipeline.l3_loop import run_l3
from core.pipeline.l4_persist import (
    append_summary_row, write_pdf_json, write_trace,
)
from core.pipeline.core.decorators import (
    apply_all_decorators, load_all as load_decorators,
)
from core.pipeline.registry import load_all
from core.pipeline.exceptions import L0EmptyError
from core.pipeline.types import (
    Context, PipelineResult, PinTask, ProgressReporter, Verdict,
)


logger = logging.getLogger(__name__)


class _SafeReporter:
    """包一层防御 wrapper：reporter callback 抛异常时只记 log，不影响 pin 处理."""

    def __init__(self, inner):
        self._inner = inner

    def set_pins_total(self, n):
        try:
            self._inner.set_pins_total(n)
        except Exception as e:
            logger.warning("[reporter] set_pins_total(%d) raised: %r", n, e)

    def on_stage(self, stage):
        try:
            self._inner.on_stage(stage)
        except Exception as e:
            logger.warning("[reporter] on_stage(%r) raised: %r", stage, e)

    def on_pin_start(self, pin_id):
        try:
            self._inner.on_pin_start(pin_id)
        except Exception as e:
            logger.warning("[reporter] on_pin_start(%r) raised: %r", pin_id, e)

    def on_pin_done(self, pin_id, ok):
        try:
            self._inner.on_pin_done(pin_id, ok)
        except Exception as e:
            logger.warning("[reporter] on_pin_done(%r) raised: %r", pin_id, e)

    def on_warning(self, warning):
        try:
            self._inner.on_warning(warning)
        except Exception as e:
            logger.warning("[reporter] on_warning(%r) raised: %r", warning, e)


def _verdict_from_l1(l1) -> Verdict:
    if l1.device_type:
        return Verdict(source="l1", connected=True,
                       device_type=l1.device_type, reason=None)
    return Verdict(source="l1", connected=False, device_type=None,
                   reason="l1_empty")


def _verdict_l0_empty() -> Verdict:
    return Verdict(source="l0_empty", connected=False, device_type=None,
                   reason="vector_degree_zero")


def run_pipeline(pdf_path: Path, png_path: Optional[Path], out_dir: Path,
                 client, reporter: Optional[ProgressReporter] = None) -> PipelineResult:
    if not logging.getLogger().handlers:
        logging.basicConfig(level=logging.INFO,
                            format="%(asctime)s %(levelname)s %(name)s %(message)s")
    if reporter is not None:
        reporter = _SafeReporter(reporter)
    import time as _time
    _t_start = _time.time()
    load_all()
    load_decorators()
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_csv = out_dir / "summary.csv"
    pdf_stem = pdf_path.stem

    doc = fitz.open(str(pdf_path))
    page = doc[0]

    png_img = None
    scale = 1.0
    if png_path and Path(png_path).exists():
        png_img = Image.open(png_path).convert("RGB")
        scale = png_img.size[0] / page.rect.width

    ctx = Context(
        pdf_path=Path(pdf_path), png_path=Path(png_path) if png_path else None,
        out_dir=out_dir, pdf_stem=pdf_stem, page=page,
        png_img=png_img, scale_png_per_pt=scale, client=client,
    )

    if reporter:
        reporter.on_stage("L0_probe")
    try:
        legacy_tasks: list[PinTask] = discover(page, pdf_stem=pdf_stem)
    except Exception as e:
        return PipelineResult(pdf_stem=pdf_stem, interfaces=[],
                               error=f"l0_failed: {e!r}",
                               l0_mode="legacy")
    tasks: list[PinTask] = legacy_tasks
    mode = os.environ.get("L0_MODE", "probe").strip().lower()
    _l0_mode = "legacy"
    if mode == "probe":
        try:
            from core.pipeline.l0_probe import (
                discover_probe, probe_ecu_keywords,
            )
            probe_tasks = discover_probe(
                page, pdf_stem, client=client, out_dir=out_dir,
            )
            replaced = probe_ecu_keywords()
            legacy_kept = [t for t in legacy_tasks
                           if t.ecu_keyword not in replaced]
            tasks = legacy_kept + probe_tasks
            logger.info("[L0] mode=probe legacy_kept=%d probe=%d total=%d",
                        len(legacy_kept), len(probe_tasks), len(tasks))
            _l0_mode = "probe"
        except Exception as e:
            logger.error("[L0] probe FAILED for %s (%r), entire PDF falls back "
                         "to legacy", pdf_stem, e)
            errlog = out_dir / "errors.log"
            try:
                with errlog.open("a") as f:
                    f.write(f"{pdf_stem}\tprobe_full_fallback\t{e!r}\n")
            except Exception:
                pass
            tasks = legacy_tasks
            _l0_mode = "legacy_fallback"
    if not tasks:
        raise L0EmptyError(
            f"L0 probe 未抽到任何 connector pin（mode={_l0_mode}, pdf={pdf_path.name})"
        )

    if reporter:
        reporter.set_pins_total(len(tasks))
        reporter.on_stage("L1_bfs")

    def _run_one(task: PinTask):
        """LLM stage for a single PinTask. Runs on a private ctx copy so
        task-local attributes (_current_pin_slug / _l3_turns) used by
        l3_loop and the tool layer cannot race across threads."""
        pin_id = f"{pdf_stem}/{task.ecu_keyword}/{task.connector}/{task.interface}"
        if reporter:
            reporter.on_pin_start(pin_id)
        pctx = copy.copy(ctx)
        ok = True
        try:
            l1 = run_l1(task, pctx)
        except Exception as e:
            from core.pipeline.types import Endpoint, L1Result
            l1 = L1Result(device_type=None, terminal=None, confidence=None,
                          endpoint=Endpoint(kind="none", pin_id=None, xy=None,
                                            path_length_pt=0.0),
                          start_degree=0, crop_path=None,
                          opus_error=f"l1_crash: {e!r}")
            ok = False
            if reporter:
                reporter.on_warning({
                    "pin_id": pin_id,
                    "stage": "L1_bfs",
                    "error": f"{type(e).__name__}: {e}",
                })
        triggered, escalate = evaluate(l1)
        l3_turns: list = []
        if escalate:
            verdict = run_l3(task, l1, triggered, pctx)
            l3_turns = getattr(pctx, "_l3_turns", [])
        else:
            verdict = _verdict_from_l1(l1)
        verdict = apply_all_decorators(verdict, pctx, task, l1)
        if reporter:
            reporter.on_pin_done(pin_id, ok)
        return task, l1, triggered, l3_turns, verdict

    concurrency = max(1, PIN_CONCURRENCY.get())
    verdicts: list[tuple[PinTask, Verdict]] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=concurrency) as ex:
        # executor.map preserves submission order, so the serial
        # post-processing below (logging cadence + summary.csv + trace files
        # + verdicts list order) matches the pre-concurrency behaviour 1:1.
        results = ex.map(_run_one, tasks)
        for task, l1, triggered, l3_turns, verdict in results:
            # Second-pass D-Bus filter: L0 already drops bands whose interface
            # label is D-Bus; here we also discard any group whose resolved
            # device_type comes back as D-Bus so downstream artifacts (trace,
            # summary.csv, per-PDF JSON, PipelineResult) never see it.
            if verdict.device_type and DBUS_RE.search(verdict.device_type):
                continue

            if verdict.connected and verdict.device_type:
                logger.info("[connect] %s pin=%s iface=%r -> device=%r  (source=%s)",
                            task.ecu_display, task.connector, task.interface,
                            verdict.device_type, verdict.source)
            else:
                logger.info("[connect] %s pin=%s iface=%r -> UNRESOLVED  (source=%s reason=%s)",
                            task.ecu_display, task.connector, task.interface,
                            verdict.source, verdict.reason)

            status = ("connected" if verdict.connected
                      else ("empty" if l1.endpoint.kind == "none" else "unresolved"))
            append_summary_row(summary_csv, task, verdict, status=status)
            write_trace(out_dir=out_dir, task=task, l1=l1,
                        triggered_rules=triggered, l3_turns=l3_turns, verdict=verdict)
            verdicts.append((task, verdict))

    if reporter:
        reporter.on_stage("L4_persist")
    json_path = write_pdf_json(out_dir, pdf_stem, verdicts)

    # write_pdf_json triggers the lazy polarion refresh; if that refresh failed
    # this run, the index is empty for a fixable reason (token/network) rather
    # than a normal table miss. Surface exactly one loud warning so the caller
    # knows to renew the token and re-run, instead of silently shipping blanks.
    if reporter:
        try:
            from core.mapping import query as _mq
            _refresh_err, _refresh_at = _mq.last_refresh_error()
            if _refresh_err and _refresh_at and _refresh_at >= _t_start:
                reporter.on_warning({
                    "stage": "L4_persist",
                    "code": "polarion_refresh_failed",
                    "message": (
                        "Polarion 索引刷新失败(token 可能过期),本次 index 为空;"
                        "请续期 token 后在 /admin/refresh-index 重刷,再重跑解析。"
                    ),
                })
        except Exception as _e:
            logger.warning("[L4] polarion refresh-warning check failed: %r", _e)
    # l4_persist 不感知 l0_mode；写盘后由 controller 注入到 JSON 顶层，
    # 让下游 (gt6 / 对账脚本) 一眼能看出这份结果是 probe 出的还是兜底来的。
    try:
        import json as _json
        _payload = _json.loads(json_path.read_text())
        _payload["l0_mode"] = _l0_mode
        json_path.write_text(_json.dumps(_payload, indent=2, ensure_ascii=False))
    except Exception as _e:
        logger.warning("[L4] inject l0_mode into %s failed: %r", json_path, _e)
    return PipelineResult(
        pdf_stem=pdf_stem,
        interfaces=[
            {"ecu_type": t.ecu_display, "interface": t.interface, "device_type": v.device_type,
             "connector": t.connector, "index": ""}
            for t, v in verdicts if v.connected and v.device_type
        ],
        error=None,
        l0_mode=_l0_mode,
    )
