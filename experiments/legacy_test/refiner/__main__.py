"""CLI: python -m refiner --prompt v1 [--run TS] [--model sonnet|opus]"""
from __future__ import annotations

import argparse
import sys

from refiner.refine import refine


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m refiner",
        description="读 eval.json + 当前 prompt → Claude API → 写下一版草稿。",
    )
    parser.add_argument("--prompt", required=True, help="当前 prompt 版本（如 v1）")
    parser.add_argument("--run", default=None, help="run_id；缺省取该 version 最新 run")
    parser.add_argument(
        "--model",
        default="opus",
        choices=["sonnet", "opus"],
        help="模型别名（默认 opus → claude-opus-4-7）",
    )
    args = parser.parse_args(argv)

    out_path = refine(version=args.prompt, run_id=args.run, model=args.model)
    print(f"draft written: {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
