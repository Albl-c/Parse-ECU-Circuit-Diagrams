"""R1b: BFS terminated at a non-pin leaf — likely inside device symbol."""
from typing import Optional

from core.pipeline.registry import register_rule
from core.pipeline.types import L1Result


@register_rule(id="R1b_endpoint_not_pin",
               description="endpoint_kind=='dead_end' (BFS into device interior)")
def trigger(l1: L1Result) -> Optional[str]:
    if l1.endpoint.kind == "dead_end":
        return "endpoint_kind=dead_end"
    return None
