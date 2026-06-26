"""L2 rule engine — three seed rules cover spec §5.1."""
import pytest

from core.pipeline.l2_engine import evaluate
from core.pipeline.registry import RULES_REGISTRY, load_all
from core.pipeline.types import Endpoint, L1Result


@pytest.fixture(autouse=True)
def _load_rules():
    load_all()


def _l1(*, device=None, endpoint_kind="pin", start_degree=2):
    ep = Endpoint(kind=endpoint_kind, pin_id=99 if endpoint_kind == "pin" else None,
                  xy=(0, 0) if endpoint_kind != "none" else None,
                  path_length_pt=10.0)
    return L1Result(device_type=device, terminal=None, confidence=None,
                    endpoint=ep, start_degree=start_degree, crop_path=None)


def test_r1_triggers_when_start_degree_zero():
    triggered, esc = evaluate(_l1(device="Foo", start_degree=0))
    assert "R1_bfs_dead" in triggered and esc is True


def test_r1_triggers_when_endpoint_none():
    triggered, esc = evaluate(_l1(device=None, endpoint_kind="none", start_degree=1))
    assert "R1_bfs_dead" in triggered and esc is True


def test_r1b_triggers_on_dead_end():
    triggered, esc = evaluate(_l1(device="Foo", endpoint_kind="dead_end"))
    assert "R1b_endpoint_not_pin" in triggered and esc is True


def test_r2_triggers_when_device_contains_xcode():
    triggered, esc = evaluate(_l1(device="Heater *2 (X305)", endpoint_kind="pin"))
    assert "R2_endpoint_contains_xcode" in triggered and esc is True


def test_no_rule_triggers_on_clean_result():
    triggered, esc = evaluate(_l1(device="RC top light primary light (TL17)",
                                   endpoint_kind="pin"))
    assert triggered == []
    assert esc is False


def test_three_rules_registered():
    expected = {"R1_bfs_dead", "R1b_endpoint_not_pin", "R2_endpoint_contains_xcode"}
    assert expected.issubset(set(RULES_REGISTRY.keys()))
