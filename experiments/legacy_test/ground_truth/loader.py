"""Ground truth loader: source.xlsx → ground_truth/{N}.json (canonical schema).

See docs/superpowers/specs/2026-05-22-prompt-refinement-loop-design.md §4.2.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import openpyxl

# Canonical column order — must match GT sheet header and downstream scorer expectations.
CANONICAL_COLS: list[str] = [
    "ECU_Type",
    "Interface",
    "Device_Type",
    "Connector",
    "Index",
]

_WS_RE = re.compile(r"\s+")


def norm(v: Any) -> str:
    """Normalize a cell value.

    - None → ''
    - Replace newlines with space
    - Collapse runs of whitespace into single space
    - Trim leading / trailing whitespace
    """
    if v is None:
        return ""
    s = str(v).replace("\n", " ").replace("\r", " ")
    s = _WS_RE.sub(" ", s)
    return s.strip()


def find_image_for_sheet(sheet_id: str, archived_dir: Path) -> str:
    """Resolve sheet_id → unique PNG filename in archived_dir.

    Globs ``{sheet_id}_*.png``. Raises FileNotFoundError if none,
    ValueError if more than one matches.
    """
    archived_dir = Path(archived_dir)
    matches = sorted(archived_dir.glob(f"{sheet_id}_*.png"))
    if len(matches) == 0:
        raise FileNotFoundError(
            f"no PNG for sheet '{sheet_id}' in {archived_dir} "
            f"(pattern '{sheet_id}_*.png')"
        )
    if len(matches) > 1:
        names = [m.name for m in matches]
        raise ValueError(
            f"multiple PNGs for sheet '{sheet_id}' in {archived_dir}: {names}"
        )
    return matches[0].name


def load_sheet(wb, sheet_id: str, archived_dir: Path) -> dict:
    """Read one sheet into the canonical dict (§4.2).

    Header row is validated against CANONICAL_COLS. Data rows that are
    entirely empty (all cells → '') are skipped.
    """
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
        # Pad / truncate to expected width
        cells = list(raw_row[: len(CANONICAL_COLS)])
        while len(cells) < len(CANONICAL_COLS):
            cells.append(None)
        normalized = [norm(c) for c in cells]
        if all(v == "" for v in normalized):
            continue  # skip blank rows
        rows.append(dict(zip(CANONICAL_COLS, normalized)))

    return {
        "image": find_image_for_sheet(sheet_id, archived_dir),
        "sheet": sheet_id,
        "rows": rows,
    }


def build_all(xlsx_path: Path, archived_dir: Path, out_dir: Path) -> list[Path]:
    """Convert every sheet in xlsx_path to out_dir/{sheet_id}.json.

    Returns the list of written paths (in sheet order).
    """
    xlsx_path = Path(xlsx_path)
    archived_dir = Path(archived_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.load_workbook(xlsx_path, data_only=True)

    written: list[Path] = []
    for sheet_id in wb.sheetnames:
        data = load_sheet(wb, sheet_id, archived_dir)
        out_path = out_dir / f"{sheet_id}.json"
        out_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        written.append(out_path)
    return written
