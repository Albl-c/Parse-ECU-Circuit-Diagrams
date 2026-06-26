"""Excel → ground-truth JSON converter.

Reuses the canonical schema and per-sheet logic from
``test/ground_truth/loader.py`` (origin of this code), with two changes:

  * ``archived_dir`` defaults to this folder's parent (``pdfs/``) and is
    searched **recursively** (``rglob``) so PDFs/PNGs split across vehicle
    subdirs (MD70 P-fit/, MD90 Slotin/archived/, ...) are all reachable.
  * Matches both ``{sheet_id}_*.png`` and ``{sheet_id}_*.pdf`` for the
    ``image`` field, since the source layout under pdfs/ is PDF-first.

CLI:
    python convert.py source.xlsx --out ./gt/ [--archived-dir PATH]

Output: ``<out>/{sheet_id}.json`` — one file per workbook sheet, schema
identical to the existing GT (compatible with
``core.pipeline.eval.compare_to_truth``).
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import openpyxl

CANONICAL_COLS: list[str] = [
    "ECU_Type",
    "Interface",
    "Device_Type",
    "Connector",
    "Index",
]

_WS_RE = re.compile(r"\s+")
_IMAGE_EXTS = ("png", "pdf")

# Connector cells that bundle multiple pins on one row, e.g.
# "X305_3_4" → ["X305_3", "X305_4"], "X309_2_3_4" → ["X309_2","X309_3","X309_4"].
# Naked Xcodes (e.g. "X309") and single-pin connectors pass through unchanged.
_COMBINED_CONNECTOR_RE = re.compile(r"^(X\d{3})((?:_\d+){2,})$")


def _expand_connector(conn: str) -> list[str]:
    m = _COMBINED_CONNECTOR_RE.match(conn)
    if not m:
        return [conn]
    xcode, tail = m.group(1), m.group(2)
    return [f"{xcode}_{p}" for p in tail.lstrip("_").split("_")]


def norm(v: Any) -> str:
    if v is None:
        return ""
    s = str(v).replace("\n", " ").replace("\r", " ")
    return _WS_RE.sub(" ", s).strip()


def find_image_for_sheet(sheet_id: str, archived_dir: Path) -> str:
    archived_dir = Path(archived_dir)
    matches: list[Path] = []
    for ext in _IMAGE_EXTS:
        matches.extend(archived_dir.rglob(f"{sheet_id}_*.{ext}"))
    matches = sorted(set(matches))
    if not matches:
        raise FileNotFoundError(
            f"no image for sheet '{sheet_id}' under {archived_dir} "
            f"(patterns: {', '.join(f'{sheet_id}_*.{e}' for e in _IMAGE_EXTS)})"
        )
    if len(matches) > 1:
        names = [m.name for m in matches]
        raise ValueError(
            f"multiple images for sheet '{sheet_id}' under {archived_dir}: {names}"
        )
    return matches[0].name


def load_sheet(wb, sheet_id: str, archived_dir: Path,
               allow_missing_image: bool = False) -> dict:
    if sheet_id not in wb.sheetnames:
        raise KeyError(f"sheet '{sheet_id}' not found in workbook")
    ws = wb[sheet_id]

    row_iter = ws.iter_rows(values_only=True)
    try:
        header = next(row_iter)
    except StopIteration:
        raise ValueError(f"sheet '{sheet_id}' is empty")

    header_clean = [norm(c) for c in header[: len(CANONICAL_COLS)]]
    if header_clean != CANONICAL_COLS:
        raise ValueError(
            f"sheet '{sheet_id}' header mismatch: "
            f"expected {CANONICAL_COLS}, got {header_clean}"
        )

    rows: list[dict[str, str]] = []
    for raw_row in row_iter:
        cells = list(raw_row[: len(CANONICAL_COLS)])
        while len(cells) < len(CANONICAL_COLS):
            cells.append(None)
        normalized = [norm(c) for c in cells]
        if all(v == "" for v in normalized):
            continue
        base = dict(zip(CANONICAL_COLS, normalized))
        for pin_conn in _expand_connector(base["Connector"]):
            rows.append({**base, "Connector": pin_conn})

    try:
        image = find_image_for_sheet(sheet_id, archived_dir)
    except FileNotFoundError:
        if not allow_missing_image:
            raise
        image = ""

    return {"image": image, "sheet": sheet_id, "rows": rows}


def build_all(xlsx_path: Path, archived_dir: Path, out_dir: Path,
              allow_missing_image: bool = False) -> list[Path]:
    xlsx_path = Path(xlsx_path)
    archived_dir = Path(archived_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.load_workbook(xlsx_path, data_only=True)
    written: list[Path] = []
    for sheet_id in wb.sheetnames:
        data = load_sheet(wb, sheet_id, archived_dir,
                          allow_missing_image=allow_missing_image)
        out_path = out_dir / f"{sheet_id}.json"
        out_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        written.append(out_path)
    return written


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx", help="path to source workbook")
    ap.add_argument("--out", default="./gt",
                    help="output directory for {sheet}.json files "
                         "(default: ./gt relative to CWD)")
    ap.add_argument("--archived-dir",
                    default=str(Path(__file__).resolve().parent.parent),
                    help="directory to recursively search for "
                         "{sheet_id}_*.png/pdf (default: pdfs/)")
    ap.add_argument("--allow-missing-image", action="store_true",
                    help="emit JSON with image='' when no PNG/PDF is found "
                         "(useful before the source files are staged)")
    args = ap.parse_args()

    xlsx = Path(args.xlsx)
    if not xlsx.exists():
        print(f"[convert] xlsx not found: {xlsx}", file=sys.stderr)
        return 1

    paths = build_all(xlsx, Path(args.archived_dir), Path(args.out),
                      allow_missing_image=args.allow_missing_image)
    print(f"[convert] wrote {len(paths)} files to {args.out}")
    for p in paths:
        print(f"  - {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
