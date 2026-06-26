"""Tool registry + terminate flag semantics."""
from types import SimpleNamespace
from unittest.mock import MagicMock

from core.pipeline.registry import TOOLS_REGISTRY, load_all


def setup_module(_):
    load_all()


def test_four_tools_registered():
    assert {"recrop", "ask_opus_again", "mark_connected", "mark_empty"} \
        .issubset(set(TOOLS_REGISTRY.keys()))


def test_terminating_tools_return_terminate_flag():
    for name in ("mark_connected", "mark_empty"):
        t = TOOLS_REGISTRY[name]
        args = ({"device_type": "X", "reason": "r"} if name == "mark_connected"
                else {"reason": "r"})
        out = t.execute(args, ctx=None)
        assert out.get("__terminate__") is True
        assert out["verdict"]["source"] == "l3"


def test_non_terminating_tools_do_not_terminate(tmp_path):
    ctx = SimpleNamespace(png_img=None, out_dir=tmp_path, pdf_stem="t",
                          _current_pin_slug="X1_1", scale_png_per_pt=1.0)
    out = TOOLS_REGISTRY["recrop"].execute(
        {"center_xy_pdf": [0, 0], "pad": 700, "crop_id": "x"}, ctx,
    )
    assert "__terminate__" not in out


def test_recrop_anthropic_schema_has_required_fields():
    t = TOOLS_REGISTRY["recrop"]
    s = t.anthropic_schema()
    assert s["name"] == "recrop"
    assert "center_xy_pdf" in s["input_schema"]["required"]
    assert "pad" in s["input_schema"]["required"]
