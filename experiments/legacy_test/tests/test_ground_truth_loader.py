"""Tests for ground_truth.loader."""
import json
from pathlib import Path

import pytest

from ground_truth.loader import (
    build_all,
    find_image_for_sheet,
    load_sheet,
    norm,
)

import openpyxl

REPO_ROOT = Path(__file__).resolve().parents[1]
XLSX_PATH = REPO_ROOT / "ground_truth" / "source.xlsx"
ARCHIVED_DIR = REPO_ROOT / "pdf_processor" / "archived"

CANONICAL_COLS = ["ECU_Type", "Interface", "Device_Type", "Connector", "Index"]


def test_norm_strips_whitespace_and_newlines():
    assert norm("  hello\n world  ") == "hello world"


def test_norm_none_to_empty():
    assert norm(None) == ""


def test_norm_collapses_multiple_whitespace():
    assert norm("a\t\tb \n\n c") == "a b c"


def test_find_image_for_sheet_unique(tmp_path):
    (tmp_path / "3_foo.png").write_bytes(b"")
    assert find_image_for_sheet("3", tmp_path) == "3_foo.png"


def test_find_image_for_sheet_missing_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        find_image_for_sheet("3", tmp_path)


def test_find_image_for_sheet_multiple_raises(tmp_path):
    (tmp_path / "3_foo.png").write_bytes(b"")
    (tmp_path / "3_bar.png").write_bytes(b"")
    with pytest.raises(ValueError):
        find_image_for_sheet("3", tmp_path)


def test_find_image_for_sheet_prefix_not_confused(tmp_path):
    # "1_foo.png" should not match sheet "11"
    (tmp_path / "1_foo.png").write_bytes(b"")
    (tmp_path / "11_bar.png").write_bytes(b"")
    assert find_image_for_sheet("1", tmp_path) == "1_foo.png"
    assert find_image_for_sheet("11", tmp_path) == "11_bar.png"


def test_load_sheet_real():
    wb = openpyxl.load_workbook(XLSX_PATH, data_only=True)
    data = load_sheet(wb, "1", ARCHIVED_DIR)

    assert data["sheet"] == "1"
    assert data["image"].startswith("1_") and data["image"].endswith(".png")
    assert isinstance(data["rows"], list)
    assert len(data["rows"]) > 0

    for row in data["rows"]:
        assert list(row.keys()) == CANONICAL_COLS
        # All values are normalized strings (no None, no leading/trailing ws, no \n)
        for v in row.values():
            assert isinstance(v, str)
            assert "\n" not in v
            assert v == v.strip()
        # Index column should be empty string (sheet always has None there)
        assert row["Index"] == ""


def test_build_all_writes_11_files(tmp_path):
    paths = build_all(XLSX_PATH, ARCHIVED_DIR, tmp_path)
    assert len(paths) == 11
    json_files = sorted(tmp_path.glob("*.json"))
    assert len(json_files) == 11
    expected_names = {f"{i}.json" for i in range(1, 12)}
    assert {p.name for p in json_files} == expected_names

    # Spot check content of file "1.json"
    data = json.loads((tmp_path / "1.json").read_text(encoding="utf-8"))
    assert data["sheet"] == "1"
    assert data["image"].startswith("1_")
    assert len(data["rows"]) > 0
    assert list(data["rows"][0].keys()) == CANONICAL_COLS
