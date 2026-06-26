"""compare_to_truth helpers: _norm, _to_index — table-driven."""
import pytest

from core.pipeline.eval.compare_to_truth import _norm, _to_index


@pytest.mark.parametrize("raw, expected", [
    ("PuMu \n(36W)",              "pumu36w"),
    ("PuMu (36W)",                "pumu36w"),
    ("Top Light -TL14\n(350mA, 3W)", "toplighttl14350ma3w"),
    ("Top Light -TL14 (350mA,3W)",   "toplighttl14350ma3w"),
    ("", ""),
    (None, ""),
    ("DCU", "dcu"),
])
def test_norm_strips_whitespace_and_commas(raw, expected):
    assert _norm(raw) == expected


@pytest.mark.parametrize("stem, expected", [
    ("1_MD70 P_Fit AdV_Concept", "1"),
    ("13_(2024-020) MD90 P-Fit ...", "13"),
    ("Sheet1", "1"),
    ("Sheet13", "13"),
    ("1", "1"),
    ("foobar", "foobar"),
])
def test_to_index_extracts_first_digit_run(stem, expected):
    assert _to_index(stem) == expected
