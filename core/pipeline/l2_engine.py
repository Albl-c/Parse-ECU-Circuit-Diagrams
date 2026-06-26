"""L2: walk RULES_REGISTRY; return triggered IDs and whether to escalate."""
from __future__ import annotations

from core.pipeline.registry import RULES_REGISTRY, load_all
from core.pipeline.types import L1Result


def evaluate(l1: L1Result) -> tuple[list[str], bool]:
    load_all()
    triggered: list[str] = []
    for rule in RULES_REGISTRY.values():
        reason = rule.trigger(l1)
        if reason:
            triggered.append(rule.id)
    return triggered, bool(triggered)
