"""Loop CLI 集成测试：paths + __main__ 派发。run_round 走真实 runner 太慢，单测它太重，放到手动 smoke 里。"""
from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

from loop import __main__ as loop_main
from loop import paths


def test_new_run_id_format():
    rid = paths.new_run_id()
    datetime.strptime(rid, "%Y%m%d_%H%M%S")
    assert len(rid) == 15


def test_list_runs_empty_when_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "RESULT_ROOT", tmp_path)
    assert paths.list_runs("v999") == []
    assert paths.latest_run("v999") is None


def test_list_runs_sorted_and_latest(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "RESULT_ROOT", tmp_path)
    (tmp_path / "v1" / "20260101_000000").mkdir(parents=True)
    (tmp_path / "v1" / "20260301_120000").mkdir(parents=True)
    (tmp_path / "v1" / "20260201_080000").mkdir(parents=True)
    assert paths.list_runs("v1") == [
        "20260101_000000", "20260201_080000", "20260301_120000",
    ]
    assert paths.latest_run("v1") == "20260301_120000"


def test_path_helpers(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "RESULT_ROOT", tmp_path)
    assert paths.raw_path("v1", "T").name == "raw.json"
    assert paths.eval_path("v1", "T").name == "eval.json"
    assert paths.log_path("v1", "T").name == "runner.log"
    assert paths.run_dir("v1", "T") == tmp_path / "v1" / "T"


def test_cli_no_subcommand_exits(capsys):
    with pytest.raises(SystemExit):
        loop_main.main([])


def test_cli_gt_build_invokes_loader(monkeypatch, tmp_path):
    """gt-build 子命令应该调 ground_truth.loader.build_all。"""
    called = {}

    def fake_build_all(xlsx, archived, out):
        called["xlsx"] = xlsx
        called["out"] = out
        return [out / "1.json"]

    import ground_truth.loader as gt_loader
    monkeypatch.setattr(gt_loader, "build_all", fake_build_all)
    rc = loop_main.main(["gt-build"])
    assert rc == 0
    assert "xlsx" in called


def test_cli_score_resolves_default_run(monkeypatch, tmp_path, capsys):
    """score 子命令不传 --run 时应取 latest_run。"""
    monkeypatch.setattr(paths, "RESULT_ROOT", tmp_path)
    rd = tmp_path / "v1" / "20260101_000000"
    rd.mkdir(parents=True)
    raw = rd / "raw.json"
    raw.write_text("[]", encoding="utf-8")

    captured = {}

    def fake_score_run(*, raw_path, gt_dir, archived_dir, version, run_id, out_path):
        captured["version"] = version
        captured["run_id"] = run_id
        captured["raw_path"] = raw_path
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text("{}", encoding="utf-8")
        return {"overall": {"precision": 0.5, "recall": 0.5, "f1": 0.5,
                            "tp": 1, "fp": 1, "fn": 1}}

    import scorer.score as scorer_score
    monkeypatch.setattr(scorer_score, "score_run", fake_score_run)
    rc = loop_main.main(["score", "--prompt", "v1"])
    assert rc == 0
    assert captured["version"] == "v1"
    assert captured["run_id"] == "20260101_000000"


def test_cli_score_missing_run_exits(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "RESULT_ROOT", tmp_path)
    with pytest.raises(SystemExit) as e:
        loop_main.main(["score", "--prompt", "v1"])
    assert "没有任何 run" in str(e.value)


def test_cli_refine_passes_args(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "RESULT_ROOT", tmp_path)
    (tmp_path / "v1" / "20260101_000000").mkdir(parents=True)
    captured = {}

    def fake_refine(*, version, run_id, model):
        captured["version"] = version
        captured["run_id"] = run_id
        captured["model"] = model
        return Path(tmp_path) / "v2.draft.md"

    import refiner.refine as refiner_refine
    monkeypatch.setattr(refiner_refine, "refine", fake_refine)
    rc = loop_main.main(["refine", "--prompt", "v1", "--model", "opus"])
    assert rc == 0
    assert captured == {"version": "v1", "run_id": "20260101_000000", "model": "opus"}


def test_parse_only_splits():
    assert loop_main._parse_only(None) is None
    assert loop_main._parse_only("") is None
    assert loop_main._parse_only("1,3,5") == ["1", "3", "5"]
    assert loop_main._parse_only(" 1 , 3 ") == ["1", "3"]
