"""L3 agent loop — terminates on mark_connected/empty, falls back on budget."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.pipeline.l3_loop import run_l3
from core.pipeline.registry import load_all
from core.pipeline.types import Context, Endpoint, L1Result, PinTask


@pytest.fixture(autouse=True)
def _load():
    load_all()


def _block(type_, **kw):
    b = MagicMock()
    b.type = type_
    for k, v in kw.items():
        setattr(b, k, v)
    return b


def _resp(*blocks, in_tok=100, out_tok=50):
    r = MagicMock()
    r.content = list(blocks)
    r.usage.input_tokens = in_tok
    r.usage.output_tokens = out_tok
    return r


def _ctx(tmp_path):
    return Context(
        pdf_path=Path("/dev/null"), png_path=None, out_dir=tmp_path,
        pdf_stem="t", page=None, png_img=None,
        scale_png_per_pt=1.0, client=MagicMock(),
    )


def _l1():
    ep = Endpoint(kind="dead_end", pin_id=None, xy=(100, 100), path_length_pt=20)
    return L1Result(device_type="Heater *2 (X305)", terminal="+",
                    confidence="medium", endpoint=ep, start_degree=2,
                    crop_path=None)


def _task():
    return PinTask(pdf_stem="t", interface="Heater", connector="X305_3",
                   pin_rect_pdf=(0, 0, 1, 1), anchor_xy_pdf=(0, 0),
                   pin_label_text="1")


def test_terminates_on_mark_connected(tmp_path):
    ctx = _ctx(tmp_path)
    ctx.client.messages.create.return_value = _resp(
        _block("tool_use", id="t1", name="mark_connected",
               input={"device_type": "Double Flap Heater (12V, 2W)",
                      "reason": "wire reaches heater symbol body"}),
    )
    v = run_l3(_task(), _l1(), ["R2_endpoint_contains_xcode"], ctx)
    assert v.source == "l3" and v.connected and v.device_type == "Double Flap Heater (12V, 2W)"


def test_falls_back_to_l1_when_budget_exhausted_and_l1_has_device(tmp_path):
    ctx = _ctx(tmp_path)
    ctx.client.messages.create.return_value = _resp(
        _block("text", text="hmm"),
    )
    v = run_l3(_task(), _l1(), ["R1b_endpoint_not_pin"], ctx)
    assert v.source == "l1_on_budget_fallback"
    assert v.connected is True
    assert v.device_type == "Heater *2 (X305)"
    assert v.reason == "budget_exceeded"


def test_falls_back_to_unresolved_when_budget_exhausted_and_l1_empty(tmp_path):
    ctx = _ctx(tmp_path)
    ctx.client.messages.create.return_value = _resp(
        _block("text", text="hmm"),
    )
    ep = Endpoint(kind="dead_end", pin_id=None, xy=(0, 0), path_length_pt=0)
    l1_empty = L1Result(device_type=None, terminal=None, confidence=None,
                        endpoint=ep, start_degree=0, crop_path=None)
    v = run_l3(_task(), l1_empty, ["R1b_endpoint_not_pin"], ctx)
    assert v.source == "budget_fallback"
    assert v.connected is False
    assert v.device_type is None


def test_handles_multi_turn_with_tool_results(tmp_path):
    ctx = _ctx(tmp_path)
    second = _resp(_block("tool_use", id="t2", name="mark_connected",
                          input={"device_type": "Foo", "reason": "ok"}))
    first = _resp(_block("tool_use", id="t1", name="ask_opus_again",
                         input={"crop_id": "l1_anchor", "hint": "re-read"}))
    ctx.client.messages.create.side_effect = [first, second]
    v = run_l3(_task(), _l1(), [], ctx)
    assert v.device_type == "Foo"
    assert ctx.client.messages.create.call_count == 2
