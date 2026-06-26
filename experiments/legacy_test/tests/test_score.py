"""scorer.score 的集成测试：构造 mini raw / gt / meta 跑 score_run。"""
from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
import yaml

from scorer import score as score_mod
from scorer.score import rename_keys, score_run


# ---------------- rename_keys ----------------

def test_rename_keys_basic():
    rows = [{"ecu_type": "DCU", "connected_device": "Heater", "interface": "X"}]
    schema = {
        "ecu_type": "ECU_Type",
        "interface": "Interface",
        "connected_device": "Device_Type",
        "connector": "Connector",
        "index": "Index",
    }
    out = rename_keys(rows, schema)
    assert out == [{
        "ECU_Type": "DCU",
        "Interface": "X",
        "Device_Type": "Heater",
        "Connector": "",
        "Index": "",
    }]


# ---------------- helpers ----------------

def _write_mini_prompt(tmp_path: Path, version: str, normalize: dict) -> Path:
    """在 tmp_path 下伪造一个 prompts/<version>/ 目录，monkey 用得上。"""
    pdir = tmp_path / "prompts" / version
    pdir.mkdir(parents=True)
    (pdir / "prompt.md").write_text("mini prompt body", encoding="utf-8")
    meta = {
        "name": version,
        "output_schema": {
            "ecu_type": "ECU_Type",
            "interface": "Interface",
            "connected_device": "Device_Type",
            "connector": "Connector",
            "index": "Index",
        },
        "normalize": normalize,
    }
    (pdir / "meta.yaml").write_text(yaml.safe_dump(meta), encoding="utf-8")
    return tmp_path / "prompts"


def _patch_prompts_dir(monkeypatch, prompts_dir: Path) -> None:
    """重定向 prompts.loader.PROMPTS_DIR + scorer.score.PROMPTS_DIR 到 tmp。"""
    import prompts.loader as loader_mod

    monkeypatch.setattr(loader_mod, "PROMPTS_DIR", prompts_dir)
    monkeypatch.setattr(score_mod, "PROMPTS_DIR", prompts_dir)


# ---------------- score_run ----------------

def test_score_run_perfect_f1(tmp_path, monkeypatch):
    """1 张图、2 行 predicted、2 行 gt 同 key → overall F1 = 1.0。"""
    prompts_dir = _write_mini_prompt(
        tmp_path,
        "vtest",
        {"trim": True, "collapse_ws": True, "case_insensitive": True},
    )
    _patch_prompts_dir(monkeypatch, prompts_dir)

    raw = [{
        "image": "1_foo.png",
        "elapsed": 10.0,
        "overall_success": True,
        "parsed_data": {
            "interfaces": [
                {"ecu_type": "DCU", "interface": "Heater",
                 "connected_device": "Light", "connector": "X1", "index": ""},
                {"ecu_type": "BCM", "interface": "CAN",
                 "connected_device": "Door", "connector": "X2", "index": "1"},
            ],
            "notes": "ok",
        },
    }]
    raw_path = tmp_path / "raw.json"
    raw_path.write_text(json.dumps(raw), encoding="utf-8")

    gt_dir = tmp_path / "gt"
    gt_dir.mkdir()
    gt_data = {
        "image": "1_foo.png",
        "sheet": "1",
        "rows": [
            {"ECU_Type": "DCU", "Interface": "Heater",
             "Device_Type": "Light", "Connector": "X1", "Index": ""},
            {"ECU_Type": "BCM", "Interface": "CAN",
             "Device_Type": "Door", "Connector": "X2", "Index": "1"},
        ],
    }
    (gt_dir / "1.json").write_text(json.dumps(gt_data), encoding="utf-8")

    out_path = tmp_path / "out" / "eval.json"
    result = score_run(
        raw_path=raw_path,
        gt_dir=gt_dir,
        archived_dir=tmp_path / "archived",
        version="vtest",
        run_id="20260522_000000",
        out_path=out_path,
    )

    assert result["overall"]["f1"] == 1.0
    assert result["overall"]["tp"] == 2
    assert result["n_images"] == 1
    assert result["images"][0]["scores"]["tp"] == 2
    assert result["images"][0]["scores"]["fp"] == 0
    assert result["images"][0]["scores"]["fn"] == 0
    # eval.json 真落盘
    assert out_path.exists()
    written = json.loads(out_path.read_text(encoding="utf-8"))
    assert written["overall"]["f1"] == 1.0
    assert written["prompt_version"] == "vtest"
    assert written["run_id"] == "20260522_000000"
    assert written["prompt_sha"]  # 非空


def test_score_run_partial_match(tmp_path, monkeypatch):
    """partial：3 predicted / 3 gt，2 共有 → tp=2 fp=1 fn=1，F1=2/3。"""
    prompts_dir = _write_mini_prompt(
        tmp_path,
        "vtest",
        {"trim": True, "case_insensitive": True},
    )
    _patch_prompts_dir(monkeypatch, prompts_dir)

    raw = [{
        "image": "2_bar.png",
        "elapsed": 5.0,
        "overall_success": True,
        "parsed_data": {
            "interfaces": [
                {"ecu_type": "A", "interface": "I", "connected_device": "D1",
                 "connector": "C", "index": ""},
                {"ecu_type": "B", "interface": "I", "connected_device": "D2",
                 "connector": "C", "index": ""},
                {"ecu_type": "Z", "interface": "I", "connected_device": "ZZ",
                 "connector": "C", "index": ""},
            ],
            "notes": "",
        },
    }]
    raw_path = tmp_path / "raw.json"
    raw_path.write_text(json.dumps(raw), encoding="utf-8")

    gt_dir = tmp_path / "gt"
    gt_dir.mkdir()
    gt_data = {
        "image": "2_bar.png",
        "sheet": "2",
        "rows": [
            {"ECU_Type": "A", "Interface": "I", "Device_Type": "D1",
             "Connector": "C", "Index": ""},
            {"ECU_Type": "B", "Interface": "I", "Device_Type": "D2",
             "Connector": "C", "Index": ""},
            {"ECU_Type": "Q", "Interface": "I", "Device_Type": "QQ",
             "Connector": "C", "Index": ""},
        ],
    }
    (gt_dir / "2.json").write_text(json.dumps(gt_data), encoding="utf-8")

    out_path = tmp_path / "out" / "eval.json"
    result = score_run(
        raw_path=raw_path,
        gt_dir=gt_dir,
        archived_dir=tmp_path / "archived",
        version="vtest",
        run_id="20260522_010000",
        out_path=out_path,
    )

    o = result["overall"]
    assert o["tp"] == 2
    assert o["fp"] == 1
    assert o["fn"] == 1
    # P = R = 2/3, F1 = 2/3
    assert math.isclose(o["f1"], 2 / 3, rel_tol=1e-9)

    img = result["images"][0]
    assert img["scores"]["tp"] == 2
    assert len(img["diff"]["fp"]) == 1
    assert len(img["diff"]["fn"]) == 1
    # predicted_rows 已被改写成 canonical 列名
    assert "ECU_Type" in img["predicted_rows"][0]
    assert "ecu_type" not in img["predicted_rows"][0]
