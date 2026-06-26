"""CLI entry: ``python -m ground_truth`` → build all GT JSONs.

Defaults are pulled from ``config.settings`` so paths stay consistent across
modules.
"""
from __future__ import annotations

import sys

from config import settings

from .loader import build_all


def main() -> int:
    xlsx_path = settings.GROUND_TRUTH_DIR / "source.xlsx"
    archived_dir = settings.ARCHIVED_IMAGES_DIR
    out_dir = settings.GROUND_TRUTH_DIR

    if not xlsx_path.exists():
        print(f"[ground_truth] source xlsx not found: {xlsx_path}", file=sys.stderr)
        return 1

    paths = build_all(xlsx_path, archived_dir, out_dir)
    print(f"[ground_truth] wrote {len(paths)} files to {out_dir}")
    for p in paths:
        print(f"  - {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
