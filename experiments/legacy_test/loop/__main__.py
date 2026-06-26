"""统一 CLI 入口：python -m loop {run|score|round|serve|refine|gt-build}"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from prompts.loader import list_versions

from loop import paths, run as loop_run


def _default_version() -> str:
    versions = list_versions()
    if not versions:
        sys.exit("没有 prompt 版本，请先创建 prompts/v1/")
    return versions[-1]


def _resolve_run(version: str, run_id: str | None) -> str:
    if run_id is not None:
        return run_id
    latest = paths.latest_run(version)
    if latest is None:
        sys.exit(f"version={version} 下没有任何 run，请先 `loop run --prompt {version}`")
    return latest


def cmd_gt_build(_args) -> int:
    from ground_truth.loader import build_all
    from config import settings as cfg
    xlsx = cfg.GROUND_TRUTH_DIR / "source.xlsx"
    out_dir = cfg.GROUND_TRUTH_DIR / "truth_table"
    out = build_all(xlsx, cfg.ARCHIVED_IMAGES_DIR, out_dir)
    print(f"[gt-build] 写出 {len(out)} 份 JSON → {out_dir}")
    return 0


def cmd_run(args) -> int:
    version = args.prompt or _default_version()
    run_id, raw = loop_run.run_round(version, only=args.only)
    print(f"[run] version={version} run_id={run_id}")
    print(f"[run] raw={raw}")
    return 0


def cmd_score(args) -> int:
    from scorer.score import score_run
    from config import settings as cfg
    version = args.prompt or _default_version()
    run_id = _resolve_run(version, args.run)
    raw = paths.raw_path(version, run_id)
    if not raw.exists():
        sys.exit(f"raw.json 不存在: {raw}")
    out = paths.eval_path(version, run_id)
    result = score_run(
        raw_path=raw,
        gt_dir=cfg.GROUND_TRUTH_DIR / "truth_table",
        archived_dir=cfg.ARCHIVED_IMAGES_DIR,
        version=version,
        run_id=run_id,
        out_path=out,
    )
    overall = result.get("overall", {})
    print(f"[score] version={version} run_id={run_id}")
    print(f"[score] overall: P={overall.get('precision', 0):.3f} "
          f"R={overall.get('recall', 0):.3f} F1={overall.get('f1', 0):.3f} "
          f"tp={overall.get('tp', 0)} fp={overall.get('fp', 0)} fn={overall.get('fn', 0)}")
    print(f"[score] eval={out}")
    return 0


def cmd_round(args) -> int:
    rc = cmd_run(args)
    if rc != 0:
        return rc
    version = args.prompt or _default_version()
    args.run = paths.latest_run(version)
    rc = cmd_score(args)
    if rc != 0:
        return rc
    # refine 失败软降级:写 status.refine_error,返回 0
    try:
        if not hasattr(args, "model") or args.model is None:
            args.model = "sonnet"
        cmd_refine(args)
    except Exception as e:
        sp = paths.run_dir(version, args.run) / "status.json"
        if sp.exists():
            d = json.loads(sp.read_text(encoding="utf-8"))
            d["refine_error"] = str(e)
            sp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[round] refine 失败(已记 status.refine_error): {e}")
    return 0


def cmd_serve(args) -> int:
    from frontend.app import create_app
    app = create_app()
    app.run(port=args.port, debug=args.debug)
    return 0


def cmd_refine(args) -> int:
    from refiner.refine import refine
    version = args.prompt or _default_version()
    run_id = _resolve_run(version, args.run)
    out_path = refine(version=version, run_id=run_id, model=args.model)
    print(f"[refine] draft → {out_path}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="loop", description="Prompt 精炼闭环 CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="跑 L2 推理，写 raw.json")
    p_run.add_argument("--prompt", default=None, help="prompt 版本（默认最新）")
    p_run.add_argument("--only", default=None, help="sheet ID 子集，逗号分隔，如 1,3,5")
    p_run.set_defaults(func=cmd_run)

    p_score = sub.add_parser("score", help="算分，写 eval.json")
    p_score.add_argument("--prompt", default=None)
    p_score.add_argument("--run", default=None, help="run_id（默认最新）")
    p_score.set_defaults(func=cmd_score)

    p_round = sub.add_parser("round", help="run + score 一气呵成")
    p_round.add_argument("--prompt", default=None)
    p_round.add_argument("--only", default=None)
    p_round.add_argument("--run", default=None)
    p_round.add_argument("--model", default="opus", choices=["sonnet", "opus"],
                         help="refine 用的 Claude 模型(默认 opus → claude-opus-4-7)")
    p_round.set_defaults(func=cmd_round)

    p_serve = sub.add_parser("serve", help="起 Flask 浏览器查看")
    p_serve.add_argument("--port", type=int, default=5500,
                         help="默认 5500（5000 常被其他本地服务占用）")
    p_serve.add_argument("--debug", action="store_true")
    p_serve.set_defaults(func=cmd_serve)

    p_refine = sub.add_parser("refine", help="Claude 读 eval.json 出新版 prompt 草稿")
    p_refine.add_argument("--prompt", default=None)
    p_refine.add_argument("--run", default=None)
    p_refine.add_argument("--model", default="opus", choices=["sonnet", "opus"])
    p_refine.set_defaults(func=cmd_refine)

    p_gt = sub.add_parser("gt-build", help="xlsx → ground_truth/N.json")
    p_gt.set_defaults(func=cmd_gt_build)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
