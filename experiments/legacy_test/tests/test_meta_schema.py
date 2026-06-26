"""Guard: every prompts/v*/meta.yaml must declare output_schema + normalize.

scorer/score.py reads both at runtime; missing them silently corrupts F1.
"""
from pathlib import Path

import pytest
import yaml

PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
REQUIRED_SCHEMA_KEYS = {"ecu_type", "interface", "connector", "index"}
REQUIRED_NORMALIZE_KEYS = {"trim", "collapse_ws", "strip_parens", "case_insensitive"}


def _version_dirs():
    return sorted(p for p in PROMPTS_DIR.iterdir() if p.is_dir() and p.name.startswith("v"))


@pytest.mark.parametrize("vdir", _version_dirs(), ids=lambda p: p.name)
def test_meta_has_output_schema_and_normalize(vdir):
    meta_path = vdir / "meta.yaml"
    assert meta_path.exists(), f"missing {meta_path}"
    meta = yaml.safe_load(meta_path.read_text(encoding="utf-8"))

    schema = meta.get("output_schema")
    assert isinstance(schema, dict), f"{vdir.name}: output_schema missing or not a dict"
    missing_schema = REQUIRED_SCHEMA_KEYS - set(schema.keys())
    assert not missing_schema, f"{vdir.name}: output_schema missing keys {missing_schema}"
    assert "device_type" in schema or "connected_device" in schema, (
        f"{vdir.name}: output_schema must map either 'device_type' or 'connected_device' to a canonical column"
    )

    norm = meta.get("normalize")
    assert isinstance(norm, dict), f"{vdir.name}: normalize missing or not a dict"
    missing_norm = REQUIRED_NORMALIZE_KEYS - set(norm.keys())
    assert not missing_norm, f"{vdir.name}: normalize missing keys {missing_norm}"
