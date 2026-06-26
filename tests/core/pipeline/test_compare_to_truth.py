"""compare_to_truth: 5-bucket logic on synthetic fixtures."""
import json
from pathlib import Path

from core.pipeline.eval.compare_to_truth import compare


def _write(p: Path, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(obj, ensure_ascii=False))


def test_five_buckets(tmp_path):
    pdir = tmp_path / "pipeline"
    tdir = tmp_path / "truth"

    _write(pdir / "1_foo.json", {"interfaces": [
        {"ecu_type": "DCU", "interface": "Heater", "connector": "X305_3",
         "device_type": "Double Flap Heater", "index": ""},
        {"ecu_type": "DCU", "interface": "Heater", "connector": "X305_4",
         "device_type": "Wrong Name", "index": ""},
        {"ecu_type": "DCU", "interface": "Heater", "connector": "X310_9",
         "device_type": "Spurious", "index": ""},
    ]})
    _write(tdir / "1.json", {"rows": [
        {"ECU_Type": "DCU", "Interface": "Heater", "Connector": "X305_3",
         "Device_Type": "double  flap heater", "Index": ""},
        {"ECU_Type": "DCU", "Interface": "Heater", "Connector": "X305_4",
         "Device_Type": "Real Name", "Index": ""},
        {"ECU_Type": "DCU", "Interface": "Heater", "Connector": "X305_5",
         "Device_Type": "Missing Device", "Index": ""},
    ]})
    rep = compare(pdir, tdir)
    assert rep["totals"]["match"] == 1
    assert rep["totals"]["diff_value"] == 1
    assert rep["totals"]["test_missed"] == 1
    assert rep["totals"]["test_extra"] == 1
    assert rep["device_hit_rate"] == 0.5
