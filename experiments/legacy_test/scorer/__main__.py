"""scorer CLI 入口：python -m scorer --raw ... --version ... --run ... --out ..."""
from __future__ import annotations

import argparse
from pathlib import Path

from scorer.score import score_run

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GT_DIR = REPO_ROOT / "ground_truth"
DEFAULT_ARCHIVED_DIR = REPO_ROOT / "pdf_processor" / "archived"


def main() -> None:
    parser = argparse.ArgumentParser(prog="scorer", description="给一次 run 算 F1 并写 eval.json")
    parser.add_argument("--raw", required=True, type=Path, help="raw.json 路径")
    parser.add_argument("--version", required=True, help="prompt 版本号，如 v1")
    parser.add_argument("--run", required=True, help="run_id，如时间戳")
    parser.add_argument("--out", required=True, type=Path, help="eval.json 输出路径")
    parser.add_argument("--gt-dir", type=Path, default=DEFAULT_GT_DIR, help="ground_truth 目录")
    parser.add_argument("--archived-dir", type=Path, default=DEFAULT_ARCHIVED_DIR, help="pdf_processor/archived 目录")
    args = parser.parse_args()

    result = score_run(
        raw_path=args.raw,
        gt_dir=args.gt_dir,
        archived_dir=args.archived_dir,
        version=args.version,
        run_id=args.run,
        out_path=args.out,
    )
    o = result["overall"]
    print(
        f"[scorer] version={args.version} run={args.run} "
        f"n={result['n_images']} P={o['precision']:.3f} R={o['recall']:.3f} F1={o['f1']:.3f} "
        f"(tp={o['tp']} fp={o['fp']} fn={o['fn']})"
    )


if __name__ == "__main__":
    main()
